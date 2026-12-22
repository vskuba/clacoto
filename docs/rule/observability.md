# Observability — the execution trace

> The execution log must answer the question "what exactly happened in this run" a week
> after the run. And it must **never bring down the thing it logs**.

Search: execution trace of a run, trace write must not break the run, step snapshot instead of reference, variables initial state and diffs, close running runs at start

No secrets in the log — [observability secrets](observability_secrets.md); "where the
database time goes" — [observability watch](observability_watch.md).

## 1. The main rule

> ⚠️ **A logging failure does not interrupt the process.** Every public trace-write function
> is wrapped in `try/except`. Observation is not business logic; a failed `INSERT` into the
> trace has no right to bring down the run.

```python
async def trace_step_start(...):
    try:
        ...
    except Exception as e:
        log.warning(f"trace_step_start failed: {e}")
```

The flip side: a silently vanished trace. So in `except` — a warning to the log, not
`pass`.

## 2. Structure: the run and the steps

Two tables: **the run** (what was launched, how it ended) and **the steps** (what was done
inside).

Nesting (a scenario called a sub-scenario) — a self-reference `parent_id` plus a depth
field. The depth is redundant, but without it the tree is not built in one query.

The tree is assembled by a walk from the root; the build needs **cycle protection** —
broken data must not hang the page.

## 3. A snapshot instead of a reference

Definitions change: a step is renamed, deleted, its type changed. If the trace references
only the definition `id`, old runs become unreadable.

So a step record stores a **snapshot** at the moment of execution: the name, type, key
parameters — plus the definition `id` as a **nullable** reference. The definition is
deleted → the trace still reads.

## 4. Execution order ≠ definition order

Two different fields, and confusing them is expensive:

| Field | Meaning |
|------|-------|
| position in the definition | where the step stands in the scenario |
| execution index | which one in a row it was executed in this run |

Loops and jumps mean one definition step gives several execution records. Sorting the step
list — **by execution index**, otherwise a run with a loop looks like nonsense.

## 5. Variables: the initial state and the diffs

Storing the full variable snapshot at every step is expensive and unreadable. What is
stored:

- **the initial state** — on the run
- **the diff** — at every step: what appeared, what changed

Restoring the state at step N = the initial + applying the diffs by execution index.

### 5.1 Trimming the values

Values are trimmed by a constant limit (tens of thousands of characters) with an explicit
trim marker. The reason — one step returning a giant response must not bloat the database
and hang the viewing page. The marker is mandatory: otherwise trimmed data reads as real.

## 6. Unfinished runs

The process is killed/restarted — the runs stay in "running" status forever.

The solution: **at application start, close all "running" runs** with a mark of emergency
termination. It is a cheap operation at start and the only way to tell "running now" from
"was going when everything fell over".

## 7. Stopping on the fly

To stop an active run you need a registry of active tasks in the process memory:
`{run id → task}`. Stopping — cancelling the task, and the cancel handler moves the run to
"stopped" status, not "error".

The limitation you must know and document: the registry is **in the memory of one
process**. With several workers only the process's own run can be stopped.

## 8. Rerunning

A useful feature — relaunch a run with the same input data. Three mandatory properties:

1. It runs **against the current definition** of the scenario, not the archived one — it
   is a debugging tool "does it work now?", not a time machine.
2. It goes in a **separate/isolated session**, so as not to spoil the data of the original.
3. It creates a **new run**, not appending to the old one.

## 9. Access

Rights are separate per action, not in one piece (see [auth](auth.md)): viewing the list,
viewing details, stopping, rerunning. Viewing details is already a sensitive operation:
**real user data lies in the trace**, including the contents of requests to external
services.

## 10. The switch and the cleanup

- **A logging enable flag** in the environment: on a loaded installation or when debugging
  the log itself, it must be possible to turn it off without editing code.
- **TTX/TTL cleanup is mandatory.** The trace is the fastest-growing table after the query
  log.
- If the cleanup is not implemented yet — **this is written honestly into the documentation,
  as a known gap**, not hushed up. An unwritten gap is found by a full disk.

## 11. Pitfalls

1. **A trace write without `try/except`** — an observation failure brings down the business
   process
2. **`except: pass`** — the trace silently vanishes, nobody knows
3. **A reference to the definition without a snapshot** — old runs unreadable after editing
   the scenario
4. **Sorting by definition position** — a run with a loop looks mixed up
5. **No value trimming** — one step bloats the database and hangs the page
6. **No closing of "running" at start** — forever hanging runs
7. **No cleanup** — the trace table is bigger than the rest of the database
8. **A secret in the query log** — a password, cookie or key printed together with the
   arguments; the log lives for months and spreads through correspondence
   ([observability secrets](observability_secrets.md) §1)
9. **A row per query run instead of a row per its kind** — the load counter itself becomes
   a load: at six thousand requests a minute that is ten million rows a day in the very
   database they were going to fix ([observability watch](observability_watch.md) §1)
10. **The reset counter counts itself** — it goes to the database with ordinary queries, and
    without `mysql_watch_hold()` it registers its own work anew at every reset
    ([observability watch](observability_watch.md) §1)
11. **Parsing the value whole for two thousand characters** — the price is proportional to
    the length, and paid synchronously in the event loop: 500 KB = 65 ms, when the
    application answers no one. Cut before parsing, not after
    ([observability watch](observability_watch.md) §1)
12. **A measurement with the counter off** — gives an honest zero and the false conclusion
    "no overhead expenses". The observation price is only checked with the observation on.

## 12. Why

A trace that fails must not fail the run, and a snapshot must not change after the fact; the journal is read a week later.

## 13. Example

❌ Storing a live object reference in the trace and letting a logging error raise.
✅ Store a snapshot, catch logging errors, and close unfinished runs.
