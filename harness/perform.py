"""Thin HTTP client for Perform's playback API — Wander's narrator surface.

Wander drives Perform to make an episode *heard*: each scene's narrative and
the coaching feedback are spoken on Perform's `voice` bus via POST /speak (the
day-one OS-voice path — Perform SPEC §2, §6 step 1). Wander owns *what* is said,
the *order*, and *interruption*; Perform owns the speakers and knows nothing
about scenes, tiers, or generation (Perform SPEC §2 boundaries). One narrator
voice, one bus — deliberately the smallest useful thing, because Perform's own
SPEC warns that the multi-bus/ducking/treatment layer is "the fun part and
therefore the most likely to consume the project before step 1 is usable."

Two hard rules, both from Perform's constraints:

- **Best-effort.** If Perform is down, playback must never take down the game.
  Every call swallows transport/HTTP errors and returns; the scene still
  renders, just silently. Same posture as harness/telemetry.
- **Silent unless asked.** Perform SPEC §8: a run should never make noise
  unless explicitly enabled. So this is OFF unless `WANDER_PERFORM` is truthy —
  tests and ordinary `uvicorn` runs stay quiet by default.

Env:
- ``WANDER_PERFORM``          — "1"/"true"/"yes"/"on" to enable narration (default off).
- ``PERFORM_BASE_URL``        — default http://localhost:8770.
- ``WANDER_NARRATOR_VOICE``   — an OS ``say`` voice name; empty = system default.
- ``WANDER_PERFORM_TREATMENT``— clean | phone | internal_bridge | incident_bridge
  (default clean). Lets an incident session sound like a bridge without any
  per-scene authoring.
"""

from __future__ import annotations

import logging
import os
from collections.abc import Iterable

import httpx
from opentelemetry.instrumentation.httpx import HTTPXClientInstrumentor

from harness.telemetry import get_tracer

log = logging.getLogger(__name__)
_tracer = get_tracer(__name__)

# Perform's speech.MAX_CHARS. Over it, /speak returns 422; scene narratives are
# well under, but truncate defensively rather than let one long scene 422.
_MAX_CHARS = 2000
_VOICE_BUS = "voice"
_TRUTHY = {"1", "true", "yes", "on"}


class PerformClient:
    """Synchronous, reused across a run. Call `narrate_turn` from a FastAPI
    background task so the request never blocks on `say` synthesis."""

    def __init__(
        self,
        *,
        base_url: str,
        enabled: bool,
        voice: str = "",
        treatment: str = "clean",
        timeout_s: float = 10.0,
    ) -> None:
        self._base_url = base_url.rstrip("/")
        self._enabled = enabled
        self._voice = voice
        self._treatment = treatment
        self._timeout_s = timeout_s
        self._client: httpx.Client | None = None

    @classmethod
    def from_env(cls) -> PerformClient:
        return cls(
            base_url=os.environ.get("PERFORM_BASE_URL", "http://localhost:8770"),
            enabled=os.environ.get("WANDER_PERFORM", "").strip().lower() in _TRUTHY,
            voice=os.environ.get("WANDER_NARRATOR_VOICE", ""),
            treatment=os.environ.get("WANDER_PERFORM_TREATMENT", "clean"),
        )

    @property
    def enabled(self) -> bool:
        return self._enabled

    def _http(self) -> httpx.Client:
        # Lazily built: importing this module never opens a socket, and a
        # disabled performer never constructs a client at all.
        if self._client is None:
            client = httpx.Client(base_url=self._base_url, timeout=self._timeout_s)
            # Injects traceparent so a Perform span joins the Wander/Conduct
            # trace on the same work (Perform pins the shared OTel attr keys).
            HTTPXClientInstrumentor.instrument_client(client)
            self._client = client
        return self._client

    def stop_voice(self) -> None:
        """Interrupt and clear the voice bus. Called before a new scene so
        advancing cuts stale narration instead of queueing behind it —
        Wander drives Perform faster than a person can react (SPEC §3)."""
        if not self._enabled:
            return
        try:
            self._http().post(f"/buses/{_VOICE_BUS}/stop")
        except httpx.HTTPError as e:
            log.debug("perform stop_voice failed: %s", e)

    def speak(
        self,
        text: str,
        *,
        label: str,
        voice: str | None = None,
        treatment: str | None = None,
    ) -> None:
        """Place one utterance on the voice bus. Best-effort; empty text is a
        no-op. `voice` overrides the client default per-utterance (an empty
        string is an explicit "system default"); `None` keeps the client
        default. `label` is the opaque trace-correlation handle Perform logs
        but never interprets (SPEC §3)."""
        if not self._enabled:
            return
        flat = " ".join((text or "").split())
        if not flat:
            return
        if len(flat) > _MAX_CHARS:
            flat = flat[:_MAX_CHARS]
        body = {
            "text": flat,
            "voice": self._voice if voice is None else voice,
            "bus": _VOICE_BUS,
            "treatment": treatment or self._treatment,
            "label": label,
        }
        try:
            self._http().post("/speak", json=body)
        except httpx.HTTPError as e:
            log.debug("perform speak failed (%s): %s", label, e)

    def cue(self, asset: str, *, bus: str, label: str) -> None:
        """Place a built-in library asset (e.g. a `tone.*`) on a bus by logical
        name. Used for outcome cues on the music bus — a separate lane from the
        voice, so the tone plays concurrently and ducked under the narration.
        Best-effort."""
        if not self._enabled:
            return
        body = {
            "asset": asset,
            "media": "audio",
            "duration": {"kind": "intrinsic"},
            "label": label,
        }
        try:
            self._http().post(f"/buses/{bus}/items", json=body)
        except httpx.HTTPError as e:
            log.debug("perform cue failed (%s): %s", asset, e)

    def show_backdrop(
        self, path: str, *, label: str, transition: str = "dissolve"
    ) -> None:
        """Place a still on the backdrop bus (the visual surface, /surface).
        `until_replaced` so it holds until the next scene's backdrop swaps it
        in; `dissolve` because a hard cut between backdrops looks broken in a
        way it doesn't sound broken (SPEC §3). Best-effort."""
        if not self._enabled:
            return
        body = {
            "path": path,
            "media": "image",
            "duration": {"kind": "until_replaced"},
            "transition": transition,
            "label": label,
        }
        try:
            self._http().post("/buses/backdrop/items", json=body)
        except httpx.HTTPError as e:
            log.debug("perform show_backdrop failed (%s): %s", label, e)

    def play_path(
        self, path: str, *, label: str, treatment: str | None = None
    ) -> None:
        """Place an already-synthesized audio file on the voice bus. This is
        the scenario path: Conduct generated it, Wander hands over the local
        path (same host), Perform plays it (SPEC §4). Best-effort."""
        if not self._enabled:
            return
        body = {
            "path": path,
            "media": "audio",
            "duration": {"kind": "intrinsic"},
            "treatment": treatment or self._treatment,
            "label": label,
        }
        try:
            self._http().post(f"/buses/{_VOICE_BUS}/items", json=body)
        except httpx.HTTPError as e:
            log.debug("perform play_path failed (%s): %s", label, e)

    def narrate_turn(
        self, lines: Iterable[tuple[str, str, str]], *, stop_first: bool = True
    ) -> None:
        """Speak an ordered list of (text, label, voice) on the voice bus. Runs
        as a background task; the lines queue serially on the one bus and play
        in order. `voice` per line is a resolved voice name ("" = system
        default) — Wander resolves logical roles to voices (harness/cast.py)
        before calling. `stop_first` interrupts whatever was playing (a scene
        change); pass False to append (feedback then the next scene, uninterrupted)."""
        if not self._enabled:
            return
        with _tracer.start_as_current_span("wander.perform.narrate"):
            if stop_first:
                self.stop_voice()
            for text, label, voice in lines:
                self.speak(text, label=label, voice=voice)

    def close(self) -> None:
        if self._client is not None:
            self._client.close()
            self._client = None
