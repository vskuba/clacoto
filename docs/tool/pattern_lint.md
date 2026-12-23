# pattern_lint — the pattern engine and its cards

> Finds the kind of every file from the `PATTERN` cards, runs the rules of that kind, and prints
> one finding per line in the same shape as `docs_lint`. The engine is the command; the cards are
> the knowledge.

Search: run pattern lint, check files against PATTERN cards, pattern lint report, pattern lint json, pattern lint live rules, pattern lint exceptions

The contract is [`docs/rule/pattern.md`](../rule/pattern.md). The cards have their own pages:
[`pattern_plugin.md`](../rule/pattern_plugin.md), [`pattern_skill.md`](../rule/pattern_skill.md),
[`pattern_service.md`](../rule/pattern_service.md),
[`pattern_setting.md`](../rule/pattern_setting.md),
[`pattern_event.md`](../rule/pattern_event.md) and
[`pattern_pattern.md`](../rule/pattern.md) (the pattern pattern itself, in § 7). This page is
the command, the file kinds and the accounting around the findings.

## 1. What it is for

The engine turns the pattern pages into one check a person and a test run can call. It answers
which file belongs to which kind, which rule the file breaks, what the rule expected and what the
file has. It does not decide what is right: the page and its `PATTERN` card say that. It only finds
the kind, runs the rules, applies the allow markers and reports the result.

## 2. How to run it

```bash
python -m clacoto.pattern_.pattern_lint .
python -m clacoto.pattern_.pattern_lint src/clacoto/pattern_/pattern_plugin.py --json
python -m clacoto.pattern_.pattern_lint . --live
```

| Option | What it does |
|--------|--------------|
| `root` | a file or a folder; a folder is walked |
| `--json` | print the findings as a JSON array, without the summary |
| `--live` | run `live` rules too; without it only `lint` rules run |

The command returns 0 on a clean run, 1 when a stop remains, and 2 for a missing root or a file
that fits two kinds with no `base` relation.

The text output uses the `docs_lint` shape: `file:line: level rule: expected X, found Y`, an
optional hint, the `files` and `exceptions` counts, and a summary line. A `look` finding is printed
and does not fail the run.

## 3. How it works

The engine loads every `PATTERN` card in `src/clacoto/pattern_/pattern_*.py` (except the engine and
test modules), asks each card's `match` about a file, and runs the card's rules. A file that fits two cards goes to the card whose `base` names the other; a second fit is a card
error. The rules of a base card also run, in order, and a rule name runs once.

The tools are:

| Tool | What it does |
|------|--------------|
| `pattern_lint` | loads the cards, finds the kind, runs the rules, applies allows and prints the report |
| `pattern_plugin` | the plugin kind: a repository with `.claude-plugin/plugin.json` |
| `pattern_skill` | the skill kind: `skills/<name>/SKILL.md` |
| `pattern_service` | the service kind: `service_/service.py` records and their units |
| `pattern_setting` | the setting kind: package-root `settings_/settings.py` records |
| `pattern_event` | the event kind: `event_/event.py` records and their journal write sites |
| `pattern_pattern` | the pattern kind: a pattern page and its check module |

A rule is `lint`, `live` or `reader`. `lint` reads the file and always runs; `live` runs the thing
and runs only with `--live`; `reader` is a person's question and has no function. A `stop` rule
fails the run; a `look` rule only tells. `pattern_lint` does not create files, move files or keep a
debt ratchet, and it has no `--new`.

`pattern_lint: allow <rule> — <why>` in a comment of the file itself silences that rule's finding
in that file. A marker without a rule or a reason is a `stop`. Markers for rules outside the pattern cards are skipped, so `docs_lint` markers on pattern pages
stay quiet. The count of pattern exceptions is printed on every text run.

The engine is offered to the shared tests as the lint name `pattern` in
`src/clacoto/clacoto/clacoto_tests_seam.py`. The shared runner can call it; no repository enables it in `pyproject.toml` yet, so a normal test
run does not include it. Run the command by hand or enable the lint when its debt is ready.

## 4. Known problems

- `plugin_package_folder` is a new rule: the existing plugin repositories put their package under
  `src/`, so they report this finding. It is the approved shape for new plugins, not a claim that
  the old layout is already moved.
- Five older pattern pages (docs, hook, outcome, test, tool) still lack their check modules, so
  they report `pattern_pair` debt; the engine does not hide it with an allow marker.
- A plugin manifest is JSON and cannot carry a comment, so a finding reported on `plugin.json`
  cannot be allowed. A finding reported on a text file can use the marker in that file.
- Cards are read only from the core package; an outside pattern is not loaded. Registration of
  outside patterns is still open.
- The `pattern` lint is not switched on in any `pyproject.toml`; the tests seam knows it, but a
  repository still has to enable it. There is no debt ratchet and no `--new` sample generator.
- `--json` prints only the findings array; the `files` and `exceptions` counts are text-output
  only.
- `pattern_sample` runs the engine again on a temporary copy of the sample with `live` off, so a
  sample cannot test a live rule and cannot recurse into itself.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          7d1bba24
pattern_event 17993a7c  unverified
pattern_lint  7055d441
pattern_pattern 15ee2898
pattern_plugin 1bc0b93d
pattern_service ca3e032c
pattern_setting e43653ee
pattern_skill db48e8eb
-->
