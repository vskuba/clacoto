"""`sqlite3__test`: read-only opens of a foreign sqlite file and the BLOB parsing — offline.

Strategy: a real sqlite file is built in `tmp_path` (the stdlib engine is local, no foreign
app needed); the read-only copy, the `mode=ro` open, the v10 localStorage parser and the raw
`instr()` scan are checked on it. The shared `/tmp/.clacoto-sqlite` is never written — every
copy goes to `tmp_path`.
"""
import sqlite3
import sys
from pathlib import Path

# pytest slips the directory of this file into sys.path; we unfold the paths the same way
# the layer modules do — the repository root first.
_here = str(Path(__file__).resolve().parent)
sys.path[:] = [item for item in sys.path if item not in ('', '.', _here)]
sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
import clacoto_path  # noqa: F401,E402  — it lays out hooks/, scripts/ and src/ on the path

import clacoto.sqlite3_.sqlite3_ as mod


# ————— the read-only copy —————


def test_copy_readonly_stages_a_copy_in_tmp(tmp_path):
    """A foreign file is copied byte-for-byte into the tmp dir, the source untouched."""
    src = _db(tmp_path)
    copies = str(tmp_path / 'copies')

    copy, err = mod.sqlite3_readonly_copy(src, copies)

    assert err is None
    assert Path(copy).is_file()
    assert Path(copy).parent == Path(copies)
    assert Path(copy).read_bytes() == Path(src).read_bytes()


def test_copy_readonly_missing_file_reports_plainly(tmp_path):
    """A missing source is a plain error string, not an exception."""
    copy, err = mod.sqlite3_readonly_copy(str(tmp_path / 'nope.sqlite'), str(tmp_path / 'c'))

    assert copy is None
    assert 'no DB file' in err


def test_connect_readonly_opens_the_copy(tmp_path):
    """The staged copy opens read-only and answers a query."""
    src = _db(tmp_path)

    conn, err = mod.sqlite3_connect_readonly(src, str(tmp_path / 'copies'))

    assert err is None
    try:
        rows = conn.execute('SELECT key FROM data').fetchall()
        assert rows == [('token',)]
    finally:
        conn.close()


# ————— the v10 localStorage parser —————


def test_kv_extract_reads_key_value_pairs():
    """Two v10 records decode into a key→value dict, the 16-byte tails skipped."""
    blob = b'\x01name\x00ann\x00' + b'\x00' * 16 + b'\x01city\x00kyiv\x00' + b'\x00' * 16

    kv, err = mod.sqlite3_kv_extract(blob)

    assert err is None
    assert kv == {'name': 'ann', 'city': 'kyiv'}


def test_kv_extract_empty_blob_reports_plainly():
    """A NULL blob is a plain error, not a crash."""
    kv, err = mod.sqlite3_kv_extract(None)

    assert kv is None
    assert 'NULL' in err


# ————— the raw BLOB scan —————


def test_scan_blob_finds_the_substring(tmp_path):
    """The raw instr() scan locates the substring with its table and offset."""
    src = _db(tmp_path)

    rows, err = mod.sqlite3_blob_scan(src, b'oxc-secret', tmp_dir=str(tmp_path / 'copies'))

    assert err is None
    assert len(rows) == 1
    assert rows[0]['table'] == 'data'
    assert rows[0]['offset'] == 2
    assert rows[0]['value_prefix'] == 'xxoxc-secr'


def test_scan_blob_absent_pattern_is_empty(tmp_path):
    """A pattern that is not in any blob yields an empty list, no error."""
    src = _db(tmp_path)

    rows, err = mod.sqlite3_blob_scan(src, b'not-there', tmp_dir=str(tmp_path / 'copies'))

    assert err is None
    assert rows == []


# ————— the deprecated names answer —————


def test_old_sqllite3_names_alias_the_new():
    """The old sqllite3 module and names resolve to the new sqlite3_ ones."""
    # COMPAT: the old path is imported on purpose — the alias finder must keep it answering.
    import clacoto.sqllite3.sqllite3_ as old
    assert old is mod
    assert old.sqllite3_connect_readonly is mod.sqlite3_connect_readonly
    assert old.sqllite3_copy_readonly is mod.sqlite3_readonly_copy
    assert old.sqllite3_kv_extract is mod.sqlite3_kv_extract
    assert old.sqllite3_read_localstorage is mod.sqlite3_localstorage_read
    assert old.sqllite3_scan_blob is mod.sqlite3_blob_scan
    assert old.SQLLITE3_TMP_DIR == mod.SQLITE3_TMP_DIR


# ── implementation details ──


def _db(tmp_path, name='app.sqlite'):
    """A real sqlite file with a BLOB column and one row holding a raw substring."""
    path = str(tmp_path / name)
    conn = sqlite3.connect(path)
    conn.execute('CREATE TABLE data (key TEXT, value BLOB)')
    conn.execute('INSERT INTO data (key, value) VALUES (?, ?)', ('token', b'xxoxc-secretxx'))
    conn.commit()
    conn.close()
    return path
