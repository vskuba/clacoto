"""A registry of what was done, by key: a jsonl journal, the last row is the key's face.

Search: journal of what was published by key, jsonl ledger of account actions, last row is the face of the key
Documentation: web_signup_flow

Publications on other people's platforms and accounts set up require memory: after any
breakage the state "published / under moderation / rebuffed" is restored from logs at
random — while a registry is cross-checked in a minute. The key is a string at the caller's
choice (`vidhuky.com`, `marker.org.ua#review-123`); the fields are a dict, any kind: the
platform itself dictates what it reports with.

The journal is **append-only**: there are no row edits, every change is a new row with the
key's full face (the old face + fresh fields). The price — the file grows; the gain — a
half journal reads to the end, a torn last row does not hide the past.

## What is here

* `web_ledger_put` — an upsert of a key: its last row + new fields;
* `web_ledger_get` — the key's face (or the whole journal as a list, `all_rows`).
"""
import json
import sys
from datetime import datetime, timezone


def web_ledger_put(path: str, key: str, fields: dict | None = None) -> dict:
    """Write a key into the journal: the face = the former face + fresh fields.

    Search: append a key row to the ledger, remember what was done for this key, journal the publish action

    Args:
        path: the journal file (`.jsonl`); if absent, it gets created.
        key: the record's key, at the caller's discretion.
        fields: fresh fields; `None`/empty — just a repeat of the last face.

    Returns:
        {'ok': True, 'row': the face written (with key/seq/at)} or
        {'ok': False, 'row': {}, 'error': in words}
    """
    face = web_ledger_get(path, key=key)
    if not face['ok']:
        return face
    row = dict(face['rows'][0]) if face['rows'] else {}
    row.pop('seq', None)
    row.pop('at', None)
    row.update(fields or {})
    row['key'] = key
    row['seq'] = (face['rows'][0]['seq'] + 1) if face['rows'] else 1
    row['at'] = datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')
    try:
        with open(path, 'a', encoding='utf-8') as f:
            f.write(json.dumps(row, ensure_ascii=False) + '\n')
        return {'ok': True, 'row': row, 'error': ''}
    except OSError as e:
        return {'ok': False, 'row': {}, 'error': str(e)}


def web_ledger_get(path: str, key: str = '', all_rows: bool = False) -> dict:
    """Read the journal: each key's face (or the faces of all rows, all_rows).

    Search: read the ledger key faces, last state of each key, what was done to these keys

    Args:
        path: the journal file; no file — an empty list, not a refusal.
        key: only this key; empty — all keys.
        all_rows: True — the whole journal from old to new, without collapsing by keys.

    Returns:
        {'ok': True, 'rows': [...]}, on refusal — {'ok': False, 'rows': [],
        'error': in words}. A torn row at the journal's end is skipped silently: its
        half is not a face anyway.
    """
    try:
        with open(path, encoding='utf-8') as f:
            raw = f.read().splitlines()
    except FileNotFoundError:
        return {'ok': True, 'rows': [], 'error': ''}
    except OSError as e:
        return {'ok': False, 'rows': [], 'error': str(e)}
    rows: list = []
    for line in raw:
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if isinstance(row, dict) and 'key' in row:
            rows.append(row)
    if all_rows:
        out = rows if not key else [r for r in rows if r['key'] == key]
        return {'ok': True, 'rows': out, 'error': ''}
    last: dict = {}
    for row in rows:
        last[row['key']] = row
    out = list(last.values())
    if key:
        out = [last[key]] if key in last else []
    return {'ok': True, 'rows': out, 'error': ''}


if __name__ == '__main__':
    a = sys.argv[1:]
    if len(a) < 2:
        print('usage: python -m web_.web_ledger put FILE KEY [\'{"field":"value"}\']')
        print('       python -m web_.web_ledger get FILE [KEY] [--all]')
        raise SystemExit(2)
    if a[0] == 'put':
        body = json.loads(a[3]) if len(a) > 3 else {}
        print(web_ledger_put(a[1], a[2], body))
    else:
        print(web_ledger_get(a[1], key=a[2] if len(a) > 2 and a[2] != '--all' else '',
                             all_rows='--all' in a))
