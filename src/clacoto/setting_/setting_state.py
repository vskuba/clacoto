"""
Round-schedule state on top of `setting_`: JSON with defaults and `dynamic=1`.

Search: json state on top of settings, round state between ticks, dynamic state not shown as a setting

Everything a round remembers between ticks (a search schedule: whether the thing
is active, shifts, the last run and why it did not happen) lives in one `setting`
row. Bare `setting_get` is silent about this: the value is a string, every domain
spreads the defaults by hand, `dynamic=1` gets forgotten — and human-facing state
crawls onto the "Settings → Values" page as if it were a setting.

Here the trick is done once: read → parse JSON (say it in words if it is not
JSON) → top up with defaults → return a dict; a patch goes on top of the state,
the write carries `dynamic=1`. Rounds keep their own work: what a day and a shift
mean, what counts as state — that is the domain, not the layer.
"""
import argparse
import asyncio
import json
import sys
from pathlib import Path

if __package__ in (None, ''):
    _here = str(Path(__file__).resolve().parent)
    sys.path[:] = [item for item in sys.path if item not in ('', '.', _here)]
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
    import clacoto_path  # noqa: F401,E402  — lays out hooks/, scripts/ and src/ on the path itself

from clacoto.setting_.setting_ import setting_get, setting_set, setting_delete


async def setting_state(key: str, defaults: dict | None = None) -> dict:
    """State of a key: parsed JSON on top of defaults.

    Search: read the json state with defaults, parsed state dict of a key, state merged over defaults

    Args:
        key: the row key in `setting`.
        defaults: what is missing from the row; no row — they are the whole answer.

    Returns:
        The merged dict (the database value on top of defaults, key by key).

    Raises:
        ValueError: the row holds a non-object JSON (or not an object at all).
    """
    raw = await setting_get(key, '')
    if not raw:
        return dict(defaults or {})
    try:
        saved = json.loads(raw)
    except (TypeError, ValueError):
        raise ValueError(f'setting {key!r} value is not JSON: {raw[:80]!r}')
    if not isinstance(saved, dict):
        raise ValueError(f'setting {key!r} value is not a JSON object '
                         f'but {type(saved).__name__}')
    return {**(defaults or {}), **saved}


async def setting_state_patch(key: str, patch: dict,
                              defaults: dict | None = None) -> dict:
    """Edit the state by key: read → topped up with the patch → written with dynamic=1.

    Search: patch the json state of a key, update part of the stored state, write state with dynamic flag

    Returns the resulting state — a round's step should not re-read what it has
    just put.

    Args:
        key: the row key.
        patch: what to overwrite (intersects the defaults without touching other keys).
        defaults: defaults for missing keys (see `setting_state`).

    Returns:
        The resulting state after the edit.
    """
    state = await setting_state(key, defaults)
    state.update(patch)
    await setting_set(key, json.dumps(state, ensure_ascii=False), dynamic=1)
    return state


async def setting_state_clear(key: str) -> None:
    """Take the state off the shelf: the row removed — the round lives by defaults again.

    Search: delete the state row, reset the state to defaults, take the state off the shelf
    """
    await setting_delete(key)


if __name__ == '__main__':
    ap = argparse.ArgumentParser(
        description='JSON state in setting: read / patch (dynamic=1). '
                    'From the host the database is visible on the published port — '
                    'MYSQL_HOST/MYSQL_PORT are named by the caller.')
    ap.add_argument('command', choices=['read', 'patch', 'clear'])
    ap.add_argument('key', help='the row key in setting')
    ap.add_argument('--defaults', default='{}', help='defaults as a JSON object')
    ap.add_argument('--patch', default='{}', help='the edit as a JSON object')
    ns = ap.parse_args()
    try:
        if ns.command == 'read':
            out = asyncio.run(setting_state(ns.key, json.loads(ns.defaults)))
        elif ns.command == 'patch':
            out = asyncio.run(setting_state_patch(
                ns.key, json.loads(ns.patch), json.loads(ns.defaults)))
        else:
            out = None
            asyncio.run(setting_state_clear(ns.key))
        print(json.dumps(out, ensure_ascii=False, indent=1) if out is not None
              else 'cleared')
    except (ValueError, TypeError) as err:
        raise SystemExit(f'error: {err}')
