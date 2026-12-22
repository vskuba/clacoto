r"""JSON out to a human: Cyrillic strings live, not `\uXXXX`.

Search: json out to a human, cyrillic strings not escapes, print an object as readable json, CLI JSON output single document, print one JSON document to stdout
Documentation: json_out

The reverse half of `json_from_string`: that one parses text into an object, this
one hands the object back as a string. Every module CLI ends the same way — a
`json.dumps` with the same three arguments, rewritten in each `__main__` and
sometimes missing `ensure_ascii`.
"""
import json
from typing import Any


def json_out(obj: Any, indent: int = 1) -> str:
    r"""A Python object as human-readable JSON: Cyrillic as letters, dates by path.

    Search: dump an object as readable json, human readable json without unicode escapes, json with dates for a person, CLI JSON output single document, print one JSON document to stdout

    Args:
        obj: what to show — dict, list, anything serializable; Path,
            datetime and others go through `str()` rather than a refusal.
        indent: nesting indent; 0 — a single line.

    Returns:
        str: JSON text; `ensure_ascii=False` — no `\u0410` junk instead of "А".
    """
    return json.dumps(obj, ensure_ascii=False, indent=indent or None, default=str)
