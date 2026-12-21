# Observability Rules — the execution trace

> The execution log must answer the question "what exactly happened in this run" a
> week after the run. And it must **never bring down the thing it logs**.

## 1. The main rule

> ⚠️ **A logging failure does not interrupt the process.** Every public trace-write
> function is wrapped in `try/except`. Observation is not business logic; a failed
> `INSERT` into the trace has no right to bring down the run.

```python
async def trace_step_start(...):
    try:
        ...
    except Exception as e:
        log.warning(f"trace_step_start failed: {e}")
```

The flip side: a silently vanished trace. So in `except` — a warning to the log,
not `pass`.

## 2. Structure: the run and the steps

Two tables: **the run** (what was launched, how it ended) and **the steps** (what
was done inside).

Nesting (a scenario called a sub-scenario) — a self-reference `parent_id` plus a
depth field. The depth is redundant, but without it the tree is not built in one
query.

The tree is assembled by a walk from the root; the build needs **cycle protection**
— broken data must not hang the page.

## 3. A snapshot instead of a reference

Definitions change: a step is renamed, deleted, its type changed. If the trace
references only the definition `id`, old runs become unreadable.

So a step record stores a **snapshot** at the moment of execution: the name, type,
key parameters — plus the definition `id` as a **nullable** reference. The
definition is deleted → the trace still reads.

## 4. Execution order ≠ definition order

Two different fields, and confusing them is expensive:

| Field | Meaning |
|------|-------|
| position in the definition | where the step stands in the scenario |
| execution index | which one in a row it was executed in this run |

Loops and jumps mean one definition step gives several execution records. Sorting
the step list — **by execution index**, otherwise a run with a loop looks like
nonsense.

## 5. Variables: the initial state and the diffs

Storing the full variable snapshot at every step is expensive and unreadable. What
is stored:

- **the initial state** — on the run
- **the diff** — at every step: what appeared, what changed

Restoring the state at step N = the initial + applying the diffs by execution index.

### Trimming the values

Values are trimmed by a constant limit (tens of thousands of characters) with an
explicit trim marker. The reason — one step returning a giant response must not
bloat the database and hang the viewing page. The marker is mandatory: otherwise
trimmed data reads as real.

## 6. Unfinished runs

The process is killed/restarted — the runs stay in "running" status forever.

The solution: **at application start, close all "running" runs** with a mark of
emergency termination. It is a cheap operation at start and the only way to tell
"running now" from "was going when everything fell over".

## 7. Stopping on the fly

To stop an active run you need a registry of active tasks in the process memory:
`{run id → task}`. Stopping — cancelling the task, and the cancel handler moves the
run to "stopped" status, not "error".

The limitation you must know and document: the registry is **in the memory of one
process**. With several workers only the process's own run can be stopped.

## 8. Rerunning

A useful feature — relaunch a run with the same input data. Three mandatory
properties:

1. It runs **against the current definition** of the scenario, not the archived one
   — it is a debugging tool "does it work now?", not a time machine.
2. It goes in a **separate/isolated session**, so as not to spoil the data of the
   original.
3. It creates a **new run**, not appending to the old one.

## 9. Access

Rights are separate per action, not in one piece (see `auth_rules.md`): viewing the
list, viewing details, stopping, rerunning. Viewing details is already a sensitive
operation: **real user data lies in the trace**, including the contents of requests
to external services.

## 10. ⚠⚠ No secrets in the log — neither in the trace nor in the query log

> The log travels beyond the machine: it is read in the console, copied into
> correspondence, handed to support and stored for months. **A secret that got into
> the log is considered revealed** — rotating it is cheaper than proving the
> opposite.

The most dangerous is not the trace but the **SQL query log**: it prints every query
with its values (`| Args: (...)`), and through them leaves everything the machine
authorizes with — an account password on a foreign site, a set of cookies after
sign-in, a password inside JSON settings, a connection string to a proxy.

`clacoto_tools/mysql_/mysql_log.py` takes care of this, and it is enabled in both
cursors of `mysql_.py` — calling it separately is not needed. The secret is
recognized two ways at once:

| Way | What it catches | Example |
|--------|-----------|--------|
| by column name | the value entirely | `SET password = %s`, `storage_state`, `proxy_url`, `token` |
| by content | a secret inside a non-secret | `"api_password": "…"` in JSON settings, a password in `scheme://user:pass@host` |

⚠ **The values stay.** Replacing the whole argument string with a label would make
the log useless: "UPDATE … WHERE id = %s" without values answers none of the
debugging questions. Only what is recognized as a secret is hidden.

⚠ **An empty value stays empty, it does not turn into a label.** "The password did
not arrive" — the most common trouble in these places, and it must be told apart at
one glance. The length is not shown: it is itself a hint to the one guessing.

⚠ **The query parsing is not complete, and that is deliberate.** An unfamiliar form
— the value is printed as is: the log must not go silent where the parsing tripped.
This does not weaken the protection, content secrets are caught anyway.

⚠ **The trimming rules live apart from the database log** — in
`clacoto_tools/logging_/logging_secret.py`, and they can be called from anywhere. It
is done this way because text goes outward not only from it: the body of a foreign
site's refusal also goes into the log and can also carry a password (`ExampleAi`, the
"Requests" tab). A second copy of these regular expressions would diverge from the
first on the very first day the key list is extended — and would diverge **silently**:
the log would look cleaned.

For your own log — one line:

```python
from logging_.logging_secret import logging_secret_clean

logger_info(f'site response: {logging_secret_clean(body)}')
```

⚠ **Guessing "looks like a token" is deliberately absent.** A forty-character string
can be both a key and a message identifier; cutting it out, we would lose exactly
what the log is read for. A secret is recognized **by the name next to it**.

What to do with a new secret column: add the name to `MYSQL_LOG_SECRET_COLUMNS` (or
the key to `MYSQL_LOG_SECRET_KEYS`). The comparison goes **by containment**, so
`api_password`, `password_hash`, and `user_token` fit under the already listed ones.

The same rule for the trace and for any of your `logger_info`: the **name** of the key
and the fact of the access go into the log, not the value. An access to the password
— a separate event ("someone pressed show"), and this is valuable; the password
itself is not needed there.

## 11. ⚠⚠ "Where the database time goes" — by a counter, not by printing every query

Printing the query (`mysql_log_line`) answers the question "what was just asked",
and for debugging this is enough. It answers the question "which query eats the
database" **not at all**: thousands of rows a minute, they are identical, and you
cannot sum them with your eyes. Measured on a live server: a worker wrote 6832 rows
a minute, of them 6809 — this printing.

`clacoto_tools/mysql_/mysql_watch.py` answers it — the same queries, but **summed**:

```python
from mysql_.mysql_watch import mysql_watch_on, mysql_watch_drain

mysql_watch_on('uvicorn')      # enable at the entry point
rows = mysql_watch_drain()     # take a batch: a row per query KIND
```

The measurement sits in both cursors of `mysql_.py` and goes **always**, regardless
of `MYSQL_LOG_QUERIES`: printing and counting are different things and are silenced
apart. Counting is off by default; the project turns it on and decides where the
batch goes.

⚠ **The switch is better kept by the project as a runtime value, not an environment
variable.** Counting is turned on exactly when something lags — that is on a live
installation; a variable requires a config edit with a restart, and on prod also a
deploy override that erases it. A value from the settings table is read at every
reset tick and works without a restart — that is also where the place is for
checking the counter state (`mysql_watch_on` / `mysql_watch_off`). Wrap the trip for
the value itself in `mysql_watch_hold()`: otherwise the counter registers the query
kind it makes itself.

⚠⚠ **One row per query kind, not per its run.** A row per run — that is ten million
rows a day and doubled load on the very database they were going to fix with this
counter. The "kind" is the text with placeholders, collapsed by whitespace and by
the length of `IN (%s, %s, …)` lists: without the last one the same selection would
give a new kind at every list size.

⚠ **Values are kept from the longest run, not the last one.** The question sounds
"why is this query **sometimes** slow", and it is answered by the values of the run
that was in fact slow. The secrets from them are cut by `mysql_log_args` — the same
code that cleans the printing (§10), there must be no second copy of the rules.

⚠ **Database answers are not stored in any form** — only the query, its values, and
the numbers (how many times, how much time total and worst case, how many rows came
back). The counter observes the load, not the data.

⚠⚠ **The counter must be cheaper than what it counts — and on large values too.**
`mysql_watch_note` throws nothing and waits for nothing: a broken counter has no
right to bring down the application's queries. There too is a ceiling on the number
of kinds — the query text can be assembled in place, and with an unlucky build there
will be as many kinds as you like.

The main price, though, is **parsing the values**, and it is cut to the ceiling
BEFORE parsing, not after. Parsing costs time proportional to the length, and values
in this layer run to hundreds of kilobytes (a run's variable snapshot, a rendered
step, a response body). Measured: 3 KB — 2.8 ms, 100 KB — 27 ms, 500 KB — **65 ms**.
Two thousand characters go into the database, meaning the full price was paid for a
discarded tail.

Counting happens **synchronously from the event loop**, and the loop is single-thread:
these 65 ms are the time when the application answers no one. Live (2026-09-29): the
queries stopped keeping up, clients began to abort them, the aborted ones did not
return connections to the pool — and after ten aborts everything that goes to the
database froze. There was not a single error in the logs: an exhausted pool does not
drop the query, it waits.

⚠ The same parsing must not be held under a lock: the lock is thread-based, and
neighboring threads queue up behind what already blocks the loop. Under the lock —
only assignments; the parsing goes before it, and its result is accepted only if no
one else beat the time record during it.

⚠ A trimmed value is marked. A fragment without a mark reads as a whole, and the
trouble is sought in data that was not seen.

⚠ **The one who drains the batch must stay silent about itself** (`mysql_watch_hold()`):
the drain goes to the database with ordinary queries, and without this the counter
would count its own work — registering it anew at every drain, so the batch would
never empty out.

## 12. The switch and the cleanup

- **A logging enable flag** in the environment: on a loaded installation or when
  debugging the log itself, it must be possible to turn it off without editing code.
- **TTX/TTL cleanup is mandatory.** The trace is the fastest-growing table after the
  query log.
- If the cleanup is not implemented yet — **this is written honestly into the
  documentation, as a known gap**, not hushed up. An unwritten gap is found by a
  full disk.

## Pitfalls

1. **A trace write without `try/except`** — an observation failure brings down the
   business process
2. **`except: pass`** — the trace silently vanishes, nobody knows
3. **A reference to the definition without a snapshot** — old runs unreadable after
   editing the scenario
4. **Sorting by definition position** — a run with a loop looks mixed up
5. **No value trimming** — one step bloats the database and hangs the page
6. **No closing of "running" at start** — forever hanging runs
7. **No cleanup** — the trace table is bigger than the rest of the database
8. **A secret in the query log** — a password, cookie or key printed together with
   the arguments; the log lives for months and spreads through correspondence (§10)
9. **A row per query run instead of a row per its kind** — the load counter itself
   becomes a load: at six thousand requests a minute that is ten million rows a day
   in the very database they were going to fix (§11)
10. **The reset counter counts itself** — it goes to the database with ordinary
    queries, and without `mysql_watch_hold()` it registers its own work anew at every
    reset (§11)
11. **Parsing the value whole for two thousand characters** — the price is
    proportional to the length, and paid synchronously in the event loop: 500 KB = 65
    ms, when the application answers no one. Cut before parsing, not after (§11)
12. **A measurement with the counter off** — gives an honest zero and the false
    conclusion "no overhead expenses". The observation price is only checked with the
    observation on; it was exactly this mistake that the 2026-09-29 trouble slipped past
