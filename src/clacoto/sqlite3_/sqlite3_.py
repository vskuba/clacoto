"""
Working with sqlite files of foreign applications: read-only opens of locked DBs, raw BLOB scan.

Search: read a sqlite file another app has open, sqlite locked database read only, scan a foreign app blob for a string, firefox profile localstorage

SQLite does not let you read a DB file that an application keeps open for writing, and
`file:...?mode=ro` on such a file gives "attempt to write a readonly database":
the engine still requires write rights even for read-only mode. There is one way in: take
a copy into tmp and open the copy — hence the `immutable` on the copy: nobody writes to it.

Next to it lies the parsing of Firefox localStorage BLOBS ("data" with type 2: `key` — raw
bytes at the start of the Blob, and `typeof(value)` lies 'text'/'blob' from build to build) —
the same mechanism is read by `browser/browser_profile.py` and `slack_/slack_.py`.
"""
import hashlib
import json
import os
import shutil
import sqlite3

# ── constants ──

SQLITE3_TMP_DIR = '/tmp/.clacoto-sqlite'  # directory of read-only copies; not in /tmp without 0700 rights

# ── public API of the module ──


def sqlite3_connect_readonly(db_path: str, tmp_dir: str = SQLITE3_TMP_DIR) -> tuple:
    """Open a foreign DB read-only: a copy in tmp, opened with `mode=ro`.

    Search: open a locked sqlite read only, copy the db to tmp and open mode ro, connect to a foreign app database without unlocking

    Args:
        db_path: path to the DB file of a foreign application.
        tmp_dir: directory for the copies; created when needed.

    Returns:
        (connection, None) or (None, 'error text').
    """
    tmp_path, err = sqlite3_readonly_copy(db_path, tmp_dir)
    if err:
        return None, err
    try:
        conn = sqlite3.connect(f'file:{tmp_path}?mode=ro', uri=True)
        return conn, None
    except sqlite3.Error as err:
        return None, f'read-only copy did not open ({tmp_path}): {err}'


def sqlite3_readonly_copy(db_path: str, tmp_dir: str = SQLITE3_TMP_DIR) -> tuple:
    """Assemble a read-only copy of the DB in tmp and return its path.

    Search: read only copy of a sqlite file in tmp, snapshot of a foreign db for safe reads, copy the locked database aside

    The copy is taken once and serves all subsequent reads: the DB file of a foreign
    application is locked for writing, and `mode=ro` with the direct file does not save you.

    Args:
        db_path: path to the source (possibly locked) file.
        tmp_dir: directory for the copies.

    Returns:
        (copy path, None) or (None, 'error text').
    """
    if not os.path.isfile(db_path):
        return None, f'no DB file: {db_path}'
    if not os.path.isdir(tmp_dir):
        try:
            os.makedirs(tmp_dir, exist_ok=True)
            os.chmod(tmp_dir, 0o700)
        except OSError as err:
            return None, f'tmp directory did not assemble ({tmp_dir}): {err}'
    tmp_path = os.path.join(tmp_dir, os.path.basename(db_path) + '.' +
                            hashlib.sha256(db_path.encode('utf-8')).hexdigest()[:12] + '.ro')
    if not os.path.isfile(tmp_path):
        staged = tmp_path + '.part'
        try:
            shutil.copy2(db_path, staged)
            os.chmod(staged, 0o600)
            os.replace(staged, tmp_path)
        except OSError as err:
            try:
                os.unlink(staged)
            except OSError:
                pass
            return None, f'copy failed: {err}'
    return tmp_path, None


def sqlite3_kv_extract(blob) -> tuple:
    """Extract "key → value" pairs from a localStorage BLOB (Firefox v10 format).

    Search: key value pairs from a localstorage blob, decode firefox v10 blob records, unpack localStorage entries from bytes

    Record format: `\\x01 key \\x00 value \\x00 expiration:f64le lastAccess:f64le`
    in a row, where `key` is raw bytes at the start of the Blob, and `typeof(value)` lies
    'text'/'blob' from build to build — hence the scan over raw bytes.

    Args:
        blob: bytes from the column (bytes/bytearray/memoryview) or None.

    Returns:
        (dict, None) or (None, 'error text').
    """
    if blob is None:
        return None, 'BLOB is empty (NULL): did we not find the data column?'
    data = bytes(blob) if not isinstance(blob, (bytes, bytearray, memoryview)) else blob
    out = {}
    pos, size = 0, len(data)
    while pos + 1 < size and data[pos] == 0x01:
        nul = data.find(b'\x00', pos + 1)
        if nul < 0:
            break
        key = data[pos + 1:nul].decode('utf-8', 'ignore')
        pos = nul + 1
        nul = data.find(b'\x00', pos)
        if nul < 0:
            break
        value = data[pos:nul].decode('utf-8', 'ignore')
        pos = nul + 1
        out[key] = value
        pos += 16  # expiration and lastAccess — two f64 LE
    return out, None


def sqlite3_localstorage_read(db_path: str) -> tuple:
    """Read localStorage from `storage/default/*/ls/data.sqlite` of a Firefox profile.

    Search: read localstorage of a firefox profile, browser saved values from data sqlite, cookies siblings in the firefox profile

    Keys in the "data" BLOB lie as raw bytes at the start of the Blob; `typeof()` lies,
    so strings with blob and text types are parsed the same way — with the v10 parser.

    Args:
        db_path: path to `data.sqlite` inside the profile.

    Returns:
        ({key: value}, None) or (None, 'error text').
    """
    conn, err = sqlite3_connect_readonly(db_path)
    if err:
        return None, err
    try:
        out = {}
        for row in conn.execute('SELECT key, typeof(value), value FROM data').fetchall():
            if row[1] == 'blob':
                kv = sqlite3_kv_extract(row[2])[0]
                if kv:
                    out.update(kv)
                else:
                    out[row[0]] = _sqlite3_blob_key(row[2])
            elif row[1] == 'text':
                out.update(_sqlite3_json_map(row[2] or ''))
            else:
                out[row[0]] = '' if row[2] is None else str(row[2])
        return out, None
    except sqlite3.Error as err:
        return None, f'localStorage did not read: {err}'
    finally:
        conn.close()


def sqlite3_blob_scan(db_path: str, pattern: bytes, column: str = 'value',
                      table: str = '', limit: int = 20,
                      tmp_dir: str = SQLITE3_TMP_DIR) -> tuple:
    """Find a substring in table BLOBS without decoding the format: raw scan with `instr()`.

    Search: find a substring in sqlite blobs, raw instr scan of a blob column, where does this value hide in the db blobs

    "The key in the Blob lies as raw bytes at the start of the Blob, typeof(value) lies 'text'"
    — `LIKE` on a BLOB column drifts from build to build, `instr(BLOB, x'..')` does not:
    it compares bytes as they are, and JSON parsing is not needed because the Blob is not JSON.

    Args:
        db_path: path to the DB (copy).
        pattern: bytes to search for (b'xoxc-', b'd='...).
        column: name of the BLOB column; empty — search across all BLOB columns.
        table: table name; empty — search across all tables with a BLOB column.
        limit: how many findings to return.
        tmp_dir: directory for the read-only copies.

    Returns:
        ([{'table', 'key', 'offset', 'length', 'value_prefix'}], None) —
        `value_prefix` is cut to 10 bytes: dumps with tokens do not breed secrets.
    """
    conn, err = sqlite3_connect_readonly(db_path, tmp_dir)
    if err:
        return None, err
    try:
        if table:
            tables = [table]
        else:
            tables = [r[0] for r in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' "
                "AND sql LIKE '%BLOB%' COLLATE NOCASE").fetchall()]
        rows, found = [], 0
        for table_name in tables:
            columns = ([column] if column else
                       [c[1] for c in conn.execute(f'PRAGMA table_info("{table_name}")').fetchall()
                        if (c[2] or '').upper() == 'BLOB'])
            for column_name in columns:
                sql = (f'SELECT rowid, "{column_name}", length("{column_name}") '
                       f'FROM "{table_name}" WHERE instr("{column_name}", ?) > 0 LIMIT ?')
                for row in conn.execute(sql, (bytes(pattern), limit)).fetchall():
                    blob = row[1] if isinstance(row[1], (bytes, bytearray)) else b''
                    rows.append({'table': table_name, 'key': _sqlite3_blob_key(blob),
                                 'offset': bytes(blob).find(bytes(pattern)) if blob else -1,
                                 'length': row[2],
                                 'value_prefix': bytes(blob)[:10].decode('utf-8', 'ignore')})
                    found += 1
                    if found >= limit:
                        return rows, None
        return rows, None
    except sqlite3.Error as err:
        return None, f'raw BLOB scan failed: {err}'
    finally:
        conn.close()


# Deprecated aliases of the `sqllite3` names — the namespace took the sqlite3_ spelling
# (the bare sqlite3 is the stdlib); the old ones keep answering (registry: clacoto/clacoto_alias.py).
sqllite3_connect_readonly = sqlite3_connect_readonly
sqllite3_copy_readonly = sqlite3_readonly_copy
sqllite3_kv_extract = sqlite3_kv_extract
sqllite3_read_localstorage = sqlite3_localstorage_read
sqllite3_scan_blob = sqlite3_blob_scan
SQLLITE3_TMP_DIR = SQLITE3_TMP_DIR


# ── implementation details ──


def _sqlite3_blob_key(blob) -> str:
    """v10 record key: raw bytes after the first 0x01 byte up to the first 0x00."""
    try:
        raw = bytes(blob) if blob else b''
    except Exception:
        return ''
    start = raw.find(b'\x01')
    if start < 0:
        return ''
    end = raw.find(b'\x00', start + 1)
    if end < 0:
        end = len(raw)
    return raw[start + 1:end].decode('utf-8', 'ignore')


def _sqlite3_json_map(text: str) -> dict:
    """Parse a JSON map from the value (old Firefox builds put JSON straight into the BLOB)."""
    try:
        return {str(k): str(v) for k, v in json.loads(text).items()}
    except (ValueError, TypeError, AttributeError):
        return {}


if __name__ == '__main__':  # py-codex-hist load-line: edit the shell string, do not touch the code above
    import argparse
    import sys

    _P = argparse.ArgumentParser(description=__doc__.split('\n')[1])
    _P.add_argument('--db', help='DB file of a foreign application')
    _P.add_argument('--grep', help='raw substring for the raw BLOB scan, e.g. b"xoxc-"')
    _P.add_argument('--table', default='', help='table; empty — all with a BLOB column')
    _P.add_argument('--column', default='value', help='BLOB column')
    _P.add_argument('--kv', action='store_true', help='show kv from the localStorage BLOB')
    _C = _P.parse_args()
    if not _C.db:
        raise SystemExit('error: give --db with the path to the DB')
    if not _C.kv and not _C.grep:
        raise SystemExit('error: for a scan give --grep, for kv — --kv')
    if _C.kv:
        _kv, _err = sqlite3_localstorage_read(_C.db)
        if _err:
            raise SystemExit(f'error: {_err}')
        for _k, _v in sorted(_kv.items()):
            print(f'{_k[:64]:<64} = {_v[:10]}… ({len(_v)}b)')
    else:
        _rows, _err = sqlite3_blob_scan(_C.db, _C.grep.encode('utf-8', 'ignore'),
                                        _C.column, _C.table)
        if _err:
            raise SystemExit(f'error: {_err}')
        if not _rows:
            raise SystemExit(f'error: no {_C.grep!r} in {_C.table or "all BLOB columns"}')
        for _r in _rows:
            print(f"{_r['table']}.{_r['key'][:48]:<48} offset={_r['offset']} "
                  f"len={_r['length']} value={_r['value_prefix']!r}")
    raise SystemExit(0)