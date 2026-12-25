# code_lint — the tool, test and hook pattern validator

> Checks a file or a tree against the tool pattern, routes tests to the test profile and hooks to
> the hook profile, and reports each finding as a wall (`stop`) or as old debt (`look`). The
> deploy's `debt` check uses its whole-tree counts as a ratchet against the base.

Search: check tool pattern, lint function order, code_lint options, lint test profile, lint hook profile, stop and look lint

The rule names, levels and reasons live on the pattern pages: [`pattern_tool.md`](../rule/pattern_tool.md)
(module tools), [`pattern_test.md`](../rule/pattern_test.md) (tests) and
[`pattern_hook.md`](../rule/pattern_hook.md) (hooks). This page is the command, the profiles and the
accounting around the findings.

## 1. What it is for

The validator turns the pattern into one check a person and a deploy can run. It answers which
definitions are out of order, names and docstrings that break the grammar, tests that miss their
profile and hooks whose card disagrees with the wiring. It only moves definitions with `--fix`; a
rename stays a human decision.

## 2. How to run it

```bash
cct code_.code_lint src
cct code_.code_lint src/clacoto/note_/note_take.py --full
cct code_.code_lint src --fix --dry
```

The same command is `python -m clacoto.code_.code_lint <root> [options]`.

| Option | What it does |
|--------|--------------|
| `root` | a `.py` file or a directory; a directory is walked |
| `--full` | list the whole debt, not only the `stop` findings |
| `--json` | print the findings as JSON |
| `--profile layer\|project\|hook` | choose the naming profile; empty picks it from the path (a `hooks/` tree takes `hook`) |
| `--check` | report only, write nothing — the default behaviour |
| `--fix` | move private definitions below publics and the `__main__` guard last; only the order rules are fixed |
| `--dry` | with `--fix`: show a unified diff, write nothing (without `--fix` it exits 2) |
| `--coverage` | list public functions that no test references by name (T9); a hint, exits 0 (a missing root still exits 2) |

Exit codes: 0 when there is no `stop` finding; 1 when a `stop` remains or `--fix` refuses a manual
rewrite; 2 for a bad invocation or a missing root. `--coverage` exits 0 whatever it reports
(a missing root still exits 2).

## 3. How it works: profiles and levels

The profiles differ only where the tree differs:

- **`layer`** — the layer's `src/clacoto/**`; a bare package folder is allowed when the name is free
  (not a keyword or a stdlib module). **`project`** — a project's `.clacoto/tools/**`; package folders
  always keep the trailing underscore. **`hook`** — a `hooks/` tree; a folder is a subject
  (`claude_hook`, `claude_dsh`, the manifest's own) or a role (`gate`, `hook`), not an importable
  package. `cli_help` stands down for a hook because a hook has no flags.
- **Test profile** — a `*_test.py`, `test_*.py`, `conftest.py` or a file under a `tests/` suite dir
  is routed to it regardless of `--profile`. Its rules are on `pattern_test.md`.
- **Hook profile** — a file in a `hooks/` tree that `hooks/hooks.json` references or that carries a
  module-level `HOOK` card. Other modules under `hooks/` are ordinary tools.

Every finding has one of two levels:

| Level | Meaning |
|-------|---------|
| `stop` | holds the run: a rule on a definition or file the change added or touched, an order violation in a tool file, or a rule named in `CODE_LINT_STOP_ALWAYS` |
| `look` | old debt: a finding over an untouched definition or file; shown with `--full`, never makes the exit code 1 |

The default output shows only `stop`; `--full` shows both. The **severity switch**
`CODE_LINT_STOP_ALWAYS` in `code_lint.py` names rules that stop in every file, touched or not; today
it names `search_line`. It is not a per-file exception — there is no `allow` marker on the tool side.

## 4. The debt ratchet

`debt` covers what `lint` misses. `lint` judges only changed code, so the whole-tree `--full` count
can grow without showing there; an untracked new file falls outside `_changed` altogether. `debt`
therefore counts each rule's whole-tree `--full` findings and compares the totals with the selected
base (`origin/master` in this layer). Any increase holds the deploy and reports the rule, the
before → after counts and the new offenders; an equal or smaller total passes, because paying debt
down is optional and adding it is not.

The base totals are cached under `~/.cache/clacoto/lint_debt/` by tree hash, so only a changed base
tree is counted again. Without a visible base the check prints a note instead of holding. Every run
writes the per-rule totals to the `lint.debt` journal event; the Clacoto "Lint debt" table in the
stats report reads those events for its rule × repo view: the latest count and its change from the
previous interval.

## 5. Known problems

- The lint selects by **files**, not by lines: a finding in a file you touched can stand on an old
  line. The debt ratchet counts the whole tree for that reason. The deploy's `--whole` is a one-off
  full pass, not a deploy setting.
- `--fix` moves order only; a naming finding is a rename and stays manual. A rewrite that does not
  parse or does not pass the order rules is refused, the file is not written and the command exits 1.
- Outside a git repository everything counts as new code, so every finding is `stop`. Inside a
  repository the CLI measures changedness against HEAD plus the working tree and index; the deploy
  passes its selected base (`origin/master` here) in addition.
- A file with a syntax error is skipped by the AST rules rather than reported; a missing path is
  a `RuntimeError` and exits 2. `--coverage` searches by name and misses indirect coverage by design.
- The generated documentation block and the generated `hooks/hooks.json` are not guessed from the
  source; regenerate them with their own commands (`docs/tool/docs_blocks.md`,
  `docs/guide/hook_dispatcher.md`).

<!-- docs_lint:synced — written by docs_lint, do not edit
page          ad990d17
code_lint     1f20fc33
-->
