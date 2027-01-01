"""Tests of the cached stats report's self-refresh: paths, the age check, the lock and the detached spawn.

The spawn is checked against a standing-in `subprocess.Popen` — no real child runs, no stats are
collected. The age and lock checks take a substituted "now" or an ancient mtime, so the tests
never wait on the wall clock. The tick's guards (off switch, probe mark, pytest) are checked to
hold the spawn; the common fresh case is one stat and an immediate answer.

Search: stats cache freshness test, stats refresh lock takeover, detached spawn never twice, tick guards
"""
import os
import sys
import subprocess
import time

import pytest

from clacoto.clacoto import clacoto_stats_cache as cache


@pytest.fixture
def report(tmp_path, monkeypatch):
    """A temporary home with the report folder; returns the folder path."""
    monkeypatch.setenv('HOME', str(tmp_path))
    monkeypatch.delenv('CLACOTO_STATS_REFRESH', raising=False)
    monkeypatch.delenv('CLACOTO_USAGE_PROBE', raising=False)
    monkeypatch.delenv('CLAUDE_PLUGIN_DATA', raising=False)
    folder = tmp_path / '.cache' / 'clacoto' / 'report'
    folder.mkdir(parents=True)
    return folder


def test_paths_expand_the_home_at_call_time(report):
    """The cache paths follow HOME at call time, not at import."""
    html, js, lock = cache.clacoto_stats_cache_paths()
    assert html == str(report / 'stats.html')
    assert js == str(report / 'stats.json')
    assert lock == str(report / 'stats.lock')
    assert cache.clacoto_stats_cache_dir() == str(report)


def test_cache_dir_env_override_keeps_a_preview_out_of_the_live_cache(report, tmp_path, monkeypatch):
    """An explicit cache directory override moves every report path with it."""
    own = tmp_path / 'preview-report'
    monkeypatch.setenv(cache.CLACOTO_STATS_CACHE_DIR_ENV, str(own))
    assert cache.clacoto_stats_cache_dir() == str(own)
    assert cache.clacoto_report_dir('stats.json') == str(own / 'stats.json')
    assert cache.clacoto_stats_cache_paths()[1] == str(own / 'stats.json')


def test_fresh_and_due_by_age(report):
    """A missing model is due; a young one is fresh; an old one without a lock is due."""
    assert cache.clacoto_stats_cache_fresh() is False       # no model yet
    assert cache.clacoto_stats_cache_due() is True          # missing — the first prompt builds it
    _model(report, age_s=10)
    assert cache.clacoto_stats_cache_fresh() is True
    assert cache.clacoto_stats_cache_due() is False
    _model(report, age_s=cache.CLACOTO_STATS_CACHE_TTL_S + 60)
    assert cache.clacoto_stats_cache_fresh() is False
    assert cache.clacoto_stats_cache_due() is True          # stale and no lock — refresh


def test_a_model_of_the_previous_release_is_stale(report, tmp_path, monkeypatch):
    """A young model collected before the running environment was released is collected again."""
    prefix = tmp_path / 'venv'
    prefix.mkdir()
    monkeypatch.setattr(cache.sys, 'prefix', str(prefix))
    _model(report, age_s=100)
    assert cache.clacoto_stats_cache_fresh() is True        # no release mark: the age decides
    mark = prefix / cache.CLACOTO_STATS_RELEASE_FILE
    mark.write_text('{}', encoding='utf-8')
    assert cache.clacoto_stats_cache_fresh() is False
    assert cache.clacoto_stats_cache_due() is True
    os.utime(mark, (time.time() - 200, time.time() - 200))
    assert cache.clacoto_stats_cache_fresh() is True


def test_a_fresh_lock_holds_the_refresh(report):
    """A fresh lock holds a stale model's refresh and is never taken twice."""
    _model(report, age_s=cache.CLACOTO_STATS_CACHE_TTL_S + 60)
    assert cache.clacoto_stats_cache_lock_acquire() is True
    assert cache.clacoto_stats_cache_due() is False         # stale, but a refresher is at work
    assert cache.clacoto_stats_cache_lock_acquire() is False  # never take a fresh lock twice
    cache.clacoto_stats_cache_lock_release()
    assert cache.clacoto_stats_cache_due() is True          # released — due again


def test_a_stale_lock_is_taken_over(report):
    """A lock older than the stale window is a crashed refresher's — the next tick retakes it."""
    _model(report, age_s=cache.CLACOTO_STATS_CACHE_TTL_S + 60)
    lock = report / 'stats.lock'
    lock.write_text('999999 0\n')
    old = time.time() - cache.CLACOTO_STATS_LOCK_STALE_S - 60
    os.utime(lock, (old, old))
    assert cache.clacoto_stats_cache_lock_fresh() is False
    assert cache.clacoto_stats_cache_lock_acquire() is True  # the crashed refresher's lock is retaken
    assert str(os.getpid()) in lock.read_text()


def test_a_lock_of_a_dead_process_holds_nobody(report):
    """A refresher that ended without its release leaves a young lock: the next tick retakes it at once."""
    _model(report, age_s=cache.CLACOTO_STATS_CACHE_TTL_S + 60)
    ended = subprocess.Popen([sys.executable, '-c', ''])
    ended.wait()
    (report / 'stats.lock').write_text(f'{ended.pid} {time.time()}\n')
    assert cache.clacoto_stats_cache_lock_fresh() is False
    assert cache.clacoto_stats_cache_due() is True
    assert cache.clacoto_stats_cache_lock_acquire() is True


def test_release_leaves_a_foreign_fresh_lock_but_drops_a_stale_one(report):
    """Release leaves another pid's fresh lock alone but drops a stale one."""
    lock = report / 'stats.lock'
    lock.write_text('1 0\n')                                # another living process, fresh mtime
    cache.clacoto_stats_cache_lock_release()
    assert lock.exists()                                    # not ours and fresh — left alone
    old = time.time() - cache.CLACOTO_STATS_LOCK_STALE_S - 60
    os.utime(lock, (old, old))                              # the foreign refresher is gone
    cache.clacoto_stats_cache_lock_release()
    assert not lock.exists()                                # stale — dropped anyway


def test_spawn_is_detached_low_priority_and_rewrites_the_lock(report, monkeypatch):
    """The spawn is a detached nice'd child running --refresh --quiet and owns the lock."""
    calls = []

    def fake_popen(argv, **kwargs):
        calls.append((argv, kwargs))
        return _Child(4242)

    monkeypatch.setattr(subprocess, 'Popen', fake_popen)
    assert cache.clacoto_stats_cache_spawn() is True
    assert len(calls) == 1
    argv, kwargs = calls[0]
    assert argv[1:] == ['-m', 'clacoto.tool_.tool_stats', '--refresh', '--quiet']
    assert kwargs['start_new_session'] is True              # outlives the hook
    assert kwargs['stdin'] == subprocess.DEVNULL
    assert kwargs['preexec_fn'] is cache._clacoto_stats_cache_nice
    assert 'PYTHONPATH' in kwargs['env']
    lock = report / 'stats.lock'
    assert lock.read_text().split()[0] == '4242'            # the child owns the lock now
    assert (report / 'refresh.log').exists()


def test_a_released_environment_refreshes_with_its_own_code(report, tmp_path, monkeypatch):
    """An open session with an older plugin copy never lays that copy over the released code."""
    prefix = tmp_path / 'venv'
    prefix.mkdir()
    (prefix / cache.CLACOTO_STATS_RELEASE_FILE).write_text('{}', encoding='utf-8')
    copy = os.path.realpath(cache.__file__)
    for _ in range(3):
        copy = os.path.dirname(copy)
    root, foreign = os.path.dirname(copy), str(tmp_path / 'foreign')
    monkeypatch.setattr(cache.sys, 'prefix', str(prefix))
    monkeypatch.setenv('PYTHONPATH', os.pathsep.join([copy, root, foreign]))
    monkeypatch.setenv('CLACOTO_PATH_ROOT', root)
    calls = []
    monkeypatch.setattr(subprocess, 'Popen', lambda argv, **kw: calls.append(kw) or _Child(4242))
    assert cache.clacoto_stats_cache_spawn() is True
    assert calls[0]['env']['PYTHONPATH'] == foreign
    assert 'CLACOTO_PATH_ROOT' not in calls[0]['env']


def test_a_project_python_refreshes_through_the_released_environment(report, tmp_path, monkeypatch):
    """Hooks may run by the python of a project: the report is still built by the released code."""
    live = tmp_path / 'data' / 'venvs' / 'current' / 'bin' / 'python'
    live.parent.mkdir(parents=True)
    live.write_text('', encoding='utf-8')
    monkeypatch.setattr(cache.sys, 'prefix', str(tmp_path / 'project'))
    monkeypatch.setenv('CLAUDE_PLUGIN_DATA', str(tmp_path / 'data'))
    monkeypatch.delenv('PYTHONPATH', raising=False)
    calls = []
    monkeypatch.setattr(subprocess, 'Popen', lambda argv, **kw: calls.append((argv, kw)) or _Child(4242))
    assert cache.clacoto_stats_cache_spawn() is True
    assert calls[0][0][0] == str(live)
    assert calls[0][1]['env']['PYTHONPATH'] == ''


def test_a_terminal_command_finds_the_released_environment_itself(report, tmp_path, monkeypatch):
    """No hook names the folder in a terminal: the report is still built by the released code, add-ons included."""
    live = tmp_path / 'home' / '.claude' / 'plugins' / 'data' / 'clacoto-clacoto' / 'venvs' / 'current' / 'bin' / 'python'
    live.parent.mkdir(parents=True)
    live.write_text('', encoding='utf-8')
    monkeypatch.setenv('HOME', str(tmp_path / 'home'))
    calls = []
    monkeypatch.setattr(subprocess, 'Popen', lambda argv, **kw: calls.append(argv) or _Child(4242))
    for folder in (None, str(tmp_path / 'another-plugin')):
        monkeypatch.delenv('CLAUDE_PLUGIN_DATA', raising=False)
        if folder:
            monkeypatch.setenv('CLAUDE_PLUGIN_DATA', folder)
        assert cache.clacoto_stats_cache_spawn() is True
        cache.clacoto_stats_cache_lock_release()
        (report / 'stats.lock').unlink(missing_ok=True)
    assert [argv[0] for argv in calls] == [str(live)] * 2


def test_spawn_never_twice_while_the_lock_is_fresh(report, monkeypatch):
    """A second spawn while the first lock is fresh does not fork again."""
    calls = []
    monkeypatch.setattr(subprocess, 'Popen',
                        lambda argv, **kw: calls.append(argv) or _Child(1))              # a living process
    assert cache.clacoto_stats_cache_spawn() is True
    assert cache.clacoto_stats_cache_spawn() is False       # the fresh lock holds the second
    assert len(calls) == 1


def test_spawn_failure_releases_the_lock(report, monkeypatch):
    """A failed spawn releases the lock so the next prompt may retry."""
    def boom(argv, **kwargs):
        raise OSError('no fork')
    monkeypatch.setattr(subprocess, 'Popen', boom)
    assert cache.clacoto_stats_cache_spawn() is False
    assert not (report / 'stats.lock').exists()             # released — the next prompt may retry


def test_the_tick_is_two_stats_and_silent_when_fresh(report, monkeypatch):
    """The common fresh tick is a stat of the report and one of the release mark; silent, no spawn."""
    _model(report, age_s=10)
    spawned = []
    monkeypatch.setattr(cache, 'clacoto_stats_cache_spawn', lambda: spawned.append(1) or True)
    calls = []
    real_stat = cache.os.stat

    def counting_stat(path, *args, **kwargs):
        calls.append(str(path))
        return real_stat(path, *args, **kwargs)

    monkeypatch.setattr(cache.os, 'stat', counting_stat)
    for _ in range(200):
        assert cache.clacoto_stats_cache_tick() == {}
    assert spawned == []                                    # fresh — no spawn
    mark = os.path.join(cache.sys.prefix, cache.CLACOTO_STATS_RELEASE_FILE)
    assert sorted(calls) == sorted([str(report / 'stats.json'), mark] * 200)


def test_the_tick_guards_hold_the_spawn(report, monkeypatch):
    """The off switch and the probe mark hold the spawn; a person's prompt releases it."""
    _model(report, age_s=cache.CLACOTO_STATS_CACHE_TTL_S + 60)
    spawned = []
    monkeypatch.setattr(cache, 'clacoto_stats_cache_spawn', lambda: spawned.append(1) or True)
    monkeypatch.delenv('PYTEST_CURRENT_TEST', raising=False)  # lift the pytest guard to weigh the others

    monkeypatch.setenv('CLACOTO_STATS_REFRESH', '0')
    assert cache.clacoto_stats_cache_tick() == {}
    monkeypatch.delenv('CLACOTO_STATS_REFRESH')

    monkeypatch.setenv('CLACOTO_USAGE_PROBE', '1')
    assert cache.clacoto_stats_cache_tick() == {}
    monkeypatch.delenv('CLACOTO_USAGE_PROBE')

    assert spawned == []                                    # off switch and probe mark both held
    assert cache.clacoto_stats_cache_tick() == {}           # now a person's prompt — spawn
    assert spawned == [1]


def test_the_tick_never_spawns_under_pytest(report, monkeypatch):
    """Under pytest the tick never spawns, however stale the model."""
    _model(report, age_s=cache.CLACOTO_STATS_CACHE_TTL_S + 60)
    spawned = []
    monkeypatch.setattr(cache, 'clacoto_stats_cache_spawn', lambda: spawned.append(1) or True)
    monkeypatch.setenv('PYTEST_CURRENT_TEST', 'node')
    assert cache.clacoto_stats_cache_tick() == {}
    assert spawned == []


def test_the_tick_swallows_a_stumble(report, monkeypatch):
    """A stumbling spawn is swallowed — the tick never breaks the prompt."""
    _model(report, age_s=cache.CLACOTO_STATS_CACHE_TTL_S + 60)
    monkeypatch.delenv('PYTEST_CURRENT_TEST', raising=False)

    def boom():
        raise RuntimeError('the spawn stumbled')
    monkeypatch.setattr(cache, 'clacoto_stats_cache_spawn', boom)
    assert cache.clacoto_stats_cache_tick() == {}           # never breaks the prompt


def test_spawn_allowed_is_the_one_guard_owner(report, monkeypatch):
    """The shared guard answers for every automatic caller: off switch, pytest and probe hold it;
    a person's prompt releases it. The recipe courtesy refresh and the tick read this one owner."""
    monkeypatch.delenv('PYTEST_CURRENT_TEST', raising=False)
    assert cache.clacoto_stats_cache_spawn_allowed() is True    # a person's prompt
    monkeypatch.setenv('CLACOTO_STATS_REFRESH', '0')
    assert cache.clacoto_stats_cache_spawn_allowed() is False   # the explicit off switch
    monkeypatch.delenv('CLACOTO_STATS_REFRESH')
    monkeypatch.setenv('CLACOTO_USAGE_PROBE', '1')
    assert cache.clacoto_stats_cache_spawn_allowed() is False   # a probe/smoke/verification run
    monkeypatch.delenv('CLACOTO_USAGE_PROBE')
    monkeypatch.setenv('PYTEST_CURRENT_TEST', 'node')
    assert cache.clacoto_stats_cache_spawn_allowed() is False   # under pytest — no detached child


def _model(report, age_s=0.0):
    """Lay a stats.json whose mtime is `age_s` seconds in the past; returns its path."""
    path = report / 'stats.json'
    path.write_text('{"version": 2}')
    stamp = time.time() - age_s
    os.utime(path, (stamp, stamp))
    return path


class _Child:
    """A standing-in spawned child: only a pid is read off it."""
    def __init__(self, pid):
        self.pid = pid
