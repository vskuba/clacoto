"""Pass mark in shared memory: whether it is time for this unit, and "already visited".

Search: pass mark in shared memory, whether it is time for this unit, already visited flag in redis for a round
Documentation: round_runner

A round wakes up often, but the thing is done rarely: the tick is a minute, while
a unit must be walked once every half hour. The gap between "how often we wake up"
and "how often we go" is kept by a mark with its own term: set — meaning visited,
and while it lives, this unit is not due.

## ⚠ The term of the mark **is** the setting

We store no separate "when it may go again": the mark is laid with a hold equal to
the round term, and it goes out by itself. So an edit of the setting takes effect
without a restart.

⚠ But self-expiry alone is not enough: a mark set at the old term would hold the
old term to the end — a person corrected the hour by three minutes, and the round
"holds" for another forty (live example: editing `template_every` on the panel,
while the "pass in 41 min" counter still stands at the old). So the mark keeps
**its term as its value**, and `due` and `left` with an `every` argument compare
it with the setting today: the term is measured from the pass, not from the day
the mark was set. Corrected 60 to 3 — if the last pass was further than three
minutes ago, the round goes at the nearest tick; corrected 3 to 60 — the next pass
is pushed to an hour from it. We cannot re-set the Redis key hold, so when the
term grows the mark lives out the old one and goes out — that is one pass ahead of
the new tempo, no more: the next tick marks the new term.

Without `every` both functions answer the old way — "is there a mark?": the layer
does not know whether it is a setting or a constant, and has no right to guess.

## ⚠⚠ The mark is set **before** the work, not after

The work takes minutes — model calls, a browser tab, walking pages. If we marked
after, a neighbouring tick could start a second such on top of the first. The cost
of an error in this direction is a missed pass; in the other direction — double
work, and for activities that go outside, suspicion from a foreign service too.

## ⚠ Doubt is resolved by inaction — but the round resolves it

Shared memory may be unavailable. If the read failed, by default we answer "not
due": an extra pass costs the work (model calls, a browser tab), a missed one only
delay. Where the cost of errors is asymmetric, doubt is resolved by silence.

⚠⚠ The default is not a rule: whoever has the cost flipped says `unknown=True`.
The layer does not know what is dearer and has no right to guess; details and a
live case — in the docstring of `round_slot_due`.

If setting failed — we say it in the log and go on: the pass matters more than the
mark. If releasing failed — we keep silent altogether, the mark will go out by its
term anyway.

## How it differs from `round_mem.py`

| | `round_slot` | `round_mem` |
|---|---|---|
| where it lives | shared memory (Redis) | a dict in the memory of the process |
| survives a restart | yes | no |
| visible to neighbouring processes | yes | no |
| price of the question | a request to Redis | a comparison of two numbers |

The choice is not about taste: if a pass is dear and cannot be repeated after a
shift restart — the slot. If a restart costs one extra pass and erring there is
safe — the memory of the process.
"""

from clacoto_tools.logging_.logging_ import logger_info
from clacoto_tools.redis_.redis_ import redis_conn_get

from clacoto_tools.round_.round_ import round_prefix

# The unit mark in the key template. ⚠ One for the layer: a template with a foreign
# mark would silently remain a key with curly braces inside — that is, one shared
# slot for all units, and the round would go to one of them instead of all.
ROUND_SLOT_MARK = '{id}'

# Floor of the hold. Shared memory does not accept a zero term — the mark would not
# be set at all, and the round would go every tick.
ROUND_SLOT_EVERY_MIN = 1


def round_slot_key(key: str, unit=None) -> str:
    """Ready mark key: template plus walked unit.

    Search: ready mark key for a unit, redis key of a round slot, template plus the walked unit

    Args:
        key: the key whole, or a template with the `{id}` mark.
        unit: the walked unit (site number, account, device). `None` — the key is
            already ready.

    Returns:
        The key string.

    ⚠ The mark is substituted only if it is in the template: a key without a mark
    is the lawful case "one slot for the whole installation" (so go the cleaners
    and reconciliations, which have no walked units at all).
    """
    text = str(key)

    return text.replace(ROUND_SLOT_MARK, str(unit)) if unit is not None else text


def round_slot_due(key: str, unit=None, what: str = '',
                   unknown: bool = False, every: float | None = None) -> bool:
    """Whether it is time to go for this unit; no mark yet — time to go.

    Search: is it time to go for this unit, no mark yet means time to go, slot due check of a round

    Args:
        key: the key or a template with `{id}`.
        unit: the walked unit; `None` — the key is ready.
        what: whose slot — in words, for the log ("the mailing", "the panel").
        unknown: what to answer if asking failed. By default "not due" — see below.
        every: the round term **now**, in seconds. With it an edit of the setting
            is visible at once: the term is measured from the pass, not from the
            hold of the mark (see the file header). Without it — the former "is
            there a mark?".

    Returns:
        `True` — time to go; `False` — the mark lives.

    ⚠⚠ **The side of the decision on failure is the caller's argument, not a rule
    of the layer**, and this is the same thought as `unknown` in `round_day.py`:
    the layer does not know what is dearer. The default stands on "not due",
    because that is how most are: an extra pass pays with model calls and a browser
    tab, a missed one only with delay.

    ⚠ But sometimes it is exactly the other way round, and then the argument is
    required. Reading someone else's correspondence: a missed pass means the
    message will lie until the next round, — **and a person notices this** ("she
    does not answer"); an extra one costs forty seconds, which nobody notices.
    There `unknown=True`, and writing it as an argument is more honest than keeping
    a copy of the function nearby with a flipped `return`.
    """
    try:
        slot = round_slot_key(key, unit)
        mark = redis_conn_get().get(slot)
        if mark is None:
            return True

        if every is None:
            return False

        # What has passed since the pass — the hold minus the living remainder;
        # time to go when it has reached the **current** term. Marks of the former
        # layer carried `'1'`: the hold comes out zero and the answer — "the mark
        # lives", that is, exactly the former behaviour on keys set before this
        # edit.
        left = int(redis_conn_get().ttl(slot))
        was = int(mark)
    except Exception as e:
        logger_info(f'[{round_prefix()}] mark {what} could not be read: {e}')

        return bool(unknown)

    if left == -2:                      # the key went out between the two questions
        return True
    if left < 0:                        # a key without a term — the layer sets none
        return False

    return was - int(every) >= left


def round_slot_left(key: str, unit=None, what: str = '',
                    every: float | None = None) -> int:
    """How many seconds until the next pass of this unit. `0` — may go now.

    Search: seconds until the next pass of this unit, how long the slot is held, wait time to the next walk

    Args:
        key: the key or a template with `{id}`.
        unit: the walked unit; `None` — the key is ready.
        what: whose slot — in words, for the log ("invitations", "answers").
        every: the round term **now**, in seconds; with it the counter is honest
            right after an edit of the setting (`round_slot_due`). Without it —
            the former "how long until the key goes out".

    Returns:
        int: seconds until the mark goes out. `0` — no mark, the round will take
        the unit at the nearest tick. `-1` — asking did not work out.

    ⚠ **This is not `round_slot_due` with another answer.** That one answers "yes
    or no" and on a shared-memory failure keeps silent towards "not due" — there
    an extra pass costs more than a missed one. Here the answer is a number of
    seconds, and the side of the error is its own: `-1`, "the term must not lie".
    Two different questions — two functions with names, not one with a flag.

    ⚠⚠ **Created because it was written in copies, and the copies broke.** Two
    rounds of a neighbouring project kept it at their own word for word, and both
    substituted the unit into the key themselves — `KEY.format(site_id=…)` on a
    template with the `{id}` mark. `.format` threw `KeyError`, its `except`
    swallowed it, and the "next pass in N" counter silently answered "asking did
    not work out" on a live mark with a term of 1767 seconds. The page showed no
    term for months, and it looked like "no data", not like a breakdown.

    The cure is not to fix both, but to leave no place to substitute the key by
    hand: here it is done by `round_slot_key`, and its mark is the one for the
    whole layer (`ROUND_SLOT_MARK`).
    """
    try:
        slot = round_slot_key(key, unit)
        left = int(redis_conn_get().ttl(slot))

        if every is not None and left > 0:
            # The same recount as in `round_slot_due`: the term from the pass, not
            # from the hold of the key. `due` and `left` count the same way — page
            # and round do not drift apart (the graph-clash that happened twice in
            # this project).
            left -= max(0, int(redis_conn_get().get(slot)) - int(every))
    except Exception as e:
        logger_info(f'[{round_prefix()}] slot term {what} could not be asked: {e}')

        return -1

    # `-2` — no key, `-1` — the key is there but without a term. The first means
    # "time to go", the second we cannot set (we set only `setex`), but answering
    # it with a term is still not allowed.
    return 0 if left == -2 else max(0, left)


def round_slot_mark(key: str, unit=None, every: float = 0,
                    what: str = '') -> None:
    """Marks the pass: for the next `every` seconds nothing may come here.

    Search: mark the pass in shared memory, hold the slot for the next N seconds, remember that this unit was walked

    Args:
        key: the key or a template with `{id}`.
        unit: the walked unit; `None` — the key is ready.
        every: the term in seconds — it is also the hold of the mark **and its
            value**: by it `due` and `left` recount the term when the setting is
            corrected (see the file header).
        what: whose slot — in words, for the log.

    ⚠ Zero is raised to a second: shared memory does not accept a zero hold, the
    mark would not be set at all — and the round would go every tick, that is, the
    "zero" setting would mean exactly the opposite of what was meant.
    """
    try:
        held = max(ROUND_SLOT_EVERY_MIN, int(every or 0))
        redis_conn_get().setex(round_slot_key(key, unit), held, str(held))
    except Exception as e:
        logger_info(f'[{round_prefix()}] mark {what} could not be set: {e}')


def round_slot_release(key: str, unit=None, what: str = '') -> None:
    """Releases the mark: the pass did not happen — and there is nothing to hold the slot for.

    Search: release the slot mark, the pass did not happen let it go, free the round slot after a failure

    Args:
        key: the key or a template with `{id}`.
        unit: the walked unit; `None` — the key is ready.
        what: whose slot — in words, for the log.

    Needed where the gate is already passed and the mark is set, but the work did
    not happen for a reason that will pass by itself (nothing to do, nobody online).
    Holding the slot in this case means waiting half an hour for nothing.

    ⚠ The failure is swallowed silently: the mark will go out by its term itself,
    and dropping the walk of the remaining units over an uncleared key — a
    noticeably higher price.
    """
    try:
        redis_conn_get().delete(round_slot_key(key, unit))
    except Exception as e:
        logger_info(f'[{round_prefix()}] mark {what} could not be released: {e}')