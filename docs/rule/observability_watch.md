# Observability Watch — where the database time goes, by a counter

> Printing the query answers "what was just asked"; the counter answers "which query eats
> the database". One row per query kind, values from the longest run, secrets cut by the
> same code as the query log.

Search: where database time goes, mysql watch counter, one row per query kind, mysql_watch_hold drain

## 1. "Where the database time goes" — by a counter, not by printing every query

Printing the query (`mysql_log_line`) answers the question "what was just asked", and for
debugging this is enough. It answers the question "which query eats the database" **not at
all**: thousands of rows a minute, they are identical, and you cannot sum them with your
eyes. A worker writes 6832 rows a minute, of them 6809 — this printing.

`clacoto_tools/mysql_/mysql_watch.py` answers it — the same queries, but **summed**:

```python
from mysql_.mysql_watch import mysql_watch_on, mysql_watch_drain

mysql_watch_on('uvicorn')      # enable at the entry point
rows = mysql_watch_drain()     # take a batch: a row per query KIND
```

The measurement sits in both cursors of `mysql_.py` and goes **always**, regardless of
`MYSQL_LOG_QUERIES`: printing and counting are different things and are silenced apart.
Counting is off by default; the project turns it on and decides where the batch goes.

⚠ **The switch is better kept by the project as a runtime value, not an environment
variable.** Counting is turned on exactly when something lags — that is on a live
installation; a variable requires a config edit with a restart, and on prod also a deploy
override that erases it. A value from the settings table is read at every reset tick and
works without a restart — that is also where the place is for checking the counter state
(`mysql_watch_on` / `mysql_watch_off`). Wrap the trip for the value itself in
`mysql_watch_hold()`: otherwise the counter registers the query kind it makes itself.

⚠⚠ **One row per query kind, not per its run.** A row per run — that is ten million rows a
day and doubled load on the very database they were going to fix with this counter. The
"kind" is the text with placeholders, collapsed by whitespace and by the length of
`IN (%s, %s, …)` lists: without the last one the same selection would give a new kind at
every list size.

⚠ **Values are kept from the longest run, not the last one.** The question sounds "why is
this query **sometimes** slow", and it is answered by the values of the run that was in
fact slow. The secrets from them are cut by `mysql_log_args` — the same code that cleans
the printing ([observability secrets](observability_secrets.md) §1), there must be no
second copy of the rules.

⚠ **Database answers are not stored in any form** — only the query, its values, and the
numbers (how many times, how much time total and worst case, how many rows came back). The
counter observes the load, not the data.

⚠⚠ **The counter must be cheaper than what it counts — and on large values too.**
`mysql_watch_note` throws nothing and waits for nothing: a broken counter has no right to
bring down the application's queries. There too is a ceiling on the number of kinds — the
query text can be assembled in place, and with an unlucky build there will be as many kinds
as you like.

The main price, though, is **parsing the values**, and it is cut to the ceiling BEFORE
parsing, not after. Parsing costs time proportional to the length, and values in this layer
run to hundreds of kilobytes (a run's variable snapshot, a rendered step, a response body).
Measured: 3 KB — 2.8 ms, 100 KB — 27 ms, 500 KB — **65 ms**. Two thousand characters go
into the database, meaning the full price was paid for a discarded tail.

Counting happens **synchronously from the event loop**, and the loop is single-thread: these
65 ms are the time when the application answers no one. When the queries stop keeping up,
clients begin to abort them, the aborted ones do not return connections to the pool — and
after ten aborts everything that goes to the database freezes. There is not a single error
in the logs: an exhausted pool does not drop the query, it waits.

⚠ The same parsing must not be held under a lock: the lock is thread-based, and neighboring
threads queue up behind what already blocks the loop. Under the lock — only assignments;
the parsing goes before it, and its result is accepted only if no one else beat the time
record during it.

⚠ A trimmed value is marked. A fragment without a mark reads as a whole, and the trouble is
sought in data that was not seen.

⚠ **The one who drains the batch must stay silent about itself** (`mysql_watch_hold()`): the
drain goes to the database with ordinary queries, and without this the counter would count
its own work — registering it anew at every drain, so the batch would never empty out.

## 2. Why

A counter over a long run shows which query kind eats the database; printing each query only shows the last one.

## 3. Example

❌ Reading one `mysql_log_line` and guessing the slowest query.
✅ Read the `mysql_watch` counter rows, one per query kind.
