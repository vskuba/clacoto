# Pattern — the one shape every pattern has

> A pattern is one kind of thing we make many times, described once: a page that says what is right
> and why, and a `lekalo14` description that holds it. A rule that stands in only one of the two is a
> reviewer's question.

Search: write a new pattern, pattern of patterns, what a pattern consists of, add an entity to the lint, where a pattern lives, add a lint rule

## 1. What a pattern is for

Without a pattern every new hook, tool or page is written the way its author remembers. The next
reader cannot find it, the lint cannot judge it, and one mistake is repeated in every copy.

A pattern gives the kind one name, one place and one set of fields. This page gives the same to the
patterns themselves, so that knowing one means knowing how to read all.

## 2. What deserves a pattern

| Question | Yes | No |
|----------|-----|----|
| Are there three or more of them, and will there be more? | go on | describe the one you have on its own page |
| Is it a thing that lies in files? | go on | a process (a release, a review) is a `guide/` page |
| Can a machine catch at least one mistake in it? | write the pattern | a `rule/` page without a check is enough |

Two kinds that differ in one field are one pattern with that field. A kind that adds rules to
another one is a second pattern on the same files: every matching pattern is judged, system first,
and the file still belongs to one pattern of the project.

## 3. Where a pattern lives

A pattern lives in the repository that owns the kind. The core is public and knows no plugin, so it
cannot hold the rules of a plugin's own things. Each repository keeps its own description in
`.lekalo14/`; the installed `lekalo14` package ships only the system patterns that check that folder
and every file.

| Part | Place |
|------|-------|
| this page, the engine | the core (`lekalo14` package and this page) |
| a kind that any repository can contain: tool, test, hook, documentation page | the core's `.lekalo14/` |
| a kind that only one plugin or library defines | the `.lekalo14/` of that plugin or library |
| a project | its own `.lekalo14/`; patterns are copied, not inherited |

The page and the pattern have the same name, so knowing one means knowing the other:

| Part | File |
|------|------|
| the page | `docs/rule/pattern_<entity>.md` |
| the pattern | `.lekalo14/<subject>.yaml`, imported by `.lekalo14/patterns.yaml`, the key `<entity>` |
| the validators | `.lekalo14/validators/<subject>/<subject>_<check>.py` |
| the exceptions | `.lekalo14/exceptions.yaml` |

`<entity>` is one short word: `tool`, `hook`, `test`, `docs`, `plugin`, `skill`, `service`,
`setting`, `event`, `outcome`. This page is the root of the others, so it differs in two things
only: its name has no entity, and its sections are its own, not those of § 4.

### 3.1 The entities

Written. The table is generated from the heads of the pages, so a new page brings its own row. The
pattern itself comes first: it is checked by the same command as the others.

<!-- generated:pattern-entities -->
| Entity | Page | Main point | Held by |
|---|---|---|---|
| `pattern` | [pattern.md](pattern.md) | A pattern is one kind of thing we make many times, described once: a page that says what is right and why, and a `lekalo14` description that holds it. A rule… | `lekalo14` |
| `docs` | [pattern_docs.md](pattern_docs.md) | A page lives next to the code it describes, in one of four folders, answers one question and is found by its keywords. What breaks this shape fails the tests. | `docs_lint` |
| `event` | [pattern_event.md](pattern_event.md) | A journal kind is one frozen `EventRecord` in the package's `event_/event.py`: its meaning, its payload field table (name, type, required, allowed values when… | `lekalo14` |
| `hook` | [pattern_hook.md](pattern_hook.md) | A hook is one function of the event, named as its file, with a `HOOK` card saying where it hangs. One dispatcher process per event imports every hook and… | `code_lint` |
| `outcome` | [pattern_outcome.md](pattern_outcome.md) | One outcome is one learned answer to a search intent: `Outcome / Kind / Do / Look / Avoid / Guard`. The record is English, values are `<snake_case>`… | `code_lint` |
| `plugin` | [pattern_plugin.md](pattern_plugin.md) | A plugin is a repository with a `.claude-plugin/plugin.json` manifest, a Python package folder named after the plugin, and matching names and versions in the… | `lekalo14` |
| `registry` | [pattern_registry.md](pattern_registry.md) | Everything a package gives to the core is a list in a file of its own, registered through one entry-point group. The core reads the group and never names a… | `lekalo14` |
| `service` | [pattern_service.md](pattern_service.md) | A service is one frozen `ServiceRecord` in the package's `service_/service.py`: its name, description, console script, port, health path, restart policy… | `lekalo14` |
| `setting` | [pattern_setting.md](pattern_setting.md) | A package declares every knob once in its package-root `settings_/settings.py`; the record names its owner, its default fits its kind, and no reader writes… | `lekalo14` |
| `skill` | [pattern_skill.md](pattern_skill.md) | A skill is one folder under `skills/` with a `SKILL.md` file. Its front matter names it after the folder, describes it, and keeps the combined description… | `lekalo14` |
| `test` | [pattern_test.md](pattern_test.md) | A test is not a tool: the catalog does not index it, so the tool naming, Search and CLI rules stand down. The test rules keep a test next to its module, named… | `code_lint` |
| `tool` | [pattern_tool.md](pattern_tool.md) | Every module tool in the layer and in a project has the same name grammar, order, docstrings and command-line contract. One shape lets a reader find the tool… | `code_lint` |
<!-- /generated:pattern-entities -->

Planned, in this order. The row leaves this table when the page appears:

| Entity | What it will describe |
|--------|-----------------------|
| `widget` | a block of the terminal: what it shows and how wide it is |

A kind that belongs to one plugin or library is listed in the `docs/readme.md` of its own repository.

## 4. The page

The head and the text follow [pattern_docs.md](pattern_docs.md). The sections are always these
seven, in this order, with these headings:

| § | Heading | It answers |
|---|---------|------------|
| 1 | What it is for | which problem appears without the pattern |
| 2 | What counts as one | what belongs to the kind, what looks similar and does not |
| 3 | Where it lives | the repository, the folder, the file name |
| 4 | The shape | every required field, and one complete sample to copy |
| 5 | The rules | the table below |
| 6 | Exceptions | when an exception is fair for this kind, and when it is not |
| 7 | Moving old ones | the steps that bring an old one to the shape |

A section with nothing to say keeps its heading and says so in one line. A missing heading would
leave the reader guessing whether it was forgotten.

A page that outgrows 200 lines hands a part to a neighbour, `rule/pattern_<entity>_<topic>.md`, and links to
it. The rules table stays on the pattern page.

**The rules table** has the same five columns everywhere:

| Rule | Level | Checked | What is right | Why |
|------|-------|---------|---------------|-----|
| `hook_valve` | stop | `code_lint` | a gate names the variable that mutes it | a broken gate without one blocks all work |
| `hook_budget_live` | stop | `deploy_lint --machine` | the measured time fits `budget_ms` | every tool call waits for the hook |
| `hook_message_clear` | look | `reviewer` | the message says what to do next | a refusal without a way out is bypassed |

- **Rule** — `<entity>_<what>`. The same word appears in the check output, in the exceptions file and
  in the check code. A validator's name is its two words `<subject>_<check>`.
- **Level** — `stop` fails the check, `look` only tells.
- **Checked** — what holds the rule: `lekalo14` (a pattern line or validator), `code_lint`,
  `docs_lint`, `deploy_lint --machine` (a release check of the machine), an add-on's own pattern, or
  `reviewer` for a person's question. A `reviewer` rule is always `look`: no machine fails on it.
- **Why** — required. A rule whose reason nobody can name is deleted.

## 5. The check

A pattern is one block in `.lekalo14/<subject>.yaml`, which `.lekalo14/patterns.yaml` imports; its validators are files in
`.lekalo14/validators/`:

```yaml
tool:
  description: A tool module
  files: "src/*/tool_/{name}.py"
  except: "src/*/tool_/*_test.py"
  code:
    contain: "def {name}(*"
    not_contain: "print(*"
  validators: tool_name, tool_fields
```

| Field | Meaning |
|-------|---------|
| `description` | the kind of thing the pattern describes; required |
| `files`, `except` | the paths of the pattern; `files` is required and one file has one pattern of the project |
| `comment` | every comment of the file, and in Python module, class and function docstrings |
| `code` | the program without comments and without the words inside quotes |
| `text` | the words inside quotes; in a file without code everything that is not a comment |
| `anywhere` | the file as it is, line by line |
| `validators` | the names of the validators asked about every file of the pattern |

Each of the four places takes `contain` and `not_contain`, one text or a list. The system patterns
that ship with `lekalo14` are judged first; then every matching pattern of the project is judged.
The command reads only the project and the installed package: a pattern cannot judge an external
resource, so two projects that want the same pattern copy it.

A validator is `.lekalo14/validators/<subject>/<subject>_<check>.py` with `def <subject>_<check>(file):`, a
docstring and `BAD` samples. The engine runs `BAD` through the same `file` object before it answers
for the project files. One sample is enough when the validator checks one thing; give one sample per
thing it checks. The good examples are the files of the project. Shared code lives in
`.lekalo14/helpers/<subject>_<what>.py`, imported through the package; the check imports nothing
from `clacoto`.

### 5.1 A rule is exact

A check answers "equal" or "not equal". It never answers "probably" or "looks like".

| Part of a rule | Requirement | Example |
|----------------|-------------|---------|
| expected | computed from one source: a name, a list or a number | `tmp_guard_test.py` |
| found | read from the file, not guessed | `tmp_guard_tests.py` |
| comparison | equality, membership in a list, or a numeric bound | equality |
| message | carries both values | expected `tmp_guard_test.py`, found `tmp_guard_tests.py` |

- **No exact value, no lint rule.** "The message is clear" has no expected value: it is a question for
  a reader, not a check.
- **A check that has to guess points at a loose structure.** When one thing may live in three places, fix
  the structure so that one place is left, and check that place. Do not teach the check the three places.
- **What depends on the machine is not lint.** The same code gives another time under load, so a live
  question is a rule of `deploy_lint --machine`, not of `lekalo14`.
- **Every validator has a `BAD` sample for each thing it checks.** A live rule has a failing and a
  passing test. The good examples are the project's files; the wrong examples prove that the check
  says what was meant.

One file has one pattern of the project. System patterns may also name it, and every matching
pattern is judged, system first. Two project patterns for one file are an error in the description,
not in the file.

Every project keeps its own `.lekalo14/`. There is no entry point or shared registry for patterns;
the engine reads the project's folder and the system patterns of the installed package.

## 6. What the engine does

`lekalo14 check [--profile soft|strict] [--only files|structure] [--base <ref>] [--changed] [--time] [--pay]`
finds the kind of every file and judges it. These parts exist once, for all patterns:

- **Kinds.** Every block in `.lekalo14/` says which files belong to its kind, with
  `files` and `except`. System patterns are gathered ahead of the project's patterns and every match
  is judged. A file without a project pattern is a fault.
- **Rules.** The `contain` and `not_contain` lines of the four places always run, then the validators
  of the pattern. A validator answers `True` or an error text for each file.
- **Levels and profiles.** A fault is hard unless the rule is advice. The `soft` profile fails on
  every new fault of a hard rule and forgives old debt; `strict` fails on everything, debt and advice
  too. `project.yaml` chooses the default profile, `soft` when it is absent.
- **Ratchet.** With `--base <ref>` the check compares every checked `(file, pattern, requirement)`
  with that base. A loss is an error until the permission code fits and a person passes it in
  `LEKALO14_CONSENT`. Without `--base` a loss is a warning and the exit code stays 0.
- **Exceptions.** `.lekalo14/exceptions.yaml` lists `file: fault: reason`. The entry silences that
  fault in that file; an entry that nothing needs, or an entry without a reason, is an error. There
  are no markers in pages or code.
- **Debt.** `.lekalo14/debt.yaml` holds old faults and is written only by `init` and by `check --pay`.
  It is never edited by hand.
- **Output.** One line per fault in the shape `file:line  pattern: expected ..., Fix: ...`; the command
  exits 1 when there are hard errors. `lekalo14_report(root)` gives the rows and
  `lekalo14_check(root)` gives the complete strings. `--time` prints the phase and validator times.
- **Samples.** Validators are judged on their `BAD` samples in a child process before the project
  files. There is no `--new`; the sample in § 4 of a page is not checked by itself.
- **What is not here.** `code_lint` and `docs_lint` stay separate commands. The live rules of a
  service and other machine checks are held by `deploy_lint --machine`; `lekalo14` reads only files.

### 6.1 The lint in the tests

`lekalo14` is a check of its own. It runs **before** the tests: a tree with a wrong file is not worth
a test run. It is never started by a hook, which fires on each tool call while the file is still half
written, and it is not a part of a test run.

The landing (`deploy_precheck`) and the release (`deploy_ship`) start it through
`src/clacoto/deploy_/deploy_lekalo14.py`, and each run is counted in the journal as `lekalo14.check`. The deploy precheck calls the
whole-tree report without `--base`: every declared fault in the tree stops the land, while the
release stage decides where the ratchet's base stands. To check a file earlier, run
`lekalo14 check .` by hand.

## 7. The rules of a pattern

The kind described here is `pattern`. These nine rules held the old engine's own pages and are not
checks of `lekalo14`; the table keeps them as rules for a reviewer. A future check for them belongs
to whatever holds this page's own shape.

| Rule | Level | Checked | What is right | Why |
|------|-------|---------|---------------|-----|
| `pattern_pair` | stop | reviewer | the page and the check both exist and have the same name | a page alone is a wish, a check alone is a refusal without a reason |
| `pattern_sections` | stop | reviewer | the seven headings of § 4, in order | the reader knows where to look before opening the page |
| `pattern_rules_match` | stop | reviewer | the table and the check list the same rules, with the same level and way of checking | otherwise the text and the check demand different things |
| `pattern_rule_why` | stop | reviewer | every rule has a reason | a rule without one is broken at the first inconvenience |
| `pattern_rule_test` | stop | reviewer | every check has a test on a file that breaks it and on one that passes | a check that never fired may not work at all, and one that always fires forbids the right shape |
| `pattern_sample` | stop | reviewer | the sample from § 4 passes its own check | people copy the sample first |
| `pattern_owner` | stop | reviewer | a public repository describes no private kind | the core would publish the inside of a private plugin |
| `pattern_single` | stop | reviewer | one `<entity>` is announced by one package | two owners means two versions of one rule |
| `pattern_worth` | look | reviewer | the kind passes § 2 | a pattern for one file costs more than it saves |

## 8. Adding a pattern

1. Search: `cct find --docs rule "<the kind>"`. A pattern exists → add a rule to it.
2. Answer the three questions of § 2.
3. Collect the existing ones and write down what they already share. The pattern describes the best
   of what is there; it does not invent a new shape.
4. Write the page, sample included. Add the pattern to `.lekalo14/<subject>.yaml` with its
   `description`, `files` and `contain`/`not_contain` lines; write each validator in
   `.lekalo14/validators/` with its docstring and `BAD` sample per thing it checks.
5. Run `lekalo14 check .` over the repository. A rule that most good files break is a wrong rule.
6. Commit the page and the description (or validator) in one commit. Old files become debt or carry
   an exception with a reason, and are moved by § 7 of the page.

## 9. What is built and what is open

The engine is the installed `lekalo14` package; this repository's description is `.lekalo14/`: 14
patterns and 22 validators with their helpers. The pages for `docs`, `event`, `hook`, `outcome`,
`plugin`, `service`, `setting`, `skill`, `test` and `tool` are in `docs/rule/`, and each says where
its rules are held: `lekalo14`, `code_lint`, `docs_lint`, `deploy_lint --machine`, an add-on's
service pattern, or a reviewer. The four live service rules are `deploy_lint --machine` rules; the
six declaration service rules belong to the service pattern of an add-on, because the core declares
no service. The skill rules are `lekalo14` validators because lines and `docs_lint` did not hold
them. The nine rules in § 7 remain reviewer questions.

`docs` is the only lint switched on in `pyproject.toml`; the landing (`deploy_precheck`) calls the check
directly. The deploy precheck runs `lekalo14` in the old pattern step's place, and
`deploy_report` lists it. The old engine, its pages and the page allow markers are
gone; page exceptions live in `.lekalo14/exceptions.yaml`.

Open:

- Every repository that wants these rules keeps its own `.lekalo14`; there is no shared registry or
  entry point for patterns.
- Live rules run in `deploy_lint --machine`, not in `lekalo14 check`.
- The nine rules of § 7 and `pattern_worth` are reviewer questions; they have no machine check.
- `code_lint` and `docs_lint` remain separate linters.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          04d393e4
-->
