"""A «key→value» table snapshot and the diff against the previous visit.

Search: key value table snapshot with diff, compare against the previous visit, what changed since yesterday
Documentation: file_snap

Network watching lives on comparisons: the SOA serial yesterday and today, a set of PTR
names at the front, page hashes. By hand it is the same every time: take a snapshot,
read the old one, break «what moved / appeared / disappeared» apart by hand —
and every time there is a chance to mix up from memory («last time widget had
2015101325, I think»). Here the memory — a file: one call lays down a snapshot, the second
takes one and answers with the diff right away. The format — a flat dict of strings; for a nested
store there is `setting_/setting_state`, here — exactly a table.

## What is here

* `file_snap_save` — lay the table into a file (atomically, with a timestamp);
* `file_snap_diff` — take a new one and answer what moved since the last time;
* `file_snap_load` — just the last snapshot.

⚠ The diff counts changes only over the keys of both tables; a key gone from the
new one — is `removed`, not «changed to empty» — tell them apart consciously.
"""
import json
import os
import tempfile
from datetime import datetime, timezone


def file_snap_save(path: str, table: dict) -> dict:
    """Lay the table down as a snapshot: atomically, the previous copy — beside it as .bak.

    Search: save the table as a snapshot atomically, keep the previous copy as bak, lay down today's snapshot

    Args:
        path: the snapshot file (JSON).
        table: a flat dict «key → value-string».

    Returns:
        {'ok': bool, 'path': …, 'count': int, 'saved_at': ISO,
         'error': in words (empty on success)}
    """
    tmp = ''                     # the error branch reads it: makedirs may fall before mkstemp
    try:
        os.makedirs(os.path.dirname(os.path.abspath(path)) or '.', exist_ok=True)
        if os.path.exists(path):
            _snap_bak(path)
        fd, tmp = tempfile.mkstemp(dir=os.path.dirname(os.path.abspath(path)),
                                   suffix='.tmp')
        with os.fdopen(fd, 'w', encoding='utf-8') as f:
            json.dump({'saved_at': datetime.now(timezone.utc)
                       .strftime('%Y-%m-%dT%H:%M:%SZ'),
                       'table': {k: str(v) for k, v in table.items()}},
                      f, ensure_ascii=False, indent=1)
        os.replace(tmp, path)
        return {'ok': True, 'path': path, 'count': len(table),
                'saved_at': datetime.now(timezone.utc)
                .strftime('%Y-%m-%dT%H:%M:%SZ'), 'error': ''}
    except OSError as e:
        if os.path.exists(tmp):
            os.unlink(tmp)
        return {'ok': False, 'path': path, 'count': 0, 'saved_at': '',
                'error': f'{type(e).__name__}: {e}'}


def file_snap_diff(path: str, table: dict, *, save: bool = True) -> dict:
    """Take the table and answer with the diff against the last snapshot.

    Search: diff the table against the last snapshot, what appeared and disappeared since last time, added removed keys of a snapshot

    Args:
        path: the snapshot file; no file — the first snapshot, an empty diff.
        table: the new table.
        save: lay the new snapshot after the comparison (otherwise — only the check).

    Returns:
        {'ok': bool, 'first': no previous snapshot,
         'changed': {key: {'was', 'now'}}, 'added': {key: value},
         'removed': {key: the former}, 'same': int,
         'prev_saved_at': ISO|'', 'saved_at': ISO|'' (if save),
         'error': in words}
    """
    prev = file_snap_load(path)
    if prev['error']:
        return {'ok': False, 'first': False, 'changed': {},
                'added': {}, 'removed': {}, 'same': 0,
                'prev_saved_at': prev['saved_at'], 'saved_at': '',
                'error': prev['error']}
    if prev['table'] is None:
        saved = file_snap_save(path, table) if save else \
            {'ok': True, 'saved_at': '', 'error': ''}
        return {'ok': saved['ok'], 'first': True, 'changed': {},
                'added': {}, 'removed': {}, 'same': 0,
                'prev_saved_at': '',
                'saved_at': saved['saved_at'] if saved['ok'] else '',
                'error': saved['error']}
    old = prev['table']
    new = {k: str(v) for k, v in table.items()}
    changed = {k: {'was': old[k], 'now': new[k]}
               for k in old.keys() & new.keys() if old[k] != new[k]}
    added = {k: v for k, v in new.items() if k not in old}
    removed = {k: v for k, v in old.items() if k not in new}
    same = sum(1 for k in old.keys() & new.keys() if old[k] == new[k])
    saved = file_snap_save(path, table) if save else \
        {'ok': True, 'saved_at': '', 'error': ''}
    return {'ok': saved['ok'], 'first': False, 'changed': changed, 'added': added,
            'removed': removed, 'same': same,
            'prev_saved_at': prev['saved_at'],
            'saved_at': saved['saved_at'] if saved['ok'] else '',
            'error': saved['error']}


def file_snap_load(path: str) -> dict:
    """The last snapshot: {'table': dict|None, 'saved_at': ISO|'', 'error'}.

    Search: read the last snapshot, saved at and table from the file, previous snapshot contents

    No file — table None without an error (the first visit is not a breakage).
    """
    try:
        with open(path, encoding='utf-8') as f:
            js = json.load(f)
        if not isinstance(js, dict):
            return {'table': None, 'saved_at': '',
                    'error': 'ValueError: snapshot is not an object'}
        table = js.get('table')
        if not isinstance(table, dict):
            return {'table': None, 'saved_at': js.get('saved_at', ''),
                    'error': 'ValueError: snapshot table is not an object'}
        return {'table': table, 'saved_at': js.get('saved_at', ''), 'error': ''}
    except FileNotFoundError:
        return {'table': None, 'saved_at': '', 'error': ''}
    except (OSError, ValueError) as e:
        return {'table': None, 'saved_at': '',
                'error': f'{type(e).__name__}: {e}'}


def _snap_bak(path: str) -> None:
    """The previous snapshot — into .bak; a corrupted file must not remain the only one."""
    try:
        os.replace(path, path + '.bak')
    except OSError:
        pass


if __name__ == '__main__':
    import argparse

    _P = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    _P.add_argument('cmd', choices=('show', 'diff'))
    _P.add_argument('path')
    _P.add_argument('--json', help='the new table as a JSON file (for diff)')
    _C = _P.parse_args()
    if _C.cmd == 'show':
        _got = file_snap_load(_C.path)
        for _k, _v in sorted((_got['table'] or {}).items()):
            print(f'{_k:<32} {_v}')
        print(f'saved_at={_got["saved_at"]} err={_got["error"]}')
        _res = {'ok': not _got['error']}
    else:
        _table = json.load(open(_C.json, encoding='utf-8')) if _C.json else {}
        _res = file_snap_diff(_C.path, _table)
        print(f"first={_res['first']} moved={len(_res['changed'])} "
              f"new={len(_res['added'])} gone={len(_res['removed'])} "
              f"same={_res['same']} (was from {_res['prev_saved_at']})")
        for _k, _c in _res['changed'].items():
            print(f'  ~ {_k}: {_c["was"]} -> {_c["now"]}')
    raise SystemExit(0 if _res.get('ok') else 1)