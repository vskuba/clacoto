"""Pass: walk the units in one body — gate, mark before the work, the work itself.

Search: pass over many units in one body, gate mark and work per unit, walk sites accounts devices once each
Documentation: round_runner

A round is "once every N seconds"; a pass is one of its firings. A round that
runs not one thing but many (sites, accounts, devices) always has a pass of one
shape:

```text
for each unit:
    gate did not let it through — next
    mark the pass at this unit's term     ← before the work, not after
    do the work, fold the result into the answer
```

Four lines, and every round wrote them anew. They drifted apart not in shape but
in details: one marked after the work, another forgot that units have different
terms, a third dropped the walk of the rest on a failure at the first.

## ⚠ The gate answers as a whole, with both halves

`gate` is the activity switch, the shift hours, the round term, and — where it
exists — an alarm that tells the pass to come early. The halves differ between
rounds: for one, cleaning is due even with a silent feed; for another the feed
wakes the pass early. Split them into two arguments and neither would answer for
both.

## ⚠⚠ The result is counted by the round, not the pass

`work` returns anything, and this "anything" is simply folded into the answer as
`(unit, result)` pairs. Numbers must not be summed here: for one round the result
is "how many were written", for another "how many were checked" and "how many of
them are online", for a third a dict with four counters. The pass knows nothing
about them and should not.

The decision "whether to release the slot" lives there too: a pass in vain should
not hold the slot, but what counts as "in vain" the round knows — it has the
reasons and the words for the log nearby (`round_slot_release`).

## ⚠ A unit failure: by default it drops the walk

`keep_going=False` — the failure flies out, past `round_loop`, and the remaining
units of this pass are not walked. That is right when a failure at one means a
failure at all (the database fell, a shared service is down): walking the rest
would mean collecting the same error ten more times.

`keep_going=True` — the failure goes to the log, the walk continues. That is
right when the units are independent: one site changed its markup, another has a
busy browser pool — the rest are not bothered by it.

⚠ The choice between them is the round's decision, not the layer's. The default
stands on "drops" only because that is the behaviour of the hand-written passes
the layer is built from: a silent shift on "continues" would hide the failures
that are visible now.
"""

from collections.abc import Awaitable, Callable

from clacoto_tools.datetime_.datetime_ import datetime_day_minutes
from clacoto_tools.logging_.logging_ import logger_exception

from clacoto_tools.round_.round_ import round_prefix
from clacoto_tools.round_.round_slot import round_slot_mark


async def round_pass_run(rows: list, *,
                         work: Callable[..., Awaitable],
                         gate: Callable[..., Awaitable[bool]] | None = None,
                         every: Callable[..., Awaitable] | None = None,
                         key: str = '', what: str = '',
                         unit_of: Callable | None = None,
                         offset_hours: int = 0,
                         keep_going: bool = False) -> list[tuple]:
    """Walks the units in one skeleton; returns "unit — result" pairs.

    Search: walk the units with gate and mark, pass over rows doing the work once each, unit by unit pass of a round

    Args:
        rows: the units to walk. Numbers, dicts, tuples — whatever the query
            returned.
        work: the work. Called `work(row, minutes)`; returns anything.
        gate: the gate. Called `gate(row, minutes)`; `None` — let everyone in.
        every: this unit's term in seconds. Called `every(unit)`.
            Required when `key` is given.
        key: the slot key or a template with `{id}`. Empty — the pass sets no
            slot mark (the round has either no units or its pace is kept another
            way).
        what: whose pass — in words, for the log.
        unit_of: how to take the unit from a row. `None` — `row['id']` for a
            dict, the row itself for anything else.
        offset_hours: the hour offset; from it the local minutes of the day are
            computed, which go into `gate` and `work`.
        keep_going: whether to swallow the failure of one unit (see the file
            header).

    Returns:
        List of `(row, work result)` pairs — only for the units that passed the
        gate. Those that did not pass do not appear at all: "did not go" and
        "went and nothing came of it" are different things, and the round counts
        them.

    Raises:
        ValueError: `key` given without `every` — there is nowhere to put the
            slot mark.
    """
    if key and every is None:
        raise ValueError('`key` given without `every`: no term to take the mark from')

    out: list[tuple] = []
    minutes = datetime_day_minutes(offset_hours)
    pick = unit_of or _unit_default

    for row in rows or []:
        try:
            unit = pick(row)

            if gate is not None and not await gate(row, minutes):
                continue

            # ⚠ Mark before the work: the set takes minutes, and the next tick
            # would start a second one on top of the first (`round_slot.py`).
            if key:
                round_slot_mark(key, unit, await every(unit), what)

            out.append((row, await work(row, minutes)))
        except Exception as e:
            if not keep_going:
                raise

            # The activity name is attached only when it is named: "pass ,
            # unit #3" with a hanging comma reads like a typo in the code.
            logger_exception(
                f'[{round_prefix()}] pass{" " + what if what else ""},'
                f' unit #{_said(row, pick)}: {e}', exc=e)

    return out


def _unit_default(row):
    """Default walked unit: `id` for a dict, the row itself for anything else."""
    return row['id'] if isinstance(row, dict) else row


def _said(row, pick) -> str:
    """How to name the unit in a log line when taking it failed.

    ⚠ With its own guard, not a second call to `pick`: the failure could have
    happened **inside** `pick` (no such key in the row), and a repeated call
    would drop the log instead of the walk — that is, take away exactly the line
    by which the trouble is found.
    """
    try:
        return str(pick(row))
    except Exception:
        return '?'