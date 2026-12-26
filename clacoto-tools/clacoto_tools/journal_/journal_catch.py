"""A catch on the root logger: everything written as an error lands in the journal.

Search: errors into the journal automatically, every logged exception reaches the database, catch unhandled asyncio errors into the journal, forget to write the error and lose it
Documentation: journal

The journal can be filled with ad-hoc calls — "caught an exception, wrote it down".
That works only until the first forgotten branch: the writing code is busy with its
own job, and the journal line in it has to be **remembered**. A reminder that depends
on the memory of the person it is addressed to does not work.

So the source is one and external: a handler attached to the root logger at the
ERROR level. Any `logger_exception`, `logging.error`, `logging.exception` and an
unhandled asyncio task exception (printed by asyncio itself through its own logger)
leave a line in the journal **without a single journal-related line in the code**.

## ⚠ Installed once per process, and it must be installed

The handler does not appear by itself: `logging_init()` knows nothing about project
tables. So every entry point calls `journal_catch_install` next to its
`logging_init()`: server, workers, cron jobs. A forgotten entry point does not break —
it is just silent in the journal.

## ⚠⚠ Not all loggers reach the root

Uvicorn configures its own (`uvicorn.error`) with `propagate = False`: its own
errors never reach the root handler. So the installation walks the list of detached
loggers and attaches to each. Those that reach the root do not get a second handler:
the record would be doubled — two repetitions for one failure.

## ⚠⚠ Recursion guard is mandatory

Writing to the database itself calls code that may complain to the same logger.
Without the thread flag this goes into infinite recursion instead of the journal.

## ⚠ Where this handler must not go

Into a process without a database. If the container has no access to the journal
database, the handler would silently pile up write failures: do not install it there.
"""

import logging
import threading
import traceback as traceback_module

# The level we write from. Below ERROR is not errors: WARNING usually means
# "strange, but working", and the journal would be flooded with them.
JOURNAL_CATCH_LEVEL = logging.ERROR

# Loggers that may be detached from the root by their own settings. We attach to
# them only if `propagate` is really off — otherwise duplication.
JOURNAL_CATCH_LOGGERS = ('uvicorn.error', 'rq.worker')

# Marks of foreign code in the file path. They pick the last **own** frame
# (`_frame`) out of the traceback.
JOURNAL_CATCH_FOREIGN = ('/site-packages/', '/dist-packages/', '/lib/python')

# Mark of the most common layer. ⚠ It is also "foreign" for frame selection, though
# the code is ours: almost the whole layer is thin wrappers, and on a query error the
# frame would stop at `mysql_.py:111 execute`, identical for every project query.
JOURNAL_CATCH_LAYER = '/clacoto/'


class JournalCatch(logging.Handler):
    """Journal handler: an ERROR-level record is a row in the project table.

    It is not created directly but via `journal_catch_install`: that one makes sure
    there is exactly one handler per process.
    """

    def __init__(self, source: str, write, skip: tuple = (),
                 level: int = JOURNAL_CATCH_LEVEL):
        super().__init__(level=level)
        self.source = source
        self.write = write
        self.skip = tuple(skip)

    def emit(self, record: logging.LogRecord) -> None:
        """Write a record to the journal. Does not raise — as a handler should not."""
        # ⚠ `getattr`, not `.flag`: `threading.local` creates the value per
        # thread, and in a thread that never set it the attribute simply does not exist.
        if getattr(_busy, 'flag', False):
            return

        if any(record.name.startswith(one) for one in self.skip):
            return

        _busy.flag = True
        try:
            self.write(source=self.source,
                       message=record.getMessage(),
                       level=record.levelname,
                       logger_name=record.name,
                       traceback_text=journal_catch_traceback(record),
                       context=journal_catch_context(record))
        except Exception:
            # A journal handler has no right to break the one who journals.
            self.handleError(record)
        finally:
            _busy.flag = False


def journal_catch_install(source: str, write, *, skip: tuple = (),
                          loggers: tuple = JOURNAL_CATCH_LOGGERS,
                          level: int = JOURNAL_CATCH_LEVEL) -> JournalCatch | None:
    """Attach the journal to the process loggers. Called next to `logging_init()`.

    Search: attach the journal to the loggers, route logged errors into the journal table, install the error journal next to logging init

    Args:
        source: whose process this is — "server", "worker", "cron job". It goes into
            the journal line as is: the journal is not the place for a vocabulary
            check, a lost record is worse than an unfamiliar label.
        write: what to write with. Called as
            `write(source=, message=, level=, logger_name=, traceback_text=,
            context=)` — the project decides which table and with what fingerprint.
        skip: whose records to skip past the journal — by logger name prefix.
            ⚠ The project journal module itself must be listed here: it reports its
            own failures at INFO level, but if it ever complains at ERROR — a record
            about an unavailable database would go to the same unavailable database.
        loggers: detached from the root — see ⚠⚠ in the header.
        level: from which level to write.

    Returns:
        The installed handler; `None` if one was already installed.

    ⚠ **Idempotent.** A second call does not install a second handler: uvicorn
    lifespan restarts on code reload, and every error would be counted twice.
    """
    global _current

    if _current is not None:
        return None

    handler = JournalCatch(source, write, skip=skip, level=level)
    logging.getLogger().addHandler(handler)

    for name in loggers:
        other = logging.getLogger(name)
        if not other.propagate:
            other.addHandler(handler)

    _current = handler
    _installed_loggers.clear()
    _installed_loggers.extend(loggers)

    return handler


def journal_catch_remove() -> None:
    """Remove the handler — needed by tests and one-off scripts, not by the app.

    Search: detach the journal handler, remove the error journal in a test, stop routing errors into the journal
    """
    global _current

    if _current is None:
        return

    logging.getLogger().removeHandler(_current)
    for name in _installed_loggers:
        logging.getLogger(name).removeHandler(_current)

    _current = None
    _installed_loggers.clear()


def journal_catch_traceback(record: logging.LogRecord) -> str:
    """Traceback of the record: from the exception, or from the call stack if none.

    Search: traceback of a log record, stack from the exception or the call site, where did the logged error break
    """
    if journal_catch_failed(record):
        return ''.join(traceback_module.format_exception(*record.exc_info))

    return record.stack_info or ''


def journal_catch_context(record: logging.LogRecord) -> dict:
    """Where it happened. Fields chosen so a file can be opened from them.

    Search: file and line where the error happened, journal context fields from a record, open the file that failed

    ⚠⚠ **The location is taken from the traceback, not from the record fields**,
    when there is an exception. Record fields show who called the logger, and it is
    called through the common layer wrapper (`logger_exception`) — then every second
    error in the journal would carry the same `logging_.py:49`. The last traceback
    frame shows where it actually broke.

    `trace_id` is put into the record by the common layer `logger_info`/`logger_exception` —
    it ties the error to the other lines of the same run.
    """
    context = {'module': record.module,
               'func': record.funcName,
               'line': record.lineno,
               'file': record.pathname,
               'thread': record.threadName,
               'process': record.process}

    if journal_catch_failed(record):
        frame = _frame(traceback_module.extract_tb(record.exc_info[2]))
        if frame:
            context |= {'file': frame.filename, 'line': frame.lineno,
                        'func': frame.name}

    trace_id = getattr(record, 'trace_id', '')
    if trace_id:
        context['trace_id'] = str(trace_id)

    return context


def journal_catch_failed(record: logging.LogRecord) -> bool:
    """Whether the record carries a real exception.

    Search: is this a real exception or noise, does the record carry an exception, noneType none traceback check

    ⚠ Checking `record.exc_info` alone is not enough: `logger_exception` is called
    even outside `except`, and then logging puts `(None, None, None)` into the record —
    formatting such a "traceback" gives the line `NoneType: None`, which we would save
    as an error traceback.
    """
    return bool(record.exc_info and record.exc_info[1] is not None)


# ── Private ───────────────────────────────────────────────────────────────────

# The process handler: there is one, and a repeated install knows that.
_current: JournalCatch | None = None

# Which detached loggers we attached to — those are the ones we remove.
_installed_loggers: list = []

# The "we are inside a write now" flag — per thread: writes come from different ones.
_busy = threading.local()
_busy.flag = False


def _frame(frames: list):
    """The traceback frame that should be shown in the journal line.

    ⚠⚠ **Not the last frame, but the last own one.** The last is almost always a
    foreign library: for a database error it is `pymysql/err.py:154 raise_mysql_exception`,
    identical for all queries and telling nothing. A human needs a line of **their**
    code that called the foreign library — that is the one opened in the editor. The
    foreign part does not go anywhere: the traceback is stored whole.

    ⚠⚠ The common layer is also "foreign" in this sense, though the code is ours — see
    `JOURNAL_CATCH_LAYER`. So the preference is three-tier: project code →
    common layer → foreign library.
    """
    if not frames:
        return None

    own = [one for one in frames
           if not any(mark in one.filename for mark in JOURNAL_CATCH_FOREIGN)]
    project = [one for one in own if JOURNAL_CATCH_LAYER not in one.filename]

    return (project or own or frames)[-1]
