# Code Structure — split by responsibility, keep one pattern

> One file — one responsibility; a module offers actions, not its mechanics; the same thing
> done in three places is one pattern; a wrapper whose reason is gone is removed. The cut
> follows the subject (DDD), and responsibility goes where the data for it already lie
> (GRASP).

Search: split a file by responsibility, when to split a module, rule of three duplicate, overengineering wrapper, where to place a new module

## 1. One responsibility: split files, do not smear knowledge

One file — one responsibility. Instead of a fat module — a namespace directory with several small files.

The guideline — **up to ~150–200 lines**. Exceeding it is not a crime in itself, but it is a signal to check whether the file combines several responsibilities.

### 1.1 The feature that it is time to split

The file does several different things. A typical breakdown of one module of ~370 lines:

| File | Responsibility |
|------|-----------------|
| `<domain>_pipeline.py` | the state machine |
| `<domain>_claim.py` | work capture, lock reclaiming |
| `<domain>_state.py` | writing states and history to the DB |
| `<domain>_plan.py` | data format (serialization) |
| `<domain>_agent.py` | executor roles |

Each file after the split gets **its own function prefix** per [code](code.md) §2.2. The same goes for HTTP routers: an entity's CRUD in one file, the pipeline/operations in a separate one.

The same cut for a set of independent checks is `src/clacoto/precheck_/`: one check
in a file of its own (`precheck_rule_<name>.py`), the shared ground in
`precheck_base.py`, and the ordered list the runner walks in `precheck_rules.py`.
The runner (`deploy_.deploy_precheck`) names no check itself — a new check is a new
file and one line in the list (`tool/deploy_precheck.md` § 1).

## 2. The approach — DDD, SOLID and GRASP

Splitting is not the goal in itself, otherwise instead of one fat file you get five thin ones with the same confused knowledge. **The cut follows the subject (DDD), and responsibility goes where the data for it already lie (GRASP).** SOLID names the same discipline for a class or module: one reason to change, extension without modifying the closed part, substitutable subtypes, small interfaces and dependencies on abstractions. What this means in edits here:

| Principle | How it looks in this code |
|---------|--------------------------|
| DDD: a module is named by its subject | the folder is named by what it is about, not by who calls it ([code](code.md) §1.1) |
| DDD: one language | a word in a function's name — the same one by which the subject is named in the docstring and in conversation |
| DDD: a context boundary | project knowledge (tables, roles, states) does not move into the common layer — [tool rules](llm_tool.md) §1 |
| GRASP: Information Expert | the one who has the data decides; dragging in others' innards to decide is the feature that responsibility lies in the wrong place |
| GRASP: High Cohesion | the file does one thing — §1 above |
| GRASP: Low Coupling | outward sticks the action, not the device — §4 |
| GRASP: Polymorphism / Indirection | a family of cases — a "name → class" registry, not an `if` branch ([llm](llm.md) §1) |
| GRASP: Protected Variations | someone else's format, protocol, driver is closed by its own function: when they change — one place is edited |

The principle names are needed not for beauty but as a shared vocabulary in an argument
about an edit: "Information Expert is violated here" is shorter than "the function visits
three other modules to compute what one of them knows in full".

## 3. The same thing is done once

**Three places doing the same thing is not three functions, but one pattern with a point of difference.** Code smeared over copies is not "slightly duplicated": an edit goes into one copy of three, and from then on that is three different behaviors under one meaning. Copies drift silently — that is what makes them dangerous.

```python
# ❌ — three almost identical functions, differing in one line
async def report_daily_send(chat_id: int) -> dict: ...     # collect → render → send
async def report_weekly_send(chat_id: int) -> dict: ...    # the same
async def report_monthly_send(chat_id: int) -> dict: ...   # the same

# ✅ — one skeleton, the difference as a parameter
async def report_send(chat_id: int, period: str = "daily") -> dict: ...
```

The threshold is the **rule of three**: two similar places are still a coincidence, the third — already a pattern. The number is named for the same reason as "more than two" in [code folders](code_folders.md) §1.1: "when it looks similar" is not a feature — to the author it looks similar at the fifth copy, to the reader at the second, and in an edit discussion — to nobody.

A shared function with an `if` on a service name knows two services of three; models behind OpenRouter never get the setting. The cure is not a fourth branch but a "prefix → class" registry, where a new service = a file + a registry line ([llm](llm.md) §1).

⚠ **Similar in shape is not always one in meaning.** The feature of a false merge: inside a
common function an `if mode == ...` appears, and the branches share not a single line. That
means two different responsibilities were glued, and now every edit to one touches the
other. A false generalization is worse than a duplicate: a duplicate is visible to the eye,
while a glue pretends to be a pattern.

⚠ **A deliberate duplicate is explained right in the docstring** — otherwise the next reader will "tidy it up" and get coupling where there was none. The reason is recorded next to the code so the copy stays a decision.

⚠ The cost of merging **here** — an edit to all projects at once: deleting one of three public functions means breaking whoever called exactly that one. The order is the same as in [code folders](code_folders.md) §1.2 — new code is written as a pattern right away, existing code is merged when it is being edited anyway; extending by a defaulted parameter is safe, removing a public name — is not.

## 4. The cell hides its mechanics

A module offers **actions** outward, not its device. Everything else is private at the end of the file ([code layout](code_layout.md) §1), and this is not a matter of line order: every name sticking out someone will import, and it stops being a detail that can be changed.

| What is not handed outward | Why |
|------------------|--------|
| a connection, a cursor, a session, a raw driver response | the caller starts closing, reopening and fixing them — the mechanics spread across the code |
| the order of steps ("first X, then Y") | the order is the module's knowledge; handed outward, it will be repeated by every caller in its own way |
| the format of someone else's API or file | it changes — N places get edited instead of one |
| a dictionary of internal state | editing a field breaks readers the module does not know about |

```python
# ❌ — the sequence is known by every caller, each in its own way
conn = <domain>_connect(); <domain>_auth(conn)
rows = <domain>_fetch(conn, query); <domain>_close(conn)

# ✅ — the sequence inside, outward — an action
rows = <domain>_fetch(query)
```

A check in one phrase: **the caller must be enough with the docstring's first line** ([code
docstring](code_docstring.md) §1.1). If reading the body was needed — mechanics stick out,
not an action.

## 5. Features of smeared knowledge

| Symptom | What it means |
|---------|-----------------|
| one change requires edits in three files | the knowledge has no owner, it is smeared |
| a function pulls data from three other modules to decide | responsibility does not lie where the data are (Information Expert) |
| an `if` on a service name, type or mode in a shared function | instead of a branch — a registry or a strategy (§3) |
| copypaste with two words replaced | a missed parameter |
| callers repeat the same call chain | the order should live inside (§4) |
| the module has a dozen public names, and three actions | details were exposed outward |

The mechanical part of this is caught by the "functions with matching bodies" check in
[code checks](code_checks.md).

## 6. Wrapping that outlived its reason (overengineering)

New code is rarely written "for growth" — its **edits** make it overcomplicated. Three implementations, two were removed — the abstraction stayed over one. Two modes, nobody turns the second one on anymore — the parameter and the branch under it live. A function carries a second name as a wrapper "just in case". Separately each trace is harmless and looks like part of the design: the reader builds a reasoning on it ("there are apparently several implementations here") and spends time on mechanics that are long gone.

That is why they look at **the file, not the diff**: you came into an old file for one line —
look around, whether wrapping from past edits stayed nearby.

| Symptom | What to do |
|---------|-------------|
| an abstraction (ABC, interface, factory, registry) with one implementation | remove the layer, call the implementation directly; when the second case comes — the abstraction will appear by the rule of three (§3) |
| a parameter with a default no call ever changes | an option without a user — remove the parameter and the branch under it |
| a parameter every call passes the same value to | it distinguishes nothing — make the value part of the function |
| a function that only passes its parameters to another | the second name of one action — leave one |
| a class of `__init__` and one method | state for a single call — a function |
| a `try`/fallback/check for a case that does not happen | protection against a removed mode — remove it together with the mode |
| a setting, flag or config key that never changes anywhere | a constant disguised as a choice |

⚠ **An abstraction stays when it closes something foreign** — an API format, a driver, a
protocol (Protected Variations, §2), or when the second case is already known from the task.
Then the reason goes into the docstring: otherwise the next revisor will take it down.

⚠ **A public name in the common layer is removed carefully**: "nobody passes it here" does
not mean "nowhere" — projects call it. The order is the same as in §3: it goes when the code
is being edited anyway.

⚠ Symmetry with §3: there the rule of three forbids **not** generalizing the third copy,
here it forbids generalizing the **first**. An abstraction over one case is not foresight
but a guess about the future that someone then has to maintain.

The mechanical part (wrappers, dead options of private functions, abstractions with one
heir, class-as-function) — `python3 -m clacoto.code_.code_overengineering <files|directory>`
([code overengineering](../tool/code_overengineering.md)); the revision check calls it over
the batch's files itself.

## 7. Three branches of code placement

Putting a file in the wrong branch is not a stylistic slip but a **functional error**: the
tools branch and the scheduler branch have special behavior.

| Branch | Purpose | Special behavior |
|-------|-----------|------------------|
| `<root>/**` | business logic by namespace | none |
| `<root>/tool/**` | tools of the workflow engine | auto-discovered, land in the DB and are offered to the LLM |
| `<root>/cronjob/**` | scheduler entry points | run as a process, need `__main__` |

- **Do not put ordinary business logic into the tools branch** — it will automatically
  become a tool. Details — [tool rules](llm_tool.md).
- **A file in the scheduler branch is thin:** argument parsing, a call to a domain function,
  printing the result, closing the pool in `finally`. The feature of a violation — a file
  without `__main__`.
- **Asyncio runners living in the application process** (launched from lifespan) are not
  cronjobs. Their place is in the domain folder.

## 8. Bringing existing code up to standard

You are editing a file whose names do not match its namespace — bring them to the rule in
passing. This is an expected part of the work, not a scope violation.

When renaming, check that the name is not used as a string anywhere:

```bash
grep -rn "old_name" <code_dirs> <template_dirs> tests/
```

If what got renamed/moved is a tool, the tools registry must be re-synchronized after the
edit: the paths live in the DB.

## 9. Example

❌ Three files each with a near-identical `_format_*` helper.
✅ One `format_value()` function with a point of difference for each caller.
