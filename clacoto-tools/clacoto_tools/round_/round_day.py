"""Daily quota: how much is already done for the local calendar day.

Search: daily quota of the round, how much is done for the calendar day, not more than N times a day
Documentation: round_runner

The third way to hold a round back, next to the slot and the pace, and it answers
a different question. The slot says "no more often than once every N seconds", the
pace — the same but cheaper; the quota says "no more than N pieces per day". The
first two are about frequency, the third — about count, and they cannot stand in
for each other: a minute pause does not keep a thousand letters from going out,
and a quota of a hundred does not keep them from going out in a single minute.

## ⚠ The day is local, not server

The database lives on UTC, while shifts and panels run on local time. Counting the
quota by server days, with a three-hour offset, it would end at three in the
morning — and a person promised "a hundred letters a day" would get them inside
boundaries they do not understand.

## ⚠ The date is computed once, not twice

Two queries, each with its own `NOW()` inside, would disagree at the day boundary:
the first would manage to answer "yesterday", the second would say "today". Rare —
but exactly at the boundary this matters, because that is where the quota resets.

## ⚠⚠ What a failure means — the round decides, not the layer

A read failure returns `unknown`, and the choice of this number is principled.
With zero it is set where it is better to go (the quota is counted by the log, a
missed pass costs more than an extra); with a ceiling (`10 ** 6`) — where it is
better to stay silent: the database did not answer, so there is no count, and you
cannot send living people "as many as we could manage".

The layer does not guess: it has neither knowledge about the activity nor the
right to decide for it.
"""

from clacoto_tools.logging_.logging_ import logger_info
from clacoto_tools.mysql_.mysql_ import mysql_get_db_async
from clacoto_tools.sql_.sql_build import SQL_BUILD_NAME_RE

from clacoto_tools.round_.round_ import round_prefix


async def round_day_count(table: str, where: dict, *,
                          date_column: str, offset_hours: int = 0,
                          unknown: int = 0, what: str = '') -> int:
    """How many rows of the table fall into the local calendar day.

    Search: how many rows fall into the local calendar day, count of operations done today, per day quota from a table

    Args:
        table: the table.
        where: what to filter the rows by — "column: value", compared with `=`.
            Never empty: a quota without a filter would count the whole
            installation at once.
        date_column: the column with the event date the day filter runs on.
        offset_hours: the hour offset of the local time.
        unknown: what to return on a read failure (see the file header).
        what: whose quota — in words, for the log.

    Returns:
        The number of rows, or `unknown` if asking failed.

    Raises:
        ValueError: a bad table or column name, or an empty `where`.

    ⚠ Table and column names travel into the query **as text** — an identifier is
    not passed by substitution in any database. So they are checked at the entrance,
    and this is the only protection against foreign text in a query to the live
    schema. The `where` values go by substitution, as they should.
    """
    if not where:
        raise ValueError('`where` is required: a quota without a filter counts the whole installation')

    name = _name(table)
    date_name = _name(date_column)
    cols = [_name(one) for one in where]
    hours = int(offset_hours or 0)
    tail = ' AND '.join(f'`{one}` = %s' for one in cols)

    try:
        async with mysql_get_db_async() as db:
            await db.execute('SELECT DATE(NOW() + INTERVAL %s HOUR) AS d',
                             (hours,))
            today = ((await db.fetchone()) or {}).get('d')

            # ⚠⚠ A range over the **plain** column, not `DATE(column + …) = …`:
            # an expression over a column does not take the index, and every call
            # walked all the filtered rows. ExampleAi measurement 30.11.2026: an
            # invitations table of 47 thousand rows, a hundred calls a minute —
            # 1331 seconds of database time over 35 minutes, more than half a
            # core. The sense is the same: local day `[today, today + 1)` is the
            # server `[today − h, today + 1 − h)`.
            await db.execute(
                f'SELECT COUNT(*) AS n FROM `{name}`'
                f' WHERE {tail}'
                f'   AND `{date_name}` >= TIMESTAMP(%s) - INTERVAL %s HOUR'
                f'   AND `{date_name}` < TIMESTAMP(%s) + INTERVAL 1 DAY'
                f'                         - INTERVAL %s HOUR',
                (*where.values(), today, hours, today, hours))
            row = await db.fetchone()
    except Exception as e:
        logger_info(f'[{round_prefix()}] day count {what} could not be asked: {e}')

        return int(unknown)

    return int((row or {}).get('n') or 0)


def _name(name: str) -> str:
    """A table or column name — or a refusal.

    ⚠ The rule and the expression are the same as in `sql_build`: a second own
    list of allowed characters would silently drift from the first.
    """
    text = str(name)
    if not SQL_BUILD_NAME_RE.fullmatch(text):
        raise ValueError(f'bad name: {text!r}')

    return text