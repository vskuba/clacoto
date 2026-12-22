# Journal of failures — route errors to the project journal through a logging handler

> Errors reach the project's journal through a root logger handler, so the code that fails does not need a line about the journal.

Search: journal failures with root logger handler, error fingerprint and repeat counter, journal sink synchronous write, journal catch installation, clean old failure rows

## 1. Why the source must be external

Writing a journal line at the place of an exception works only until the first forgotten branch.
The code that fails is busy with its own work, and a reminder addressed to it depends on its
memory. In practice, several explicit calls produced no journal records at all; in one project
they landed only in `data/log/app.log` inside the container, and a failed nightly job was
discovered from a person saying "something is not working".

The source is therefore one and external: a handler on the root logger. Any `logger_exception`,
`logging.error`, `logging.exception`, and an unhandled asyncio task exception leave a record
through that handler.

## 2. Commands

```python
from clacoto_tools.journal_.journal_catch import journal_catch_install

journal_catch_install('uvicorn', journal_write, skip=('src.error.', 'journal'))
```

Call this once per entry point, next to `logging_init()`. `logging_init()` does not know the
project's tables, so the installation is separate. It is idempotent: the first call returns the
installed handler, later calls return `None` and ignore their arguments. The project supplies
the writing function; the layer supplies the catch, the key, and the sink. `journal_catch_remove()`
detaches the handler for tests and one-off scripts.

## 3. What is here, and what is in the project

| Layer | Project |
|-------|---------|
| handler on the logger (`journal_catch`) | where to write and which columns |
| the "same error" fingerprint (`journal_key`) | whose records to let past (`skip`) |
| the writing discipline (`journal_sink`) | the process caption for a human |

The project gives the layer one writing function with arguments `source`, `message`, `level`,
`logger_name`, `traceback_text`, and `context`. What to do with them is the project's business:
one project writes its own `journal` table, another adds a fifth source to an existing error
table.

## 4. The outpost — journal_catch

One installation per entry point: the server, workers, and cronjobs. It does not appear by
itself, and a forgotten entry point is silent in the journal without breaking the application.

The installation is idempotent, because a reload restarts the lifespan and a second handler
would count every error twice. Uvicorn's own logger (`uvicorn.error`) sets `propagate = False`, so the
installation walks the detached loggers listed in `JOURNAL_CATCH_LOGGERS` (`uvicorn.error` and
`rq.worker`) and attaches only when propagation is actually off; `loggers` and `level` can
override the list and the `ERROR` threshold. A per-thread flag (`threading.local`) prevents the journal
writer's own complaints from recursing into the same logger; writes come from different
threads. The project's journal module belongs in
`skip`: a record about an unavailable database must not try to write into that database.
With the default level, below `ERROR` nothing is written.

Do not install the outpost in a process without a database. It would silently accumulate
writing failures.

### 4.1 The place is taken from the traceback, not from the record's fields

The record's fields name the caller, which is often a shared wrapper (`logging_.py:49`). The
place is taken from the last frame of the traceback that belongs to the project, then the common
layer (`mysql_.py:111 execute`), then a foreign library. The last frame overall is usually a
database driver: for a database error it is `pymysql/err.py:154 raise_mysql_exception`, identical
across all queries and saying nothing about the project line to open in an editor.

A truthy `record.exc_info` is not enough: `logger_exception` can be called outside an `except`,
and logging stores `(None, None, None)`. Formatting that gives `NoneType: None`. The guard
`journal_catch_failed` distinguishes this case.

## 5. The fingerprint — journal_key

A broken cycle produces the same error every second. One line per fingerprint, with a repeat
counter, keeps the table searchable.

```python
key = journal_key(process, logger_name, message=text)   # 32 characters of md5
```

Changing pieces are removed from `message`: uuids, memory addresses such as `0x7f…`, and numbers
of three digits or more. Two-digit numbers are kept because "code 42" and "code 43" are usually
different errors. Only the first line of the message is used, so an attached traceback's addresses
do not split the same error; only its first 2000 characters enter the hash. `parts` are hashed as
given, without normalization. md5 is chosen for length, not for security: the key signs nothing.

### 5.1 The fingerprint must get into the table's unique key

Counting is not enough; a repeat must find its line by the key. If the table's unique key does
not contain the fingerprint, failures merge into one row. In one project the unique key was
`(source, site_id)` with `site_id = 0`, so the fingerprint went into `source` as
`crash:uvicorn:<key>`. Check the actual unique key, not just the presence of a call.

## 6. Writing — journal_sink

```python
journal_sink_write(sql, row, what='journal')   # True or False; does not throw
```

The write is synchronous even when the surrounding application is asynchronous. A logger can
be called from a request, an RQ thread, or a cronjob whose loop is about to close; a background
write in the last two cases is silently lost. A few milliseconds on a rare event are cheaper
than a lost record. `journal_sink_close()` closes the connection for tests and one-off scripts.

The sink owns one `pymysql` connection per process under a lock, not the application pool. A
pool belongs to the application loop and is not reachable from a worker thread. A ping before
each write avoids a closed idle socket: the database severs idle connections by `wait_timeout`,
and the journal can be silent for days, so without the ping the first night error would go into
a closed socket. After a failure the connection is forgotten so the
next write starts a new one. The sink catches ordinary exceptions and returns `False`; it
complains only at INFO, because a complaint at ERROR would be caught by the same outpost and
recurse.

## 7. Cleanup: failures age out, domain rejections do not

A process failure is a story: it happened, it was read, it aged out. A domain rejection is a
state: "the site list is not updating" means it is broken right now and must stay until it
updates. A cleanup by time must distinguish the two. In a shared table, a sign in `source`
such as `LIKE 'crash:%'` does that.

Compare time with the same precision as the column. `NOW()` rounds down to a second, while a
column may be `datetime(3)`; use `NOW(3)`.

## 8. A checklist of connecting to a new project

1. A writing function with the arguments from section 3, over `journal_sink_write`.
2. The table's unique key contains the fingerprint.
3. A thin installation wrapper in the project that knows `skip` and what to write.
4. A call next to `logging_init()` in every entry point, and none in a process without a database.
5. A process caption for a human as one function, not a dictionary: the key with a fingerprint
   is new every time.
6. Cleanup of failures by time, leaving domain rejections alone.

## 9. Known problems

- A journal inside the project dies with the database it reports. Keep the journal external.
- Cleanup by time deletes domain rejections. Distinguish a process failure from a state that
  must stay until the data updates.
- A caption dictionary with a fingerprint is new every time. Use a stable caption function.
- `NOW()` rounds to a second while a column may be `datetime(3)`. Compare at the same precision.
- A process without a database must not call the journal. Put the call in entry points that have
  one.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          522defd0
journal_catch c1c62991
journal_key   4a9bb12b
journal_sink  3586e97b
-->
