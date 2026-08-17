"""Narrator — turns a turn's lines into speech across the three services.

The scenario synthesis path (conduct#50 decision): for each line, Wander asks
**Conduct** to synthesize it in a logical voice (harness/cast.py names the
voice), takes the local `output/{job}.mp3` path Conduct writes, and hands it to
**Perform** to play on the voice bus. Wander owns *what* is said, the *order*,
and *interruption*; Conduct makes the audio; Perform owns the speakers.

Backends (``WANDER_SYNTH``):
- ``conduct`` (default) — Conduct TTS → path → Perform. Real registered voices.
- ``say`` — Perform's day-one OS `say` path, one system voice. No Conduct
  needed; the "say the migration finished" fallback. Logical cast names don't
  apply, so lines are spoken in the default voice.

Enable/silence follow the same rules as the pieces it drives: OFF unless
``WANDER_PERFORM`` is set, and best-effort throughout — if Conduct or Perform
is unreachable, the turn is silent, never broken.

Env:
- ``WANDER_PERFORM``      — enable narration (default off).
- ``WANDER_SYNTH``        — conduct | say (default conduct).
- ``CONDUCT_OUTPUT_DIR``  — where Conduct writes TTS output (default ~/conduct/output).
- plus the Perform vars (harness/perform.py) and Conduct creds (harness/conduct.py).
"""

from __future__ import annotations

import logging
import os
from collections.abc import Iterable
from pathlib import Path

from harness.conduct import ConductClient, ConductError
from harness.perform import PerformClient
from harness.telemetry import get_tracer

log = logging.getLogger(__name__)
_tracer = get_tracer(__name__)

_TRUTHY = {"1", "true", "yes", "on"}
_DEFAULT_OUTPUT_DIR = Path.home() / "conduct" / "output"


class Narrator:
    def __init__(
        self,
        *,
        enabled: bool,
        backend: str,
        performer: PerformClient,
        conduct: ConductClient | None,
        output_dir: str | os.PathLike[str],
    ) -> None:
        self._enabled = enabled
        self._backend = backend
        self._performer = performer
        self._conduct = conduct
        self._output_dir = output_dir

    @classmethod
    def from_env(cls) -> Narrator:
        enabled = os.environ.get("WANDER_PERFORM", "").strip().lower() in _TRUTHY
        backend = (os.environ.get("WANDER_SYNTH", "conduct").strip().lower() or "conduct")
        performer = PerformClient.from_env()
        output_dir = os.environ.get("CONDUCT_OUTPUT_DIR") or _DEFAULT_OUTPUT_DIR

        conduct: ConductClient | None = None
        if enabled and backend == "conduct":
            try:
                conduct = ConductClient()
            except ConductError as e:
                # No Conduct creds but conduct backend asked for: don't half-work.
                log.warning(
                    "WANDER_SYNTH=conduct but Conduct client unavailable (%s) — "
                    "narration disabled. Set CONDUCT_* creds or WANDER_SYNTH=say.",
                    e,
                )
                enabled = False
        self = cls(
            enabled=enabled,
            backend=backend,
            performer=performer,
            conduct=conduct,
            output_dir=output_dir,
        )
        return self

    @property
    def enabled(self) -> bool:
        return self._enabled

    def narrate(
        self,
        lines: Iterable[tuple[str, str, str]],
        *,
        stop_first: bool = True,
        treatment: str | None = None,
        cue: str | None = None,
    ) -> None:
        """Speak an ordered list of (text, label, voice). Runs as a background
        task so the request never waits on synthesis. `stop_first` clears the
        voice bus so advancing a scene cuts stale narration. `treatment`
        overrides the audio treatment for this turn (e.g. incident_bridge).
        `cue` is a built-in tone asset played on the music bus — a separate
        lane, so it lands concurrently and ducked under the narration (used for
        outcome cues on terminal scenes)."""
        if not self._enabled:
            return
        with _tracer.start_as_current_span("wander.narrate") as span:
            span.set_attribute("narrate.backend", self._backend)
            if stop_first:
                self._performer.stop_voice()

            cued = False

            def _maybe_cue() -> None:
                # Fire the outcome cue right as the first voice audio is placed,
                # not up front — otherwise the synth delay lets a sub-second
                # tone finish before the voice even starts, so it leads instead
                # of underlaying.
                nonlocal cued
                if cue and not cued:
                    self._performer.cue(cue, bus="music", label=f"cue:{cue}")
                    cued = True

            for text, label, voice in lines:
                if not (text or "").strip():
                    continue
                if self._backend == "conduct" and self._conduct is not None:
                    path = self._conduct.tts(
                        text, voice=voice, output_dir=self._output_dir
                    )
                    if path:
                        _maybe_cue()
                        self._performer.play_path(path, label=label, treatment=treatment)
                else:
                    # say backend: one system voice; logical names don't apply.
                    _maybe_cue()
                    self._performer.speak(text, label=label, voice="", treatment=treatment)

    def close(self) -> None:
        self._performer.close()
        if self._conduct is not None:
            self._conduct.close()
