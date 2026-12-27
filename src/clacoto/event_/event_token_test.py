"""Checks for event_token: named tokens, SHA-256 storage, file modes, locks and the CLI."""
import hashlib
import json
import os
import stat
import subprocess
import sys

from clacoto.event_.event_token import (event_token_add, event_token_check, event_token_drop,
                                       event_token_list, _main)


def test_event_token_add_prints_once_and_stores_only_name_day_sha256(tmp_path):
    """The returned token is the only plaintext; the store keeps its SHA-256, the name and day."""
    target = tmp_path / 'state' / 'event_tokens.json'
    got = event_token_add('deploy', path=str(target))
    assert got['ok'] is True and got['error'] == ''
    token = got['token']
    assert len(token) >= 40
    text = target.read_text(encoding='utf-8')
    assert token not in text and hashlib.sha256(token.encode()).hexdigest() in text
    stored = json.loads(text)
    assert set(stored) == {'deploy'}
    assert set(stored['deploy']) == {'sha256', 'day'}
    assert stored['deploy']['day'] == got['day']
    assert event_token_check(token, path=str(target)) == 'deploy'
    assert event_token_list(path=str(target)) == [{'name': 'deploy', 'day': got['day']}]


def test_event_token_store_and_folder_have_owner_only_modes(tmp_path):
    """The state folder is 0700, the store and its side lock are 0600."""
    target = tmp_path / 'state' / 'event_tokens.json'
    assert event_token_add('modes', path=str(target))['ok'] is True
    assert stat.S_IMODE(target.parent.stat().st_mode) == 0o700
    assert stat.S_IMODE(target.stat().st_mode) == 0o600
    lock = target.with_name(target.name + '.lock')
    assert stat.S_IMODE(lock.stat().st_mode) == 0o600
    assert lock.exists()


def test_event_token_check_compares_every_stored_hash_and_answers_the_name(tmp_path, monkeypatch):
    """The check uses compare_digest against every stored hash, not stopping at the first match."""
    import clacoto.event_.event_token as module
    target = tmp_path / 'state' / 'event_tokens.json'
    first = event_token_add('one', path=str(target))['token']
    event_token_add('two', path=str(target))
    calls = []
    real = module.hmac.compare_digest

    def counted(left, right):
        calls.append((left, right))
        return real(left, right)

    monkeypatch.setattr(module.hmac, 'compare_digest', counted)
    assert event_token_check(first, path=str(target)) == 'one'
    assert len(calls) == 2
    assert event_token_check('not-a-token', path=str(target)) == ''
    assert event_token_check('', path=str(target)) == ''


def test_event_token_drop_refuses_the_token_immediately_and_refuses_bad_names(tmp_path):
    """A dropped name is gone at once; a duplicate add keeps the old hash and a bad name is refused."""
    target = tmp_path / 'state' / 'event_tokens.json'
    good = event_token_add('gone', path=str(target))
    token = good['token']
    assert event_token_check(token, path=str(target)) == 'gone'
    assert event_token_add('gone', path=str(target))['ok'] is False
    assert event_token_check(token, path=str(target)) == 'gone'
    assert event_token_drop('gone', path=str(target)) == {'ok': True, 'error': ''}
    assert event_token_check(token, path=str(target)) == ''
    assert event_token_list(path=str(target)) == []
    assert event_token_drop('gone', path=str(target))['ok'] is False
    assert event_token_add('', path=str(target))['ok'] is False
    assert event_token_add('bad\x1bname', path=str(target))['ok'] is False


def test_event_token_two_processes_adding_at_once_lose_neither(tmp_path):
    """Two separate processes adding different names: the lock and atomic replace keep both."""
    target = str(tmp_path / 'state' / 'event_tokens.json')
    script = ('import sys\nfrom clacoto.event_.event_token import event_token_add\n'
              "got = event_token_add(sys.argv[1], path=sys.argv[2])\n"
              'raise SystemExit(0 if got["ok"] else 3)\n')
    children = [subprocess.Popen([sys.executable, '-c', script, f'p{i}', target])
                for i in range(4)]
    assert [child.wait(timeout=30) for child in children] == [0, 0, 0, 0]
    names = [entry['name'] for entry in event_token_list(path=target)]
    assert names == ['p0', 'p1', 'p2', 'p3']


def test_event_token_cli_add_prints_only_the_token_list_shows_names_and_drop_revokes(
        tmp_path, monkeypatch, capsys):
    """The terminal add prints the token once; list hides it; drop revokes it."""
    home = tmp_path / 'home'
    monkeypatch.setenv('HOME', str(home))
    assert _main(['add', 'cli']) == 0
    token = capsys.readouterr().out.strip()
    assert token and '\n' not in token
    target = home / '.local' / 'state' / 'clacoto' / 'event_tokens.json'
    assert target.exists() and token not in target.read_text(encoding='utf-8')
    assert event_token_check(token) == 'cli'
    assert _main(['list']) == 0
    listed = capsys.readouterr().out
    assert 'cli ' in listed and token not in listed
    assert _main(['drop', 'cli']) == 0
    assert capsys.readouterr().out == ''
    assert event_token_check(token) == ''
    assert _main(['drop', 'cli']) == 1
    assert 'no event token' in capsys.readouterr().err
