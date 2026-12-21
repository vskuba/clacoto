"""`clacoto_home_guard_test`: every test runs under its own home, the real one stands still.

The guard is the shared plugin `clacoto_tools.tests_.tests_isolation`: a temporary `HOME` for every
test, and a tripwire on the real `~/.claude` files. This file holds the promises that guard
makes, each one provable without touching the machine's home:

    (a) a test's `HOME`, `Path.home()` and `expanduser('~')` all point at a temporary directory
        with an empty `.claude/` in it — a write lands there, not in the person's home;
    (b) a subprocess started from a test inherits that home through the environment;
    (c) the redirect is a default, not a cage: a test that sets a home of its own is answered the
        same way by all three;
    (d) the tripwire sees a change of the watched files — proven on a stand-in home, so the check
        is exercised without a mark on the real one;
    (e) the watched files are not only settings: the machine's own entry point `~/.local/bin/cct`
        is watched as a link, because a repointed link leaves no other trace;
    (f) the cache and config dirs live inside the temporary home: `XDG_CACHE_HOME` and
        `XDG_CONFIG_HOME` point there, so a cache write never reaches the real `~/.cache`;
    (g) the console environment is clean: the session-id names the usage reader drops are gone
        and the probe mark is on — a suite run is a probe, not a person's session;
    (h) the opt-out works: a test marked `clacoto_real_env` runs with the machine's real home.
"""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from clacoto_tools.tests_ import tests_isolation as isolation


def test_every_test_gets_its_own_home():
    """The redirect is in place for the whole test, and the temporary home comes seeded."""
    home = Path(os.environ['HOME'])
    assert home != isolation._REAL_HOME, 'the test runs under the machine home — the redirect is off'
    assert Path.home() == home and Path(os.path.expanduser('~')) == home
    assert (home / '.claude').is_dir(), 'the temporary home must come with an empty .claude/'


def test_the_cache_and_config_dirs_live_in_the_temporary_home():
    """`XDG_CACHE_HOME` and `XDG_CONFIG_HOME` point inside the temporary home: a cache write
    lands there, never in the real `~/.cache` — the journals the real home keeps stay still."""
    home = Path(os.environ['HOME'])
    assert home != isolation._REAL_HOME
    assert Path(os.environ['XDG_CACHE_HOME']) == home / '.cache'
    assert Path(os.environ['XDG_CONFIG_HOME']) == home / '.config'
    assert (home / '.cache').is_dir() and (home / '.config').is_dir()


def test_the_console_environment_is_a_probe_environment():
    """The suite run is a probe: every session-id name the usage reader drops is gone and the
    probe mark is on — the journal records a test run as probe+synthetic, not as the human's."""
    from clacoto.tool_.tool_usage import TOOL_USAGE_PROBE_ENV, TOOL_USAGE_SESSION_ENV
    for name in TOOL_USAGE_SESSION_ENV:
        assert os.environ.get(name) is None, f'{name} survived into the test environment'
    assert os.environ.get(TOOL_USAGE_PROBE_ENV) == '1'


def test_a_subprocess_inherits_the_test_home():
    """A test spawns a process — it must see the same home, or it writes into the real one."""
    out = subprocess.run(
        [sys.executable, '-c',
         'import os; from pathlib import Path; print(os.environ["HOME"]); print(Path.home()); '
         'print((Path.home() / ".claude").is_dir())'],
        capture_output=True, text=True, check=True)
    home, path_home, seeded = out.stdout.split()
    assert home == os.environ['HOME'] == path_home
    assert seeded == 'True' and Path(home) != isolation._REAL_HOME


def test_a_test_can_still_pick_its_own_home(monkeypatch):
    """A test that needs another home keeps working: all three answers follow the environment."""
    mine = Path(os.environ['HOME']) / 'my-own-home'
    monkeypatch.setenv('HOME', str(mine))
    (mine / '.claude').mkdir(parents=True)
    (mine / '.claude' / 'settings.json').write_text(json.dumps({'statusLine': 'mine'}),
                                                    encoding='utf-8')
    assert Path.home() == mine and Path(os.path.expanduser('~')) == mine
    assert json.loads((Path.home() / '.claude' / 'settings.json').read_text(encoding='utf-8'))


@pytest.mark.clacoto_real_env
def test_the_opt_out_marker_keeps_the_machine_home():
    """A test marked `clacoto_real_env` runs with the machine's real home — no redirect."""
    assert Path(os.environ['HOME']) == isolation._REAL_HOME
    assert Path.home() == isolation._REAL_HOME


def test_the_tripwire_sees_a_real_home_write(tmp_path):
    """A write into a real home is a change the tripwire reports — on a stand-in home."""
    home = tmp_path / 'real-home'
    (home / '.claude').mkdir(parents=True)
    (home / '.claude' / 'settings.json').write_text('{"statusLine": "mine"}', encoding='utf-8')

    shallow = isolation.tests_isolation_home_state(home)
    deep = isolation.tests_isolation_home_state(home, deep=True)
    assert shallow['.claude/settings.json'] is not None and deep['.claude.json'] is None

    (home / '.claude' / 'settings.json').write_text('{"enabledPlugins": {"clacoto@clacoto": true}}',
                                                    encoding='utf-8')
    after = isolation.tests_isolation_home_state(home, deep=True)
    lines = isolation.tests_isolation_home_diff(shallow, isolation.tests_isolation_home_state(home))
    assert len(lines) == 1 and lines[0].startswith('.claude/settings.json:')
    assert len(isolation.tests_isolation_home_diff(deep, after)) == 1
    assert 'the test run changed the real home' in isolation._clacoto_home_complaint(home, lines)


def test_the_tripwire_check_fails_a_real_home_write(tmp_path):
    """The tripwire itself: a changed watched file fails the run, a still one does not."""
    home = tmp_path / 'real-home'
    (home / '.claude').mkdir(parents=True)
    (home / '.claude' / 'settings.json').write_text('{"statusLine": "mine"}', encoding='utf-8')

    before = isolation.tests_isolation_home_state(home)
    assert isolation.tests_isolation_home_check(home, before) == []         # nothing moved — nothing to say

    (home / '.claude' / 'settings.json').write_text('{"enabledPlugins": {"clacoto@clacoto": true}}',
                                                    encoding='utf-8')
    with pytest.raises(AssertionError, match='changed the real home'):
        isolation.tests_isolation_home_check(home, before)


def test_the_guard_watches_the_claude_settings_files():
    """The watched set is the person's settings and entry point; a file that is not there is watched as missing.

    The unified journal rides at the end of both sets — the D1 rule: no test appends to the real
    journal; the entry is the ledger-derived one, so the check names no path of another owner.
    """
    journal = (isolation.CLACOTO_HOME_JOURNAL_FILE,)
    assert isolation.CLACOTO_HOME_GUARD_FILES == ('.claude/settings.json', '.claude/settings.local.json',
                                                  '.claude/CLAUDE.md', '.claude.json', '.local/bin/cct') + journal
    assert isolation.CLACOTO_HOME_STRICT_FILES == ('.claude/settings.json', '.claude/settings.local.json',
                                                   '.claude/CLAUDE.md', '.local/bin/cct') + journal
    assert isolation.tests_isolation_home_state(Path('/no/such/home')) == {rel: None
                                                                  for rel in isolation.CLACOTO_HOME_GUARD_FILES}


def test_the_tripwire_sees_a_repointed_entry_point(tmp_path):
    """The incident shape: `~/.local/bin/cct` moved into a session worktree — a moved link is a change."""
    home = tmp_path / 'real-home'
    stay = tmp_path / 'checkout'
    (home / '.local' / 'bin').mkdir(parents=True)
    (stay / 'bin').mkdir(parents=True)
    (stay / 'bin' / 'cct').write_text('#!/bin/sh\n', encoding='utf-8')
    link = home / '.local' / 'bin' / 'cct'
    link.symlink_to(stay / 'bin' / 'cct')

    before = isolation.tests_isolation_home_state(home)
    assert isolation.tests_isolation_home_check(home, before) == []         # the link stands still

    worktree = tmp_path / 'worktree' / '.claude' / 'worktrees' / 'session-1'
    (worktree / 'bin').mkdir(parents=True)
    (worktree / 'bin' / 'cct').write_text('#!/bin/sh\n', encoding='utf-8')
    link.unlink()
    link.symlink_to(worktree / 'bin' / 'cct')

    lines = isolation.tests_isolation_home_diff(before, isolation.tests_isolation_home_state(home))
    assert len(lines) == 1 and lines[0].startswith('.local/bin/cct:')
    with pytest.raises(AssertionError, match='changed the real home'):
        isolation.tests_isolation_home_check(home, before)


def test_a_move_no_test_caused_is_reported_not_failed():
    """The note set moves on its own: a change there is a line at the end of the session."""
    before = len(isolation._CLACOTO_HOME_NOTES)
    isolation._clacoto_home_note(Path('/stand-in/home'), ['.claude.json: 1 -> 2'])
    assert len(isolation._CLACOTO_HOME_NOTES) == before + 1
    assert 'stand-in/home' in isolation._CLACOTO_HOME_NOTES[-1]
    isolation._CLACOTO_HOME_NOTES.pop()         # the run's own summary stays the run's own
