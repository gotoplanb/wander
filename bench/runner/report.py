"""Render the SQLite bench results into a markdown report.

Reads every *trial* in `runs.db` and reports per-(spec, model) **pass
rates** across trials, not a single score.

Usage::

    python -m bench.runner.report                       # to stdout
    python -m bench.runner.report --out bench/reports/v6/report.md

## Why rates, not scores

This renderer used to keep only `MAX(runs.id)` per spec — the latest run —
and report its scores as *the* result. That was defensible when a spec was
sampled once. It isn't now: generation is non-deterministic (five trials of
`count_vowels` on one model produced five distinct programs), so a single
trial is close to a coin flip on any spec a model finds marginal. Reporting
one draw per spec silently promotes sampling noise to a finding — and under
`--repeat N` it would have discarded N-1 of every N trials.

So every finished trial counts, and a cell reads `k/n` — passed k of n
attempts. "Compiles 3 times in 5" is a different claim from "compiles 5
times in 5", and the old format could not tell them apart.

## What counts as a trial

Runs with a NULL `finished_at` are excluded. `run_spec` calls `finish_run`
on its error paths too, so a genuine model failure *is* a finished run and
correctly counts against the model. A NULL means the process died mid-run
(Ctrl-C, crash) — that row is an artifact of the harness, not an
observation about a model, and counting it as a failure would score the
model on our own interruptions. It also means this renders correctly
against a sweep that's still in flight.
"""

from __future__ import annotations

import argparse
import sqlite3
import sys
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from .store import DEFAULT_DB_PATH

PASS = 5.0  # dimensions are scored 1-5; 5 is a clean pass


@dataclass(frozen=True)
class _Trial:
    """One (spec, model) attempt — a single generation, scored."""

    spec_id: str
    model: str
    kind: str
    run_id: int
    compile: float | None
    golden: float | None
    property: float | None  # noqa: A003 — column name from the dimensions table

    @property
    def compiled(self) -> bool:
        return (self.compile or 0) >= PASS

    @property
    def golden_passed(self) -> bool:
        # A submission that didn't compile didn't pass the goldens. Scoring
        # golden only over compiling trials would condition on the very thing
        # that varies, and inflate every model toward 100%.
        return self.compiled and (self.golden or 0) >= PASS

    @property
    def property_passed(self) -> bool:
        return self.compiled and (self.property or 0) >= PASS


@dataclass
class _Cell:
    """Aggregate of every trial for one (spec, model) pair."""

    spec_id: str
    model: str
    kind: str
    trials: int = 0
    compiled: int = 0
    golden: int = 0
    property_pass: int = 0
    property_trials: int = 0  # trials on specs that actually have a suite

    @property
    def flaky(self) -> bool:
        """Passed sometimes, failed others — precisely what a single sample
        cannot see, and the reason --repeat exists."""
        return 0 < self.golden < self.trials


def _load_trials(db_path: Path) -> list[_Trial]:
    conn = sqlite3.connect(db_path)
    try:
        cur = conn.execute(
            """
            SELECT
              r.spec_id, g.model, g.kind, r.id,
              MAX(CASE WHEN d.name = 'compile'  THEN d.score END) AS compile,
              MAX(CASE WHEN d.name = 'golden'   THEN d.score END) AS golden,
              MAX(CASE WHEN d.name = 'property' THEN d.score END) AS property
            FROM runs r
            JOIN gen_jobs g ON g.run_id = r.id
            LEFT JOIN eval_jobs e ON e.gen_job_id = g.id
            LEFT JOIN dimensions d ON d.eval_job_id = e.id
            WHERE r.finished_at IS NOT NULL
            GROUP BY r.id, g.model, g.kind
            ORDER BY r.spec_id, (g.kind = 'shadow'), g.model, r.id
            """
        )
        return [_Trial(*row) for row in cur.fetchall()]
    finally:
        conn.close()


def _specs_with_property(trials: list[_Trial]) -> set[str]:
    """Specs where a property suite exists — i.e. some trial recorded a
    property score. A model that fails to compile on such a spec still owes
    it a property failure; a model on a spec with no suite owes nothing."""
    return {t.spec_id for t in trials if t.property is not None}


def _cells(trials: list[_Trial]) -> dict[tuple[str, str], _Cell]:
    has_prop = _specs_with_property(trials)
    out: dict[tuple[str, str], _Cell] = {}
    for t in trials:
        key = (t.spec_id, t.model)
        c = out.get(key)
        if c is None:
            c = out[key] = _Cell(spec_id=t.spec_id, model=t.model, kind=t.kind)
        c.trials += 1
        c.compiled += t.compiled
        c.golden += t.golden_passed
        if t.spec_id in has_prop:
            c.property_trials += 1
            c.property_pass += t.property_passed
    return out


def _summarize_per_model(cells: dict[tuple[str, str], _Cell]) -> list[dict]:
    by_model: dict[str, list[_Cell]] = {}
    for c in cells.values():
        by_model.setdefault(c.model, []).append(c)

    out: list[dict] = []
    for model, cs in by_model.items():
        trials = sum(c.trials for c in cs)
        compiled = sum(c.compiled for c in cs)
        golden = sum(c.golden for c in cs)
        prop_trials = sum(c.property_trials for c in cs)
        prop_pass = sum(c.property_pass for c in cs)
        out.append({
            "model": model,
            "kind": cs[0].kind,
            "specs": len(cs),
            "trials": trials,
            "compiled": compiled,
            "compile_rate": compiled / trials if trials else 0.0,
            "golden": golden,
            "golden_rate": golden / trials if trials else 0.0,
            "prop_trials": prop_trials,
            "prop_pass": prop_pass,
            "property_rate": (prop_pass / prop_trials) if prop_trials else None,
            "flaky_specs": sum(1 for c in cs if c.flaky),
        })
    out.sort(key=lambda r: (-r["golden_rate"], -r["compile_rate"]))
    return out


def _cell_str(c: _Cell | None) -> str:
    if c is None or c.trials == 0:
        return "—"
    if c.golden == c.trials:
        return f"**{c.golden}/{c.trials}**"
    if c.golden == 0:
        return f"✗ 0/{c.trials}"
    return f"⚠ {c.golden}/{c.trials}"  # flaky


def render(db_path: Path) -> str:
    trials = _load_trials(db_path)
    if not trials:
        return "# Bench report\n\n(no finished runs in store)\n"

    cells = _cells(trials)
    specs = sorted({t.spec_id for t in trials})
    models = sorted({t.model for t in trials})
    summary = _summarize_per_model(cells)

    counts = [c.trials for c in cells.values()]
    n_min, n_max = min(counts), max(counts)
    n_desc = f"{n_min}" if n_min == n_max else f"{n_min}–{n_max}"

    when = datetime.now(UTC).strftime("%Y-%m-%d")
    L: list[str] = []
    L.append(f"# Wander bench report — {when}")
    L.append("")
    L.append(
        "Multi-model evaluation of the [algorithm spec corpus](../../specs/) "
        "across the Conduct `code_generation` fleet, scored on the "
        "deterministic `compile`, `golden` and `property` dimensions from "
        "[`code_eval`](https://github.com/gotoplanb/conduct/issues/26)."
    )
    L.append("")
    L.append(
        f"**{len(specs)} specs × {len(models)} models × {n_desc} trials "
        f"= {len(trials)} scored generations.**"
    )
    L.append("")
    L.append(
        "> Every cell is a **pass rate over repeated trials**, not a single "
        "score. Generation is non-deterministic, so one sample per spec "
        "cannot tell a model that can't do a spec apart from one that got "
        "unlucky once. Reports v2–v5 predate both this and the shadow-drop "
        "fix (shadows were being dropped whenever the primary finished "
        "first), so their numbers are not comparable with these."
    )
    L.append("")

    # --- Headline ---
    top = summary[0]
    L.append("## Headline")
    L.append("")
    L.append(
        f"**`{top['model']}` leads** — passed the golden suite on "
        f"{top['golden']}/{top['trials']} generations "
        f"({top['golden_rate']:.0%}), compiling on {top['compile_rate']:.0%}."
    )
    L.append("")

    # Does `golden` actually discriminate, or is it just re-reporting
    # `compile`? If every compiling generation also passes every golden test,
    # the suite measures nothing the compiler didn't already catch, and the
    # corpus ranks models purely on "emits valid Rust". That's a finding about
    # the bench itself and belongs at the top, not buried under a table.
    if all(s["golden"] == s["compiled"] for s in summary):
        L.append(
            "> ⚠️ **`golden` adds no signal beyond `compile` in this corpus.** "
            "Every generation that compiled also passed its entire golden "
            "suite, for every model — so the ranking above is really just a "
            "ranking on whether the model emits valid Rust. The corpus cannot "
            "currently see correctness differences, because at this difficulty "
            "there aren't any. Harder specs are needed before `golden` means "
            "anything, and before preference pairs for DPO can come from it."
        )
        L.append("")

    flaky = sorted(
        (c for c in cells.values() if c.flaky),
        key=lambda c: (c.golden / c.trials, c.spec_id),
    )
    if flaky:
        L.append(
            f"**{len(flaky)} (spec, model) pairs are flaky** — they pass on "
            "some trials and fail on others. A single-sample run would have "
            "recorded each as a hard pass or a hard fail, essentially at "
            "random:"
        )
        L.append("")
        for c in flaky:
            L.append(
                f"- `{c.spec_id}` / `{c.model}` — passed {c.golden}/{c.trials}"
            )
        L.append("")

    # --- Per-model summary ---
    L.append("## Per-model summary")
    L.append("")
    L.append(
        "Rates are over **generations** (specs × trials), not specs. A "
        "generation that fails to compile counts as a golden and property "
        "failure — it did not pass those suites, and excluding it would "
        "condition on the outcome being measured."
    )
    L.append("")
    L.append(
        "| Model | Kind | Specs | Trials | Compile rate | Golden rate "
        "| Property rate | Flaky specs |"
    )
    L.append("|---|---|---:|---:|---:|---:|---:|---:|")
    for s in summary:
        prop = (
            f"{s['property_rate']:.0%} ({s['prop_pass']}/{s['prop_trials']})"
            if s["property_rate"] is not None else "—"
        )
        L.append(
            f"| `{s['model']}` | {s['kind']} | {s['specs']} | {s['trials']} | "
            f"{s['compile_rate']:.0%} ({s['compiled']}/{s['trials']}) | "
            f"{s['golden_rate']:.0%} ({s['golden']}/{s['trials']}) | "
            f"{prop} | {s['flaky_specs']} |"
        )
    L.append("")

    # --- Per-spec breakdown ---
    L.append("## Per-spec breakdown")
    L.append("")
    L.append(
        "Each cell is `passed/trials` on the golden suite. "
        "**Bold** = passed every trial, `⚠` = flaky (passed some, failed "
        "others), `✗` = never passed, `—` = no data."
    )
    L.append("")
    L.append("| Spec | " + " | ".join(f"`{m}`" for m in models) + " |")
    L.append("|---|" + "|".join(":---:" for _ in models) + "|")
    for spec in specs:
        row = [_cell_str(cells.get((spec, m))) for m in models]
        L.append(f"| `{spec}` | " + " | ".join(row) + " |")
    L.append("")

    # --- Reproduce ---
    L.append("## Reproduce")
    L.append("")
    L.append("```sh")
    L.append("# Sample every spec 5 times across the Conduct-configured fleet:")
    L.append("python -m bench.runner --all --repeat 5")
    L.append("")
    L.append("# Re-render this report from the updated SQLite:")
    L.append("python -m bench.runner.report --out bench/reports/v6/report.md")
    L.append("```")
    L.append("")
    L.append(
        "Fleet membership lives in Conduct's `code_generation` routing rule "
        "(`preferred_model` + `eval_shadow_models`). To compare a different "
        "set of models, change the rule, not the harness."
    )
    L.append("")
    return "\n".join(L)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(
        prog="bench.runner.report",
        description="Render the bench results SQLite into markdown.",
    )
    p.add_argument(
        "--db", type=Path, default=DEFAULT_DB_PATH,
        help="Path to runs.db (default: bench/runs/runs.db)",
    )
    p.add_argument(
        "--out", type=Path, default=None,
        help="Write to this path instead of stdout.",
    )
    args = p.parse_args(argv)
    if not args.db.exists():
        print(f"no runs.db at {args.db}", file=sys.stderr)
        return 2
    md = render(args.db)
    if args.out is None:
        sys.stdout.write(md)
    else:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(md)
        print(f"wrote {args.out}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
