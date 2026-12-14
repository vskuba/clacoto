"""Tests of the Drive walk: id parsing, folder search, walking with paths and grouping — offline.

The Drive is a stand-in: `google_drive_list` reads a flat table of entries, understanding
`name =`, `mimeType` and `'id' in parents` the way live Drive does; `google_drive_file`
is always replaced — the network is never touched at any entrance. The walk's decisions
are checked: what counts as an "id", the order of passes, and the depth ceiling.
"""
import asyncio
import re

import clacoto.google_drive_.google_drive_walk as gw
from clacoto.google_drive_.google_drive_ import GOOGLE_DRIVE_FOLDER_MIME
from clacoto.google_drive_.google_drive_walk import (google_drive_find, google_drive_folder,
                                            google_drive_id_of, google_drive_walk,
                                            google_drive_walk_groups)

ID = '1TfgC8S7abcDEF-ghIJ'          # 21 characters: matches the id formula
FOLDER = GOOGLE_DRIVE_FOLDER_MIME


# ————— the stand-in Drive —————


def _rec(rid, name, parent=(), folder=False):
    """A Drive-shaped entry: id, name, parents; `folder=True` — the folder type."""
    return {'id': rid, 'name': name, 'mimeType': FOLDER if folder else 'image/png',
            'parents': [parent] if isinstance(parent, str) else list(parent)}


def _fake_drive(monkeypatch, records, files=None, calls=None):
    """The door replacement: `list` filters `records` by the `q` condition, `file` takes from `files`."""
    calls = calls if calls is not None else []

    async def fake_list(query, fields='', key_path='', order_by='name_natural', pages_max=50):
        calls.append({'kind': 'list', 'q': query, 'order_by': order_by})
        want_name = re.search(r"name = '([^']*)'", query)
        want_parent = re.search(r"'([^']*)' in parents", query)
        folders_only = f"mimeType = '{FOLDER}'" in query
        out = []
        for row in records:
            if want_name and row['name'] != want_name.group(1):
                continue
            if folders_only and row['mimeType'] != FOLDER:
                continue
            if want_parent and want_parent.group(1) not in row['parents']:
                continue
            out.append(dict(row))
        return out

    async def fake_file(file_id, fields='', key_path=''):
        calls.append({'kind': 'file', 'q': file_id})
        return dict((files or {}).get(file_id, {}))      # 404 is legitimate: {}

    monkeypatch.setattr(gw, 'google_drive_list', fake_list)
    monkeypatch.setattr(gw, 'google_drive_file', fake_file)
    return calls


def _lists(calls):
    return [c for c in calls if c['kind'] == 'list']


def _files_asked(calls):
    return [c['q'] for c in calls if c['kind'] == 'file']


# ————— the id from what a human brought —————


def test_id_of_plain_id_passes_through():
    """Long Latin run without spaces is an id, returned as is."""
    assert google_drive_id_of(ID) == ID


def test_id_of_name_is_not_id():
    """A folder name is not an id: with a space, a dot, or short."""
    for ref in ('Photo Archive', 'korosteleva.yekaterina', 'short-1', ''):
        assert google_drive_id_of(ref) == '', ref


def test_id_of_id_is_trimmed():
    """Copy-paste with fields: edge spaces do not bother the id."""
    assert google_drive_id_of(f'  {ID}\n') == ID


def test_id_of_folder_url():
    """Link `.../folders/<id>?usp=drive_link` — the id comes out of it, params do not matter."""
    assert google_drive_id_of(f'https://drive.google.com/drive/folders/{ID}?usp=drive_link') == ID


def test_id_of_file_url_and_uc_url():
    """`/file/d/<id>/edit` and `uc?id=<id>` — the same ids wherever they sit."""
    assert google_drive_id_of(f'https://drive.google.com/file/d/{ID}/edit') == ID
    assert google_drive_id_of(f'https://drive.google.com/u/0/uc?id={ID}&export=download') == ID


def test_id_of_url_with_short_id_yields_nothing():
    """A short link tail fails the id formula — not an id, no reason to ask Drive."""
    assert google_drive_id_of('https://drive.google.com/drive/folders/short123') == ''


def test_id_of_usercontent_thumb_url():
    """`lh3.../d/<id>=s400` — a preview URL; the id is cut out before the suffix."""
    assert google_drive_id_of(f'https://lh3.googleusercontent.com/d/{ID}=s400') == ID


# ————— search by name —————


def test_find_rejects_apostrophe_before_any_request():
    """An apostrophe in the name breaks the Drive condition — refused at once, not an ugly `q`."""
    try:
        asyncio.run(google_drive_find("Anna's photos"))
        raise AssertionError('RuntimeError expected')
    except RuntimeError as err:
        assert 'apostrophe' in str(err)


def test_find_builds_exact_query_oldest_first(monkeypatch):
    """Exact name, live files, `createdTime` order — the oldest namesake first."""
    calls = _fake_drive(monkeypatch, [_rec('a', 'Project Photos', 'root', folder=True)])
    out = asyncio.run(google_drive_find('Project Photos'))
    assert [r['id'] for r in out] == ['a']
    entry, = calls
    assert "name = 'Project Photos'" in entry['q'] and 'trashed = false' in entry['q']
    assert entry['order_by'] == 'createdTime'


def test_find_folders_only_and_parent_clauses(monkeypatch):
    """Folders only and inside the given one — both caveats in the condition, file namesakes pass by."""
    calls = _fake_drive(monkeypatch, [_rec('f', 'X', 'P', folder=True),
                                      _rec('i', 'X', 'P'),
                                      _rec('e', 'X', 'other', folder=True)])
    out = asyncio.run(google_drive_find('X', parent='P', folders_only=True))
    assert [r['id'] for r in out] == ['f']
    assert f"mimeType = '{FOLDER}'" in calls[0]['q']
    assert "'P' in parents" in calls[0]['q']


def test_find_returns_all_twins(monkeypatch):
    """All namesakes come back — silently picking one would be worse."""
    _fake_drive(monkeypatch, [_rec('f1', 'Photos', 'a', folder=True),
                              _rec('f2', 'Photos', 'b', folder=True)])
    assert [r['id'] for r in asyncio.run(google_drive_find('Photos', folders_only=True))] == \
        ['f1', 'f2']


# ————— the folder by name/id/link —————


def test_folder_by_id_takes_row_without_searching(monkeypatch):
    """A copied id: one question to Drive, name search is not touched."""
    calls = _fake_drive(monkeypatch, [], files={ID: _rec(ID, 'Target', 'root', folder=True)})
    out = asyncio.run(google_drive_folder(ID))
    assert [r['id'] for r in out] == [ID]
    assert _files_asked(calls) == [ID]
    assert _lists(calls) == []                         # not a single `files.list`


def test_folder_url_resolves_to_id_row(monkeypatch):
    """A link from the address bar — the same path: Drive is asked by the id from the link."""
    calls = _fake_drive(monkeypatch, [], files={ID: _rec(ID, 'T', 'r', folder=True)})
    out = asyncio.run(google_drive_folder(f'https://drive.google.com/drive/folders/{ID}'))
    assert _files_asked(calls) == [ID] and out[0]['id'] == ID


def test_folder_id_of_a_file_is_not_a_folder(monkeypatch):
    """The id points at a file, not a folder — it must not count as a folder."""
    calls = _fake_drive(monkeypatch, [], files={ID: _rec(ID, 'x.png')})
    assert asyncio.run(google_drive_folder(ID)) == []
    assert _lists(calls)                               # it fell through to name search — and came up empty


def test_folder_id_in_wrong_parent_not_accepted(monkeypatch):
    """`parent` narrows the id too: a folder with the right id but elsewhere — no match."""
    calls = _fake_drive(monkeypatch, [], files={ID: _rec(ID, 'T', 'elsewhere', folder=True)})
    assert asyncio.run(google_drive_folder(ID, parent='mine')) == []
    assert _files_asked(calls) == [ID]                 # asked, but not accepted


def test_folder_exact_name_single_query(monkeypatch):
    """The name hit by exact search — the forgiving walk over all folders never starts."""
    calls = _fake_drive(monkeypatch, [_rec('a', 'Project Photos', 'r', folder=True)])
    out = asyncio.run(google_drive_folder('Project Photos'))
    assert [r['id'] for r in out] == ['a']
    assert len(_lists(calls)) == 1 and "name = 'Project Photos'" in calls[0]['q']


def test_folder_apostrophe_skips_exact_query(monkeypatch):
    """A name with an apostrophe: no exact query is built at all — only the forgiving walk."""
    calls = _fake_drive(monkeypatch, [_rec('a', "Anna's gallery", 'r', folder=True)])
    out = asyncio.run(google_drive_folder("Anna's gallery"))
    assert [r['id'] for r in out] == ['a']
    assert len(_lists(calls)) == 1
    assert "name = '" not in calls[0]['q']             # the name never entered the Drive condition


def test_folder_forgives_padded_name(monkeypatch):
    """A live miss: folder ` korosteleva_yekaterina` with a leading space — asked without it, found."""
    _fake_drive(monkeypatch, [_rec('a', ' korosteleva_yekaterina', 'r', folder=True)])
    out = asyncio.run(google_drive_folder('korosteleva_yekaterina'))
    assert [r['id'] for r in out] == ['a']


def test_folder_blank_ref_is_empty_without_requests(monkeypatch):
    """Empty input — empty output, Drive is not asked at all."""
    calls = _fake_drive(monkeypatch, [_rec('a', 'X', 'r', folder=True)])
    assert asyncio.run(google_drive_folder('  ')) == []
    assert calls == []


# ————— the tree walk —————


def test_walk_collects_files_with_paths_depth_first(monkeypatch):
    """Leaves with paths from the entry point, folders stay out of the list, entry fields intact."""
    _fake_drive(monkeypatch, [_rec('r1', 'root.png', 'root'),
                              _rec('A', 'photo', 'root', folder=True),
                              _rec('a1', 'd.png', 'A'),
                              _rec('B', 'public', 'A', folder=True),
                              _rec('b1', 'x.jpg', 'B')])
    out = asyncio.run(google_drive_walk('root'))
    assert [r['path'] for r in out] == ['root.png', 'photo/d.png', 'photo/public/x.jpg']
    assert all(r['mimeType'] != FOLDER for r in out)
    assert out[1]['id'] == 'a1'                        # the entry carries its original fields + path


def test_walk_depth_guard_stops_recursion(monkeypatch):
    """Depth ceiling: current-level files are collected, deeper — we do not go."""
    _fake_drive(monkeypatch, [_rec('A', 'one', 'root', folder=True),
                              _rec('a1', 'g.jpg', 'A'),
                              _rec('B', 'two', 'A', folder=True),
                              _rec('b1', 'deep.png', 'B')])
    out = asyncio.run(google_drive_walk('root', depth_max=2))
    assert [r['path'] for r in out] == ['one/g.jpg']   # deep.png is past the ceiling — invisible


def test_walk_of_empty_folder_is_empty_list(monkeypatch):
    """An empty folder (and an unshared one) — an empty list, no exception."""
    _fake_drive(monkeypatch, [])
    assert asyncio.run(google_drive_walk('nothing')) == []


def test_walk_groups_key_by_folder_path(monkeypatch):
    """Grouping: entry-point files go under '', the rest by parent folder."""
    _fake_drive(monkeypatch, [_rec('r1', 'root.png', 'root'),
                              _rec('A', 'photo', 'root', folder=True),
                              _rec('a1', 'd.png', 'A'),
                              _rec('a2', 'i.jpg', 'A')])
    groups = asyncio.run(google_drive_walk_groups('root'))
    assert [r['id'] for r in groups['']] == ['r1']
    assert [r['id'] for r in groups['photo']] == ['a1', 'a2']


def test_walk_query_asks_only_live_children(monkeypatch):
    """Every level — the condition `'id' in parents and trashed = false`."""
    calls = _fake_drive(monkeypatch, [_rec('A', 'f', 'root', folder=True),
                                      _rec('a1', 'g.png', 'A')])
    asyncio.run(google_drive_walk('root'))
    assert len(_lists(calls)) == 2                     # root and A; nothing deeper
    assert all('in parents and trashed = false' in c['q'] for c in _lists(calls))


def test_find_and_walk_use_same_list_entry(monkeypatch):
    """`find` is the same `list` with an exact name; the walk has no duplicated door."""
    calls = _fake_drive(monkeypatch, [_rec('a', 'Photos', 'r', folder=True),
                                      _rec('b', 'Photo', 'r', folder=True)])
    out = asyncio.run(google_drive_find('Photos'))
    assert [r['id'] for r in out] == ['a']             # exact match, a prefix passes by
    assert calls[0]['q'] == "name = 'Photos' and trashed = false"
