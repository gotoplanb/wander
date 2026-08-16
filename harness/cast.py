"""Cast — which voice speaks a given role. THE resolver seam for Conduct.

Wander owns the cast (participant → voice) per Perform SPEC §2, but the
authoritative mapping is slated to live in Conduct as a named-voice registry
(gotoplanb/conduct#50): a client asks for a logical role and gets a consistent
voice without carrying the table. This module is that single seam.

Today `resolve_voice` reads a per-role env override — a deliberate stopgap so
multi-voice is demonstrable *before* the registry exists. When the registry
lands, this function becomes a call to Conduct and nothing else in Wander
changes: the render path and episodes only ever name logical roles
('narrator', 'coach', later in-world participants like 'tier1' /
'leadership' / 'customer'), never a machine's installed voice names.

An empty string means "no override — let Perform/`say` use its default voice."
"""

from __future__ import annotations

import os

_ENV_PREFIX = "WANDER_VOICE_"
# Legacy single-narrator var kept working as an alias for the narrator role.
_LEGACY = {"narrator": "WANDER_NARRATOR_VOICE"}


def resolve_voice(role: str) -> str:
    """Voice name for a logical role, or "" for the system default.

    Stopgap resolution order (until conduct#50): ``WANDER_VOICE_<ROLE>``, then
    a legacy alias for known roles, then empty (default). Unknown roles simply
    resolve to the default voice rather than erroring — a new role added to an
    episode degrades to "narrated in the default voice", never a crash."""
    role = role.strip().lower()
    value = os.environ.get(_ENV_PREFIX + role.upper())
    if value is None and role in _LEGACY:
        value = os.environ.get(_LEGACY[role])
    return (value or "").strip()
