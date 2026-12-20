"""Tests of the `web_ledger` registry: an append-only jsonl, a key's face, resilience to garbage.

A real file journal in tmp_path: the behaviour on broken rows and the seq sequence are
checked — that is what the journal was conceived append-only for.
"""
import json
import re

from clacoto_tools.web_ import web_ledger


# ————— the write —————

def test_put_creates_first_face_with_seq_one_and_utc_stamp(tmp_path):
    """The key's first record: seq=1, at — a UTC stamp, the key inside the face."""
    p = tmp_path / 'ledger.jsonl'
    res = web_ledger.web_ledger_put(str(p), 'vidhuky.com', {'status': 'published'})
    assert res['ok'] and res['row']['seq'] == 1
    assert re.fullmatch(r'\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z', res['row']['at'])
    assert _faces(p) == [res['row']]


def test_put_merges_old_face_and_bumps_seq(tmp_path):
    """An update — a new face = the old + fresh fields, seq +1, the old row intact."""
    p = tmp_path / 'ledger.jsonl'
    web_ledger.web_ledger_put(str(p), 'k', {'a': 1, 'b': 2})
    res = web_ledger.web_ledger_put(str(p), 'k', {'b': 3})
    assert res['row'] == {'a': 1, 'b': 3, 'key': 'k', 'seq': 2, 'at': res['row']['at']}
    assert len(_lines(p)) == 2 and _faces(p)[0]['b'] == 2


def test_put_without_fields_repeats_face_under_new_seq(tmp_path):
    """No fields — a repeat of the face: the same set, seq one higher."""
    p = tmp_path / 'ledger.jsonl'
    web_ledger.web_ledger_put(str(p), 'k', {'a': 1})
    res = web_ledger.web_ledger_put(str(p), 'k')
    assert res['row']['a'] == 1 and res['row']['seq'] == 2


def test_put_on_locked_path_reports_not_raises(tmp_path):
    """The journal is a directory: ok=False with the error in words, without an exception."""
    d = tmp_path / 'dir'
    d.mkdir()
    res = web_ledger.web_ledger_put(str(d), 'k')
    assert res['ok'] is False and res['rows'] == [] and res['error']


# ————— the read —————

def test_get_missing_file_is_empty_journal_not_error(tmp_path):
    """No journal yet — an empty list, ok=True: the first run is not exceptional."""
    res = web_ledger.web_ledger_get(str(tmp_path / 'none.jsonl'))
    assert res == {'ok': True, 'rows': [], 'error': ''}


def test_get_collapses_to_last_face_per_key(tmp_path):
    """A key's face is its last row; the row order does not affect the collapse."""
    p = tmp_path / 'ledger.jsonl'
    web_ledger.web_ledger_put(str(p), 'a', {'v': 1})
    web_ledger.web_ledger_put(str(p), 'b', {'v': 10})
    web_ledger.web_ledger_put(str(p), 'a', {'v': 2})
    rows = web_ledger.web_ledger_get(str(p))['rows']
    assert {r['key']: r['v'] for r in rows} == {'a': 2, 'b': 10}
    assert len(rows) == 2


def test_get_by_key_and_all_rows(tmp_path):
    """key filters, all_rows shows the whole journal from old to new."""
    p = tmp_path / 'ledger.jsonl'
    web_ledger.web_ledger_put(str(p), 'a', {'v': 1})
    web_ledger.web_ledger_put(str(p), 'a', {'v': 2})
    assert [r['seq'] for r in
            web_ledger.web_ledger_get(str(p), key='a', all_rows=True)['rows']] == [1, 2]
    assert len(web_ledger.web_ledger_get(str(p), key='nope')['rows']) == 0


def test_get_skips_torn_garbage_and_non_records(tmp_path):
    """Garbage does not hide the live: a torn row, an array and a dict without key — skipped."""
    p = tmp_path / 'ledger.jsonl'
    p.write_text('{"key":"a","v":1}\n'          # the live one
                 '{"name":"not the key"}\n'     # without a key
                 '[1,2,3]\n'                    # not a dict
                 '{"key":"b","seq":1',          # torn
                 encoding='utf-8')
    rows = web_ledger.web_ledger_get(str(p))['rows']
    assert rows == [{'key': 'a', 'v': 1}]


def test_get_on_directory_reports_not_raises(tmp_path):
    """The path is a directory: ok=False in words, rows empty — the journal must not drop the walk."""
    d = tmp_path / 'dir'
    d.mkdir()
    res = web_ledger.web_ledger_get(str(d))
    assert res['ok'] is False and res['rows'] == [] and res['error']


def _lines(path):
    return path.read_text(encoding='utf-8').splitlines()


def _faces(path):
    return [json.loads(x) for x in _lines(path)]
