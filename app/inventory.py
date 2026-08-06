"""The incident "evidence bag" — a read-only view over collected world state.

Wander episodes already accumulate world_state flags as the player takes the
right actions (e.g. incident-tier2's `confirmed_scope`, `notified_supplier`).
This module reframes a declared subset of those flags as a *bag of collected
evidence* the player can ask to see, and gives each flag a human label.

Two deliberate design choices (see wander#28):

- **No UI panel.** The player just *asks* — "what's in my bag?" — and gets a
  printed list. `is_inventory_query` detects the ask; the surfaces (FastAPI,
  MCP) intercept it as a meta-command that prints the bag WITHOUT advancing
  the scene or scoring the turn. Making the player choose to check turns
  "inventory your evidence before you escalate" into a deliberate act, which
  is itself the discipline being taught.

- **The manifest is episode content.** Which flags are bag items, their
  order, and their labels live in the episode's optional `inventory_items`
  table (`Episode.inventory_manifest`). Episodes without that table simply
  have no bag — this module no-ops for them.
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, NamedTuple

if TYPE_CHECKING:
    from typing import Any

    from app.scenes import Episode

# Phrases that mean "show me my bag". Kept deliberately specific so a real
# incident action ("I have the session IDs") isn't swallowed as a query — the
# cost of a false positive is only that one action gets the bag instead of a
# score, and the player retypes. Matched against the lowercased input.
_QUERY_PATTERNS = tuple(
    re.compile(p)
    for p in (
        r"\binventory\b",
        r"\bevidence bag\b",
        r"\b(my|the) bag\b",
        r"what('?s| is| do i have| have i)\b.*\b(bag|inventory|evidence|collect|got|have)\b",
        r"\bwhat have i (got|collected)\b",
        r"\b(check|show|list|see)\b.*\b(bag|inventory|evidence)\b",
        r"\bwhat do i (have|hold|got)\b",
    )
)


def is_inventory_query(text: str) -> bool:
    """True if the player is asking to see their evidence bag."""
    if not text:
        return False
    low = text.strip().lower()
    return any(p.search(low) for p in _QUERY_PATTERNS)


class BagItem(NamedTuple):
    key: str
    label: str
    collected: bool


def collected_items(episode: Episode, world_state: dict[str, Any]) -> list[BagItem]:
    """The bag as an ordered list of (key, label, collected).

    Empty if the episode declares no manifest. `collected` is truthiness of
    the flag in world_state, so an item the player hasn't earned yet shows as
    not-collected rather than being hidden — the gaps are the teaching."""
    manifest = getattr(episode, "inventory_manifest", None) or {}
    return [
        BagItem(key=key, label=label, collected=bool(world_state.get(key)))
        for key, label in manifest.items()
    ]


def render_bag_text(episode: Episode, world_state: dict[str, Any]) -> str:
    """Plain-text bag, for the MCP/CLI surfaces (the web UI renders the list
    itself). Uses check/empty marks; states plainly when nothing is tracked."""
    items = collected_items(episode, world_state)
    if not items:
        return "This episode doesn't track an evidence bag."
    have = sum(1 for i in items if i.collected)
    lines = [f"Evidence bag ({have}/{len(items)} collected):"]
    for item in items:
        mark = "[x]" if item.collected else "[ ]"
        lines.append(f"  {mark} {item.label}")
    return "\n".join(lines)
