"""`mysql_rehearse_test`: running a migration on a copy — the commands are stand-ins, the comparing is our own.

Offline strategy: `subprocess.run` is substituted; while comparing the runs (`_after`),
completing tables by foreign keys, the name filter, and the fact that a migration failure is
not an accident but a result — are the module's logic, and that is what we check.
"""
import subprocess
import os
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

import clacoto.mysql_.mysql_rehearse as mod


# ————— table names: the single defense against splicing —————


@pytest.mark.parametrize('name,expected', [
    ('users', True),
    ('users2', True),
    ('shop.users', True),
    ("users'; DROP TABLE y; --", False),
    ('user-name', False),
    ('users.', False),
    ('', False),
    ('таблица', False),
])
def test_name_ok(name, expected):
    assert mod._name_ok(name) is expected


# ————— completing tables by foreign keys —————


def test_tables_adds_parents_from_source(monkeypatch):
    seen = _fake_run(monkeypatch, stdout='roles\n')

    got = mod.mysql_rehearse_tables(['users', 'logs'], 'dump --sql={sql}')

    assert got == ['logs', 'roles', 'users']
    assert "TABLE_NAME IN ('users', 'logs')" in seen['commands'][0]
    assert '{sql}' not in seen['commands'][0]


def test_tables_drops_names_unfit_for_sql_text(monkeypatch):
    seen = _fake_run(monkeypatch, stdout='')

    mod.mysql_rehearse_tables(["users", "x'; DROP TABLE y; --"], 'dump --sql={sql}')

    assert "IN ('users')" in seen['commands'][0]  # foreign SQL will not get into the query text
    assert 'DROP' not in seen['commands'][0]


def test_tables_all_junk_skips_question(monkeypatch):
    seen = _fake_run(monkeypatch, stdout='')

    assert mod.mysql_rehearse_tables(['user-name'], 'dump') == []
    assert seen['commands'] == []


# ————— the run —————


def test_run_resets_dumps_then_applies_twice(tmp_path, monkeypatch):
    migration = tmp_path / 'step.sql'
    migration.write_text('ALTER TABLE t;', encoding='utf-8')
    seen = {'commands': [], 'payloads': []}

    def fake_run(command, timeout):
        seen['commands'].append(command)
        return 'DUMP' if command.startswith('dump') else ''

    def fake_feed(command, payload):
        seen['payloads'].append(payload)
        return 'ДО 5\nПОСЛЕ 7' if payload == 'DUMP' else 'ДО 0\nПОСЛЕ 7'

    monkeypatch.setattr(mod, '_run', fake_run)
    monkeypatch.setattr(mod, '_feed', fake_feed)

    got = mod.mysql_rehearse_run(str(migration), 'dump {sql}', 'mysql -e source', 'reset')

    assert got['idempotent'] is True  # a differing «ДО» is the norm, «ПОСЛЕ» is what gets compared
    assert seen['commands'] == ['reset', 'dump ']  # the reset comes before the slice, not after
    assert seen['payloads'] == ['DUMP', 'ALTER TABLE t;', 'ALTER TABLE t;']


def test_run_empty_dump_is_spoiled_copy(tmp_path, monkeypatch):
    migration = tmp_path / 'm.sql'
    migration.write_text('X', encoding='utf-8')
    monkeypatch.setattr(mod, '_run', lambda command, timeout: '')
    monkeypatch.setattr(mod, '_feed', lambda command, payload: 'unreachable')

    with pytest.raises(RuntimeError, match='dump is empty: check the command that takes the slice'):
        mod.mysql_rehearse_run(str(migration), 'dump', 'apply', 'reset')


def test_run_flags_second_run_differing(tmp_path, monkeypatch):
    migration = tmp_path / 'm.sql'
    migration.write_text('X', encoding='utf-8')
    answers = ['loading', 'ДО 0\nПОСЛЕ 5\n', 'ДО 5\nПОСЛЕ 6\n']
    monkeypatch.setattr(mod, '_run', lambda command, timeout: 'DUMP')
    monkeypatch.setattr(mod, '_feed', lambda command, payload: answers.pop(0))

    assert mod.mysql_rehearse_run(str(migration), 'dump', 'apply', 'reset')['idempotent'] is False


# ————— commands —————


def test_run_failing_command_raises_with_stderr(monkeypatch):
    seen = _fake_shell(monkeypatch, returncode=1, stderr=' mysqldump: failure ')

    with pytest.raises(RuntimeError, match='failure'):
        mod._run('mysqldump db > f', 600)
    assert seen['shell'] is True and seen['timeout'] == 600


def test_run_returns_stdout_on_success(monkeypatch):
    _fake_shell(monkeypatch, returncode=0, stdout='tables…')

    assert mod._run('ls', 60) == 'tables…'


def test_feed_keeps_failure_as_result_not_exception(monkeypatch):
    # A migration failure is exactly the rehearsal result: show it, do not hide it.
    seen = _fake_shell(monkeypatch, returncode=1, stdout='part done\n',
                       stderr='ERROR 1054 at 0x8d')

    got = mod._feed('mysql', 'ALTER TABLE t;')

    assert 'part done' in got and 'ERROR 1054' in got
    assert seen['input'] == 'ALTER TABLE t;'
    assert seen['errors'] == 'replace' and seen['timeout'] == mod.MYSQL_REHEARSE_APPLY_TIMEOUT


def test_feed_survives_missing_streams(monkeypatch):
    _fake_shell(monkeypatch, returncode=0, stdout=None, stderr=None)

    assert mod._feed('mysql', 'X') == ''


# ————— comparing the runs —————


def test_after_ignores_before_lines():
    # «ДО» is meant to change: the second run sees its own work already.
    assert mod._after('ДО 0\nПОСЛЕ 5\n') == mod._after('ДО 100\nПОСЛЕ 5\n')


def test_after_catches_value_under_the_label():
    # In vertical output (`\G`) the value sits under the label line.
    assert mod._after('ПОСЛЕ x\n  a: 1') != mod._after('ПОСЛЕ x\n  a: 2')
    assert mod._after('service\nAFTER it\n  a: 1') == mod._after('other\nAFTER it\n  a: 1')


def test_after_without_markers_compares_everything():
    # A migration may have no check rows — extra alarm is better.
    assert mod._after('one\n\ntwo  \n') == mod._after('one\ntwo')
    assert mod._after('one\ntwo') != mod._after('one\nthree')


# ————— the report —————


def test_format_shows_both_runs_and_verdict():
    out = mod.mysql_rehearse_format({'clean': 'a', 'again': None, 'idempotent': False})

    assert '── clean run\na' in out
    assert '── repeat\n(no output)' in out
    assert 'idempotent: ⚠ NO' in out

    assert 'idempotent: yes' in mod.mysql_rehearse_format({'idempotent': True})


def test_timeout_constants_are_generous():
    # A slice over ssh and a long migration — seconds and minutes, they must not be cut off.
    assert mod.MYSQL_REHEARSE_DUMP_TIMEOUT == 600
    assert mod.MYSQL_REHEARSE_APPLY_TIMEOUT == 900


# ————— running as a program —————


def test_cli_help_exits_zero():
    root = str(Path(__file__).resolve().parents[3])
    got = subprocess.run([sys.executable, '-m', 'clacoto.mysql_.mysql_rehearse', '--help'],
                         cwd=root, env={**os.environ, 'PYTHONPATH': root},
                         capture_output=True, text=True, timeout=60)
    assert got.returncode == 0 and 'usage' in got.stdout.lower()


# ————— helpers —————


def _fake_run(monkeypatch, stdout=''):
    """Patches the module's `_run`: a journal of commands, the default output."""
    seen = {'commands': []}

    def fake(command, timeout):
        seen['commands'].append(command)
        return stdout

    monkeypatch.setattr(mod, '_run', fake)

    return seen


def _fake_shell(monkeypatch, returncode=0, stdout='', stderr=''):
    """Patches the module's `subprocess.run`; returns a journal of keyword arguments."""
    seen = {}

    def fake(command, **kw):
        seen.update(kw)
        return SimpleNamespace(returncode=returncode, stdout=stdout, stderr=stderr)

    monkeypatch.setattr(mod, 'subprocess', SimpleNamespace(run=fake))

    return seen
