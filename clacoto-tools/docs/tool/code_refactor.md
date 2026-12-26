# Code refactor proposals — a minimal plan per finding

> Turns every smell finding and every drifted pattern row into one ranked plan for the smallest catalog
> pattern that resolves it: files, interfaces, tests first, ordered steps and risk. The run edits nothing.

Search: propose a refactoring plan, minimal pattern for a smell, pattern proposal with tests first, rank refactoring plans, refactor drift plan

## 1. Purpose

The implementation lives in `clacoto-tools/clacoto_tools/code_/`. For a smell or a drifted pattern instance, the planner proposes the minimal catalog pattern that resolves
it and reuses what the code already has instead of inventing a parallel device. Every finding from
`code_smell.md` and every inventory row with drifts from `code_pattern.md` yields exactly one plan.
A plan is input for human approval; the proposal itself edits nothing — proven by hashing three real
roots before and after a run, every file byte-identical.

## 2. Commands

```bash
python3 -m clacoto_tools.code_.code_refactor_plan src
python3 -m clacoto_tools.code_.code_refactor_plan src --all
python3 -m clacoto_tools.code_.code_refactor_plan src --json
python3 -m clacoto_tools.code_.code_refactor_plan a/ b/
```

The default root is `.`; exit code is always `0`. A file that does not parse yields no plans and never a
crash. Python, PHP and JS/TS are read as the code map parses them. The text report shows the top
`CODE_REFACTOR_REPORT_SHOW_LIMIT` (10) plans and counts all plans in the header, with a footer counting the
plans it omitted; `--all` (or `show=None`) renders every plan.
The JSON report always carries the full report.

## 3. How it works

`code_refactor_plan.py` builds and ranks the plans; `code_refactor_report.py` renders the text and the stable JSON.
One dict per finding, ranked, ids `P-01`, `P-02`, … in ranked order:

| Key | What it holds |
|---|---|
| `id`, `kind` | `P-NN` and `smell` or `drift` |
| `title`, `source` | the one-line proposal and the finding it comes from (id, file, line, detail) |
| `evidence` | the spots that motivate the plan — the smell finding or the drift rows, each with file, line, id and text |
| `pattern` | `{id, name_en, why}` — the minimal catalog pattern and why it is minimal; for a reshape rung it carries the rung id, and for a leave plan the id is `leave_as_is` |
| `rung` | the ladder rung the evidence fit (`leave_as_is`, `keyword_args`, `parameter_object`, `builder`, `move_method`, `extract_function`, `service_layer`, …); for a drift plan the row's shape |
| `verdict` | `propose` or `leave_as_is` |
| `reuse` | existing devices the plan reuses — recognized instances whose shape is the proposed pattern, with the role they play, ordered same file → same directory → the rest of the tree. A drift plan reuses the row's own found symbols; a smell plan reuses recognized instances of the shape. Nothing recognized gives an empty list; the risk note says so and the score rises by `CODE_REFACTOR_NEW_SEAM_RISK` |
| `files` | the files to touch (the evidence spot, plus companion files from the evidence for multi-file smells and drift evidence) |
| `interfaces` | the interfaces to add — the missing roles of the shape in the catalog's own words, or for a reshape rung the rung's name and why |
| `tests_first` | the tests to write before any edit |
| `steps` | the ordered steps: failing test first, then the interfaces and wiring (or the reshape), a shape check, then checks; a drift plan adds the reconciliation and inventory re-run, a leave plan pins behavior and records the finding |
| `risk` | `{level, notes}` — low, medium or high and what could go wrong |
| `value`, `risk_score` | the ranking numbers |

### 3.1 Smell ladders

`CODE_REFACTOR_SMELL_LADDERS` has one ladder per smell of `CODE_SMELL_CATALOG`; the test keeps the two registries
in step. Every ladder opens with `CODE_REFACTOR_LEAVE_AS_IS`: the spot works, its shape is readable and a
characterization test pins its behavior. The planner picks the lowest rung that fits the evidence.

| Smell | Ladder (cheapest first) | What fits the rung |
|---|---|---|
| `long_parameter_list` | leave as is → keyword args → parameter object → builder | a constructor with many defaulted axes and many call sites reaches the builder; a private helper or a test file stops at the first two rungs; a wide or default-heavy list reaches the parameter object; a flat list past the limit gets keyword-only arguments |
| `god_class` | leave as is → service layer | a low-severity spot leaves; otherwise one service per capability and the god class becomes a coordinator |
| `feature_envy` | leave as is → move method → extract function → service layer | a private or small method reaching into one collaborator more than its own state moves there; a method reading a cluster of foreign members owns little and gives that cluster to a focused function; a private walker/visitor method touching node members leaves as is |
| `shotgun_surgery` | leave as is → observer | an event seam lets a change touch one module; the parse shows the dispatch markers to reuse |
| `duplicated_key_families` | leave as is → data mapper | one conversion point owns the shared key family once |

For feature envy a collaborator is one recognized class whose methods cover all the finding's foreign
members; a private method or one with at most two distinct foreign members moves, a wider cluster with
at most one own member use extracts, and several or no recognized collaborators (or more own state) take
the Service Layer. A private walker/visitor method still leaves as is.

A rung's `pattern` is a catalog id or `None` (the reshape is the spot itself, such as keyword arguments).
Device rungs take the shape's missing roles as interfaces, checked over the finding's own file. The
reuse list names recognized inventory instances whose shape is the pattern; an empty list means a new
seam and raises the risk. A parameter-object plan names the parameters the carrier bundles, proposes
the carrier name from the spot and counts the call sites that change. A feature-envy plan names the
envied class and the foreign members it reaches for.

### 3.2 Drifted instances, ranking and verdict

A row with drifts already implements its shape, so the plan completes it. Missing roles become
`interfaces`, filled roles become `reuse`; the plan's third step reconciles the named drifts after
the missing roles are added, and a `contradiction` raises the plan's value. The shape is never replaced by a parallel invention.

Value is a smell severity (`high` 3, `medium` 2, `low` 1) or a drift kind (`contradiction` 3, `absent`
2) plus one point when completeness is under `CODE_PATTERN_INVENTORY_TRUST`. Risk score is files + interfaces + steps
plus `CODE_REFACTOR_NEW_SEAM_RISK` (2) when a smell plan's device rung has no existing instance of its pattern
to build on; up to 7 is `low`, up to 11 `medium`, above `high` — the smallest plan (one file, one
interface, the five steps) is low. Plans sort by value down, risk score up, then file and line — stable
for the same tree, so two runs give the same report and diffs stay meaningful.

Every plan carries a verdict: `propose` when value is above `CODE_REFACTOR_VERDICT_LOW_VALUE` and risk is not
`high`; otherwise `leave_as_is` — the finding is real but not worth a change yet. A leave plan still
names the shape the spot grows into and pins behavior with a characterization test; the next run
re-measures and upgrades the rung when evidence grows.

## 4. Known problems

- **Plans are proposals, not edits.** Nothing is written into the analyzed tree; the planner reads
  source files only and skips vendor, test and build trees. The hash proof covers more files than the
  planner reads; the counts are the state at the time, the contract is invariance.
- **A new seam raises the risk.** No recognized instance of the proposed shape makes `reuse` empty and
  adds `CODE_REFACTOR_NEW_SEAM_RISK`.
- **The cheapest rung wins.** A richer pattern is not proposed when a smaller reshape fits; a
  `leave_as_is` verdict can hide a real finding until the evidence grows.
- **Drift plans complete a shape.** They never replace the existing shape with another one.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          30b382b5
code_refactor_plan 9bebeb12  unverified
code_refactor_report 4cd3678c  unverified
-->
