"""Pre-generate an episode's fixed assets into a Perform pack.

A scene's narrative and its backdrop are the same every run — only the coaching
feedback is dynamic. So generate those once via Conduct (TTS + image) and write
a Perform pack; play time is then cache hits and pinned pack assets, not
on-the-fly generation (Perform SPEC §5: "pre-rendered assets are the primary
path, generation is the exception"). Generating the pack also warms Conduct's
content cache and Perform's, so even the first real playthrough is fast.

Produces `<PERFORM_PACKS_DIR>/<episode-id>/` with a `pack.toml` + media. The
pack is a generated artifact — not committed (we ship no media, only this
recipe). Restart Perform (or drop the folder in) to register it; assets then
resolve as `<episode-id>.<scene>.narrative` / `.backdrop`.

Usage:
    python -m scripts.pregen_pack --episode incident-tier2
    python -m scripts.pregen_pack --episode forest-demo --no-backdrops
    python -m scripts.pregen_pack --all

Needs CONDUCT_BASE_URL + CONDUCT_TOKEN (same .env as the bench). Backdrops are
slow (~20s each) — expect several minutes for a full episode.
"""

from __future__ import annotations

import argparse
import os
import re
import shutil
import sys
from pathlib import Path

from app.episodes import list_episode_ids, load_episode
from harness import cast
from harness.conduct import ConductClient

# Perform's pack loader rejects keys that encode scene *position* — these words
# followed by a digit (docs/packs.md). Our scene ids are semantic, but validate
# so a future "scene_01"-style id fails here, loudly, rather than at Perform boot.
_FORBIDDEN_KEY = re.compile(r"(scene|turn|step|act|beat|line|part|chapter)\d", re.I)

_DEFAULT_PACKS_DIR = Path.home() / "perform" / "packs"
_BACKDROP_STYLE = "backdrop-wide"


def _packs_dir() -> Path:
    return Path(os.environ.get("PERFORM_PACKS_DIR") or _DEFAULT_PACKS_DIR)


def _output_dir() -> Path:
    return Path(os.environ.get("CONDUCT_OUTPUT_DIR") or (Path.home() / "conduct" / "output"))


def _toml_escape(s: str) -> str:
    return s.replace("\\", "\\\\").replace('"', '\\"')


def pregen_episode(
    episode_id: str, *, client: ConductClient, backdrops: bool
) -> tuple[int, int]:
    """Generate one episode's pack. Returns (assets_written, assets_failed)."""
    episode = load_episode(episode_id)
    pack_dir = _packs_dir() / episode_id
    pack_dir.mkdir(parents=True, exist_ok=True)
    out_dir = _output_dir()
    narrator_voice = cast.resolve_voice("narrator")

    # (key, filename, media) entries for the manifest.
    entries: list[tuple[str, str, str]] = []
    failed = 0

    def _check_key(key: str) -> bool:
        if _FORBIDDEN_KEY.search(key):
            print(f"  ! skip {key!r}: key encodes scene position (Perform would reject it)")
            return False
        return True

    for scene in episode.scenes.values():
        # Narrative → narrator voice → audio.
        text = (scene.narrative or "").strip()
        key = f"{scene.id}.narrative"
        if text and _check_key(key):
            src = client.tts(text, voice=narrator_voice, output_dir=out_dir)
            if src:
                fname = f"{scene.id}.narrative.mp3"
                shutil.copy2(src, pack_dir / fname)
                entries.append((key, fname, "audio"))
                print(f"  ok  {key}")
            else:
                failed += 1
                print(f"  FAIL {key} (tts)")

        # Backdrop ← visual_description → still.
        if backdrops:
            desc = (scene.visual_description or "").strip()
            bkey = f"{scene.id}.backdrop"
            if desc and _check_key(bkey):
                src = client.image(desc, style=_BACKDROP_STYLE, output_dir=out_dir)
                if src:
                    fname = f"{scene.id}.backdrop.png"
                    shutil.copy2(src, pack_dir / fname)
                    entries.append((bkey, fname, "image"))
                    print(f"  ok  {bkey}")
                else:
                    failed += 1
                    print(f"  FAIL {bkey} (image)")

    # Write the manifest.
    lines = ["schema_version = 1", f'id = "{_toml_escape(episode_id)}"', ""]
    for key, fname, media in entries:
        lines.append(f'[assets."{_toml_escape(key)}"]')
        lines.append(f'file = "{_toml_escape(fname)}"')
        lines.append(f'media = "{media}"')
        lines.append("")
    (pack_dir / "pack.toml").write_text("\n".join(lines))
    print(f"wrote {pack_dir}/pack.toml — {len(entries)} assets, {failed} failed")
    return len(entries), failed


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="scripts.pregen_pack")
    g = p.add_mutually_exclusive_group(required=True)
    g.add_argument("--episode", help="episode id")
    g.add_argument("--all", action="store_true", help="every episode")
    p.add_argument(
        "--no-backdrops", action="store_true",
        help="narration only, skip the slow image generation",
    )
    args = p.parse_args(argv)

    ids = list_episode_ids() if args.all else [args.episode]
    total_ok = total_fail = 0
    with ConductClient() as client:
        for eid in ids:
            print(f"\n=== {eid} ===")
            try:
                ok, fail = pregen_episode(
                    eid, client=client, backdrops=not args.no_backdrops
                )
            except FileNotFoundError as e:
                print(f"  not found: {e}", file=sys.stderr)
                continue
            total_ok += ok
            total_fail += fail
    print(f"\ndone: {total_ok} assets written, {total_fail} failed")
    print("restart Perform to register the new pack(s).")
    return 1 if total_fail else 0


if __name__ == "__main__":
    raise SystemExit(main())
