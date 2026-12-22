# Journal of failures (`clacoto_tools/journal_/`)

> Everything written as an error lands in the project's journal by itself — without a single
> line about the journal in the code that broke. The layer gives the writing discipline,
> the project — its own table.

## 0. ⚠⚠ Why the source must be external

The journal can be filled with calls on the spot: "caught an exception — wrote it". That is how it
gets filled exactly until the first forgotten branch. The writing code is busy with its own work, and
the line about the journal in it must be **remembered** — and a reminder depending on the memory
of the one it is addressed to does not work.

The price was measured in two projects. In ExampleAi `logger_exception` stood in five places
— the server's error middleware, three cronjobs, a worker-shift insurance — and its
records did not land **anywhere** except `data/log/app.log` inside the container. So
a cronjob that fell over night was learned about from a person with the words "something is not
working".

Therefore the source is one and external: a handler on the root logger. Any
`logger_exception`, `logging.error`, `logging.exception` and an unhandled
exception of an asyncio task (asyncio prints it itself, with its own logger) leave
a line in the journal.

## 1. What is here, and what is in the project

The border runs by the rule `docs/rule/llm_tool.md`, §1: domain knowledge — tables,
columns, captions for a human — does not leave into the layer.

| | Layer | Project |
|---|---|---|
| handler on the logger | `journal_catch` | — |
| the "same error" fingerprint | `journal_key` | — |
| the discipline of writing to the database | `journal_sink` | — |
| where to write, with which columns | — | its own `write` |
| whose records to let past | — | `skip` |
| the process's caption for a human | — | its own |

The project gives the layer one writing function. It is called like this:

```python
write(source=..., message=..., level=..., logger_name=...,
      traceback_text=..., context=...)
```

What to do with it is entirely the project's business: OtherAi writes into its own
`journal` table, ExampleAi — as a fifth source into the existing `error`. The second case
is telling: starting a table for failures is not required if a fitting one exists.

## 2. The outpost — `journal_catch`

```python
from journal_.journal_catch import journal_catch_install

journal_catch_install('uvicorn', journal_write, skip=('src.error.', 'journal'))
```

⚠ **One is installed per entry point**, next to its `logging_init()`: the server,
workers, cronjobs. It does not appear by itself — `logging_init()` does not know
the project's tables. A forgotten entry point does not break, it is just silent in the journal.

⚠ **Idempotent.** The second call does not install a second handler: uvicorn's
lifespan restarts on a code reload, and every error would be counted
twice.

⚠⚠ **Not all loggers reach the root.** Uvicorn configures its own
(`uvicorn.error`) with `propagate = False`: its own errors do not reach the root
handler at all. Therefore the installation walks the list of detached ones
(`JOURNAL_CATCH_LOGGERS`) and attaches to each — but **only if
`propagate` is actually off**, otherwise the record would double and become two
repeats for one fall.

⚠⚠ **Protection against a loop is mandatory.** Writing to the database itself calls code that may
complain into the same logger. Without a thread flag this goes into infinite
recursion, not into the journal. The flag is exactly **per thread** (`threading.local`): writes come
from different ones.

⚠ **The project's journal module itself must get into `skip`.** It speaks of its own failures
at the INFO level (it does not reach the outpost), but if it ever complained at
ERROR — a record about an unavailable database would go into that same unavailable database.

⚠ **Below ERROR nothing is written.** `WARNING` usually means "strange, but we work", and
the journal would be flooded with it.

⚠ **Where this outpost must NOT be put** — into a process without a database. OtherAi's
container-browser has no database, and the outpost there would silently accumulate writing
failures.

### ⚠⚠ The place is taken from the traceback, not from the record's fields

The `record`'s fields show who called the logger, and it is called through a wrapper of the common
layer (`logger_exception`) — and every second error in the journal would have the same
`logging_.py:49`. Therefore on a real exception the place is taken from
the last frame of the traceback.

⚠⚠ Not the last one, but **the last of one's own**. The last one is almost always someone else's
library: for a database error it is `pymysql/err.py:154 raise_mysql_exception`,
identical across all queries and saying nothing. A human needs the line of **their**
code from which the foreign library was called — that is what opens in the
editor. The preference is three-tier: project code → common layer → foreign
library. The common layer is "foreign" in this sense too, though the code is one's own: almost all of it
is thin wrappers, and the frame would stop at `mysql_.py:111 execute`.

⚠ Checking `record.exc_info` for truthiness is not enough: `logger_exception` is called also
outside `except`, and then logging puts `(None, None, None)` into the record —
formatting such a "traceback" gives the string `NoneType: None`, which we would have
saved as an error's traceback. For this there is `journal_catch_failed`.

## 3. The fingerprint — `journal_key`

A broken cycle gives the same error every second. A line for each —
tens of thousands of identical records over a night, and a table in which nothing can be found.
Therefore one line per fingerprint, and repeats are counted by a counter.

```python
key = journal_key(process, logger_name, message=text)   # 32 chars of md5
```

⚠⚠ **Changing pieces are struck out.** An error's text almost never repeats
verbatim: there is a task number in it, a session uuid, an object's address in memory. Count
the fingerprint over the text as is — and "task 5219 not found" with "task 5220 not
found" would become different errors, and the repeat counter would lose meaning.

uuids, addresses (`0x7f…`) and numbers **of three digits and more** are struck out. Two digits
are left deliberately: "code 42" and "code 43" are most often truly different errors.

⚠ **Only the first line.** A logger often gets text together with an attached
traceback, and its addresses would spread identical errors over different lines.

⚠ `md5` here is not about strength: the fingerprint signs nothing and hides nothing, it
reduces the identical to one key. It is chosen for length — 32 characters fit into a short
indexed column.

### ⚠⚠ The fingerprint must get into the table's unique key

Counting it is not enough — by it a repeat must **find its line**. If the
table's unique key does not contain the fingerprint, all failures merge into one line,
and a broken cronjob overwrites a fallen server with itself.

In ExampleAi the unique key of `error` is `(source, site_id)`, and for a failure
`site_id = 0`. Therefore the fingerprint there went **into `source`**:
`crash:uvicorn:e39650de`. The solution is not elegant, but it is the only one without a migration, and
it shows that one must check exactly the key, not the presence of a call.

## 4. Writing — `journal_sink`

```python
journal_sink_write(sql, row, what='app')     # True / False, does not throw
```

⚠⚠ **Synchronous, though everything around is asynchronous.** The logger is called from anywhere: from
a request handler, from an `rq` thread, from a cronjob whose event loop
is about to close. An asynchronous write "in the background" in the last two cases
**is lost silently** — the task does not manage to finish before the process ends, and the error
for which the journal exists disappears. A few milliseconds on a rare event
are cheaper than a lost record.

⚠⚠ **Its own connection, not a pool.** A pool belongs to the app and lives in its event
loop; an `rq` thread and a cronjob cannot reach it. Here is one `pymysql`
connection per process under a lock: writes come from different threads, and a connection is not
thread-safe.

⚠ **A ping before every write.** The database severs idle connections by
`wait_timeout`, and the journal is silent for days: without a ping the very first night error
would have gone into a closed socket.

⚠ **After a failure the connection is forgotten** — the next write will start a new
one. Otherwise one torn socket would bury the journal until the process ends.

⚠⚠ **It throws nothing, and complains only at INFO.** Writing an error must not
drop the very thing that caught this error: otherwise an unavailable database would turn "the email
did not send" into "the process fell". And the complaint goes through `logger_info`, because
the outpost listens to ERROR — a complaint about an unavailable database would go be written
into that same unavailable database, and so in a circle.

## 5. Cleanup: failures age out, domain rejections do not

A process failure is a **story**: it happened, it was read, it aged out. Cleaning
it by time is right.

⚠⚠ But a domain rejection is a **state**: the line "the site list is not updating"
means "it is broken right now" and must hang until it updates. A cleanup by
time would carry away the only explanation of what a person sees on the page.

So the cleanup condition must tell the two apart. Where failures lie in
a shared table, a sign in `source` distinguishes them (`LIKE 'crash:%'`).

⚠⚠ Compare time with **the same precision the column has**. `NOW()` rounds
**down** to a second, and time columns are often `datetime(3)`: a cleanup "older than zero
days" carried nothing away on fresh rows. You need `NOW(3)`.

## 6. A checklist of connecting to a new project

1. Your own writing function with the signature of §1 — over `journal_sink_write`.
2. Check that the table's **unique key** contains the fingerprint (§3).
3. A thin installation wrapper in the project: it knows `skip` and what to write with.
4. A call next to `logging_init()` in **every** entry point — and none in
   a process without a database.
5. The process caption for a human — **with one function**, not a dictionary: the key with
   a fingerprint is new every time, and a dictionary will not answer for it. In ExampleAi the page
   and the feed diverged exactly here: the first showed "Server crash", the second —
   the raw `crash:uvicorn:e39650de`.
6. Cleaning failures by time, not touching domain rejections (§5).