"""Error fingerprint: a stable key from changing text.

Search: error fingerprint, dedupe identical errors in the journal, stable key from changing error text, same error every second counted once
Documentation: journal

A broken loop produces the same error every second. A line per occurrence —
tens of thousands of identical records per night and a table where nothing can be
found. So there is one line per fingerprint, and repeats are counted by a counter.

## ⚠⚠ Why changing pieces are struck out

Error text almost never repeats verbatim: it carries a task number, a session uuid,
an object address in memory. Compute the fingerprint on the text as is — and "task
5219 not found" and "task 5220 not found" become different errors, and the repeat
counter loses its meaning: instead of one line the journal piles up a line per task.

So uuids, addresses (`0x7f…`) and numbers of three or more digits are struck out of
the text. Two digits are kept on purpose: "code 42" and "code 43" are most often
genuinely different errors, while "task 5219" and "task 5220" are one.

## ⚠ First line only

The logger often receives text with a traceback glued on, and its addresses would
spread identical errors across different lines. We take the first line: it is what
a human reads in the list.
"""

import hashlib
import re

# Length of the text taking part in the fingerprint. The same as the message column
# usually stores: no point computing the fingerprint on what the database will not hold.
JOURNAL_KEY_MESSAGE_MAX = 2000

# What we strike out: changing pieces — see ⚠⚠ in the header.
JOURNAL_KEY_VARIABLE = (
    # a whole uuid
    re.compile(r'\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b',
               re.I),
    # memory addresses (`at 0x7f…`)
    re.compile(r'\b0x[0-9a-f]+\b', re.I),
    # numbers of three or more digits: ids, ports, milliseconds
    re.compile(r'\b\d{3,}\b'),
)


def journal_key(*parts: str, message: str = '') -> str:
    """Fingerprint of "the very same error" — a repeat finds its line by it.

    Search: fingerprint of the very same error, error key with ids and uuids struck out, repeat finds its journal line by this key

    Args:
        parts: what distinguishes errors besides the text: process, logger name, site.
            Taken as is, without striking out: these are keys, not prose.
        message: error text. Changing pieces are struck out of it, and only the first
            line is taken.

    Returns:
        32 hexadecimal characters (md5).

    ⚠ `md5` here is not about resistance: the fingerprint neither signs nor hides,
    it only folds the identical into one key. Chosen for length — 32 characters fit
    a short indexed column.
    """
    head = str(message or '').strip().split('\n', 1)[0]
    for pattern in JOURNAL_KEY_VARIABLE:
        head = pattern.sub('#', head)

    raw = '|'.join([*(str(one or '') for one in parts),
                    head[:JOURNAL_KEY_MESSAGE_MAX]])

    return hashlib.md5(raw.encode('utf-8', errors='ignore')).hexdigest()
