# Pattern — the one shape every pattern has

> A pattern is one kind of thing we make many times, described once: a page that says what is right
> and why, and a check that holds it. A rule that stands in only one of the two is an error.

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
another one names it as its `base` (§ 5) and does not repeat its rules.

## 3. Where a pattern lives

A pattern lives in the repository that owns the kind. The core is public and knows no plugin, so it
cannot hold the rules of a plugin's own things.

| Part | Place |
|------|-------|
| this page, the engine | the core |
| a kind that any repository can contain: tool, test, hook, documentation page | the core |
| a kind that only one plugin or library defines | the repository of that plugin or library |
| a project | no patterns of its own: it follows the installed ones, with no local changes |

The page and the check have the same name, so knowing one means knowing the other:

| Part | File |
|------|------|
| the page | `docs/rule/pattern_<entity>.md` |
| the check | `pattern_/pattern_<entity>.py`, with `pattern_<entity>_test.py` beside it |

`<entity>` is one short word: `tool`, `hook`, `test`, `docs`, `plugin`, `skill`, `service`. This page is the root of the others, so
it differs in two things only: its name has no entity, and its sections are its own, not those of § 4.

### 3.1 The entities

Written. The table is generated from the heads of the pages, so a new page brings its own row. The
pattern itself comes first: it is checked by the same command as the others.

<!-- generated:pattern-entities -->
| Entity | Page | Main point | Held by |
|---|---|---|---|
| `pattern` | [pattern.md](pattern.md) | A pattern is one kind of thing we make many times, described once: a page that says what is right and why, and a check that holds it. A rule that stands in… | `pattern_lint` |
| `docs` | [pattern_docs.md](pattern_docs.md) | A page lives next to the code it describes, in one of four folders, answers one question and is found by its keywords. What breaks this shape fails the tests. | `docs_lint` |
| `event` | [pattern_event.md](pattern_event.md) | A journal kind is one frozen `EventRecord` in the package's `event_/event.py`: its meaning, its payload field table (name, type, required, allowed values when… | `pattern_lint` |
| `hook` | [pattern_hook.md](pattern_hook.md) | A hook is one function of the event, named as its file, with a `HOOK` card saying where it hangs. One dispatcher process per event imports every hook and… | `code_lint` |
| `outcome` | [pattern_outcome.md](pattern_outcome.md) | One outcome is one learned answer to a search intent: `Outcome / Kind / Do / Look / Avoid / Guard`. The record is English, values are `<snake_case>`… | `code_lint` |
| `plugin` | [pattern_plugin.md](pattern_plugin.md) | A plugin is a repository with a `.claude-plugin/plugin.json` manifest, a Python package folder named after the plugin, and matching names and versions in the… | `pattern_lint` |
| `service` | [pattern_service.md](pattern_service.md) | A service is one frozen `ServiceRecord` in the package's `service_/service.py`: its name, description, console script, port, health path, restart policy… | `pattern_lint` |
| `setting` | [pattern_setting.md](pattern_setting.md) | A package declares every knob once in its package-root `settings_/settings.py`; the record names its owner, its default fits its kind, and no reader writes… | `pattern_lint` |
| `skill` | [pattern_skill.md](pattern_skill.md) | A skill is one folder under `skills/` with a `SKILL.md` file. Its front matter names it after the folder, describes it, and keeps the combined description… | `pattern_lint` |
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
| 6 | Exceptions | when `allow` is fair for this kind, and when it is not |
| 7 | Moving old ones | the steps that bring an old one to the shape |

A section with nothing to say keeps its heading and says so in one line. A missing heading would
leave the reader guessing whether it was forgotten.

A page that outgrows 200 lines hands a part to a neighbour, `rule/pattern_<entity>_<topic>.md`, and links to
it. The rules table stays on the pattern page.

**The rules table** has the same five columns everywhere:

| Rule | Level | Checked | What is right | Why |
|------|-------|---------|---------------|-----|
| `hook_valve` | stop | lint | a gate names the variable that mutes it | a broken gate without one blocks all work |
| `hook_budget_live` | stop | live | the measured time fits `budget_ms` | every tool call waits for the hook |
| `hook_message_clear` | look | reader | the message says what to do next | a refusal without a way out is bypassed |

- **Rule** — `<entity>_<what>`. The same word appears in the lint output, in `allow` and in the code.
- **Level** — `stop` fails the tests, `look` only tells.
- **Checked** — `lint` reads the file, `live` runs the thing, `reader` is a person. A `reader` rule is
  always `look`: nothing can fail the tests on it.
- **Why** — required. A rule whose reason nobody can name is deleted.

## 5. The check

The module holds one card and one function per `lint` rule:

```python
PATTERN = {
    'entity': 'hook',
    'base': 'tool',
    'page': 'pattern_hook',
    'match': pattern_hook_match,
    'rules': {
        'hook_valve': {'level': 'stop', 'checked': 'lint', 'run': pattern_hook_valve},
        'hook_budget_live': {'level': 'stop', 'checked': 'live', 'run': pattern_hook_budget_live},
        'hook_message_clear': {'level': 'look', 'checked': 'reader'},
    },
}
```

| Field | Meaning |
|-------|---------|
| `entity` | the word from the file name |
| `base` | the pattern whose rules apply as well; left out when there is none |
| `page` | the page name without `.md` |
| `match` | takes a path, answers whether the file is of this kind |
| `rules` | every rule of the page's table, `reader` ones included |

A rule function takes one file and returns findings: the line, **the expected value, the value found**
and how to fix it. It does not print, does not read settings, does not decide whether old code is
forgiven.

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
- **What depends on the machine is not lint.** The same code gives another time under load, so a time is
  measured by a `live` rule; the lint compares only what is written in the file.
- **Every rule has a right and a wrong example in its tests.** The machine does exactly what the rule
  says; the examples prove that the rule says what was meant.

One file belongs to one kind. When two patterns match, the one that names the other as its `base`
wins; any other double match is an error in the patterns, not in the file.

A pattern outside the core is not loaded by this engine yet. The design is to announce it through
the package's registration, the same way an extension announces its other parts; its module would
import nothing from the core at the top, so the package still works where the core is not installed.
The engine currently reads only the cards in this package.

## 6. What the engine does

`python -m clacoto.pattern_.pattern_lint <file|folder> [--json] [--live]` finds the kind of every
file and runs its rules. These parts exist once, for all patterns:

- **Kinds.** Every `PATTERN` card in `src/clacoto/pattern_/pattern_*.py` says whether a file belongs
  to its kind. A file that matches more than one kind goes to the card that names the other as its
  `base`; any other double match is an error in the cards.
- **Rules.** `lint` rules read the file and always run. `live` rules run only with `--live`.
  `reader` rules have no function and are a person's question.
- **Levels.** A `stop` rule makes the run exit 1. A `look` rule is printed and fails nothing.
- **Exceptions.** `pattern_lint: allow <rule> — <why>` in a comment of the file itself silences
  that rule in that file. Without a reason it is a `stop`. Every text run prints the count. A valid
  marker whose rule is not a pattern rule is ignored, so `docs_lint`'s `pattern_lint:` markers on
  pattern pages do not become stale.
- **Output.** The `docs_lint` text shape, or a JSON array with `--json`. The text run prints the
  matched file count and the exception count.
- **Samples.** There is no `--new`; the sample in § 4 of a page is checked by `pattern_sample`.
- **What is not here.** There is no debt ratchet and no moving of `code_lint` or `docs_lint` under
  this engine. They stay as commands; they do not call the engine.

### 6.1 The lint in the tests

Every lint is meant to be checked by the tests, never by a hook. A hook fires on each tool call,
while the file is still half written, and costs memory and time on every one of them. The tests run
when the work is ready to be judged.

The engine is registered as the lint name `pattern` in
`src/clacoto/clacoto/clacoto_tests_seam.py`, beside `docs`. The shared test runner can call it, but
no `pyproject.toml` switches it on yet, so the tests do not run it automatically. The deploy
precheck runs it as `pattern_lint` — stops new against the base only, so an old stop is debt and
never holds a land. To check a file earlier, run `python -m clacoto.pattern_.pattern_lint` on it
by hand.

## 7. The rules of a pattern

The kind described here is `pattern`. The engine checks every pattern by this table, this page
included, apart from the two differences named in § 3.

| Rule | Level | Checked | What is right | Why |
|------|-------|---------|---------------|-----|
| `pattern_pair` | stop | lint | the page and the check both exist and have the same name | a page alone is a wish, a check alone is a refusal without a reason |
| `pattern_sections` | stop | lint | the seven headings of § 4, in order | the reader knows where to look before opening the page |
| `pattern_rules_match` | stop | lint | the table and the card list the same rules, with the same level and way of checking | otherwise the text and the lint demand different things |
| `pattern_rule_why` | stop | lint | every rule has a reason | a rule without one is broken at the first inconvenience |
| `pattern_rule_test` | stop | lint | every `lint` and `live` rule has a test on a file that breaks it and on one that passes | a check that never fired may not work at all, and one that always fires forbids the right shape |
| `pattern_sample` | stop | live | the sample from § 4 passes its own check | people copy the sample first |
| `pattern_owner` | stop | lint | a public repository describes no private kind | the core would publish the inside of a private plugin |
| `pattern_single` | stop | lint | one `<entity>` is announced by one package | two owners means two versions of one rule |
| `pattern_worth` | look | reader | the kind passes § 2 | a pattern for one file costs more than it saves |

## 8. Adding a pattern

1. Search: `cct find --docs rule "<the kind>"`. A pattern exists → add a rule to it.
2. Answer the three questions of § 2.
3. Collect the existing ones and write down what they already share. The pattern describes the best
   of what is there; it does not invent a new shape.
4. Write the page, sample included, then the card and the rules, each with a test.
5. Run the lint over all repositories. A rule that most good files break is a wrong rule.
6. Commit the page and the check in one commit. Old files become debt and are moved by § 7 of the page.

## 9. What is built and what is open

The engine, the `PATTERN` card shape and the cards for `plugin`, `skill` and `pattern` exist. The
pattern pages for those three kinds are in `docs/rule/` and each rule has a wrong and a right test
beside its module.

⚠ Only `docs_lint` runs in the tests, in a repository that switches it on
([tests_lint.md](../../clacoto-tools/docs/tool/tests_lint.md)). The `pattern` lint is registered in
the seam and runs in the deploy precheck (stops new against the base), but no repository switches
it on in the tests yet. Until `code_lint` does too, it is called by the review gate
(`claude_hook_gate_code_review`). The change that adds the lint to the tests removes that call.
The gate keeps only the questions a machine cannot answer.

Open:

- The older pattern pages for docs, hook, outcome, test and tool have no check module yet; they
  report `pattern_pair` debt.
- `code_lint` still holds the rules for tools, tests and hooks. Its `look` rules are not moved to
  `PATTERN` cards.
- The `pattern` lint is in the tests seam but is not switched on in any `pyproject.toml`.
- There is no debt ratchet, no `--new`, and no registration of patterns outside the core.
- `pattern_worth` is a `reader` rule; it has no function and no exact value.
