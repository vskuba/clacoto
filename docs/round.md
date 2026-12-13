# Rounds and visits — `tools/system/round_/`: do once in N seconds while the shift runs

> A round — "wake up every N seconds and work until the shift ends";
> a visit — one of its firings. The layer gives the skeleton (`round_loop`), three different
> ways to hold back a visit (a slot, a pace, a daily quota) and a walk over units with one
> body (`round_pass_run`). What the layer does not have — the shift itself and the knowledge about the subject:
> "what is a walk unit" and "what counts as the outcome" stays with the project.

## 1. Why the layer: four lines that diverge silently

A round written by hand is always the same one:

```python
while time.monotonic() < deadline:
    await asyncio.sleep(tick)
    try:
        await work()
    except Exception as e:
        logger_exception(f'[project] round {name}: {e}', exc=e)
```

Four lines, and you can get them wrong five ways: take calendar hours
instead of monotonic ones, not trim the sleep by the remainder until the deadline, not set the lower
sleep bound, catch `except Exception` together with `CancelledError` (the worker
will stop switching off) or, on the contrary — catch nothing, and one failure will drop
the whole shift.

The price was measured, not assumed. In `DatingAi` twenty
rounds of one shift go through this skeleton; in `PersonaAI` its **verbatim
duplicate** lay next, 65 lines long — the same `min/max`, the same catch-all, the same rereading of the belt, only
the log prefix different. The second variant was not written out of laziness: they did not find the first one.

## 2. Three words: the shift, the round, the visit

| Word | What it is | Who answers for it |
|-------|---------|----------------------|
| **shift** | "who spins and how long": the set of the process's rounds and its deadline | the project |
| **round** | "do once in N seconds while the shift runs" | `round_loop` |
| **visit** | one firing of a round: walk the units, do the deed | `round_pass_run` |

**The shift is absent from the layer deliberately.** In one project it is three rounds and
an `asyncio.gather`, in another twenty-one plus a socket holder and waiting for
utility tasks. They have exactly one call in common — `round_deadline(hold_sec)`.
Extracting the shift would mean extracting the project's list of occupations into the common layer.

Why the shift is finite at all, if the work is infinite: a restart once in a few
hours — a code update without a manual restart, a reset of accumulated connections and
the natural point where a dead worker is replaced with a live one. An infinite process gives
none of the three.

## 3. Composition

| File | About what | When needed |
|------|-------|-------------|
| `round_.py` | the round's skeleton, the deadline, the log word | always |
| `round_slot.py` | the visit's mark in Redis: survives a restart | a visit costs dearly |
| `round_mem.py` | the pace in the process's dictionary: does not survive | a visit costs cheaply |
| `round_pass.py` | walking units: gate → mark → deed | there is more than one unit |
| `round_day.py` | the daily quota: "no more than N pieces" | the quota is given by count |

The call contracts — in the docstrings, they are edited together with the code. Here — the order
of work and what people already stumbled on.

## 4. Attaching to a new project

### 4.1 Name the installation in the log — once

```python
from round_.round_ import round_prefix_set

round_prefix_set('dating')          # the log lines become `[dating] round …`
```

⚠ **The call is placed at the level of the module that imports all the project's rounds
anyway** — in a project that is its own adapter over the layer
(`src/<domain>/round.py`). Attach it to an entry point — you will have to repeat it in each:
the worker has its own, the web application its own, a one-off script a third. A forgotten one will give in the
log an anonymous `[round]` exactly where people will be looking for the line.

### 4.2 Set up a shift

```python
from round_.round_ import round_deadline, round_loop, round_offset_loop

async def shift_run(hold_sec: int) -> dict:
    deadline = round_deadline(hold_sec)

    await asyncio.gather(
        round_loop(deadline, 60, 'sweep', sweep_round_run),
        round_offset_loop(deadline, 60, 'mailing', mailing_round_run),
    )
```

`round_loop` calls the body with no arguments; `round_offset_loop` passes into it the hourly
offset, reread by **every** round. The choice between them is one question:
does the round look at the wall clock. A shift schedule, calendar days, "do not send at
night" — yes, it looks, then `round_offset_loop`.

⚠ The rounds launch together, not in turn: a queue would mean a slow
round delaying a fast one, and the second's tick would stop being a tick.

### 4.3 Choose what to hold a visit back with

Three ways answer **different** questions, and substituting one with another is
impossible: a minute pause does not stop a thousand letters from leaving, and a hundred-piece quota does not stop them
from leaving in one minute.

| Question | With what | Survives a restart |
|--------|-----|-----------------------|
| "no oftener than once in N seconds, and this is expensive" | `round_slot_*` | yes |
| "no oftener than once in N seconds, and this is cheap" | `round_mem_*` | no |
| "no more than N pieces per local day" | `round_day_count` | yes (counts by the database) |

The choice criterion between the first two — the price of an extra visit. A browser tab,
a model call, a letter to a live person — a slot. An extra log line, an extra
query to your own database — the process memory: a shift restart costs one extra
visit, and erring that way is safe.

### 4.4 Describe a visit

```python
async def mailing_round_run(offset_hours: int = 0) -> dict:
    made = 0

    for _, result in await round_pass_run(
            await _sites(), offset_hours=offset_hours,
            gate=_gate, every=_every, work=_work,
            key='dating:mailing:round:{id}', what='mailing',
            unit_of=lambda row: int(row['site_id'])):
        made += int((result or {}).get('made') or 0)

    return {'made': made}
```

- `gate(row, minutes)` — the gate **in full**: the occupation's switch, the shift hours, the round's
  due date, and where it happens — an alarm telling to visit early;
- `every(unit)` — this unit's due date in seconds; it is also the mark's retention, and
  with the same number the mark is written (the key's **value**), so that the gate and
  the page passing `every=` into `round_slot_due` / `round_slot_left`
  see the setting's edit on the same tick (§ "The mark's due date outward");
- `work(row, minutes)` — the deed; returns anything;
- `unit_of` — how to take the unit out of a row; by default a dict's `row['id']`
  and the row itself for everything else.

The answer — a list of `(row, outcome)` pairs only for those that passed the gate. Summing outcomes
the layer deliberately cannot do: one round's outcome is "how many composed", another's
"is how many checked and how many of them online", a third's is a dictionary with four
counters.

## 5. The order inside a visit, and why it is such

```text
gate → the mark by the due date → the deed
```

⚠⚠ **The mark is set before the deed, not after.** The deed goes on for minutes: model calls,
a browser tab, a page walk. Mark after — a neighboring tick will manage to start
a second same one over the first. The price of an error in this direction — a missed visit; in the
reverse — double work, and for occupations that go outward, also suspicion
from a foreign service.

The reverse side: a visit that did not happen in vain must not hold the slot — for
this there is `round_slot_release`. But what counts as "in vain", the round knows, not the
layer: next to it lie both the reasons and the words for the log.

### The mark's due date outward: `round_slot_left`

The panel asks the round "when will you be back" — and the answer to this is **not your own
arithmetic over time**: the source is the mark's own `TTL`, and starting a second
count ("the last visit plus the term") is nowhere and no need. But `due` and `left` have
an `every` argument — the round's **current** term: the mark stores its retention as the value,
and with this argument the term is measured **from the visit**, not from the key expiring. Therefore
a setting's edit on the fly is seen by the nearest tick, not when the old
mark finishes enduring; without the argument both answer with the pure `TTL` — the former behavior of rounds
that keep the setting to themselves.

⚠⚠ **The function was set up because it was written in copies, and the copies broke
identically.** Two rounds of a neighboring project kept it verbatim, and each
substituted the unit into the key **itself** — `KEY.format(site_id=…)` over a template with
the `{id}` mark. `.format` threw a `KeyError`, an `except` swallowed it, and the counter
silently answered "could not ask" over a live mark with a 1767-second term.
The page did not show the term for months, and it looked like "there is no data", not
like a breakage.

The cure is not in fixing both, but in there being **nowhere** to substitute the key by hand:
here `round_slot_key` does it, and the mark is one across the whole layer
(`ROUND_SLOT_MARK`).

## 6. Which way a doubt resolves on a failure

The layer resolves a doubt in **three different directions**, and each was chosen by the price of an error:

| What failed | The decision | Why |
|----------------|---------|--------|
| read the slot's mark | `unknown`, by default "not time yet" | **the round decides**, see below |
| set the mark | we go anyway | the visit matters more than the mark |
| remove the mark | we keep silent altogether | it will expire by the term itself |
| **ask the mark's term** (`round_slot_left`) | `-1`, "I do not know" | it is shown to a **human**, see below |
| ask the daily count | `unknown` | **the round decides**, see below |

⚠⚠ **The term has its own error side, and it is not like `round_slot_due`'s.** That one
answers "yes or no" and on a failure is silent toward "not time yet": an extra visit
pays with model calls. `round_slot_left` answers with a **number of seconds**, and that number
goes to a screen for a human — "the next visit in N". An invented term there
is worse than honest silence: by it they wait, and then look for a breakage. Hence `-1`, and
the page is obliged to tell it apart from zero.

⚠ **Its zero means "there is no mark — time yet", not "zero seconds".** Redis answers
an absent key with `-2`; were we to give it out as is, the show would write
"could not" where the round will set to work on the nearest tick.

⚠⚠ **`unknown` is the caller's argument in both cases, and the layer does not guess it.**
The slot's default stands on "not time yet", because most are like that: an extra
visit pays with model calls and a browser tab. But it happens the other way — taking
someone else's correspondence picks up a live person's reply late by a missed visit ("she does not
reply"), and pays for an extra one with forty seconds nobody notices. There
`unknown=True`.

For the daily quota the zero is set where it is better to go; the ceiling (`10 ** 6`) — where
it is better to hold back: the database did not answer, so there is no count, and sending live people
"as many as it takes" is not allowed.

⚠ The sign by which this is recognized in someone else's code: next to the layer lies its own
copy of its function with an inverted `return`. It means someone lacked an argument —
and the argument must be added into the layer, not a copy next to it.

## 7. Checking

The common layer has no suite of its own — the edits are checked by the consumer projects
(`CLAUDE.md`, §"Checking"). What to check after a `round_` edit:

```bash
# at the consumer: the rounds in full
cd <project> && .venv/bin/pytest -m core -q

# the layer's smoke without a project: the import and the pure functions
cd .clacoto/core && PYTHONPATH=. python -c "
from round_.round_slot import round_slot_key
from round_.round_mem import round_mem_due, round_mem_mark
mem = {}
assert round_slot_key('x:{id}', 7) == 'x:7'
assert round_mem_due(mem, 'a', 60) and (round_mem_mark(mem, 'a') or True)
assert not round_mem_due(mem, 'a', 60)
print('ok')"
```

⚠ A round's tests **do not wait by seconds**. `asyncio.sleep` is substituted (it accumulates how much
sleep was asked and returns control right away) and `time.monotonic` — together they give
a controllable course of time. Without substitution a `while` loop either ends at once, or
never ends, and one round's run per tick takes minutes.

## Pitfalls

1. **`time.time()` instead of `round_deadline`** — looks the same and works the
   same until the first clock correction; then the shift ends instantly or never
   ends. Comparing monotonic with calendar is impossible, and by eye there is
   no difference: both `float`, both "seconds".
2. **`except Exception` would catch `CancelledError` too** — it is a descendant of
   `BaseException`, and this is not an accident: the shift's stop comes exactly
   from the task's cancellation. Swallow it — the process will not finish at all.
3. **The mark after the deed** — a neighboring tick starts a second over the first. The most
   expensive of the local misses: for occupations going outward it costs not work, but
   a foreign service's trust.
4. **A belt read once for the shift** — the setting is edited on the fly, and the
   remembered value holds the old schedule until the shift's end, that is, hours.
   That is why `round_offset_loop` asks the setting with every round.
5. **The mark's zero retention** — Redis does not accept it, the mark is not set
   at all, and the "zero" setting means exactly the opposite of what was intended: the round goes
   on every tick. Raised to a second (`ROUND_SLOT_EVERY_MIN`).
6. **One pace key for two occupations** — the fast one eats the slow one's term, and
   "why the letter went out twenty minutes later" is explained by nothing. The key is composite:
   `(unit, occupation)`.
7. **A quota by server days** — the database lives by UTC, and a human looks at the wall
   clock: with a three-hour offset the promised "a hundred a day" resets at three
   in the morning.
8. **A gate split into two arguments** — the halves differ between rounds (for one a cleanup is
   mandatory even with a silent set, for another the feed wakes the visit early), and
   neither of the two arguments answers for both. `gate` answers in full.
9. **`keep_going=True` by default** — would hide the failures that are visible
   now. The default stands on "a failure drops the walk" because that is the behavior of the
   handwritten visits the layer was assembled from; moving to "keeps going" is
   the round's deliberate decision, not a side effect of moving onto the layer.
