"""`file_snap` tests: a «key→value» table snapshot and the diff against the previous visit.

Everything in `tmp_path`: the JSON is written for real, `.bak` is checked in place. No network
and no databases needed — the module memory is the file itself.
"""
import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

import clacoto_tools.file_.file_snap as mod
from clacoto_tools.file_.file_snap import file_snap_diff, file_snap_load, file_snap_save

REPO = Path(__file__).resolve().parents[2]

ISO = re.compile(r'^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$')


# ————— save / load —————

def test_file_snap_save_writes_table_and_timestamp(tmp_path):
    """The file — is JSON with saved_at and the table; non-strings in values become strings."""
    path = str(tmp_path / 'snap.json')
    res = file_snap_save(path, {'a': '1', 'n': 2015101325})
    assert res['ok'] is True and res['count'] == 2 and res['error'] == ''
    assert ISO.match(res['saved_at'])
    assert _raw(path)['table'] == {'a': '1', 'n': '2015101325'}


def test_file_snap_save_twice_keeps_previous_as_bak(tmp_path):
    """The second snapshot does not eat the first: the previous copy beside it as .bak."""
    path = tmp_path / 'snap.json'
    file_snap_save(str(path), {'a': 'old'})
    file_snap_save(str(path), {'a': 'new'})
    assert _raw(path)['table'] == {'a': 'new'}
    assert _raw(str(path) + '.bak')['table'] == {'a': 'old'}


def test_file_snap_load_missing_is_first_visit(tmp_path):
    """No file — table None and an empty error: the first visit is not a breakage."""
    assert file_snap_load(str(tmp_path / 'none.json')) == \
        {'table': None, 'saved_at': '', 'error': ''}


def test_file_snap_load_broken_json_reports_error(tmp_path):
    """The corrupted JSON is named, not swallowed: table None, the error non-empty."""
    path = tmp_path / 'snap.json'
    path.write_text('{ not json', encoding='utf-8')
    got = file_snap_load(str(path))
    assert got['table'] is None and got['error'].startswith('JSONDecodeError')


def test_file_snap_load_non_object_reports_error(tmp_path):
    """A JSON list in place of the snapshot is a damaged snapshot, not a crash."""
    path = tmp_path / 'snap.json'
    path.write_text('[]', encoding='utf-8')
    got = file_snap_load(str(path))
    assert got['table'] is None and got['error'].startswith('ValueError')


def test_file_snap_load_directory_reports_error(tmp_path):
    """A directory in place of the snapshot — IsADirectoryError in words, not an exception."""
    got = file_snap_load(str(tmp_path))
    assert got['table'] is None and got['error'].startswith('IsADirectoryError')


def test_file_snap_save_error_keeps_contract_and_no_temp(tmp_path, monkeypatch):
    """An OSError while writing — the normal answer {'ok': False}, no leftover .tmp files."""
    def boom(*a, **kw):
        raise OSError('the disk ran out')
    monkeypatch.setattr(mod.json, 'dump', boom)
    path = tmp_path / 'snap.json'
    res = file_snap_save(str(path), {'a': '1'})
    assert res['ok'] is False and res['error'].startswith('OSError')
    assert not path.exists() and list(tmp_path.glob('*.tmp')) == []


def test_file_snap_save_unusable_folder_returns_error_not_crash(tmp_path):
    """An ordinary file in place of a folder: the promised ok False with a clear error."""
    blocker = tmp_path / 'blocker'
    blocker.write_text('not a folder', encoding='utf-8')
    res = file_snap_save(str(blocker / 'snap.json'), {'a': '1'})
    assert res['ok'] is False and res['error']


# ————— diff —————

def test_file_snap_diff_first_saves_and_calls_it_first(tmp_path):
    """The first visit: first True, an empty diff, the snapshot laid down."""
    path = str(tmp_path / 'snap.json')
    res = file_snap_diff(path, {'a': '1'})
    assert res['ok'] is True and res['first'] is True and res['error'] == ''
    assert res['changed'] == {} and res['added'] == {} and res['same'] == 0
    assert ISO.match(res['saved_at'])
    assert _raw(path)['table'] == {'a': '1'}


def test_file_snap_diff_without_save_writes_nothing(tmp_path):
    """save=False on the first visit — only the check: no file was created."""
    path = tmp_path / 'snap.json'
    res = file_snap_diff(str(path), {'a': '1'}, save=False)
    assert res['first'] is True and res['saved_at'] == ''
    assert not path.exists()


def test_file_snap_diff_reports_changes_added_removed_same(tmp_path):
    """The full round: the moved, the new, the gone and the same — over the keys of both tables."""
    path = str(tmp_path / 'snap.json')
    first = file_snap_save(path, {'a': '1', 'b': '2', 'c': '3'})
    res = file_snap_diff(path, {'a': '1', 'b': '9', 'd': '4'})
    assert res['first'] is False
    assert res['changed'] == {'b': {'was': '2', 'now': '9'}}
    assert res['added'] == {'d': '4'} and res['removed'] == {'c': '3'}
    assert res['same'] == 1 and res['prev_saved_at'] == first['saved_at']
    assert _raw(path)['table'] == {'a': '1', 'b': '9', 'd': '4'}


def test_file_snap_diff_dry_run_keeps_old_snapshot(tmp_path):
    """save=False: the diff does not move the memory: the former values stay in place."""
    path = str(tmp_path / 'snap.json')
    first = file_snap_save(str(path), {'a': '1'})
    res = file_snap_diff(str(path), {'a': '2'}, save=False)
    assert res['changed'] == {'a': {'was': '1', 'now': '2'}} and res['saved_at'] == ''
    assert file_snap_load(str(path))['table'] == {'a': '1'}
    assert file_snap_load(str(path))['saved_at'] == first['saved_at']


def test_file_snap_diff_damaged_previous_is_not_overwritten(tmp_path):
    """A damaged previous snapshot — ok False with the error; the file stays as it was."""
    path = tmp_path / 'snap.json'
    path.write_text('{ not json', encoding='utf-8')
    before = path.read_text(encoding='utf-8')

    res = file_snap_diff(str(path), {'a': '1'})

    assert res['ok'] is False and res['error'].startswith('JSONDecodeError')
    assert path.read_text(encoding='utf-8') == before
    assert not (tmp_path / 'snap.json.bak').exists()


def test_file_snap_diff_failed_save_is_ok_false(tmp_path, monkeypatch):
    """The comparison may be computed, but a failed save is an error, not a success."""
    path = tmp_path / 'snap.json'
    monkeypatch.setattr(mod, 'file_snap_save', lambda p, table: {
        'ok': False, 'path': p, 'count': 0, 'saved_at': '',
        'error': 'OSError: disk full'})

    res = file_snap_diff(str(path), {'a': '1'})

    assert res['ok'] is False and res['error'] == 'OSError: disk full'
    assert res['saved_at'] == '' and not path.exists()


def test_file_snap_diff_stringifies_numbers_without_false_change(tmp_path):
    """The key about «2015101325»: an int at the new count — the same value, not a change."""
    path = str(tmp_path / 'snap.json')
    file_snap_save(path, {'ep': 2015101325})
    res = file_snap_diff(path, {'ep': 2015101325})
    assert res['changed'] == {} and res['same'] == 1


# ————— the CLI —————

def test_file_snap_cli_show_prints_table(tmp_path):
    """The CLI smoke: `show` prints the table rows and saved_at, exits zero."""
    path = tmp_path / 'snap.json'
    file_snap_save(str(path), {'widget': '2015101325'})
    proc = subprocess.run([sys.executable, '-m', 'clacoto_tools.file_.file_snap', 'show', str(path)],
                          cwd=REPO, env={'HOME': os.environ['HOME'], 'PYTHONPATH': str(REPO)},
                          capture_output=True, text=True, timeout=60)
    assert proc.returncode == 0, proc.stderr
    assert 'widget' in proc.stdout and '2015101325' in proc.stdout
    assert proc.stdout.rstrip().endswith('err=')


def _raw(path):
    with open(path, encoding='utf-8') as f:
        return json.load(f)