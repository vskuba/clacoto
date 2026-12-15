"""`clacoto_home_guard_test`: every test runs under its own home, the real one stands still.

The guard lives in the root `conftest.py`: a temporary `HOME` for every test, and a tripwire on
the real `~/.claude` files. This file holds the promises that guard makes, each one provable
without touching the machine's home:

    (a) a test's `HOME`, `Path.home()` and `expanduser('~')` all point at a temporary directory
        with an empty `.claude/` in it — a write lands there, not in the person's home;
    (b) a subprocess started from a test inherits that home through the environment;
    (c) the redirect is a default, not a cage: a test that sets a home of its own is answered the
        same way by all three;
    (d) the tripwire sees a change of the watched files — proven on a stand-in home, so the check
        is exercised without a mark on the real one;
    (e) the watched files are not only settings: the machine's own entry point `~/.local/bin/cct`
        is watched as a link, because a repointed link leaves no other trace.
"""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

import conftest


def test_every_test_gets_its_own_home():
    """The redirect is in place for the whole test, and the temporary home comes seeded."""
    home = Path(os.environ['HOME'])
    assert home != conftest._REAL_HOME, 'the test runs under the machine home — the redirect is off'
    assert Path.home() == home and Path(os.path.expanduser('~')) == home
    assert (home / '.claude').is_dir(), 'the temporary home must come with an empty .claude/'


def test_a_subprocess_inherits_the_test_home():
    """A test spawns a process — it must see the same home, or it writes into the real one."""
    out = subprocess.run(
        [sys.executable, '-c',
         'import os; from pathlib import Path; print(os.environ["HOME"]); print(Path.home()); '
         'print((Path.home() / ".claude").is_dir())'],
        capture_output=True, text=True, check=True)
    home, path_home, seeded = out.stdout.split()
    assert home == os.environ['HOME'] == path_home
    assert seeded == 'True' and Path(home) != conftest._REAL_HOME


def test_a_test_can_still_pick_its_own_home(monkeypatch):
    """A test that needs another home keeps working: all three answers follow the environment."""
    mine = Path(os.environ['HOME']) / 'my-own-home'
    monkeypatch.setenv('HOME', str(mine))
    (mine / '.claude').mkdir(parents=True)
    (mine / '.claude' / 'settings.json').write_text(json.dumps({'statusLine': 'mine'}),
                                                    encoding='utf-8')
    assert Path.home() == mine and Path(os.path.expanduser('~')) == mine
    assert json.loads((Path.home() / '.claude' / 'settings.json').read_text(encoding='utf-8'))


def test_the_tripwire_sees_a_real_home_write(tmp_path):
    """A write into a real home is a change the tripwire reports — on a stand-in home."""
    home = tmp_path / 'real-home'
    (home / '.claude').mkdir(parents=True)
    (home / '.claude' / 'settings.json').write_text('{"statusLine": "mine"}', encoding='utf-8')

    shallow = conftest.clacoto_home_state(home)
    deep = conftest.clacoto_home_state(home, deep=True)
    assert shallow['.claude/settings.json'] is not None and deep['.claude.json'] is None

    (home / '.claude' / 'settings.json').write_text('{"enabledPlugins": {"clacoto@clacoto": true}}',
                                                    encoding='utf-8')
    after = conftest.clacoto_home_state(home, deep=True)
    lines = conftest.clacoto_home_diff(shallow, conftest.clacoto_home_state(home))
    assert len(lines) == 1 and lines[0].startswith('.claude/settings.json:')
    assert len(conftest.clacoto_home_diff(deep, after)) == 1
    assert 'the test run changed the real home' in conftest._clacoto_home_complaint(home, lines)


def test_the_tripwire_check_fails_a_real_home_write(tmp_path):
    """The tripwire itself: a changed watched file fails the run, a still one does not."""
    home = tmp_path / 'real-home'
    (home / '.claude').mkdir(parents=True)
    (home / '.claude' / 'settings.json').write_text('{"statusLine": "mine"}', encoding='utf-8')

    before = conftest.clacoto_home_state(home)
    assert conftest.clacoto_home_check(home, before) == []          # nothing moved — nothing to say

    (home / '.claude' / 'settings.json').write_text('{"enabledPlugins": {"clacoto@clacoto": true}}',
                                                    encoding='utf-8')
    with pytest.raises(AssertionError, match='changed the real home'):
        conftest.clacoto_home_check(home, before)


def test_the_guard_watches_the_claude_settings_files():
    """The watched set is the person's settings and entry point; a file that is not there is watched as missing."""
    assert conftest.CLACOTO_HOME_GUARD_FILES == ('.claude/settings.json', '.claude/settings.local.json',
                                                 '.claude/CLAUDE.md', '.claude.json', '.local/bin/cct')
    assert conftest.CLACOTO_HOME_STRICT_FILES == ('.claude/settings.json', '.claude/settings.local.json',
                                                  '.claude/CLAUDE.md', '.local/bin/cct')
    assert conftest.clacoto_home_state(Path('/no/such/home')) == {rel: None
                                                                 for rel in conftest.CLACOTO_HOME_GUARD_FILES}


def test_the_tripwire_sees_a_repointed_entry_point(tmp_path):
    """The incident shape: `~/.local/bin/cct` moved into a session worktree — a moved link is a change."""
    home = tmp_path / 'real-home'
    stay = tmp_path / 'checkout'
    (home / '.local' / 'bin').mkdir(parents=True)
    (stay / 'bin').mkdir(parents=True)
    (stay / 'bin' / 'cct').write_text('#!/bin/sh\n', encoding='utf-8')
    link = home / '.local' / 'bin' / 'cct'
    link.symlink_to(stay / 'bin' / 'cct')

    before = conftest.clacoto_home_state(home)
    assert conftest.clacoto_home_check(home, before) == []          # the link stands still

    worktree = tmp_path / 'worktree' / '.claude' / 'worktrees' / 'session-1'
    (worktree / 'bin').mkdir(parents=True)
    (worktree / 'bin' / 'cct').write_text('#!/bin/sh\n', encoding='utf-8')
    link.unlink()
    link.symlink_to(worktree / 'bin' / 'cct')

    lines = conftest.clacoto_home_diff(before, conftest.clacoto_home_state(home))
    assert len(lines) == 1 and lines[0].startswith('.local/bin/cct:')
    with pytest.raises(AssertionError, match='changed the real home'):
        conftest.clacoto_home_check(home, before)


def test_a_move_no_test_caused_is_reported_not_failed():
    """The note set moves on its own: a change there is a line at the end of the session."""
    before = len(conftest._CLACOTO_HOME_NOTES)
    conftest._clacoto_home_note(Path('/stand-in/home'), ['.claude.json: 1 -> 2'])
    assert len(conftest._CLACOTO_HOME_NOTES) == before + 1
    assert 'stand-in/home' in conftest._CLACOTO_HOME_NOTES[-1]
    conftest._CLACOTO_HOME_NOTES.pop()          # the run's own summary stays the run's own