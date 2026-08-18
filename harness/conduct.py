"""Thin synchronous HTTP client for Conduct's `/jobs` API.

Used by the bench runner to orchestrate `code_generation` -> `code_eval`
loops harness-side (per the "clients orchestrate, primitives are dumb"
stance from gotoplanb/conduct#22 and the README framing). Mirrors only the
endpoints the bench needs; not a full SDK.

Auth: `CONDUCT_BASE_URL` + `CONDUCT_TOKEN` env vars. Token is a client API
key minted by Conduct's `make seed` / `POST /clients` / Clients UI — format
`cdt_<random>`. See conduct/docs/auth.md for details. The admin key is
NOT what bench runs should use — admin bypasses per-client rate limits
and ownership scoping that keep multi-client deployments honest.

The MCP wrapper (mcp_server.py) sits in front of the same routes and adds
an OAuth-bearer principal layer. The client surface is the same — both
go through the routing engine, neither lets the client pick models. Multi-
model bench fan-out is `force_shadows=True` over a Conduct-configured
`eval_shadow_models` set; see bench/runner/orchestrator.py.
"""

from __future__ import annotations

import logging
import os
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx
from opentelemetry.instrumentation.httpx import HTTPXClientInstrumentor

from harness import telemetry
from harness.telemetry import get_tracer

TERMINAL_STATUSES = frozenset({"complete", "failed", "cancelled"})

log = logging.getLogger(__name__)
_tracer = get_tracer(__name__)


class ConductError(RuntimeError):
    """Any non-2xx response, transport failure, or terminal-failed job."""


@dataclass(frozen=True)
class Job:
    """Subset of Conduct's `JobOut` the bench actually reads.

    Used for both primary jobs and code_eval evaluator jobs. Shadows have
    their own dataclass (`Shadow`) because the /shadows endpoint returns a
    slightly different shape (no task_type, no metadata).
    """

    job_id: str
    status: str
    task_type: str
    model_used: str | None
    response: str | None
    error: str | None
    media_url: str | None
    metadata: dict[str, Any]

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> Job:
        return cls(
            job_id=str(d["job_id"]),
            status=str(d["status"]),
            task_type=str(d["task_type"]),
            model_used=d.get("model_used"),
            response=d.get("response"),
            error=d.get("error"),
            media_url=d.get("media_url"),
            metadata=d.get("metadata") or {},
        )


@dataclass(frozen=True)
class Shadow:
    """One eval-shadow row from GET /jobs/{parent_id}/shadows.

    `shadow_id` is the field the bench passes as `inputs.target_job_id` to
    code_eval — Conduct's `_resolve_code_eval_target` accepts either a Job
    UUID or a JobShadow UUID (conduct#35).
    """

    shadow_id: str
    model: str
    status: str
    response: str | None
    error: str | None

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> Shadow:
        return cls(
            shadow_id=str(d["id"]),
            model=str(d["model"]),
            status=str(d["status"]),
            response=d.get("response"),
            error=d.get("error"),
        )


class ConductClient:
    """Synchronous wrapper. One instance per run; reuses an httpx.Client."""

    def __init__(
        self,
        base_url: str | None = None,
        token: str | None = None,
        *,
        timeout_s: float = 30.0,
    ) -> None:
        resolved_base = base_url or os.environ.get("CONDUCT_BASE_URL")
        resolved_token = token or os.environ.get("CONDUCT_TOKEN")
        if not resolved_base:
            raise ConductError(
                "CONDUCT_BASE_URL not set (and no base_url passed)"
            )
        if not resolved_token:
            raise ConductError(
                "CONDUCT_TOKEN not set (and no token passed) — mint a client "
                "API key (cdt_<random>) per conduct/docs/auth.md"
            )
        self._client = httpx.Client(
            base_url=resolved_base.rstrip("/"),
            headers={"Authorization": f"Bearer {resolved_token}"},
            timeout=timeout_s,
        )
        # Injects `traceparent` on every outbound request. Conduct instruments
        # FastAPI, which extracts it — so our client span becomes the parent of
        # conduct's server span for free. Per-instance (not the global
        # instrument()) so importing this module never mutates a caller's
        # unrelated httpx clients.
        HTTPXClientInstrumentor.instrument_client(self._client)

    def __enter__(self) -> ConductClient:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    def close(self) -> None:
        self._client.close()

    # ----- endpoints ----------------------------------------------------

    def create_job(
        self,
        *,
        task_type: str,
        prompt: str,
        system_prompt: str = "",
        inputs: dict[str, Any] | None = None,
        is_async: bool = False,
        force_shadows: bool = False,
    ) -> Job:
        """POST /jobs. Returns the job (possibly still pending if async).

        No `model` parameter — clients don't pick models. The routing rule
        for `task_type` decides the primary; `force_shadows=True` fans out
        every configured `eval_shadow_models` entry as a parallel JobShadow
        regardless of the rule's sampling rate. The harness multi-model
        bench depends on that fan-out path.
        """
        body: dict[str, Any] = {
            "task_type": task_type,
            "prompt": prompt,
            "system_prompt": system_prompt,
            "inputs": inputs or {},
            "async": is_async,
            "force_shadows": force_shadows,
        }
        resp = self._post("/jobs", json=body)
        # Async enqueue returns a minimal {job_id, status, poll_url} 202;
        # sync returns a full JobOut. Normalize by re-fetching when needed.
        if "task_type" not in resp:
            return self.get_job(str(resp["job_id"]))
        return Job.from_dict(resp)

    def get_job(self, job_id: str) -> Job:
        """GET /jobs/{job_id}."""
        return Job.from_dict(self._get(f"/jobs/{job_id}"))

    def list_shadows(self, parent_job_id: str) -> list[Shadow]:
        """GET /jobs/{parent_job_id}/shadows.

        Returns the eval-shadow rows for the given parent — one per model
        the routing rule fanned out to. Each carries its own `shadow_id`
        that can be passed as `inputs.target_job_id` to code_eval.
        """
        data = self._get(f"/jobs/{parent_job_id}/shadows")
        return [Shadow.from_dict(s) for s in (data.get("shadows") or [])]

    # ----- text-to-speech ----------------------------------------------

    def tts(
        self,
        text: str,
        *,
        voice: str = "",
        output_dir: str | os.PathLike[str],
        poll_timeout_s: float = 60.0,
    ) -> str | None:
        """Synthesize `text` in a logical `voice` and return the local path to
        the resulting audio, or None on any failure.

        `voice` is a logical name (conduct#51) resolved server-side; empty
        lets Conduct pick its default. The worker writes `output/{job}.mp3`,
        which — same host — Wander hands straight to Perform. Best-effort:
        narration must never take down the game, so every failure logs and
        returns None rather than raising.
        """
        with _tracer.start_as_current_span("wander.conduct.tts") as span:
            if voice:
                span.set_attribute("tts.voice", voice)
            body: dict[str, Any] = {"text": text}
            if voice:
                body["voice"] = voice
            try:
                resp = self._post("/tts", json=body)
                job_id = str(resp["job_id"])
                span.set_attribute(telemetry.JOB_ID, job_id)
                job = self.poll_until_terminal(job_id, timeout_s=poll_timeout_s)
            except (ConductError, KeyError) as e:
                log.warning("tts synth failed (voice=%r): %s", voice, e)
                return None
            if job.status != "complete":
                log.warning("tts job %s ended %s", job_id, job.status)
                return None
            path = Path(output_dir) / f"{job_id}.mp3"
            if not path.exists():
                log.warning("tts output missing on disk: %s", path)
                return None
            return str(path)

    def image(
        self,
        prompt: str,
        *,
        style: str = "",
        output_dir: str | os.PathLike[str],
        poll_timeout_s: float = 120.0,
    ) -> str | None:
        """Generate a still from `prompt` in a logical `style` and return the
        local path to the PNG, or None on failure (conduct#53).

        Mirrors `tts`: `style` is a logical name (`GET /styles`) resolved
        server-side; empty uses Conduct's default. The worker writes
        `output/{job}.png` for the same-host hand-off to Perform's visual
        surface. Slow (~20s uncached), so the caller runs this off the request
        path; a generous poll timeout. Best-effort → None, never raises.
        """
        with _tracer.start_as_current_span("wander.conduct.image") as span:
            if style:
                span.set_attribute("image.style", style)
            body: dict[str, Any] = {"prompt": prompt}
            if style:
                body["style"] = style
            try:
                resp = self._post("/image", json=body)
                job_id = str(resp["job_id"])
                span.set_attribute(telemetry.JOB_ID, job_id)
                job = self.poll_until_terminal(job_id, timeout_s=poll_timeout_s)
            except (ConductError, KeyError) as e:
                log.warning("image synth failed (style=%r): %s", style, e)
                return None
            if job.status != "complete":
                log.warning("image job %s ended %s", job_id, job.status)
                return None
            path = Path(output_dir) / f"{job_id}.png"
            if not path.exists():
                log.warning("image output missing on disk: %s", path)
                return None
            return str(path)

    # ----- polling ------------------------------------------------------

    def poll_until_terminal(
        self,
        job_id: str,
        *,
        interval_s: float = 2.0,
        timeout_s: float = 600.0,
    ) -> Job:
        """Block until the job hits complete/failed/cancelled, or raise on
        timeout. The interval intentionally stays short — Conduct's worker
        is fast for local jobs and we want responsive failure reporting.
        """
        # One span for the whole wait, not one per GET — the poll count is an
        # attribute, not a hundred sibling spans. This span is where a bench
        # run's wall-clock actually goes (the worker is doing the inference),
        # so its duration is the number worth staring at in Tempo.
        with _tracer.start_as_current_span("wander.conduct.poll") as span:
            span.set_attribute(telemetry.JOB_ID, job_id)
            deadline = time.monotonic() + timeout_s
            polls = 0
            while True:
                job = self.get_job(job_id)
                polls += 1
                if job.status in TERMINAL_STATUSES:
                    span.set_attribute(telemetry.POLL_COUNT, polls)
                    span.set_attribute("job.status", job.status)
                    if job.model_used:
                        span.set_attribute(telemetry.MODEL_USED, job.model_used)
                    return job
                if time.monotonic() >= deadline:
                    span.set_attribute(telemetry.POLL_COUNT, polls)
                    span.set_attribute("job.status", job.status)
                    raise ConductError(
                        f"job {job_id} did not reach terminal state within "
                        f"{timeout_s}s (last status: {job.status})"
                    )
                time.sleep(interval_s)

    def poll_shadows_until_terminal(
        self,
        parent_job_id: str,
        *,
        interval_s: float = 2.0,
        timeout_s: float = 600.0,
    ) -> list[Shadow]:
        """Wait for every shadow of `parent_job_id` to reach a terminal state.

        Conduct drains shadows from a *lower-priority* queue than primaries
        (SimpleWorker takes [main, media, shadow] left-to-right), so a shadow
        is routinely still `running` at the instant its primary goes
        `complete`. Reading shadow status once — which is what the bench used
        to do — therefore drops the slower model from the comparison on any
        spec the primary finishes quickly. The e4b-vs-12b differential is the
        whole point of the bench, so that silent drop is fatal to it.

        An empty shadow list means the routing rule has no eval_shadow_models
        for this client, not "they haven't been created yet" — Conduct writes
        the shadow rows when the job is submitted with force_shadows. So an
        empty first read returns immediately rather than blocking for the
        full timeout.

        On timeout we log and return the last-known states rather than
        raising: one wedged shadow shouldn't discard the results of the
        models that did finish. Non-terminal shadows fall through to the
        caller's existing "skipped" handling.
        """
        with _tracer.start_as_current_span("wander.conduct.poll_shadows") as span:
            span.set_attribute(telemetry.JOB_ID, parent_job_id)
            shadows = self.list_shadows(parent_job_id)
            span.set_attribute("bench.shadow_count", len(shadows))
            if not shadows:
                return []

            deadline = time.monotonic() + timeout_s
            polls = 0
            while True:
                polls += 1
                pending = [s for s in shadows if s.status not in TERMINAL_STATUSES]
                if not pending:
                    span.set_attribute(telemetry.POLL_COUNT, polls)
                    span.set_attribute("bench.shadow_pending", 0)
                    return shadows
                if time.monotonic() >= deadline:
                    span.set_attribute(telemetry.POLL_COUNT, polls)
                    span.set_attribute("bench.shadow_pending", len(pending))
                    return shadows
                time.sleep(interval_s)
                shadows = self.list_shadows(parent_job_id)

    # ----- internals ----------------------------------------------------

    def _get(self, path: str) -> dict[str, Any]:
        try:
            r = self._client.get(path)
        except httpx.HTTPError as e:
            raise ConductError(f"GET {path}: transport error: {e}") from e
        return self._unwrap(r, "GET", path)

    def _post(self, path: str, *, json: dict[str, Any]) -> dict[str, Any]:
        try:
            r = self._client.post(path, json=json)
        except httpx.HTTPError as e:
            raise ConductError(f"POST {path}: transport error: {e}") from e
        return self._unwrap(r, "POST", path)

    @staticmethod
    def _unwrap(
        r: httpx.Response, method: str, path: str
    ) -> dict[str, Any]:
        if r.status_code >= 400:
            raise ConductError(
                f"{method} {path}: {r.status_code} {r.text[:400]}"
            )
        # 202 Accepted (async enqueue) carries {job_id, status, poll_url} —
        # we'll re-fetch via get_job; either shape is a dict here.
        return r.json()
