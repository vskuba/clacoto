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

`<entity>` is one short word: `tool`, `hook`, `test`, `docs`. This page is the root of the others, so
it differs in two things only: its name has no entity, and its sections are its own, not those of § 4.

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
- **Level** — `stop` holds the landing, `look` only tells.
- **Checked** — `lint` reads the file, `live` runs the thing, `reader` is a person. A `reader` rule is
  always `look`: nothing can stop a landing on it.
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

A rule function takes one file and returns findings: the line, what is wrong and **how to fix it**.
It does not print, does not read settings, does not decide whether old code is forgiven.

One file belongs to one kind. When two patterns match, the one that names the other as its `base`
wins; any other double match is an error in the patterns, not in the file.

A pattern outside the core is announced through the package's registration, the same way an
extension announces its other parts. Its module imports nothing from the core at the top, so the
package still works where the core is not installed.

## 6. What the engine does

`cct pattern_.pattern_lint <file|folder>` finds the kind of every file and runs its rules. These
parts exist once, for all patterns:

- **Levels.** A `stop` rule holds new and changed files. In untouched files it is shown as debt.
- **Debt.** The count per rule may fall but not grow. When it reaches zero, the rule holds everywhere.
- **Exceptions.** `pattern_lint: allow <rule> — <why>` in a comment of the file itself. Without a
  reason it does not work. Every run prints how many there are.
- **Output.** One format for a person and one for `--json`.
- **Place it runs.** In the tests, and nowhere else (below).
- **Samples.** `--new <entity> <name>` creates a file from the sample in § 4 of the page.

`code_lint` and `docs_lint` stay as commands and call the engine.

### The lint is a test

Every lint is checked by the tests, never by a hook. A hook fires on each tool call, while the file
is still half written, and costs memory and time on every one of them. The tests run when the work
is ready to be judged.

- **One place.** The core adds the lint to the shared test run, so a repository gets it with the
  package. Nobody copies a test file or configures anything.
- **It always runs.** A fast run picks only the tests a change affects, but the lint is never left
  out: a change of one page affects no other test.
- **What it reads.** A usual run checks the changed files, the run before landing checks the whole
  repository. `live` rules run only before landing, because they start the thing.
- **A finding is a failed test.** It names the file, the line, the rule and the fix. A `look` finding
  is printed and fails nothing.
- **Once per landing.** The landing reads the result of the test run and does not lint again.

To check a file earlier, run `pattern_lint` on it by hand.

## 7. The rules of a pattern

The kind described here is `pattern`. The engine checks every pattern by this table, this page
included, apart from the two differences named in § 3.

| Rule | Level | Checked | What is right | Why |
|------|-------|---------|---------------|-----|
| `pattern_pair` | stop | lint | the page and the check both exist and have the same name | a page alone is a wish, a check alone is a refusal without a reason |
| `pattern_sections` | stop | lint | the seven headings of § 4, in order | the reader knows where to look before opening the page |
| `pattern_rules_match` | stop | lint | the table and the card list the same rules, with the same level and way of checking | otherwise the text and the lint demand different things |
| `pattern_rule_why` | stop | lint | every rule has a reason | a rule without one is broken at the first inconvenience |
| `pattern_rule_test` | stop | lint | every `lint` and `live` rule has a test on a file that breaks it | a check that never fired may not work at all |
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
6. Land the page and the check in one commit. Old files become debt and are moved by § 7 of the page.

## 9. Not built yet

⚠ The engine, the `PATTERN` card and `pattern_lint` do not exist. The rules for tools, tests and
hooks are held by `code_lint` in one module; their pages now have the seven headings. The
documentation linter `docs_lint` is on the branch that builds it, not on master.

⚠ The lint does not run in the tests yet. Until it does, `code_lint` is called by the review gate
(`claude_hook_gate_code_review`) and by a separate step of the landing. The change that adds the lint
to the tests removes both calls. The gate keeps only the questions a machine cannot answer.
