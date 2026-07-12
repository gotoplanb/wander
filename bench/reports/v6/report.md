# Wander bench report — 2026-07-12

Multi-model evaluation of the [algorithm spec corpus](../../specs/) across the Conduct `code_generation` fleet, scored on the deterministic `compile`, `golden` and `property` dimensions from [`code_eval`](https://github.com/gotoplanb/conduct/issues/26).

**22 specs × 2 models × 6–8 trials = 268 scored generations.**

> Every cell is a **pass rate over repeated trials**, not a single score. Generation is non-deterministic, so one sample per spec cannot tell a model that can't do a spec apart from one that got unlucky once. Reports v2–v5 predate both this and the shadow-drop fix (shadows were being dropped whenever the primary finished first), so their numbers are not comparable with these.

## Headline

**`gemma4:e4b` leads** — passed the golden suite on 112/134 generations (84%), compiling on 87%.

**14 (spec, model) pairs are flaky** — they pass on some trials and fail on others. A single-sample run would have recorded each as a hard pass or a hard fail, essentially at random:

- `insertion_sort` / `gemma4:12b` — passed 1/6
- `quicksort` / `gemma4:12b` — passed 2/6
- `is_anagram` / `gemma4:12b` — passed 3/6
- `longest_common_prefix` / `gemma4:e4b` — passed 3/6
- `longest_common_prefix` / `gemma4:12b` — passed 3/6
- `roman_to_int` / `gemma4:e4b` — passed 3/6
- `kv_store_cli` / `gemma4:12b` — passed 4/6
- `mergesort` / `gemma4:12b` — passed 4/6
- `bfs_shortest_path` / `gemma4:e4b` — passed 5/6
- `count_vowels` / `gemma4:e4b` — passed 5/6
- `insertion_sort` / `gemma4:e4b` — passed 5/6
- `levenshtein_distance` / `gemma4:e4b` — passed 5/6
- `levenshtein_distance` / `gemma4:12b` — passed 5/6
- `fizzbuzz` / `gemma4:12b` — passed 7/8

## Per-model summary

Rates are over **generations** (specs × trials), not specs. A generation that fails to compile counts as a golden and property failure — it did not pass those suites, and excluding it would condition on the outcome being measured.

| Model | Kind | Specs | Trials | Compile rate | Golden rate | Property rate | Flaky specs |
|---|---|---:|---:|---:|---:|---:|---:|
| `gemma4:e4b` | job | 22 | 134 | 87% (116/134) | 84% (112/134) | 89% (91/102) | 6 |
| `gemma4:12b` | shadow | 22 | 134 | 86% (115/134) | 75% (101/134) | 77% (79/102) | 8 |

## Per-spec breakdown

Each cell is `passed/trials` on the golden suite. **Bold** = passed every trial, `⚠` = flaky (passed some, failed others), `✗` = never passed, `—` = no data.

| Spec | `gemma4:12b` | `gemma4:e4b` |
|---|:---:|:---:|
| `bfs_shortest_path` | **6/6** | ⚠ 5/6 |
| `binary_search_sorted` | **6/6** | **6/6** |
| `bubble_sort` | **6/6** | **6/6** |
| `count_vowels` | **6/6** | ⚠ 5/6 |
| `dijkstra_shortest_path` | **6/6** | **6/6** |
| `factorial` | **6/6** | **6/6** |
| `fibonacci_nth` | **6/6** | **6/6** |
| `fizzbuzz` | ⚠ 7/8 | **8/8** |
| `insertion_sort` | ⚠ 1/6 | ⚠ 5/6 |
| `is_anagram` | ⚠ 3/6 | **6/6** |
| `is_palindrome` | ✗ 0/6 | **6/6** |
| `kv_store_cli` | ⚠ 4/6 | ✗ 0/6 |
| `levenshtein_distance` | ⚠ 5/6 | ⚠ 5/6 |
| `longest_common_prefix` | ⚠ 3/6 | ⚠ 3/6 |
| `longest_common_subsequence` | **6/6** | **6/6** |
| `markdown_subset` | ✗ 0/6 | ✗ 0/6 |
| `max_in_slice` | **6/6** | **6/6** |
| `mergesort` | ⚠ 4/6 | **6/6** |
| `quicksort` | ⚠ 2/6 | **6/6** |
| `reverse_string` | **6/6** | **6/6** |
| `roman_to_int` | **6/6** | ⚠ 3/6 |
| `sum_to_n` | **6/6** | **6/6** |

## Reproduce

```sh
# Sample every spec 5 times across the Conduct-configured fleet:
python -m bench.runner --all --repeat 5

# Re-render this report from the updated SQLite:
python -m bench.runner.report --out bench/reports/v6/report.md
```

Fleet membership lives in Conduct's `code_generation` routing rule (`preferred_model` + `eval_shadow_models`). To compare a different set of models, change the rule, not the harness.
