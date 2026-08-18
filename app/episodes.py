"""Episode loader."""

import json
import sqlite3
from pathlib import Path

from app.scenes import Episode, Scene, Transition

EPISODES_DIR = Path(__file__).parent.parent / "episodes"

_cache: dict[str, Episode] = {}


def _episode_path(episode_id: str) -> Path:
    return EPISODES_DIR / episode_id / "episode.sqlite"


def list_episode_ids() -> list[str]:
    """Every installed episode id (a subdir of episodes/ with an episode.sqlite),
    sorted. Drives batch tooling like the asset pre-generator."""
    if not EPISODES_DIR.is_dir():
        return []
    return sorted(
        d.name for d in EPISODES_DIR.iterdir() if (d / "episode.sqlite").exists()
    )


def load_episode(episode_id: str) -> Episode:
    """Load an episode by id. Cached after first call."""
    if episode_id in _cache:
        return _cache[episode_id]

    db_path = _episode_path(episode_id)
    if not db_path.exists():
        raise FileNotFoundError(
            f"Episode {episode_id!r} not found at {db_path}. "
            f"Run the matching migration script in scripts/."
        )

    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    try:
        meta_row = conn.execute("SELECT * FROM episode_metadata").fetchone()
        if meta_row is None:
            raise ValueError(f"Episode {episode_id!r} has no metadata row.")

        scenes: dict[str, Scene] = {}
        for scene_row in conn.execute("SELECT * FROM scenes").fetchall():
            sid = scene_row["id"]
            transitions = [
                Transition(
                    condition=t["condition"],
                    next_scene_id=t["next_scene_id"],
                    state_delta=json.loads(t["state_delta"] or "{}"),
                    # `requires` is a newer column (wander#28); older episode DBs
                    # don't have it, so read defensively rather than assume it.
                    requires=(
                        json.loads(t["requires"])
                        if "requires" in t.keys() and t["requires"]
                        else []
                    ),
                )
                for t in conn.execute(
                    "SELECT * FROM transitions WHERE scene_id = ? ORDER BY position",
                    (sid,),
                ).fetchall()
            ]
            scenes[sid] = Scene(
                id=sid,
                title=scene_row["title"],
                narrative=scene_row["narrative"],
                visual_description=scene_row["visual_description"],
                evaluation_context=scene_row["evaluation_context"],
                transitions=transitions,
                intro_video=scene_row["intro_video"],
                ambient_video=scene_row["ambient_video"],
                is_terminal=bool(scene_row["is_terminal"]),
                outcome=scene_row["outcome"],
            )

        # Optional evidence-bag manifest. The table is new (wander#28) and most
        # episodes don't have it, so probe sqlite_master rather than assume the
        # table exists — a missing table just means "no bag", not an error.
        inventory_manifest: dict[str, str] = {}
        has_inventory = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='inventory_items'"
        ).fetchone()
        if has_inventory:
            for item_row in conn.execute(
                "SELECT item_key, label FROM inventory_items ORDER BY position"
            ).fetchall():
                inventory_manifest[item_row["item_key"]] = item_row["label"]

        # perform_treatment is a newer, optional column — read defensively so
        # older episode DBs (which lack it) still load.
        meta_keys = meta_row.keys()
        perform_treatment = (
            meta_row["perform_treatment"] if "perform_treatment" in meta_keys else None
        )

        episode = Episode(
            id=meta_row["id"],
            title=meta_row["title"],
            description=meta_row["description"] or "",
            version=meta_row["version"],
            author=meta_row["author"] or "",
            world_constraints=meta_row["world_constraints"] or "",
            opening_scene_id=meta_row["opening_scene_id"],
            initial_world_state=json.loads(meta_row["initial_world_state"]),
            scenes=scenes,
            inventory_manifest=inventory_manifest,
            perform_treatment=perform_treatment,
        )
        _cache[episode_id] = episode
        return episode
    finally:
        conn.close()


def clear_cache() -> None:
    _cache.clear()
