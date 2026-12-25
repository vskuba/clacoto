"""Tests for `deploy_workdirs`: the owner principle over the deploy family's temp dirs.

Everything happens under `tmp_path` passed as the worktree root — the real /tmp is never
touched. A "dead owner" is a marker naming a pid with no fake `/proc` entry; a "live" one,
the same fake root with the directory standing in for the process.
"""
import json
import os
import re
import time

from pathlib import Path

import pytest

from clacoto.deploy_ import deploy_workdirs as wd


def test_root_is_the_worktree_override_or_the_user_tmp():
    """`worktree_root` is the test seam; empty falls back to `/tmp/<user>` on disk."""
    assert wd.deploy_workdirs_root('/somewhere/base') == Path('/somewhere/base')
    assert wd.deploy_workdirs_root() == wd.deploy_workdirs_root('')
    assert str(wd.deploy_workdirs_root()).startswith(('/tmp/', '/var/tmp/'))


def test_root_moves_off_a_tmpfs_tmp_to_disk_and_never_into_the_home(monkeypatch):
    """A tmpfs `/tmp` puts the land root on disk; the watched home is never the place."""
    monkeypatch.delenv('CLACOTO_DEPLOY_ROOT', raising=False)
    monkeypatch.setattr(wd, 'deploy_workdirs_is_tmpfs', lambda path, mounts=None: True)
    root = wd.deploy_workdirs_root()
    assert root.parent == Path('/var/tmp')
    assert Path.home() not in root.parents


def test_is_tmpfs_reads_the_longest_mount_prefix():
    """The longest matching mountpoint decides; tmpfs only when it names tmpfs."""
    mounts = ('sysfs /sys sysfs rw 0 0\n'
              'tmpfs /tmp tmpfs rw 0 0\n'
              'ext4 / ext4 rw 0 0\n')
    assert wd.deploy_workdirs_is_tmpfs('/tmp/user', mounts)
    assert not wd.deploy_workdirs_is_tmpfs('/home/user', mounts)
    assert not wd.deploy_workdirs_is_tmpfs('/nowhere', 'ext4 / ext4 rw 0 0\n')


# ————— the scratch: created, owned, and gone whatever the exit looked like —————

def test_scratch_is_removed_after_the_block_success_and_failure(tmp_path):
    """An ok block and a raising block both leave the parent clean — the owner principle."""
    land = tmp_path / 'repo-land'
    with wd.deploy_workdirs_scratch(land, 'base-', tool='t') as tmp:
        assert tmp.name.startswith('base-')
        assert tmp.is_relative_to(land)
        assert json.loads((tmp / wd.DEPLOY_WORKDIRS_OWNER_FILE).read_text())['pid'] == os.getpid()
        (tmp / 'work.txt').write_text('x', encoding='utf-8')
        held = tmp
    assert not held.exists()
    assert list(land.iterdir()) == []

    with pytest.raises(ValueError):
        with wd.deploy_workdirs_scratch(land, 'base-') as tmp:
            held = tmp
            raise ValueError('the run died')
    assert not held.exists()
    assert list(land.iterdir()) == []


def test_scratch_moved_into_the_cache_survives_and_cleans_the_registration(tmp_path):
    """The success path renames the scratch away; the cleanup then finds nothing to remove."""
    land = tmp_path / 'repo-land'
    dest = land / 'newest'
    with wd.deploy_workdirs_scratch(land, 'base-') as tmp:
        (tmp / 'payload.txt').write_text('x', encoding='utf-8')
        os.replace(tmp, dest)
    assert dest.is_dir() and (dest / 'payload.txt').is_file()
    assert wd.deploy_workdirs_cleanup() == []          # nothing left to sweep
    assert not any(one.name.startswith('base-') for one in land.iterdir())


# ————— the sweep: the next run removes a crashed run's scratch —————

def test_sweep_drops_the_dead_scratch_and_spares_the_live_one(tmp_path, monkeypatch):
    """Dead owner pid — gone; live owner, finished snapshot and fresh work — stay."""
    land = tmp_path / 'repo-land'
    dead = land / 'deadbeefdeadbeefdeadbeefdeadbeefdeadbeef' / 'base-deadbeef'
    live = land / 'c0ffee00c0ffee00c0ffee00c0ffee00c0ffee00' / 'base-living12'
    legacy_old = land / 'aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa' / 'base-legacyyy'
    legacy_fresh = land / 'bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb' / 'base-fresheee'
    cache_dir = land / 'cccccccccccccccccccccccccccccccccccccccc'
    for one in (dead, live, legacy_old, legacy_fresh):
        one.mkdir(parents=True)
        (one / 'half-extracted').write_text('x', encoding='utf-8')
    _owner(dead, pid=4242, started=time.time() - 7200)
    _owner(live, pid=4343, started=time.time() - 10)
    monkeypatch.setattr(wd, '_deploy_workdirs_alive',
                        lambda pid, started=None, proc_root='/proc': int(pid) != 4242)
    stamp = cache_dir / 'v1.0.0'
    stamp.mkdir(parents=True)
    (stamp / '.baseland-sha').write_text('c' * 40, encoding='utf-8')   # a cache, not a scratch
    old = time.time() - wd.DEPLOY_WORKDIRS_GRACE_SECONDS - 500
    os.utime(legacy_old, (old, old))

    gone = wd.deploy_workdirs_sweep(tmp_path)['dropped']

    assert sorted(Path(one).name for one in gone) == ['base-deadbeef', 'base-legacyyy']
    assert not dead.exists() and not legacy_old.exists()
    assert live.is_dir() and legacy_fresh.is_dir() and stamp.is_dir()


def test_sweep_never_walks_into_a_venv(tmp_path, monkeypatch):
    """A `venv-*` shaped path inside a real venv is not the tools' scratch: left alone."""
    land = tmp_path / 'repo-land'
    inner = land / ('a' * 40) / 'venv' / 'lib' / 'python3.12' / 'site-packages'
    inner.mkdir(parents=True)
    (inner / 'base-deadbeef').mkdir()
    monkeypatch.setattr(wd, '_deploy_workdirs_alive', lambda *a, **k: False)

    wd.deploy_workdirs_sweep(tmp_path)

    assert (inner / 'base-deadbeef').is_dir()


# ————— the retention: newest two keys per level, the rest of the history gone —————

def test_retain_keeps_the_newest_two_shas_and_drops_the_rest(tmp_path):
    """Four base shas under one land root: the two by last use stay, the older two are gone."""
    land = tmp_path / 'repo-land'
    now = time.time()
    shas = {}
    for index, letter in enumerate('abcd'):
        sha = ('%x' % (index + 1)) * 40
        spot = land / sha / 'venv' / 'bin'
        spot.mkdir(parents=True)
        (spot / 'python').write_text('x', encoding='utf-8')
        stamp = spot.parent.parent / 'base'
        stamp.mkdir()
        (stamp / '.baseland-sha').write_text(sha, encoding='utf-8')
        used = now - (4 - index) * 3600          # d newest, a oldest
        for one in (spot / 'python', spot, spot.parent, stamp, land / sha):
            os.utime(one, (used, used))
        shas[letter] = sha

    report = wd.deploy_workdirs_retain(land)

    assert sorted(one.rsplit('/', 1)[-1][0] for one in report['dropped']) == ['1', '2']
    assert (land / shas['c'] / 'venv' / 'bin' / 'python').is_file()
    assert (land / shas['d'] / 'base').is_dir()
    assert not (land / shas['a']).exists() and not (land / shas['b']).exists()


def test_retain_holds_a_busy_key_and_a_live_owner_over_the_quota(tmp_path, monkeypatch):
    """Beyond the newest two, only a last use inside the busy window or a live pid stays."""
    land = tmp_path / 'repo-land'
    land.mkdir()
    now = time.time()
    monkeypatch.setattr(wd, '_deploy_workdirs_alive',
                        lambda pid, started=None, proc_root='/proc': int(pid) == 4242)
    spots = {}
    # k1, k2: the two newest (kept); k3: old but a live run owns it (kept); k4: old, dead (gone).
    for letter, ago in (('a', 10), ('b', 3600), ('c', 3 * 3600), ('d', 4 * 3600)):
        spot = land / format(ord(letter), '040x')
        spot.mkdir()
        _used(spot, now - ago)
        spots[letter] = spot
    _owner(spots['c'], pid=4242, started=now - 3 * 3600)     # an old key, but its run lives
    _used(spots['c'], now - 3 * 3600)

    report = wd.deploy_workdirs_retain(land)

    kept = {Path(one).name for one in report['kept']}
    assert kept == {spots['a'].name, spots['b'].name, spots['c'].name}
    assert not spots['d'].exists()


def test_retain_descends_the_matrix_levels_and_spares_non_keys(tmp_path):
    """The per-version venvs of the matrix are version keys; the layout dirs never are."""
    land = tmp_path / 'repo-land'
    versions = land / 'matrix' / 'deps' / ('e' * 40) / ('f' * 64) / 'fakedep'
    now = time.time()
    for index, version in enumerate(('1.0.0', '1.1.0', '1.2.0')):
        spot = versions / version / 'venv'
        spot.mkdir(parents=True)
        (spot / 'pyvenv.cfg').write_text('x\n', encoding='utf-8')
        _used(spot.parent, now - (3 - index) * 3600)
    layout = land / 'matrix' / 'candidate' / 'feature-x' / ('0' * 12)
    layout.mkdir(parents=True)
    (layout / '.matrix-ref').write_text('keep me', encoding='utf-8')

    wd.deploy_workdirs_retain(land)

    assert (versions / '1.1.0' / 'venv').is_dir() and (versions / '1.2.0' / 'venv').is_dir()
    assert not (versions / '1.0.0').exists()
    assert layout.is_dir()                        # the candidate dir is layout, not a key


# ————— the space guard: a heavy step does not start on a full volume —————

def test_a_run_trims_every_tree_of_the_root(tmp_path):
    """The checks and tests trees of a repository are trimmed like its landing tree."""
    for name in ('shop-land', 'shop-checks-land', 'other-tests-land'):
        for number in range(4):
            key = tmp_path / name / (str(number) * 40)
            (key / 'venv').mkdir(parents=True)
            _used(key, time.time() - 10000 - number)

    wd.deploy_workdirs_start(tmp_path)

    for name in ('shop-land', 'shop-checks-land', 'other-tests-land'):
        assert sorted(one.name[0] for one in (tmp_path / name).iterdir()) == ['0', '1'], name


def test_a_tree_nobody_uses_goes_whole_and_a_foreign_folder_stays(tmp_path):
    """Idle past the limit: a tree of keys is dropped, a folder that holds none is not ours."""
    long_ago = time.time() - wd.DEPLOY_WORKDIRS_IDLE_SECONDS - 100
    for name in ('gone-tests-land/' + 'a' * 40, 'photos-land/summer'):
        folder = tmp_path / name
        folder.mkdir(parents=True)
        os.utime(folder, (long_ago, long_ago))
        os.utime(folder.parent, (long_ago, long_ago))

    wd.deploy_workdirs_start(tmp_path)

    assert sorted(one.name for one in tmp_path.iterdir()) == ['photos-land']


def test_guard_names_the_gigabytes_the_dirs_and_the_gc(tmp_path, monkeypatch):
    """The stop message is the report the operator needs: what, how much, and what to run."""
    base = tmp_path / 'base'
    land = base / 'repo-land'
    sha = land / ('a' * 40)
    sha.mkdir(parents=True)
    (sha / 'payload.bin').write_bytes(b'0' * 4096)
    monkeypatch.setattr(wd, 'deploy_workdirs_space',
                        lambda path, min_free_gb=0.0, probe_bytes=0:
                        {'ok': False, 'free': 0, 'error': 'disk quota exceeded'})

    with pytest.raises(RuntimeError) as bad:
        wd.deploy_workdirs_guard(land, tool='deploy_integrate')

    message = str(bad.value)
    assert message.startswith('temp volume full: ')
    assert 'GB used by' in message and 'repo-land' in message
    assert 'run deploy_integrate --gc (disk quota exceeded)' in message


def test_guard_stays_silent_while_the_volume_has_room(tmp_path, monkeypatch):
    """Roomy volume: no word, no raise — the guard costs a statvfs and a probe write."""
    land = tmp_path / 'base' / 'repo-land'
    land.mkdir(parents=True)
    wd.deploy_workdirs_guard(land, tool='deploy_matrix')      # the real volume has room
    assert list(land.iterdir()) == []               # the probe file is not left behind


# ————— the size report and the gc pass —————

def test_sizes_reports_the_family_and_gc_sweeps_it(tmp_path):
    """`--gc` answers with rows per directory, the freed total, and the state left behind."""
    base = tmp_path / 'base'
    land = base / 'repo-land'
    land.mkdir(parents=True)
    now = time.time()
    keys = {}
    for index, letter in enumerate('abc'):
        spot = land / format(index + 1, '040x')
        spot.mkdir()
        (spot / 'big.bin').write_bytes(b'0' * 8192)
        keys[letter] = spot
    scratch = keys['a'] / 'matrix-abadoned'           # a crashed run's snapshot, past the grace
    scratch.mkdir()
    for index, letter in enumerate('abc'):
        _used(keys[letter], now - (index + 1) * 86400)    # a newest, c oldest; the scratch too
    log = base / 'repo-integrate-20251221T000000.log'
    log.write_text('x', encoding='utf-8')

    report = wd.deploy_workdirs_gc(str(base))

    text = wd.deploy_workdirs_format(report)
    assert 'repo-land' in text and 'repo-integrate-20251221T000000.log' in text
    assert report['freed'] > 0
    assert not scratch.exists()                      # the sweep half: the crashed run's scratch
    assert not keys['c'].exists()                    # the retain half: only the newest two keys
    assert keys['a'].exists() and keys['b'].exists()


def test_cleanup_sweeps_the_registered_scratch_of_this_process(tmp_path):
    """The atexit half, called directly: everything claimed and not moved away is gone."""
    land = tmp_path / 'repo-land'
    spot = land / 'base-zzzzzzzz'
    spot.mkdir(parents=True)
    wd.deploy_workdirs_claim(spot, tool='t')
    gone = wd.deploy_workdirs_cleanup()
    assert str(spot) in gone
    assert not spot.exists()
    assert wd.deploy_workdirs_cleanup() == []


def test_guard_journals_a_machine_disk_row_when_the_volume_is_full(tmp_path, monkeypatch):
    """A stopped step writes one `machine.disk` row: the repo, the free and the need."""
    from clacoto.clacoto import clacoto_journal
    base = tmp_path / 'base'
    land = base / 'repo-land'
    land.mkdir(parents=True)
    seen = []
    monkeypatch.setattr(clacoto_journal, 'clacoto_journal_append',
                        lambda kind, payload, **kw: seen.append((kind, payload)))
    monkeypatch.setattr(wd, 'deploy_workdirs_space',
                        lambda path, min_free_gb=2.0, probe_bytes=0:
                        {'ok': False, 'free': 5 * 10**8, 'error': 'free space 0.5 GB'})
    monkeypatch.setattr(wd, 'deploy_workdirs_sizes', lambda root: {'rows': [], 'bytes': 0})
    with pytest.raises(RuntimeError):
        wd.deploy_workdirs_guard(land, tool='deploy_integrate', min_free_gb=2.0)
    assert seen == [('machine.disk', {'repo': 'repo', 'free_gb': 0.5, 'need_gb': 2.0})]


def _owner(path: Path, pid: int, started: float) -> None:
    """Write an owner marker as a run would have left it."""
    (path / wd.DEPLOY_WORKDIRS_OWNER_FILE).write_text(
        json.dumps({'pid': pid, 'tool': 'test', 'started': started}), encoding='utf-8')


def _used(path: Path, when: float) -> None:
    """Stamp the key and everything inside it with one moment in time."""
    try:
        os.utime(path, (when, when))
    except OSError:
        pass
    for here, dirs, files in os.walk(path):
        for name in dirs + files:
            spot = Path(here) / name
            if spot.is_symlink():                       # a venv's links carry no use signal
                continue
            try:
                os.utime(spot, (when, when))
            except OSError:
                pass


def _scratch_dirs(root) -> list:
    """The directories shaped like a run's scratch: a tool run is their owner and leaves none.

    Shared seam of the deploy tools' tests — every one of them asserts this after a run.
    """
    return sorted(str(one.relative_to(root)) for one in Path(root).rglob('*')
                  if one.is_dir() and re.fullmatch(r'(?:base|matrix)-[A-Za-z0-9_]{8}', one.name))
