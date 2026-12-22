"""The database query counter: what was asked, what it cost, and what came back.

Search: count database queries of a process, what queries did this run make and what did they cost, query counter of the session
Documentation: mysql_data

## Why

The query log (`mysql_log_line`) answers the question "what was asked just now" — and
for debugging that is enough. To the question "where does the database time go" it answers
not at all: it holds thousands of lines a minute, they are identical, and one cannot sum
them by eye. Measured on a live server: a worker wrote 6832 lines a minute, 6809 of them
were those very prints.

Here is the same thing, but summed: a line not per query run but per query **kind**,
with numbers. How many times it was asked, how much time went into it in total, how long
the slowest case took, and how many rows came back.

## ⚠ One line per fingerprint — otherwise the counter becomes the second disaster

The temptation to write a line per execution is great, and it is false: at six thousand
queries a minute that is ten million lines a day and a doubled load on that very database
one meant to fix with this counter. Therefore accumulation goes **in the process
memory**, and goes out in a batch (`mysql_watch_drain`) — who will put it where, the module
does not know and should not know.

The same trick as in the error journal: one line per fingerprint, repeats into the counter.

## What a query "kind" is

The query text with placeholders, as it was written in code: its values do not take part
anyway — they travel separately, in `args`. Only what changes from call to call at the
same place of code is reduced to one kind:

* spaces and line breaks — a query assembled from concatenated strings, and that same
  one on a single line, is one kind;
* the length of the list in `IN (%s, %s, %s)` — the number of placeholders there equals the
  number of elements, and without folding the same selection would give a new kind for each
  list size;
* the same for batches in `VALUES (...), (...)`.

## ⚠ Values are kept from the **slowest** case, not from the last one

The question for which the counter is started sounds like "why is this query sometimes
slow". The answer is the arguments of the run that was the slow one; the arguments of the
last run have no bearing on it. Secrets are cut out of them (`mysql_log_args`) — the rules
are shared with the query journal, see `docs/rule/observability_secrets.md`, §1.
"""

import hashlib
import re
import threading
import time
from datetime import datetime, timezone

from clacoto_tools.mysql_.mysql_log import mysql_log_args

# The query text length we keep. Longer is truncated: a query kind is recognized
# by its beginning, and in full it lives in the code.
MYSQL_WATCH_QUERY_MAX = 4000

# The length of the arguments line. Values come kilobyte-sized (a variable snapshot,
# a page body), and the counter has no reason to become their storage.
MYSQL_WATCH_ARGS_MAX = 2000

# How many characters of a single value reach the parsing at all.
#
# ⚠⚠ This is not decoration but a price ceiling. Parsing costs time proportional to
# length and goes synchronously in the event loop: 500 KB is 65 ms, during which the whole
# application stands. Hence the rule: a long value is cut BEFORE parsing.
#
# Twice `MYSQL_WATCH_ARGS_MAX`, because parsing adds quotes and commas: a slice cut
# exactly at the ceiling might fall short of it after parsing.
MYSQL_WATCH_VALUE_SCAN = MYSQL_WATCH_ARGS_MAX * 2

# How many different query kinds we remember. The ceiling is against a leak: a query kind
# is taken from text, and text is sometimes assembled on the spot, and a botched assembly
# would yield as many as one likes. On overflow it silently stops starting new kinds;
# the ones already started keep being counted.
MYSQL_WATCH_SHAPES_MAX = 2000


def mysql_watch_enabled() -> bool:
    """Whether queries are being counted. Off — `mysql_watch_note` returns at once.

    Search: is the query counter on, are db queries being counted, query watch state
    """
    return _watch['on']


def mysql_watch_on(source: str = '') -> None:
    """Turn the counter on, naming the process.

    Search: turn the query counter on, start counting db queries of the process, begin query watch

    Args:
        source: whose process this is — goes into every line of the batch. Empty —
            it stays empty, the caller will sort it out.

    ⚠ Turns on **counting in memory only**. Where to put the accumulated, the module does
    not decide: `mysql_watch_drain` takes it away, and whoever knows where to write calls it.
    """
    _watch['on'] = True
    _watch['source'] = str(source or '')


def mysql_watch_off() -> None:
    """Turn the counter off and forget the accumulated.

    Search: turn the query counter off, stop counting and forget the accumulated, end query watch
    """
    with _lock:
        _watch['on'] = False
        _shapes.clear()


def mysql_watch_note(query, args, ms: float, rows: int) -> None:
    """Record one query run.

    Search: record one query run, log a db query to the counter, note a query with timing

    Args:
        query: the query itself, as it went to the database.
        args: the query values or `None`.
        ms: how long the run took, milliseconds.
        rows: how many rows it returned (or touched).

    ⚠ **Throws nothing and awaits nothing.** It is a counter: it must be cheaper than
    what it counts. Any failure of it is silent, otherwise a broken counter would drop
    the application's queries.

    ⚠ During a drain (`mysql_watch_hold`) nothing counts: the drain itself goes to the
    database with the same queries, and without this the counter would count its own
    work — and would start a line for it anew at every drain.
    """
    if not _watch['on'] or getattr(_busy, 'flag', False):
        return

    try:
        shape = mysql_watch_shape(query)
        mark = mysql_watch_fingerprint(shape)
        now = datetime.now(timezone.utc)
        ms = float(ms)
        rows = max(0, int(rows or 0))

        # ⚠⚠ Values are parsed BEFORE the lock and only when they are truly needed.
        # Parsing is not an assignment: it runs regexes over every value, and values in
        # this layer come in hundreds of kilobytes (a run's variable snapshot, a rendered
        # step, a response body). Measured: 3 KB is 2.8 ms, 100 KB is 27 ms, 500 KB is 65 ms.
        #
        # Holding such a thing under `_lock` is doubly forbidden. First, the lock is
        # per-thread, and neighbouring threads queue up. Second and worse — the counter is
        # called from the event loop, and the loop is single-threaded: 65 ms of synchronous
        # work stops the WHOLE application, including answers to already accepted clients.
        # Live (production, 2026-09-29): queries stopped keeping up, clients began dropping
        # them, cancelled coroutines did not return connections to the pool — and after ten
        # cancellations the pool ran out, and with it the LLM and the panel login stood
        # still. The logs meanwhile held no error at all: an exhausted pool does not drop a
        # query, it waits forever.
        #
        # `_slow_wins` reads `slow_ms` without a lock deliberately: a race here costs
        # one extra parse in a line's lifetime, while a lock around parsing — the whole
        # application standing. The final decision is made under the lock anyway.
        text = _args_text(query, args) if _slow_wins(mark, ms) else None

        with _lock:
            one = _shapes.get(mark)
            if one is None:
                if len(_shapes) >= MYSQL_WATCH_SHAPES_MAX:
                    return
                one = _shapes[mark] = {
                    'fingerprint': mark, 'query': shape, 'source': _watch['source'],
                    'hits': 0, 'total_ms': 0.0, 'max_ms': 0.0,
                    'total_rows': 0, 'max_rows': 0,
                    'slow_ms': -1.0, 'slow_rows': 0, 'slow_args': '', 'slow_at': now,
                    'first_at': now, 'last_at': now,
                }

            one['hits'] += 1
            one['total_ms'] += ms
            one['total_rows'] += rows
            one['max_ms'] = max(one['max_ms'], ms)
            one['max_rows'] = max(one['max_rows'], rows)
            one['last_at'] = now

            # Values — from the slowest run: it is the very subject of the question.
            # ⚠ `text is not None` is mandatory: while the parsing went on, another thread
            # could record its own, even longer run. Then our parse has gone stale, and
            # overwriting a truer answer with it is forbidden.
            if ms > one['slow_ms'] and text is not None:
                one['slow_ms'] = ms
                one['slow_rows'] = rows
                one['slow_args'] = text
                one['slow_at'] = now
    except Exception:
        # The counter is silent about its troubles: it has nowhere to complain, and it
        # has no right to drop the caller.
        pass


def mysql_watch_drain() -> list[dict]:
    """Take the accumulated away and zero the count.

    Search: take the counted queries and zero them, drain the query counter, take the accumulated queries

    Returns:
        list[dict]: one line per query kind — `fingerprint`, `query`, `source`,
        `hits`, `total_ms`, `max_ms`, `total_rows`, `max_rows`, `slow_ms`,
        `slow_rows`, `slow_args`, `slow_at`, `first_at`, `last_at`.

    ⚠ **Takes away, not copies.** The second call in a row returns an empty list: the
    accumulated is given away, and holding it further is the taker's job. This is so that
    the batch does not travel to the database twice under two drains in a row.
    """
    with _lock:
        out = list(_shapes.values())
        _shapes.clear()

    return out


def mysql_watch_hold():
    """Do not count queries inside the block — `with mysql_watch_hold():`.

    Search: skip counting inside the block, with hold queries are not counted, pause the query counter briefly

    Needed by whoever drains the accumulated: the drain goes to the database with ordinary
    queries, and without this the counter would count itself.
    """
    return _Hold()


def mysql_watch_shape(query) -> str:
    """The query kind: the text without what changes from call to call.

    Search: query kind without changing values, sql shape for grouping, same query text collapsed

    Spaces and the length of placeholder lists are folded (module header). Values do not
    take part in the text — they travel in `args` separately.
    """
    text = ' '.join(str(query or '').split())
    text = _IN_LIST.sub(lambda m: f'{m.group(1)} (%s)', text)
    text = _VALUES_ROWS.sub('VALUES (%s)', text)

    return text[:MYSQL_WATCH_QUERY_MAX]


def mysql_watch_fingerprint(shape: str) -> str:
    """The fingerprint of a query kind — 32 md5 characters. By it a repeat finds its line.

    Search: fingerprint of a query shape, md5 of the query kind, group repeat queries by fingerprint
    """
    return hashlib.md5(str(shape or '').encode('utf-8', errors='ignore')).hexdigest()


# ── Private ──────────────────────────────────────────────────────────────────

# The counter state per process and the lock to it: counting happens from different
# threads — a query handler, an `rq` thread, a background task.
_watch = {'on': False, 'source': ''}
_shapes: dict[str, dict] = {}
_lock = threading.Lock()

# "We are inside a drain" — one per thread, as in the error journal: drains can happen
# from different ones, and a global flag would silence counting for someone else's.
_busy = threading.local()

# The placeholder list after `IN`: its length equals the length of the values list.
_IN_LIST = re.compile(r'\b(IN|NOT\s+IN)\s*\(\s*%s(?:\s*,\s*%s)+\s*\)', re.IGNORECASE)

# A batch of rows in an insert: `VALUES (%s, %s), (%s, %s), ...`.
_VALUES_ROWS = re.compile(r'\bVALUES\s*\(\s*%s(?:\s*,\s*%s)*\s*\)'
                          r'(?:\s*,\s*\(\s*%s(?:\s*,\s*%s)*\s*\))*', re.IGNORECASE)


class _Hold:
    """The body of `mysql_watch_hold`: raises the thread flag and lowers it back."""

    def __enter__(self):
        self._was = getattr(_busy, 'flag', False)
        _busy.flag = True
        return self

    def __exit__(self, *_):
        _busy.flag = self._was
        return False


def _slow_wins(mark: str, ms: float) -> bool:
    """Whether this run looks like a new time record. Without a lock.

    Needed to avoid parsing values where they will not come in handy anyway: a record
    happens a handful of times in a line's lifetime, while runs are thousands.

    ⚠ The answer is approximate and is meant to be: the exact comparison happens under
    the lock anyway, and one extra parse in a line's lifetime is cheaper than a lock around it.
    """
    one = _shapes.get(mark)

    return one is None or ms > one['slow_ms']


def _args_text(query, args) -> str:
    """The query values as a line, with secrets cut out and a truncated tail.

    ⚠ Cuts them with `mysql_log_args` — the same code that cleans the query journal.
    A second copy of the rules would diverge from the first on the very day the list of
    secret names is extended, and it would diverge silently.

    ⚠⚠ **Long values are cut BEFORE parsing, not after.** The database still receives
    `MYSQL_WATCH_ARGS_MAX` characters, while parsing costs time proportional to length:
    500 KB is 65 ms of synchronous work in the event loop. Cutting after parsing (as it
    was) means paying the full price for the discarded tail.

    We cut with a margin (`MYSQL_WATCH_VALUE_SCAN`), not exactly at the ceiling: parsing
    adds quotes and commas, and a secret mark is shorter than the secret itself — by an
    even slice, before cutting, the tail might fall short of the ceiling.

    ⚠ A truncated value is marked with `…`, and this is not cosmetics: the line
    `{"a": "xx` without a mark reads as a real value, not as its beginning.
    """
    if not args:
        return ''

    try:
        safe = mysql_log_args(query, _args_cut(args))
    except Exception:
        safe = _args_cut(args)

    text = str(safe)
    if len(text) <= MYSQL_WATCH_ARGS_MAX:
        return text

    # ⚠ The mark is put over the resulting line, not over a single value. A value is
    # cut twice: first before parsing (`_args_cut`), then together with the whole line
    # here — and the second trim eats the first mark if it did not fit into the ceiling.
    # Without this line the journal would hold a fragment indistinguishable from a whole
    # value.
    return text[:MYSQL_WATCH_ARGS_MAX] + '…[cut]'


def _args_cut(args):
    """Values, shortened before parsing. The shape is as at the entrance.

    Only strings and bytes get cut: numbers, dates and `None` have no length.
    """
    if isinstance(args, (list, tuple)):
        out = [_value_cut(one) for one in args]

        # We build the tuple with a tuple, not `type(args)(...)`: a named tuple's
        # constructor takes its fields one by one — the same caveat as in
        # `mysql_log_args`.
        return tuple(out) if isinstance(args, tuple) else out

    if isinstance(args, dict):
        return {key: _value_cut(one) for key, one in args.items()}

    return _value_cut(args)


def _value_cut(one):
    """One value, shortened to `MYSQL_WATCH_VALUE_SCAN` with a mark."""
    if isinstance(one, str) and len(one) > MYSQL_WATCH_VALUE_SCAN:
        return one[:MYSQL_WATCH_VALUE_SCAN] + f'…[{len(one)} chars]'

    if isinstance(one, (bytes, bytearray)) and len(one) > MYSQL_WATCH_VALUE_SCAN:
        return bytes(one[:MYSQL_WATCH_VALUE_SCAN]) + f'…[{len(one)} bytes]'.encode()

    return one
