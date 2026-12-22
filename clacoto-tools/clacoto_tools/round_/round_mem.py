"""Pace in process memory: when this key was visited last.

Search: pace in process memory, when this key was visited last, how often we go not how often we wake
Documentation: round_runner

The cheapest way to separate "how often we wake up" from "how often we go": a
`{key: time}` dict and a comparison of two numbers. No request, no network, no
failure to handle.

## ⚠ What we pay: a restart forgets the pace

The dict lives in the memory of the process. A new shift came up — it is empty,
and the very first tick thinks it is time to go for everyone. For activities
where an extra pass costs one extra row or one extra request, this is the right
trade: simplicity against precision at the shift boundary. Where an extra pass
costs a letter to a living person or a browser tab, `round_slot.py` is needed —
its mark survives a restart.

## ⚠ The key is arbitrary, and that matters more than it seems

The key is not only the walked unit: a round that runs several activities on one
unit has a pace of its own for each, and the key is composite — `(site,
table)`. One key shared by two would mean the fast activity eats the term of the
slow one, and there would be no way to explain why the letter went out twenty
minutes late.

## ⚠⚠ The mark is set before the work, for the same reason as with the slot

Sending takes seconds, and the tick can be a second long too: if we did not mark
right away, the neighbouring tick would take the same work while the first waits
for the answer. The difference from the slot is only where the mark lives — the
rule is the same one.

## The clock here is calendar, not monotonic

`time.time()`, not `time.monotonic()`: the dict survives individual passes but
not the process, and comparing its values with the monotonic clock of another
process is something we will not have to do anyway. The price of a clock
correction is one shifted pass; the price of mixing two scales in one dict is a
pass that never happens.
"""

import time


def round_mem_due(mem: dict, key, every: float) -> bool:
    """Has the pace of this key come due: at least `every` since the last pass.

    Search: is the pace of this key due, at least N since the last pass in memory, cheap in process throttle

    Args:
        mem: the pace dict — one per round, created at module level.
        key: what we mark. The walked unit, a "unit and activity" pair, an
            activity name — anything hashable.
        every: the term in seconds.

    Returns:
        `True` — time to go.

    ⚠ The first pass is always due: the key is not in the dict yet, which means
    no pass has happened yet. This is not "an error towards extra work", but the
    only correct reading of emptiness.
    """
    return time.time() - mem.get(key, 0.0) >= float(every or 0)


def round_mem_mark(mem: dict, key) -> None:
    """Remember the moment of the pass — the pace is counted from it.

    Search: remember the moment of the pass, stamp the last visit of a key, pace counted from this mark

    Args:
        mem: the same dict as in `round_mem_due`.
        key: the same key.

    ⚠ Called **before** the work, not after (see the file header).
    """
    mem[key] = time.time()