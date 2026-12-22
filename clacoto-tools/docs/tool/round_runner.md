# Rounds and visits — do once in N seconds while the shift runs

> A round — "wake up every N seconds and work until the shift ends"; a visit — one of its
> firings. The layer gives the skeleton (`round_loop`), three different ways to hold back a
> visit (a slot, a pace, a daily quota) and a walk over units with one body (`round_pass_run`).
> The shift itself and the knowledge about the subject stay with the project.

Search: run work every n seconds, round loop until shift ends, daily quota for a round, pace visits in memory, pass over units once

## 1. Purpose

Run the same work every N seconds for the duration of a shift, hold visits back without
duplicating them, and walk a list of units with one body. The page covers the order of calls and
the failure directions.

## 2. Commands

```python
from round_.round_ import (round_deadline, round_loop, round_offset_loop,
                          round_prefix_set)
```

## 3. How it works

### 3.1 Why the layer: four lines that diverge silently

A round written by hand is always the same one:

```python
while time.monotonic() < deadline:
    await asyncio.sleep(tick)
    try:
        await work()
    except Exception as e:
        logger_exception(f'[project] round {name}: {e}', exc=e)
```

Four lines, and you can get them wrong five ways: take calendar hours instead of monotonic ones,
not trim the sleep by the remainder until the deadline, not set the lower sleep bound, catch
`except Exception` together with `CancelledError` (the worker will stop switching off) or catch
nothing (one failure drops the whole shift). The price was measured: one project had the
verbatim duplicate of this skeleton next to it, 65 lines long, only the log prefix different.

### 3.2 Three words: the shift, the round, the visit

| Word | What it is | Who answers for it |
|-------|---------|----------------------|
| **shift** | "who spins and how long": the set of the process's rounds and its deadline | the project |
| **round** | "do once in N seconds while the shift runs" | `round_loop` |
| **visit** | one firing of a round: walk the units, do the deed | `round_pass_run` |

**The shift is absent from the layer deliberately.** In one project it is three rounds and an
`asyncio.gather`, in another twenty-one plus a socket holder and waiting for utility tasks. They
have exactly one call in common — `round_deadline(hold_sec)`.
### 3.3 Composition

| File | About what | When needed |
|------|-------|-------------|
| `round_.py` | the round's skeleton, the deadline, the log word | always |
| `round_slot.py` | the visit's mark in Redis: survives a restart | a visit costs dearly |
| `round_mem.py` | the pace in the process's dictionary: does not survive | a visit costs cheaply |
| `round_pass.py` | walking units: gate → mark → deed | there is more than one unit |
| `round_day.py` | the daily quota: "no more than N pieces" | the quota is given by count |

### 3.4 Attaching to a new project

Name the installation in the log once:

```python
from round_.round_ import round_prefix_set

round_prefix_set('app')          # the log lines become `[app] round …`
```

Place it at the level of the module that imports all the project's rounds anyway
(`src/<domain>/round.py`). Attach it to an entry point and you repeat it in each: the worker, the
web application, a one-off script. A forgotten one gives an anonymous `[round]` in the log.

Set up a shift:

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
offset, reread by **every** round. The choice is one question: does the round look at the wall
clock? A shift schedule, calendar days, "do not send at night" — then `round_offset_loop`. The
rounds launch together, not in turn: a queue would mean a slow round delaying a fast one.

Choose what to hold a visit back with:

| Question | With what | Survives a restart |
|--------|-----|-----------------------|
| "no oftener than once in N seconds, and this is expensive" | `round_slot_*` | yes |
| "no oftener than once in N seconds, and this is cheap" | `round_mem_*` | no |
| "no more than N pieces per local day" | `round_day_count` | yes (counts by the database) |

The choice between the first two is the price of an extra visit: a browser tab, a model call, a
letter to a live person — a slot; an extra log line or query — process memory.

Describe a visit:

```python
async def mailing_round_run(offset_hours: int = 0) -> dict:
    made = 0

    for _, result in await round_pass_run(
            await _sites(), offset_hours=offset_hours,
            gate=_gate, every=_every, work=_work,
            key='app:mailing:round:{id}', what='mailing',
            unit_of=lambda row: int(row['site_id'])):
        made += int((result or {}).get('made') or 0)

    return {'made': made}
```

- `gate(row, minutes)` — the gate in full: the occupation's switch, the shift hours, the round's
  due date, and where it happens — an alarm telling to visit early;
- `every(unit)` — this unit's due date in seconds; it is also the mark's retention, and the same
  number is written as the key's value, so the gate and `round_slot_due` / `round_slot_left` see
  a setting edit on the same tick;
- `work(row, minutes)` — the deed; returns anything;
- `unit_of` — how to take the unit out of a row; by default a dict's `row['id']` and the row
  itself for everything else.

The answer is a list of `(row, outcome)` pairs only for those that passed the gate; summing
outcomes is the round's job.

### 3.5 The order inside a visit, and why it is such

```text
gate → the mark by the due date → the deed
```

⚠⚠ **The mark is set before the deed, not after.** The deed goes on for minutes; marking after
lets a neighboring tick start a second same one over the first. The price is double work and, for
outward occupations, suspicion from a foreign service.

A visit that did not happen in vain must not hold the slot — `round_slot_release`; what counts
as "in vain" is the round's knowledge.

**The mark's due date outward: `round_slot_left`.** The panel asks the round "when will you be
back"; the source is the mark's own `TTL`, not a second count ("the last visit plus the term").
`due` and `left` take an `every` argument — the round's current term: the mark stores its
retention as the value, and with this argument the term is measured from the visit, not from the
key expiring. A shortened term is seen by the nearest tick; a longer one cannot extend the live
key, so the mark lives out the old hold and the next mark uses the new term. Without the argument
both answer with the pure `TTL`.

The function exists because copies broke identically: each substituted the unit into the key
itself, `KEY.format(site_id=…)` over a template with `{id}`; `.format` threw `KeyError`, an
`except` swallowed it, and the counter silently answered "could not ask" over a live mark. Here
`round_slot_key` does the substitution and the mark is one across the layer (`ROUND_SLOT_MARK`).

### 3.6 Which way a doubt resolves on a failure

| What failed | The decision | Why |
|----------------|---------|--------|
| read the slot's mark | `unknown`, by default "not time yet" | **the round decides** |
| set the mark | we go anyway | the visit matters more than the mark |
| remove the mark | we keep silent altogether | it will expire by the term itself |
| ask the mark's term (`round_slot_left`) | `-1`, "I do not know" | it is shown to a **human** |
| ask the daily count | `unknown` | **the round decides** |

`round_slot_due` answers "yes or no" and on a failure is silent toward "not time yet": an extra
visit pays with model calls. `round_slot_left` answers with a number of seconds that goes to a
screen for a human — an invented term is worse than honest silence: by it they wait, and then
look for a breakage. Hence `-1`, and the page must tell it apart from zero. Zero means "there is
no mark — time yet", not "zero seconds": Redis answers an absent key with `-2`, and giving it out
as is would write "could not" where the round will set to work on the nearest tick.

`unknown` is the caller's argument in both cases, and the layer does not guess it. The slot's
default stands on "not time yet"; for taking someone else's correspondence there is
`unknown=True`. For the daily quota the zero is set where it is better to go; the ceiling
(`10 ** 6`) — where it is better to hold back. A copy with an inverted `return` means the
argument was missing; add it into the layer, not a copy.

## 4. Known problems

1. **`time.time()` instead of `round_deadline`** — looks the same until the first clock
   correction; then the shift ends instantly or never ends.
2. **A bare `except:` or `except BaseException` catches `CancelledError` too** — it is a
   `BaseException`, and the shift's stop comes exactly from task cancellation. `except Exception`
   does not catch it and is the intended guard; a broader catch would swallow the stop and the
   process would not finish.
3. **The mark after the deed** — a neighboring tick starts a second over the first; for outward
   occupations it costs a foreign service's trust.
4. **A belt read once for the shift** — the setting is edited on the fly, and the remembered
   value holds the old schedule until the shift's end; `round_offset_loop` asks every round.
5. **The mark's zero retention** — Redis does not accept it, the mark is not set, and the round
   goes on every tick. Raised to a second (`ROUND_SLOT_EVERY_MIN`).
6. **One pace key for two occupations** — the fast one eats the slow one's term. The key is
   composite: `(unit, occupation)`.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          13a4e671
round         e82ab5b7
round_day     ce3c27ac
round_mem     44b480f7
round_pass    b8fd9c25
round_slot    f50dce0e
-->
