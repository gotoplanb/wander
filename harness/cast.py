"""Cast — which *logical voice name* speaks a given role.

Per the conduct#50 decision: Wander owns the cast (participant → logical voice
name); Conduct's named-voice registry (conduct#51, live) resolves logical names
→ real synthesis voices and 400s on unknown ones. So this module maps a role to
a **logical name** like "narrator" or "ops-manager" — never an engine, a voice
file, or an OS `say` voice. That logical name is passed straight through as the
`voice` field on Conduct `/tts`; Conduct decides what actually speaks it.

`GET :8000/voices` (with the client key) lists the logical names available.
Currently: `narrator`, `ops-manager`, `feedback-coach`, `first-responder`,
`customer`, `escalation-desk` (conduct#54). Add roles here as episodes
introduce participants; register the matching voices in Conduct.

An empty string means "no name — let Conduct use its default voice."
"""

from __future__ import annotations

import os

_ENV_PREFIX = "WANDER_VOICE_"
# Role → logical voice name (conduct#54). Overridable per role via
# WANDER_VOICE_<ROLE>. The out-of-world 'coach' now has its own registered
# voice (feedback-coach) — no longer borrowing ops-manager.
_DEFAULTS = {
    "narrator": "narrator",
    "coach": "feedback-coach",
    "first-responder": "first-responder",
    "escalation-desk": "escalation-desk",
    "ops-manager": "ops-manager",
    "customer": "customer",
}
# Legacy single-narrator var kept working as an alias for the narrator role.
_LEGACY = {"narrator": "WANDER_NARRATOR_VOICE"}


def resolve_voice(role: str) -> str:
    """Logical voice name for a role, or "" for Conduct's default.

    Resolution order: ``WANDER_VOICE_<ROLE>`` env override, a legacy alias for
    known roles, then the built-in default map. An unknown role resolves to ""
    (Conduct default) rather than erroring — a new role added to an episode
    degrades to "spoken in the default voice", never a crash."""
    role = role.strip().lower()
    value = os.environ.get(_ENV_PREFIX + role.upper())
    if value is not None:
        return value.strip()
    if role in _LEGACY:
        legacy = os.environ.get(_LEGACY[role])
        if legacy:
            return legacy.strip()
    return _DEFAULTS.get(role, "")
