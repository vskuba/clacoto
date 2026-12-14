"""`mysql_source_test`: a database described by a command — the process is substituted, parsing is checked by the result.

Offline strategy: `subprocess.run` is the single place where the module touches
the outside world; we substitute it with a table of answers. The base64 wrapper, noise filtering,
TSV parsing and failures — pure logic, and that is what we check, not that the mock was called.
"""
import base64
import json
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

# pytest slips the directory of this file into sys.path, and `import mysql_` stumbles
# over the neighbouring `mysql_.py`; we unfold the paths the same way the layer modules do.
_here = str(Path(__file__).resolve().parent)
sys.path[:] = [item for item in sys.path if item not in ('', '.', _here)]
sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
import clacoto_path  # noqa: F401,E402  — it lays out hooks/, scripts/ and src/ on the path

import pytest

import clacoto.mysql_.mysql_source as mod


# ————— ask: the answer as it is —————


def test_ask_keeps_answer_and_drops_password_noise(monkeypatch):
    """Password-on-the-command-line noise is not a database failure: `said` must not carry it."""
    def fake_run(cmd, **kw):
        assert kw['shell'] is True and kw['input'] == 'SELECT 1'   # the operator's command
        return SimpleNamespace(returncode=0, stdout='1\n',
                               stderr='mysql: [Warning] Using a password on the '
                                      'command line interface can be insecure.\n'
                                      'real warning\n')

    monkeypatch.setattr(subprocess, 'run', fake_run)
    got = mod.mysql_source_ask('docker exec -i db mysql -N base', 'SELECT 1')

    assert got == {'ok': True, 'out': '1\n', 'said': 'real warning'}


def test_ask_timeout_is_refusal_not_exception(monkeypatch):
    """A hung ssh is `ok=False` with a word about the deadline, not an exception: for the caller it is the same failure."""
    def fake_run(cmd, **kw):
        raise subprocess.TimeoutExpired(cmd, 7)

    monkeypatch.setattr(subprocess, 'run', fake_run)
    got = mod.mysql_source_ask('ssh prod mysql', 'SELECT 1', timeout=7)

    assert got['ok'] is False and 'within 7s' in got['said']


def test_ask_empty_sql_passes_empty_stdin(monkeypatch):
    """A command can be its own query: an empty string goes to input, not None."""
    seen = {}

    def fake_run(cmd, **kw):
        seen['input'] = kw['input']
        return SimpleNamespace(returncode=0, stdout='', stderr='')

    monkeypatch.setattr(subprocess, 'run', fake_run)
    mod.mysql_source_ask('mysql -e "SELECT 1"')

    assert seen['input'] == ''


# ————— rows: failure and parsing —————


def test_rows_refusal_raises_with_what_and_said(monkeypatch):
    monkeypatch.setattr(mod, 'mysql_source_ask',
                        lambda *a, **kw: {'ok': False, 'out': '', 'said': 'ERROR 1146'})

    with pytest.raises(RuntimeError, match='columns: ERROR 1146'):
        mod.mysql_source_rows('src', 'SELECT 1', what='columns')


def test_rows_silent_refusal_says_base_silent(monkeypatch):
    """A failure without a word is not emptiness: the text must carry a sign that the database is silent."""
    monkeypatch.setattr(mod, 'mysql_source_ask',
                        lambda *a, **kw: {'ok': False, 'out': '', 'said': ''})

    with pytest.raises(RuntimeError, match='the database is silent'):
        mod.mysql_source_rows('src', 'SELECT 1')


def test_rows_splits_tabs_and_drops_blanks(monkeypatch):
    monkeypatch.setattr(mod, 'mysql_source_ask',
                        lambda *a, **kw: {'ok': True, 'out': 'a\tb\n\n\n\nc\n', 'said': ''})

    assert mod.mysql_source_rows('src', 'SELECT 1') == [('a', 'b'), ('c',)]


# ————— json: the base64 bridge —————


def test_json_wraps_query_into_to_base64(monkeypatch):
    """The function makes the wrapper itself; the trailing `;` is removed, REPLACE is mandatory."""
    seen = {}

    def fake_ask(source, sql, timeout=None):
        seen['sql'] = sql
        return {'ok': True, 'out': _b64([1, 2]), 'said': ''}

    monkeypatch.setattr(mod, 'mysql_source_ask', fake_ask)
    assert mod.mysql_source_json('src', 'SELECT JSON_ARRAYAGG(x) FROM t;') == [1, 2]

    assert seen['sql'].startswith("SELECT REPLACE(TO_BASE64(CAST((SELECT JSON_ARRAYAGG(x) FROM t")
    assert "AS CHAR)), '\\n', '')" in seen['sql']      # line breaks are stripped in SQL
    assert not seen['sql'].rstrip().endswith(');')     # the second `;` did not get inside


def test_json_decodes_wrapped_and_untouched_base64(monkeypatch):
    """`TO_BASE64` wraps every 76 characters and prints them with tabs/newlines — no problem."""
    packed = _b64({'a': 'long value ' * 20})
    wrapped = '\n'.join(packed[i:i + 76] for i in range(0, len(packed), 76)) + '\n'

    monkeypatch.setattr(mod, 'mysql_source_ask',
                        lambda *a, **kw: {'ok': True, 'out': wrapped, 'said': ''})

    assert mod.mysql_source_json('src', 'SELECT x') == {'a': 'long value ' * 20}


@pytest.mark.parametrize('out', ['', 'NULL\n', 'null'])
def test_json_empty_or_null_is_empty_list(monkeypatch, out):
    monkeypatch.setattr(mod, 'mysql_source_ask',
                        lambda *a, **kw: {'ok': True, 'out': out, 'said': ''})

    assert mod.mysql_source_json('src', 'SELECT x') == []


def test_json_garbage_raises_not_garbage_out(monkeypatch):
    """Garbage instead of JSON is a failure: silently returning `None` would hide the breakage."""
    monkeypatch.setattr(mod, 'mysql_source_ask',
                        lambda *a, **kw: {'ok': True, 'out': 'not base64 at all!!!', 'said': ''})

    with pytest.raises(RuntimeError, match='the answer did not parse'):
        mod.mysql_source_json('src', 'SELECT x', what='rehearsal')


def test_json_refusal_raises(monkeypatch):
    monkeypatch.setattr(mod, 'mysql_source_ask',
                        lambda *a, **kw: {'ok': False, 'out': '', 'said': 'ERROR 1064'})

    with pytest.raises(RuntimeError, match='ERROR 1064'):
        mod.mysql_source_json('src', 'SELECT x')


# ————— the convention constants —————


def test_noise_list_covers_password_warning():
    """This very line was read in reports as the database's answer — the list must remember it."""
    assert any('Using a password' in one for one in mod.MYSQL_SOURCE_NOISE)


def _b64(value) -> str:
    return base64.b64encode(json.dumps(value, ensure_ascii=False).encode('utf-8')).decode()
