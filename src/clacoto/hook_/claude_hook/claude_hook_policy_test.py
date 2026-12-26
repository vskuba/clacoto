"""
Tests of the common checkpoint policy (`claude_hook_policy`): memory rotting, the nit counter, and
the choice of the writable place — without a network, live hooks, or a real `~/.cache`.

The memory is an ordinary json under `tmp_path`, the clock — the `now` parameter; the only branch
where the clock has nowhere to be substituted (`claude_hook_policy_forget`) is checked on a fresh record.
`_git_hook_dir` is checked under a fictitious git directory in `tmp_path`, not under the
real repository of the suite.
"""
import importlib
import json
import warnings

import pytest

from clacoto.hook_.claude_hook import claude_hook_answer as new_answer
from clacoto.hook_.claude_hook import claude_hook_policy
from clacoto.hook_.claude_hook.claude_hook_policy import (CLAUDE_HOOK_POLICY_SEEN_FOR, claude_hook_policy_asked,
                                           claude_hook_policy_command_valve, claude_hook_policy_forget,
                                           claude_hook_policy_note, claude_hook_policy_noted,
                                           claude_hook_policy_off, claude_hook_policy_remember,
                                           claude_hook_policy_spot, claude_hook_policy_valve_names)

NOW = 1_700_000_000.0
KEY = 'session-abc'


def test_valve_reads_own_env_name(monkeypatch):
    """The release valve — its own long variable: set — the checkpoint goes silent."""
    assert claude_hook_policy_off('CLAUDE_HOOK_POLICY_SOMETHING_CHECK_PASS') is False
    monkeypatch.setenv('CLAUDE_HOOK_POLICY_SOMETHING_CHECK_PASS', '1')
    assert claude_hook_policy_off('CLAUDE_HOOK_POLICY_SOMETHING_CHECK_PASS') is True


def test_valve_reads_a_leading_command_assignment(monkeypatch):
    """⚠ The command form: the hook's environment never sees a `NAME=1 cmd` prefix — the text does."""
    monkeypatch.delenv('CLAUDE_GATE_SOMETHING_PASS', raising=False)

    assert claude_hook_policy_off('CLAUDE_GATE_SOMETHING_PASS',
                                command='CLAUDE_GATE_SOMETHING_PASS=1 git push') is True
    assert claude_hook_policy_off('CLAUDE_GATE_SOMETHING_PASS',
                                command='FOO=1 CLAUDE_GATE_SOMETHING_PASS=1 git push') is True
    assert claude_hook_policy_off('CLAUDE_GATE_SOMETHING_PASS',
                                command='cd x && CLAUDE_GATE_SOMETHING_PASS=1 git push') is True
    assert claude_hook_policy_off('CLAUDE_GATE_SOMETHING_PASS', command='git push') is False
    assert claude_hook_policy_off('CLAUDE_GATE_SOMETHING_PASS') is False


def test_command_valve_position_and_value(monkeypatch):
    """The assignment leads a segment and carries a value; an argument or an empty value is not a valve."""
    monkeypatch.delenv('CLAUDE_GATE_SOMETHING_PASS', raising=False)
    name = 'CLAUDE_GATE_SOMETHING_PASS'

    assert claude_hook_policy_command_valve(name, f'{name}="1" git push') is True
    assert claude_hook_policy_command_valve(name, f'{name}=0 git push') is True   # as the env form: set is set
    assert claude_hook_policy_command_valve(name, f'{name}= git push') is False
    assert claude_hook_policy_command_valve(name, f'echo {name}=1') is False
    assert claude_hook_policy_command_valve(name, f'git push {name}=1') is False
    assert claude_hook_policy_command_valve(name, f'X{name}=1 git push') is False
    assert claude_hook_policy_command_valve(name, f'{name.lower()}=1 git push') is False
    assert claude_hook_policy_command_valve(name, '') is False
    assert claude_hook_policy_command_valve(name, None) is False


def test_valve_names_gives_both_spellings_new_first():
    """One function gives both spellings of a switch, whichever is passed in; a plain name has only itself."""
    assert claude_hook_policy_valve_names('CLAUDE_HOOK_DEPLOY_PASS') == \
        ('CLAUDE_HOOK_DEPLOY_PASS', 'CLAUDE_GATE_DEPLOY_PASS')
    assert claude_hook_policy_valve_names('CLAUDE_GATE_DEPLOY_PASS') == \
        ('CLAUDE_HOOK_DEPLOY_PASS', 'CLAUDE_GATE_DEPLOY_PASS')
    assert claude_hook_policy_valve_names('FAKE_VALVE') == ('FAKE_VALVE',)
    assert claude_hook_policy_valve_names('') == ()


def test_valve_env_old_and_new_spellings_release_each_other(monkeypatch):
    """An add-on declaring the old spelling is switched off by the new one, and the other way round."""
    monkeypatch.delenv('CLAUDE_HOOK_DEPLOY_PASS', raising=False)
    monkeypatch.delenv('CLAUDE_GATE_DEPLOY_PASS', raising=False)

    monkeypatch.setenv('CLAUDE_GATE_DEPLOY_PASS', '1')
    assert claude_hook_policy_off('CLAUDE_HOOK_DEPLOY_PASS') is True
    assert claude_hook_policy_off('CLAUDE_GATE_DEPLOY_PASS') is True
    monkeypatch.delenv('CLAUDE_GATE_DEPLOY_PASS')

    monkeypatch.setenv('CLAUDE_HOOK_DEPLOY_PASS', '1')
    assert claude_hook_policy_off('CLAUDE_GATE_DEPLOY_PASS') is True
    assert claude_hook_policy_off('CLAUDE_HOOK_DEPLOY_PASS') is True


def test_valve_command_prefix_old_and_new_spellings_release_each_other(monkeypatch):
    """A command prefix in either spelling releases a switch declared in either spelling."""
    monkeypatch.delenv('CLAUDE_HOOK_DEPLOY_PASS', raising=False)
    monkeypatch.delenv('CLAUDE_GATE_DEPLOY_PASS', raising=False)

    assert claude_hook_policy_off('CLAUDE_HOOK_DEPLOY_PASS',
                                  command='CLAUDE_GATE_DEPLOY_PASS=1 git push') is True
    assert claude_hook_policy_off('CLAUDE_GATE_DEPLOY_PASS',
                                  command='CLAUDE_HOOK_DEPLOY_PASS=1 git push') is True
    assert claude_hook_policy_command_valve('CLAUDE_HOOK_DEPLOY_PASS',
                                            'CLAUDE_GATE_DEPLOY_PASS=1 git push') is True
    assert claude_hook_policy_command_valve('CLAUDE_GATE_DEPLOY_PASS',
                                            'CLAUDE_HOOK_DEPLOY_PASS=1 git push') is True
    assert claude_hook_policy_off('CLAUDE_HOOK_DEPLOY_PASS', command='git push') is False


def test_spot_prefers_old_spot_dir_spelling(tmp_path, monkeypatch):
    """The old `CLAUDE_GATE_SPOT_DIR` still names the first place, like the new one."""
    named = tmp_path / 'spot'
    monkeypatch.setenv('CLAUDE_GATE_SPOT_DIR', str(named))

    assert claude_hook_policy_spot(tmp_path / 'sub' / 'mem.json') == named / 'mem.json'


def test_note_round_trip_keeps_hook_fields(tmp_path):
    """The written comes back as the checkpoint's field; `at` is set by the memory, not by the caller.

    A renamed memory file is not read back: the file lives one day, so the rename costs
    one repeated question and nothing else.
    """
    seen = tmp_path / 'seen.json'
    claude_hook_policy_note(KEY, seen, {'web': True}, now=NOW)

    got = claude_hook_policy_noted(KEY, seen, now=NOW)

    assert got['web'] is True and got['at'] == NOW

    old = tmp_path / 'claude_hook_gate_seen.json'
    claude_hook_policy_note('old-key', old, {'asks': 2}, now=NOW)
    new = tmp_path / 'claude_hook_seen.json'

    assert claude_hook_policy_asked('old-key', new, now=NOW) == 0

    claude_hook_policy_note('old-key', new, {'asks': 3}, now=NOW)

    assert json.loads(new.read_text(encoding='utf-8'))['old-key']['asks'] == 3


def test_record_expires_exactly_on_the_day_boundary(tmp_path):
    """A day we live, exactly at a day — rotted: do not interfere within a session, say it again tomorrow."""
    seen = tmp_path / 'seen.json'
    claude_hook_policy_note(KEY, seen, {'asks': 1}, now=NOW)

    assert claude_hook_policy_noted(KEY, seen, now=NOW + CLAUDE_HOOK_POLICY_SEEN_FOR - 1) != {}
    assert claude_hook_policy_noted(KEY, seen, now=NOW + CLAUDE_HOOK_POLICY_SEEN_FOR) == {}
    assert claude_hook_policy_asked(KEY, seen, now=NOW + CLAUDE_HOOK_POLICY_SEEN_FOR) == 0


def test_remember_increments_and_keeps_other_fields(tmp_path):
    """The counter up by one, the walk verdict under the same key is not erased."""
    seen = tmp_path / 'seen.json'
    claude_hook_policy_note(KEY, seen, {'web': True}, now=NOW)
    claude_hook_policy_remember(KEY, seen, now=NOW)
    claude_hook_policy_remember(KEY, seen, now=NOW)

    got = claude_hook_policy_noted(KEY, seen, now=NOW)

    assert got['asks'] == 2 and got['web'] is True
    assert claude_hook_policy_asked(KEY, seen, now=NOW) == 2


def test_forget_drops_episode_and_releaves_file_untouched(tmp_path):
    """The episode is forgotten — the counter is reset; forget does not touch a foreign key at all."""
    seen = tmp_path / 'seen.json'
    claude_hook_policy_note(KEY, seen, {'asks': 1})
    claude_hook_policy_note('other-key', seen, {'asks': 5})
    claude_hook_policy_forget('missing-key', seen)                       # the foreign one is absent — the file is intact

    assert set(claude_hook_policy._load(seen)) == {KEY, 'other-key'}
    claude_hook_policy_forget(KEY, seen)

    assert claude_hook_policy_asked(KEY, seen) == 0
    assert claude_hook_policy_asked('other-key', seen) == 5


def test_broken_memory_reads_empty(tmp_path):
    """Broken json, a list instead of a dict, a non-dict record, `at` garbage — the memory is empty, not an exception."""
    variants = ['{broken', '[1, 2]', json.dumps({'a': 'not a dict',
                                                  'b': {'at': 'yesterday'}})]

    for raw in variants:
        seen = tmp_path / 'seen.json'
        seen.write_text(raw, encoding='utf-8')

        assert claude_hook_policy_noted('a', seen, now=NOW) == {}


def test_note_swallows_unwritable_spot(tmp_path):
    """The directory is closed for writing — note stays silent instead of dropping the hook: swallowing is cheaper than falling."""
    afile = tmp_path / 'afile'
    afile.write_text('x', encoding='utf-8')

    claude_hook_policy_note(KEY, afile / 'mem.json', {'asks': 1}, now=NOW)     # nothing can be born

    assert claude_hook_policy_noted(KEY, afile / 'mem.json', now=NOW) == {}


def test_spot_prefers_named_dir(tmp_path, monkeypatch):
    """The named `CLAUDE_HOOK_POLICY_SPOT_DIR` — the first place, regardless of the author's place."""
    named = tmp_path / 'spot'
    monkeypatch.setenv(claude_hook_policy.CLAUDE_HOOK_POLICY_SPOT_DIR, str(named))

    assert claude_hook_policy_spot(tmp_path / 'sub' / 'mem.json') == named / 'mem.json'


def test_spot_takes_author_place_when_writable(tmp_path):
    """No valve, the author's place is writable — the author it is, without touching git."""
    assert claude_hook_policy_spot(tmp_path / 'mem.json') == tmp_path / 'mem.json'


def test_spot_falls_back_into_git_dir(tmp_path, monkeypatch):
    """The home directory is closed (the harness sandbox) — the memory moves into `.git/claude_hook`."""
    repo = tmp_path / 'repo'
    (repo / '.git').mkdir(parents=True)
    blocked = tmp_path / 'afile'
    blocked.write_text('x', encoding='utf-8')
    monkeypatch.chdir(repo)

    assert claude_hook_policy_spot(blocked / 'mem.json') == repo / '.git' / 'claude_hook' / 'mem.json'


def test_spot_follows_worktree_gitdir_line(tmp_path, monkeypatch):
    """Worktree: `.git` — a file with a `gitdir:` line; the memory is put into the directory it points to."""
    main = tmp_path / 'main'
    (main / '.git').mkdir(parents=True)
    work = tmp_path / 'work'
    work.mkdir()
    (work / '.git').write_text(f'gitdir: {main}/.git/worktrees/w1\n', encoding='utf-8')
    blocked = tmp_path / 'afile'
    blocked.write_text('x', encoding='utf-8')
    monkeypatch.chdir(work)

    assert claude_hook_policy_spot(blocked / 'mem.json') == \
        main / '.git' / 'worktrees' / 'w1' / 'claude_hook' / 'mem.json'


def test_spot_returns_author_when_nothing_writable(tmp_path, monkeypatch):
    """No valve, no write, no git — the author's place is returned: the `_dump`-silent one and the checkpoint decide."""
    blocked = tmp_path / 'afile'
    blocked.write_text('x', encoding='utf-8')
    monkeypatch.chdir(tmp_path)                                   # not a git repository

    assert claude_hook_policy_spot(blocked / 'mem.json') == blocked / 'mem.json'


def test_note_cleans_stale_entries_on_write(tmp_path):
    """The write cleans the rotted: the memory file does not grow with past episodes."""
    seen = tmp_path / 'seen.json'
    claude_hook_policy_note('old', seen, {'asks': 1}, now=NOW - CLAUDE_HOOK_POLICY_SEEN_FOR - 1)
    claude_hook_policy_note('fresh', seen, {'asks': 1}, now=NOW)

    assert set(json.loads(seen.read_text(encoding='utf-8'))) == {'fresh'}


def test_writable_touches_nothing(tmp_path):
    """A trial open in append mode: the content and the mtime of an existing file do not change."""
    spot = tmp_path / 'mem.json'
    spot.write_text('{"keep": 1}', encoding='utf-8')
    before = spot.stat().st_mtime_ns

    assert claude_hook_policy._writable(spot) is True

    assert spot.read_text(encoding='utf-8') == '{"keep": 1}'
    assert spot.stat().st_mtime_ns == before


@pytest.mark.parametrize('path,extra_blind,expected', [
    ('/repo/app/tool.py', (), 'first'),
    ('/repo/app/tool.md', (), 'not_code'),
    ('/repo/scratchpad/tool.py', ('scratchpad/',), 'blind'),
    ('/repo/app/.venv/lib/tool.py', ('/.venv/',), 'blind'),
    ('/repo/web/node_modules/tool.py', ('node_modules/',), 'blind'),
    ('/repo/app/migrations/0001_init.py', ('migrations/',), 'blind'),
    ('/repo/clacoto/tool_/x.py', (), 'blind'),
    ('/repo/.clacoto/tool_/x.py', (), 'first'),
])
def test_policy_once_path_table(tmp_path, monkeypatch, path, extra_blind, expected):
    """The shared pass answers by path alone, the same table the two write hooks used
    before the dedup: valve first, then suffix, then blind, then find, then memory."""
    monkeypatch.delenv('CLAUDE_HOOK_POLICY_TABLE_PASS', raising=False)
    seen = tmp_path / 'seen.json'
    state, findings = claude_hook_policy.claude_hook_policy_once(
        path, seen, valve='CLAUDE_HOOK_POLICY_TABLE_PASS', suffixes=('.py',),
        extra_blind=extra_blind, find=lambda: [('hit',)], now=NOW)
    assert state == expected
    assert findings == ([('hit',)] if expected in ('first', 'again') else [])
    if expected == 'first':
        # the same path again is `again`, the memory was written by the first call
        state, _ = claude_hook_policy.claude_hook_policy_once(
            path, seen, valve='CLAUDE_HOOK_POLICY_TABLE_PASS', suffixes=('.py',),
            extra_blind=extra_blind, find=lambda: [('hit',)], now=NOW)
        assert state == 'again'


def test_policy_once_valve_and_no_find(tmp_path, monkeypatch):
    """A released valve beats every path, and a find without hits closes the episode."""
    monkeypatch.setenv('CLAUDE_HOOK_POLICY_TABLE_PASS', '1')
    seen = tmp_path / 'seen.json'
    assert claude_hook_policy.claude_hook_policy_once(
        '/repo/app/tool.py', seen, valve='CLAUDE_HOOK_POLICY_TABLE_PASS', suffixes=('.py',),
        extra_blind=(), find=lambda: [('hit',)], now=NOW)[0] == 'released'
    monkeypatch.delenv('CLAUDE_HOOK_POLICY_TABLE_PASS')
    assert claude_hook_policy.claude_hook_policy_once(
        '/repo/app/tool.py', seen, valve='CLAUDE_HOOK_POLICY_TABLE_PASS', suffixes=('.py',),
        extra_blind=(), find=lambda: [], now=NOW)[0] == 'none'

def test_old_policy_address_answers_with_the_new_module():
    """`gate.claude_hook_gate` imports the canonical policy module, old names included."""
    with warnings.catch_warnings():
        warnings.simplefilter('ignore', DeprecationWarning)
        old = importlib.import_module('clacoto.hook_.claude_hook.gate.claude_hook_gate')
    assert old is claude_hook_policy
    for name in ('off', 'command_valve', 'spot', 'noted', 'note', 'asked', 'remember',
                 'forget'):
        old_name = f'claude_hook_gate_{name}'
        assert getattr(old, old_name) is getattr(claude_hook_policy, f'claude_hook_policy_{name}')


def test_old_answer_address_answers_with_the_new_module():
    """`gate.claude_hook_gate_answer` imports the canonical answer module, old names too."""
    with warnings.catch_warnings():
        warnings.simplefilter('ignore', DeprecationWarning)
        old = importlib.import_module('clacoto.hook_.claude_hook.gate.claude_hook_gate_answer')
    assert old is new_answer
    assert old.claude_hook_gate_answer is new_answer.claude_hook_answer
    assert (old.claude_hook_gate_answer_failure_widget
            is new_answer.claude_hook_answer_failure_widget)


def test_old_names_work_from_the_old_address(monkeypatch):
    """The names add-ons actually use work through the old address, not only by identity."""
    monkeypatch.delenv('CLAUDE_GATE_DEPLOY_PASS', raising=False)
    with warnings.catch_warnings():
        warnings.simplefilter('ignore', DeprecationWarning)
        old = importlib.import_module('clacoto.hook_.claude_hook.gate.claude_hook_gate')
    assert old.claude_hook_gate_off('CLAUDE_GATE_DEPLOY_PASS', command='echo hi') is False
    assert old.claude_hook_gate_off('CLAUDE_GATE_DEPLOY_PASS',
                                   command='CLAUDE_GATE_DEPLOY_PASS=1 echo hi') is True


@pytest.fixture(autouse=True)
def _no_spot_env(monkeypatch):
    """No valves and substitutions from the owner's environment: the memory tests are sealed."""
    monkeypatch.delenv(claude_hook_policy.CLAUDE_HOOK_POLICY_SPOT_DIR, raising=False)

