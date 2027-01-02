"""Checks for token_store and token_issue: one store, modes, atomic updates and add-on tokens."""
import hashlib
import json
import os
import stat
import subprocess
import sys

from clacoto.token_.token_issue import (token_issue_addon_drop, token_issue_addon_issue, token_issue_addon_path,
                                        token_issue_addon_reconcile, token_issue_add, token_issue_drop,
                                        token_issue_list)
from clacoto.token_.token_stats import token_stats_collect
from clacoto.token_.token_store import (token_store_path, token_store_read, token_store_touch,
                                        token_store_update)



def test_token_stats_lists_only_the_four_public_fields_in_name_order(tmp_path):
    """The stats list has name, rights, created and last_used; no hash ever leaves the store."""
    target = tmp_path / 'state' / 'tokens.json'
    assert token_issue_add('zeta', rights='events', path=str(target), now=20.0, token='z')['ok']
    assert token_issue_add('alpha', rights='events,jobs', path=str(target), now=10.0,
                           token='a')['ok']
    rows = token_stats_collect(str(target))
    assert [row['name'] for row in rows] == ['alpha', 'zeta']
    assert rows[0] == {'name': 'alpha', 'rights': ['events', 'jobs'], 'created': 10.0,
                       'last_used': 0.0}
    assert all(set(row) == {'name', 'rights', 'created', 'last_used'} for row in rows)
    assert token_store_read(target)['alpha']['sha256'] not in str(rows)
    assert token_stats_collect(str(tmp_path / 'missing' / 'tokens.json')) == []

def test_token_issue_add_stores_record_fields_and_never_the_plaintext(tmp_path):
    """The record carries name, SHA-256, rights, created, last_used; the store has no token."""
    target = tmp_path / 'state' / 'tokens.json'
    got = token_issue_add('deploy', rights='events,jobs', path=str(target), now=100.0,
                          token='known-secret-value')
    assert got['ok'] is True and got['token'] == 'known-secret-value'
    text = target.read_text(encoding='utf-8')
    assert 'known-secret-value' not in text
    assert hashlib.sha256(b'known-secret-value').hexdigest() in text
    record = json.loads(text)['deploy']
    assert record == {'name': 'deploy', 'sha256': hashlib.sha256(b'known-secret-value').hexdigest(),
                      'rights': ['events', 'jobs'], 'created': 100.0, 'last_used': 0.0}
    listed = token_issue_list(path=str(target))
    assert listed == [{'name': 'deploy', 'rights': ['events', 'jobs'], 'created': 100.0,
                       'last_used': 0.0}]
    assert 'known-secret-value' not in json.dumps(listed)
    assert record['sha256'] not in json.dumps(listed)


def test_token_store_folder_and_files_are_owner_only(tmp_path):
    """The state folder is 0700; the store and side lock are 0600."""
    target = tmp_path / 'state' / 'tokens.json'
    assert token_issue_add('modes', path=str(target))['ok'] is True
    assert stat.S_IMODE(target.parent.stat().st_mode) == 0o700
    assert stat.S_IMODE(target.stat().st_mode) == 0o600
    lock = target.with_name(target.name + '.lock')
    assert lock.exists() and stat.S_IMODE(lock.stat().st_mode) == 0o600


def test_token_issue_drop_revokes_and_refuses_missing_and_bad_names(tmp_path):
    """A dropped name leaves the store; a duplicate add keeps the old record; bad names fail."""
    target = tmp_path / 'state' / 'tokens.json'
    assert token_issue_add('gone', path=str(target), token='value')['ok'] is True
    duplicate = token_issue_add('gone', path=str(target), token='other')
    assert duplicate['ok'] is False and 'already exists' in duplicate['error']
    assert token_store_read(target)['gone']['sha256'] == hashlib.sha256(b'value').hexdigest()
    assert token_issue_drop('gone', path=str(target)) == {'ok': True, 'error': ''}
    assert token_store_read(target) == {}
    assert token_issue_drop('gone', path=str(target))['ok'] is False
    assert token_issue_add('', path=str(target))['ok'] is False
    assert token_issue_add('bad\x1bname', path=str(target))['ok'] is False
    assert token_issue_add('x', rights='nope', path=str(target))['ok'] is False
    assert token_issue_add('x', rights='events', path=str(target))['ok'] is True
    assert token_store_read(target)['x']['rights'] == ['events']


def test_token_store_two_processes_adding_at_once_lose_neither(tmp_path):
    """Separate processes adding at once: the lock and atomic replace keep every record."""
    target = str(tmp_path / 'state' / 'tokens.json')
    script = ('import sys\nfrom clacoto.token_.token_issue import token_issue_add\n'
              "got = token_issue_add(sys.argv[1], path=sys.argv[2])\n"
              'raise SystemExit(0 if got["ok"] else 3)\n')
    env = dict(os.environ)
    src = str(__import__('pathlib').Path(__file__).resolve().parents[2])
    env['PYTHONPATH'] = src + os.pathsep + env.get('PYTHONPATH', '')
    children = [subprocess.Popen([sys.executable, '-c', script, f'p{i}', target], env=env)
                for i in range(4)]
    assert [child.wait(timeout=30) for child in children] == [0, 0, 0, 0]
    names = [entry['name'] for entry in token_issue_list(path=target)]
    assert names == ['p0', 'p1', 'p2', 'p3']


def test_token_store_update_reads_changes_and_writes_under_the_lock(tmp_path):
    """The update callback sees the store, and only a changed result rewrites the file."""
    target = tmp_path / 'state' / 'tokens.json'
    assert token_issue_add('one', path=str(target), now=10.0)['ok'] is True
    before = target.stat().st_mtime_ns
    seen = []

    def no_change(tokens):
        seen.append(sorted(tokens))
        return 'unchanged', False

    assert token_store_update(target, no_change) == 'unchanged'
    assert seen == [['one']]
    assert target.stat().st_mtime_ns == before

    def change(tokens):
        tokens['one']['last_used'] = 99.0
        return 'changed', True

    assert token_store_update(target, change) == 'changed'
    assert token_store_read(target)['one']['last_used'] == 99.0


def test_token_store_touch_writes_last_used_at_most_once_a_minute(tmp_path):
    """last_used moves on a touch, then waits out a minute before the next write."""
    target = tmp_path / 'state' / 'tokens.json'
    assert token_issue_add('touch', path=str(target), now=100.0)['ok'] is True
    assert token_store_touch('touch', now=200.0, path=str(target)) is True
    assert token_store_read(target)['touch']['last_used'] == 200.0
    assert token_store_touch('touch', now=230.0, path=str(target)) is False
    assert token_store_read(target)['touch']['last_used'] == 200.0
    assert token_store_touch('touch', now=261.0, path=str(target)) is True
    assert token_store_read(target)['touch']['last_used'] == 261.0
    assert token_store_touch('missing', now=300.0, path=str(target)) is False


def test_token_addon_issue_writes_owner_only_file_and_never_overwrites_a_valid_token(tmp_path):
    """The add-on token lands in state/<name>/token 0600, the store keeps its hash, a valid file stays."""
    store = tmp_path / 'state' / 'tokens.json'
    state_home = tmp_path / 'state'
    got = token_issue_addon_issue('addon-one', path=str(store), state_home=str(state_home), now=5.0)
    assert got['ok'] is True and got['created'] is True and 'token' not in got
    token_file = state_home / 'addon-one' / 'token'
    assert token_file.exists() and token_file == token_issue_addon_path('addon-one', str(state_home))
    assert stat.S_IMODE(token_file.stat().st_mode) == 0o600
    assert stat.S_IMODE(token_file.parent.stat().st_mode) == 0o700
    plain = token_file.read_text(encoding='utf-8').strip()
    record = token_store_read(store)['addon-one']
    assert record['sha256'] == hashlib.sha256(plain.encode()).hexdigest()
    assert record['rights'] == ['events', 'jobs', 'human']
    assert plain not in json.dumps(got)
    # A second issue keeps the valid token file byte for byte.
    again = token_issue_addon_issue('addon-one', path=str(store), state_home=str(state_home), now=6.0)
    assert again['ok'] is True and again['created'] is False
    assert token_file.read_text(encoding='utf-8') == plain + '\n'
    assert token_store_read(store)['addon-one']['created'] == 5.0
    # A record from before a new right gets the right; the token itself stays.
    token_store_update(store, lambda tokens: (tokens['addon-one'].update(rights=['events', 'jobs']), True))
    renewed = token_issue_addon_issue('addon-one', path=str(store), state_home=str(state_home), now=6.5)
    assert renewed['ok'] is True and token_store_read(store)['addon-one']['rights'] == ['events', 'jobs', 'human']
    assert token_file.read_text(encoding='utf-8') == plain + '\n'
    # A broken/missing record gets a fresh token and file.
    token_store_update(store, lambda tokens: (tokens.pop('addon-one'), True))
    rebuilt = token_issue_addon_issue('addon-one', path=str(store), state_home=str(state_home), now=7.0)
    assert rebuilt['created'] is True
    assert token_file.read_text(encoding='utf-8').strip() != plain


def test_token_addon_drop_removes_the_record_and_the_token_file(tmp_path):
    """A removed add-on loses both its stored hash and its token file."""
    store = tmp_path / 'state' / 'tokens.json'
    state_home = tmp_path / 'state'
    assert token_issue_addon_issue('addon-two', path=str(store), state_home=str(state_home))['ok']
    token_file = state_home / 'addon-two' / 'token'
    assert token_file.exists()
    assert token_issue_addon_drop('addon-two', path=str(store), state_home=str(state_home))['ok']
    assert not token_file.exists()
    assert 'addon-two' not in token_store_read(store)


def test_token_addon_reconcile_issues_present_and_drops_removed_but_keeps_human_tokens(tmp_path):
    """Reconcile gives present add-ons tokens, drops removed ones with their files, keeps human tokens."""
    store = tmp_path / 'state' / 'tokens.json'
    state_home = tmp_path / 'state'
    human = token_issue_add('human', path=str(store), token='human-value')
    assert human['ok'] is True
    first = token_issue_addon_reconcile(['addon-a', 'addon-b'], path=str(store),
                                  state_home=str(state_home))
    assert first['ok'] is True and first['issued'] == ['addon-a', 'addon-b']
    assert (state_home / 'addon-a' / 'token').is_file()
    assert (state_home / 'addon-b' / 'token').is_file()
    token_a = (state_home / 'addon-a' / 'token').read_text(encoding='utf-8')
    second = token_issue_addon_reconcile(['addon-a', 'addon-c'], path=str(store),
                                   state_home=str(state_home))
    assert second['ok'] is True
    assert second['issued'] == ['addon-c'] and second['kept'] == ['addon-a']
    assert second['dropped'] == ['addon-b']
    assert (state_home / 'addon-a' / 'token').read_text(encoding='utf-8') == token_a
    assert not (state_home / 'addon-b' / 'token').exists()
    names = [entry['name'] for entry in token_issue_list(path=str(store))]
    assert names == ['addon-a', 'addon-c', 'human']
