# Code smell detection — five measured smells, one severity rule

> Measures five code smells over the `code_tree` parse and reports every finding with its file, line,
> measured value and threshold. Exit code is always 0.

Search: find code smells, long parameter list report, god class detection, feature envy scan, shotgun surgery git co-change, duplicated keys detection

## 1. Purpose

The implementation lives in `clacoto-tools/clacoto_tools/code_/smell/`. The detector turns the `code_tree` parse into one fact shape, runs five detectors keyed by `CODE_SMELL_CATALOG`
and renders one text or JSON report. It uses the code map's own tree-sitter parse (`code_tree_parse`,
one grammar, no second parser); `CODE_SMELL_FACTS_LANGS` is the per-language node table, the same pattern
the dependency map uses. A smell without evidence is dropped. One severity rule applies to all five:
2x the threshold is `high`, 1.5x is `medium`, the rest is `low`.

## 2. Commands

```bash
python3 -m clacoto_tools.code_.smell.code_smell src
python3 -m clacoto_tools.code_.smell.code_smell src --json
python3 -m clacoto_tools.code_.smell.code_smell a/ b/
```

The default root is `.`. The run is read-only and touches no file. Test files (`*_test.py`,
`*Test.php`, `.test.js`/`.spec.*` and their jsx/tsx/ts variants) and `vendor` are skipped; unsupported
extensions are skipped quietly. A file that does not parse lands in `errors` and the walk goes on; a
file that parses with syntax errors is recorded there too and its partial facts are kept.

## 3. How it works

`code_smell_facts.py` walks the tree into facts, `code_smell_catalog.py` holds the registry, `code_smell.py`
measures and ranks findings, and `code_smell_report.py` renders the report. The registry is data only. `CODE_SMELL_CATALOG` has one entry per
smell: `id`, `name`, `desc`, `languages` and `thresholds`. `CODE_SMELL_LANGUAGES` names the languages; every
smell covers all four (Python, PHP, JavaScript and TypeScript) except `shotgun_surgery`, which is
language-agnostic (git history) and ties its evidence to the files the walk parsed.

| Id | Measures | Default thresholds |
|---|---|---|
| `long_parameter_list` | declared parameters of functions and methods, including `self`/`cls` and promoted constructor parameters | `max_params: 5` |
| `god_class` | a class crossing both method count and fan-out (distinct class references) | `min_methods: 10`, `min_fan_out: 5` |
| `feature_envy` | a method whose foreign member uses (member access on a receiver that is not `self`/`this`) cross the threshold and beat its own | `min_foreign_uses: 4` |
| `shotgun_surgery` | a file whose changes co-occur with many others in the git history — read-only `git log` over a bounded window, excluding bulk commits (more than `bulk_files_max` files), merges and rename-only commits; a pair must persist in `min_persist` non-bulk commits | `min_co_changes: 8`, `git_window_commits: 300`, `max_files_per_commit: 100`, `bulk_files_max: 10`, `min_persist: 2` |
| `duplicated_key_families` | the same dict/array key set (order-insensitive) repeated across files | `min_keys: 3`, `min_files: 2` |

A detector takes `(facts, thresholds, paths)` and returns findings. `code_smell_detect(paths,
thresholds=None)` merges caller overrides with the catalog (unknown ids are ignored) and drops findings
without evidence. `CODE_SMELL_SEVERITY_HIGH_RATIO` is 2.0, `CODE_SMELL_SEVERITY_MEDIUM_RATIO` is 1.5, applied by
`code_smell_detect_severity(measured, threshold)`; `god_class` takes the worse of the method-count and
fan-out ratios as its severity.

The fact shape `code_smell_facts_map(paths)` — a folder, a file or a list of them — contains `files`/`paths` (deduped — a folder and a file
inside it are parsed once), `langs`, `classes` (`name`, `file`, `line`, `methods`, `refs` — `methods`
are direct class-body functions, `refs` are class references seen inside: instantiations, static calls,
heritage, type hints), `funcs` (`file`, `name`, `line`, `param_count`, `param_names`, `own_uses`,
`foreign_uses`, `foreign_members` — a function nested in a method is a top-level function, and an
arrow's name comes from its binding, e.g. `const half = …` → `half`), `key_families` (`keys`, `file`,
`line`) and `errors`.
A member access on a receiver that is not `self`/`this` counts as foreign; `self.store.rate()` gives
own `store` and foreign `rate`. PHP promoted constructor parameters, JS/TS heritage (`extends` /
`implements`) and TypeScript type annotations, and JS/TS shorthand object properties are read from the
same walk.

The report `code_smell_detect(paths, thresholds=None)` contains `label` (the roots joined with ` · `, or
`.` for the default), `files`, `langs`, `counts` (`findings`, `by_severity`, `by_smell`, zeros
included), `coverage` (`{smell_id: languages}`), merged `thresholds`, `findings` sorted by severity
rank, then file, then line, and `errors`. Each finding carries `smell`, `name`, `severity`,
`file`, `line`, `measured`, `threshold`, `detail`, `evidence` and `languages`.

`code_smell_report_text` prints a header (label, files, languages, findings by severity), one section per
catalog smell in registry order (heading with count and covered languages, `(no findings)` when empty),
and each finding as `severity file:line detail` with evidence indented under it (lists cut at
`CODE_SMELL_REPORT_LIST_LIMIT` = 8 with an ellipsis). The parse errors end the report, capped at
`CODE_SMELL_REPORT_ERROR_LIMIT` = 10. `code_smell_report_json` returns the same report as a stable JSON string —
every key survives the round trip.

## 4. Known problems

- **Shotgun surgery needs git history.** A folder outside a repository has no co-change findings; the
  window is bounded and bulk, merge and rename-only commits are excluded.
- **Severity is a ratio, not a priority.** A low finding is still a measured finding; thresholds are
  data in the catalog and can be overridden by `code_smell_detect`.
- **The fact walk is one pass per file.** A missing or unsupported extension is not an error; a parse
  failure is reported in `errors`.
- **A new smell needs two changes.** Add a catalog entry and a detector keyed by its id; the catalog
  test checks unique ids, languages from the registry, positive thresholds and the catalog in step
  with the detectors both ways.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          f594a5ee
code_smell    24d3bbab  unverified
code_smell_catalog 0b3ef637  unverified
code_smell_facts d407ce51  unverified
code_smell_report 169bb49f  unverified
-->
