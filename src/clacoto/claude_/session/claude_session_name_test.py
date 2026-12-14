"""Tests of the own name of a session: writing under both keys, reading by the first key found, a broken file.

The name file lives in a temporary directory; the test touches no live processes and no `~/.cache`.
"""
import json
import os
import time
from pathlib import Path

import pytest

import clacoto.claude_.session.claude_session_name as name


@pytest.fixture(autouse=True)
def sandbox(tmp_path, monkeypatch):
    """The names live in a file of a temporary directory, not in the `~/.cache` of a human."""
    path = tmp_path / 'names.json'
    monkeypatch.setattr(name, 'CLAUDE_SESSION_NAME_FILE', str(path))
    return path


def test_name_is_stored_under_both_session_and_process_keys():
    """One `sessionId` is not enough: after `/resume` the conversation is new, the process is the old one."""
    name.claude_session_name_set('Links in the status line', 'sess-old', pid=4321)
    data = _read()
    assert data['sess-old']['name'] == 'Links in the status line'
    assert data['pid:4321']['name'] == 'Links in the status line'
    assert data['pid:4321']['at'] == pytest.approx(time.time(), abs=5)


def test_name_found_by_process_key_after_resume_changes_session_id():
    name.claude_session_name_set('An audit of links', 'sess-old', pid=4321)
    assert name.claude_session_name_get('sess-new', 'pid:4321') == 'An audit of links'


def test_first_known_key_wins_and_unknown_gives_empty():
    _write({'sess-1': {'name': 'The former', 'at': 1}, 'pid:7': {'name': 'The new', 'at': 2}})
    assert name.claude_session_name_get('sess-1', 'pid:7') == 'The former'
    assert name.claude_session_name_get('', 'pid:7') == 'The new'
    assert name.claude_session_name_get('no-such', 'pid:99') == ''


def test_found_key_does_not_fall_through_to_the_next_one():
    """A key found — no further search: an entry with an empty name does not yield its place to another under the same process."""
    _write({'sess-1': {'name': '', 'at': 2}, 'pid:7': {'name': 'The old', 'at': 1}})
    assert name.claude_session_name_get('sess-1', 'pid:7') == ''


def test_name_set_by_process_only_keeps_the_process_key():
    """The hook knows only the process: the `sessionId` is empty — the file gets a single key `pid:`."""
    name.claude_session_name_set('Only the process', pid=9)
    assert set(_read()) == {'pid:9'}
    assert name.claude_session_name_get('any-id', 'pid:9') == 'Only the process'


def test_without_any_key_nothing_is_remembered():
    name.claude_session_name_set('No key at all')
    assert _read() == {}
    assert name.claude_session_name_get('sess-1', 'pid:1') == ''


def test_renaming_replaces_the_previous_one():
    name.claude_session_name_set('The first name', 'sess-1', pid=5)
    name.claude_session_name_set('The second name', 'sess-1', pid=5)
    assert name.claude_session_name_get('sess-1') == 'The second name'
    assert name.claude_session_name_get('pid:5') == 'The second name'


def test_other_sessions_names_survive_next_write():
    """Writing is a reread of the whole file: the name of another session must not disappear."""
    name.claude_session_name_set('The first', 'sess-1')
    name.claude_session_name_set('The second', 'sess-2')
    assert name.claude_session_name_get('sess-1') == 'The first'
    assert name.claude_session_name_get('sess-2') == 'The second'


def test_empty_name_reads_empty_though_record_exists():
    _write({'sess-1': {'name': '', 'at': 1}})
    assert name.claude_session_name_get('sess-1') == ''


@pytest.mark.parametrize('body', ['', 'not json', '[]', 'null', '42'])
def test_broken_file_reads_empty_and_write_repairs_it(body):
    """A broken file or none at all means "there are no names", not a crash of the status line."""
    sandbox = _as_file(body)
    assert name.claude_session_name_get('sess-1', 'pid:3') == ''
    name.claude_session_name_set('Fixing it', 'sess-1')
    assert name.claude_session_name_get('sess-1') == 'Fixing it'
    assert _read() and _read()['sess-1']['name'] == 'Fixing it'
    assert list(sandbox.parent.glob('*.tmp')) == []


def test_write_leaves_no_temp_file_behind():
    """Writing is atomic: through a temporary file and `os.replace` — no junk is left on disk."""
    name.claude_session_name_set('Clean', 'sess-1', pid=2)
    assert [item.name for item in _path().parent.iterdir()] == ['names.json']


def _read() -> dict:
    try:
        with open(_path(), encoding='utf-8') as handle:
            return json.load(handle)
    except OSError:
        return {}


def _write(value) -> None:
    with open(_path(), 'w', encoding='utf-8') as handle:
        json.dump(value, handle)


def _as_file(body: str):
    """The name file with arbitrary contents — for the check of a broken file."""
    path = _path()
    path.write_text(body, encoding='utf-8')
    return path


def _path() -> Path:
    return Path(os.path.expanduser(name.CLAUDE_SESSION_NAME_FILE))
