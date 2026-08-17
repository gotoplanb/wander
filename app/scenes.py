"""Episode + scene + transition dataclasses.

Pure data shapes — no hardcoded content. Episodes load from SQLite via
`app.episodes.load_episode`.
"""

from dataclasses import dataclass, field
from typing import Any


@dataclass
class Transition:
    """One branch out of a scene.

    The AI picks which condition fires by index (`transition_index` in its
    response). The engine applies `state_delta` deterministically when this
    transition is the one chosen — the AI never has to remember to set both
    fields consistently.

    `requires` is an evidence guard (wander#28): world_state keys that must
    all be truthy for this branch to be followable. It lets an outcome depend
    on what the player actually *collected*, deterministically, rather than on
    the model reliably cross-checking the world-state block — the AI judges
    the action's quality; the engine enforces the evidence. Transitions are
    authored best-outcome-first, with the last one an unconditional floor.
    """

    condition: str  # human-readable, shown to the AI
    next_scene_id: str
    state_delta: dict[str, Any] = field(default_factory=dict)
    requires: list[str] = field(default_factory=list)


def select_transition(
    scene: "Scene", requested_index: int, world_state: dict[str, Any]
) -> tuple[int, "Transition"]:
    """Resolve the AI's chosen transition against evidence guards.

    Clamp the requested index, then honor the pick if its `requires` are
    satisfied. If they aren't, the player is trying to reach an outcome the
    collected evidence doesn't support, so fall to the first transition (in
    author order — best first) whose guard *is* satisfied. The AI never
    upgrades an outcome this way; a guard can only hold a player back from a
    better ending they didn't earn. Returns (effective_index, transition)."""
    txs = scene.transitions
    idx = max(0, min(requested_index, len(txs) - 1))

    def satisfied(t: "Transition") -> bool:
        return all(world_state.get(k) for k in t.requires)

    if satisfied(txs[idx]):
        return idx, txs[idx]
    for i, t in enumerate(txs):
        if satisfied(t):
            return i, t
    return idx, txs[idx]  # no guard satisfied (author error) — honor the pick


@dataclass
class Scene:
    id: str
    title: str
    narrative: str
    visual_description: str
    evaluation_context: str
    transitions: list[Transition] = field(default_factory=list)
    intro_video: str | None = None
    ambient_video: str | None = None
    is_terminal: bool = False
    outcome: str | None = None  # "success" | "failure" | "partial" | None


@dataclass
class Episode:
    id: str
    title: str
    description: str
    version: str
    author: str
    world_constraints: str
    opening_scene_id: str
    initial_world_state: dict[str, Any]
    scenes: dict[str, Scene]
    # Optional "evidence bag" manifest: ordered {world_state_key: label}. Which
    # flags are collectible items and how they read to the player. Empty for
    # episodes that don't declare an `inventory_items` table. See app/inventory.py.
    inventory_manifest: dict[str, str] = field(default_factory=dict)
    # Optional Perform treatment applied to this episode's narration —
    # clean | phone | internal_bridge | incident_bridge (Perform SPEC §3). Lets
    # an incident episode sound like a bridge without any per-scene work. None
    # falls back to the narrator's configured default.
    perform_treatment: str | None = None
