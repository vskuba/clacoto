# Observability Rules — an execution trace

> The execution journal must answer the question "what exactly happened in this run" a
> week after the run. And it must **never bring down the thing it journals**.

## 1. The main rule

> ⚠️ **A logging failure does not interrupt the process.** Every public trace-writing function
> is wrapped in `try/except`. Observation is not business logic; a fallen `INSERT` into the trace
> has no right to drop the run.

```python
async def trace_step_start(...):
    try:
        ...
    except Exception as e:
        log.warning(f"trace_step_start failed: {e}")
```

The flip side: a trace that vanished silently. Therefore in `except` — a warning into the log, not
a `pass`.

## 2. Structure: a run and steps

Two tables: **a run** (what was launched, how it ended) and **steps** (what was done inside).

Nesting (a scenario called a sub-scenario) — a self-reference `parent_id` plus a depth field.
The depth is redundant, but without it the tree is not built by one query.

The tree is assembled by a walk from the root; when building, **cycle protection** is needed — broken
data must not hang the page.

## 3. A snapshot instead of a reference

Definitions change: a step was renamed, deleted, its type changed. If the trace refers
only to the definition's `id`, old runs become unreadable.

Therefore the step record stores a **snapshot** at the moment of execution: a title, a type, key
parameters — plus the definition's `id` as a **nullable** reference. The definition deleted → the trace
is still readable.

## 4. Execution order ≠ definition order

Two different fields, and confusing them is expensive:

| Field | Meaning |
|------|-------|
| the position in the definition | where the step stands in the scenario |
| the execution index | which number it ran in this run |

Loops and jumps mean one definition step gives several execution records. The step list's sort — **by
the execution index**, otherwise a run with a loop looks like nonsense.

## 5. Variables: the initial state and diffs

Storing a full snapshot of variables at every step is expensive and unreadable. What is stored:

- **the initial state** — on the run
- **the diff** — on every step: what appeared, what changed

Restoring the state at step N = the initial + applying the diffs by the execution index.

### Truncating values

Values are truncated by a constant limit (tens of thousands of characters) with an explicit mark about
the truncation. The reason — one step that returned a giant answer must not inflate the database and
hang the viewing page. The mark is required: otherwise truncated data reads as
real.

## 6. Unclosed runs

The process is killed/restarted — runs remain in the "running" status forever.

The solution: **at application start, close all "running" runs** with a flag of emergency
completion. This is a cheap operation at start and the only way to tell
"going now" from "was going when everything fell".

## 7. Stopping on the go

To stop an active run, a registry of active tasks in the process's memory is needed:
`{run id → task}`. Stopping — a task cancellation, and the cancellation handler
moves the run to the "stopped" status, not "error".

A limitation one must know and document: the registry is **in one process's memory**.
With several workers you can stop only your process's run.

## 8. A rerun

A useful function — restart a run with the same input data. Three required
properties:

1. It starts **against the current definition** of the scenario, not an archived one — that is a debugging
   tool "does it work now?", not a time machine.
2. It goes **in a separate/isolated session**, so as not to spoil the original's data.
3. It creates **a new run**, and does not append to the old one.

## 9. Access

Rights are separate by action, not as one piece (see `auth_rules.md`): viewing the list,
viewing the details, stopping, a rerun. Viewing the details is already a sensitive
operation: **real user data lies in the trace**, including the contents of requests
to external services.

## 10. ⚠⚠ There are no secrets in the journal — neither in the trace nor in the query log

> The journal goes further than the machine: it is read in consoles, copied into chats, handed
> to support and stored for months. **A secret that got into the journal is considered disclosed** —
> changing it is cheaper than proving the opposite.

The most dangerous is not the trace but the **SQL query log**: it prints every query together with
values (`| Args: (...)`), and through them rides off everything the machine authorizes with — a password
of an account on someone else's site, a set of cookies after login, a password inside JSON settings, a connection
string to a proxy.

This is handled by `tools/data/mysql_/mysql_log.py`, and it is included in both `mysql_.py` cursors — calling
it separately is not needed. A secret is recognized two ways at once:

| Way | What it catches | Example |
|--------|-----------|--------|
| by the column name | the value whole | `SET password = %s`, `storage_state`, `proxy_url`, `token` |
| by the content | a secret inside a non-secret | `"api_password": "…"` in settings JSON, a password in `scheme://user:pass@host` |

⚠ **The values stay meanwhile.** Replacing the whole line of arguments with a mark would make the
journal useless: "UPDATE … WHERE id = %s" without values answers neither debugging question.
Only what is recognized as a secret is hidden.

⚠ **An empty value stays empty and does not turn into a mark.** "The password did not arrive" —
the most common trouble in these places, and one must tell it apart at one glance. The length
is not shown meanwhile: it is by itself a hint to one who is picking.

⚠ **The query's parsing is not complete, and this is deliberate.** An unfamiliar form — the value prints
as is: the journal must not be silent where the parsing tripped. This does not weaken protection,
secrets by content are caught anyway.

⚠ **The cutting rules live apart from the database's journal** — in
`tools/system/logging_/logging_secret.py`, and they can be called from anywhere. It is done so, because
it is not the only one writing text outside: someone else's site's refusal body also rides into
the journal and can also carry a password (`DatingAi`, the "Queries" tab). A second copy
of these regexes would diverge from the first on the very first day the key list is
topped up — and would diverge **silently**: the journal would look cleaned.

Your own journal — one line:

```python
from logging_.logging_secret import logging_secret_clean

logger_info(f'site answer: {logging_secret_clean(body)}')
```

⚠ **Guessing "looks like a token" is absent here deliberately.** A forty-character
string can be both a key and a message id; cutting it, we would have lost exactly
what the journal is read for. A secret is recognized **by the name next to it**.

What to do at a new secret column: add the name into `MYSQL_LOG_SECRET_COLUMNS` (or
the key into `MYSQL_LOG_SECRET_KEYS`). The comparison goes by **containment**, therefore `api_password`,
`password_hash` and `user_token` fit under the already listed.

The same rule for the trace and any of your own `logger_info`: into the journal rides the key's **name** and
the fact of an access, not the value. An access to a password is a separate event ("someone pressed
show"), and that is valuable; the password itself is not needed there.

## 11. ⚠⚠ "Where the database's time goes" — by a counter, not by printing every query

Printing a query (`mysql_log_line`) answers the question "what was asked now", and for
debugging that is enough. To the question "which query eats the database" it does not answer **at
all**: there are thousands of lines a minute, they are identical, and you cannot sum them by eye. Measured on a live
server: a worker wrote 6832 lines a minute, 6809 of them — this printing.

`tools/data/mysql_/mysql_watch.py` answers it — the same queries, but **summed**:

```python
from mysql_.mysql_watch import mysql_watch_on, mysql_watch_drain

mysql_watch_on('uvicorn')      # switch on at the entry point
rows = mysql_watch_drain()     # take a batch: one line per KIND of query
```

The measurement stands in both `mysql_.py` cursors and goes **always**, regardless of
`MYSQL_LOG_QUERIES`: printing and counting — different things and are doused separately. The count by default
is off; the project switches it on, and it also decides where to put the batch.

⚠ **The project's switch is better kept as an execution-time value, not an environment
variable.** The count is switched on exactly when something brakes — that is, on a live
installation; a variable requires editing the config with a restart, and on prod also a bypass
of the deploy that erases it. The value from the settings table is read at every tick
of the drain and works without a restart — the place for reconciling the counter's state is
there too (`mysql_watch_on` / `mysql_watch_off`). Wrap the fetch of the value itself into
`mysql_watch_hold()`: otherwise the counter raises a kind of query that it itself makes.

⚠⚠ **One line per kind of query, not per its run.** A line for each — that is ten
million lines a day and a doubled load onto that very database, which
were being fixed by this counter. A "kind" — text with placeholders, collapsed by spaces and by the length
of `IN (%s, %s, …)` lists: without the latter the same selection would give a new kind for
each list size.

⚠ **The values are stored from the longest run, not from the last one.** The question sounds
"why is this query **sometimes** slow", and the values of that run answer it,
which was the slow one. Secrets from them are cut by `mysql_log_args` — the same code that
cleans the printing (§10), there must be no second copy of the rules.

⚠ **The database's answers are not stored in any form** — only the query, its values and numbers
(how many times, how much time total and in the worst case, how many rows were returned).
The counter watches the load, not the data.

⚠⚠ **The counter must be cheaper than what it counts — and on large values too.**
`mysql_watch_note` throws nothing and waits for nothing: a broken counter has no right
to drop the application's queries. There also a ceiling on the number of kinds — a query's text is sometimes
assembled on the spot, and with an unlucky assembly there will be as many of them as you like.

The main price — **the parsing of values**, and it is cut to the ceiling BEFORE the parsing, not after.
Parsing costs time proportional to the length, and in this layer values come in hundreds
of kilobytes (a run's variable snapshot, a rendered step, an answer's body). Measured:
3 KB — 2.8 ms, 100 KB — 27 ms, 500 KB — **65 ms**. Into the database meanwhile ride two thousand
characters, that is the full price was paid for a discarded tail.

They count **synchronously from the event loop**, and the loop is single-threaded: these 65 ms — the time when
the application answers nobody. Live (2026-09-29): queries stopped keeping up, clients
began cutting them, the cut ones did not return connections to the pool — and after ten cuts
everything that walks to the database stood still. There was not a single error in the logs: an exhausted pool does not drop
the query, it waits.

⚠ The same parsing must not be held under a lock: the lock is thread-based, and neighboring threads stand in a
queue for what already blocks the loop. Under a lock — only assignments; the parsing before
it, and its result is accepted only if the time record during that was not
beaten by someone else.

⚠ A truncated value is marked. A snippet without a mark reads as a whole, and the trouble is sought
in data nobody saw.

⚠ **The one who drains the batch must be silent about itself** (`mysql_watch_hold()`): the drain
walks to the database by ordinary queries, and without this the counter would count its own work —
raising it anew at every drain, so the batch would never empty.

## 12. The switch and cleaning

- **The inclusion flag** of logging in the environment: on a loaded installation or when
  debugging the journal itself, it must be possible to switch it off without editing code.
- **Cleaning by TTX/TTL is mandatory.** The trace — the fastest-growing table after the query
  journal.
- If cleaning is not implemented yet — **this is written into the documentation honestly, as a known
  gap**, and not kept silent about. An unrecorded gap is found by a filled disk.

## Rakes

1. **Writing the trace without `try/except`** — a fall of the observation drops the business process
2. **`except: pass`** — the trace vanishes silently, nobody knows
3. **A reference to the definition without a snapshot** — old runs unreadable after a scenario edit
4. **Sorting by the definition's position** — a run with a loop looks jumbled
5. **No truncation of values** — one step inflates the database and hangs the page
6. **No closing of "running" ones at start** — eternally hanging runs
7. **No cleaning** — the trace table is bigger than the rest of the whole database
8. **A secret in the query journal** — a password, cookie or key print together with
   the arguments; the journal lives for months and spreads across chats (§10)
9. **A line for every run of a query instead of a line for its kind** — the load counter itself
   becomes the load: at six thousand queries a minute that is ten million lines
   a day into that very database they intended to fix with it (§11)
10. **The counter's drain counts itself** — it walks to the database by ordinary queries, and without
    `mysql_watch_hold()` raises its own work anew at every drain (§11)
11. **Parsing a value whole for the sake of two thousand characters** — the price is proportional to the length, and
    it is paid synchronously in the event loop: 500 KB = 65 ms, when the application answers
    nobody. Cut before parsing, not after (§11)
12. **Measuring with the counter switched off** — gives an honest zero and a false conclusion "there is no
    overhead". Check the price of observation only with observation switched on; it is exactly this
    mistake that the 2026-09-29 trouble was missed by