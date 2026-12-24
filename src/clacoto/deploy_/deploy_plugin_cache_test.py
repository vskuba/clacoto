"""The cache sweeper on a fake Claude home: installed versions, fresh windows, live processes, trash.

Search: plugin cache sweep test fake home, keep installed newest two test, trash move restore test.

Every tree here lives under `tmp_path` and the clock is a parameter: the sweep is judged by
which directories it reports and moves, never by wall-clock luck. The real home and the real
trash are never read or written: every `apply` names a Trash under `tmp_path`.
"""
import json
import os
import shutil
import time
from pathlib import Path

from clacoto.deploy_ import deploy_plugin_cache as pc
from clacoto.deploy_ import deploy_trash as dt

NOW = 1_700_000_000.0                       # a fixed clock for every age arithmetic below


def test_sweep_keeps_installed_and_the_two_newest_dry_by_default(tmp_path):
    """Dry run lists the old ones and moves nothing; apply moves exactly them; the installed
    and the two newest others stay.

    Search: dry run lists without moving, installed and two newest survive.
    """
    installed, others = _tree(tmp_path)
    report = pc.deploy_plugin_cache_sweep(claude_home=tmp_path, now=NOW)
    assert sorted(report['dropped']) == sorted(str(one) for one in others[2:])
    assert report['dropped'] and report['bytes'] > 0
    assert all(one.is_dir() for one in [installed, *others])   # the report alone touched nothing

    applied = pc.deploy_plugin_cache_sweep(claude_home=tmp_path, apply=True, now=NOW,
                                           trash_dir=tmp_path / 'Trash')
    assert sorted(applied['dropped']) == sorted(str(one) for one in others[2:])
    assert not any(one.exists() for one in others[2:])
    assert sorted(one.name for one in (tmp_path / 'Trash' / 'files').iterdir()) == \
        sorted(one.name for one in others[2:])
    assert installed.is_dir() and others[0].is_dir() and others[1].is_dir()
    assert applied['kept'] == 3 and applied['plugins'] == 1


def test_sweep_never_removes_a_version_touched_within_the_window(tmp_path):
    """Fresh versions stay regardless of the keep count — a running process may be in one; the
    stale tail still goes.

    Search: fresh twenty-four hours protection beats keep, stale versions still dropped.
    """
    installed = _version(tmp_path, 'acme', 'widget', 'installed', 200)
    fresh = [_version(tmp_path, 'acme', 'widget', f'f{i}', hours)
             for i, hours in ((0, 2), (1, 3), (2, 4))]
    stale = _version(tmp_path, 'acme', 'widget', 'old', 50)
    _registry(tmp_path, installed)
    report = pc.deploy_plugin_cache_sweep(claude_home=tmp_path, apply=True, now=NOW)
    assert report['dropped'] == []                 # three fresh: all protected, keep never reached them
    assert all(one.is_dir() for one in fresh + [installed, stale])


def test_sweep_correct_for_version_named_dirs(tmp_path):
    """Version-named cache dirs: the installed semver dir is protected by installPath, not by a sha
    name; two lands without a bump share it (updated in place) — the sweep counts it once, keeps it,
    and drops only the obsolete versions beyond the keep count."""
    installed = _version(tmp_path, 'clacoto', 'clacoto', '0.1.1', 200)   # semver-named, old
    obsolete = _version(tmp_path, 'clacoto', 'clacoto', '0.1.0', 300)
    sha_dirs = [_version(tmp_path, 'clacoto', 'clacoto', f'{i:012x}', 40 * i) for i in range(1, 5)]
    _registry(tmp_path, installed)
    report = pc.deploy_plugin_cache_sweep(claude_home=tmp_path, apply=True, now=NOW,
                                         trash_dir=tmp_path / 'Trash')
    assert installed.is_dir() and str(installed) not in report['dropped']
    assert not obsolete.exists()                          # the obsolete semver dir goes
    assert installed.is_dir() and sha_dirs[0].is_dir() and sha_dirs[1].is_dir()

    # a second land into the SAME dir name (no version bump): mtime moves, the dir stays protected
    stamp = NOW
    os.utime(installed / 'plugin.json', (stamp, stamp))
    os.utime(installed, (stamp, stamp))
    again = pc.deploy_plugin_cache_sweep(claude_home=tmp_path, apply=True, now=NOW,
                                     trash_dir=tmp_path / 'Trash')
    assert installed.is_dir() and str(installed) not in again['dropped']
    row = next(one for one in again['rows'] if one['plugin'] == 'clacoto/clacoto')
    assert row['versions'] == 3                           # installed + the two kept others, counted once
    assert row['dropped'] == 0


def test_sweep_removes_nothing_when_the_registry_does_not_parse(tmp_path):
    """A registry that exists but cannot be read leaves the installed version unknown — the whole
    sweep stays read-only, apply included.

    Search: unparseable registry stops deletion, unknown installed version protection.
    """
    installed, others = _tree(tmp_path)
    _registry(tmp_path, installed).write_text('{not json', encoding='utf-8')
    report = pc.deploy_plugin_cache_sweep(claude_home=tmp_path, apply=True, now=NOW)
    assert report['dropped'] == []
    assert any('moves nothing' in one for one in report['notes'])
    assert all(one.is_dir() for one in [installed, *others])


def test_sweep_keeps_the_version_a_live_process_stands_in(tmp_path, monkeypatch):
    """A process whose cwd is an otherwise-doomed version directory protects that directory.

    Search: live process cwd protects cache version, proc root fake.
    """
    installed, others = _tree(tmp_path)
    doomed = others[2]                             # aged 30 h: second oldest of the doomed pair
    fake_proc = tmp_path / 'proc'
    (fake_proc / '4242').mkdir(parents=True)
    (fake_proc / '4242' / 'cwd').symlink_to(doomed)
    report = pc.deploy_plugin_cache_sweep(claude_home=tmp_path, apply=True, now=NOW,
                                         proc_root=fake_proc, trash_dir=tmp_path / 'Trash')
    assert report['dropped'] == [str(others[3])]   # only the oldest of the doomed pair goes
    assert doomed.is_dir() and not others[3].exists()


def test_sweep_on_a_home_without_cache_reports_and_returns(tmp_path):
    """No cache directory at all: a note, an empty report, no crash."""
    report = pc.deploy_plugin_cache_sweep(claude_home=tmp_path, now=NOW)
    assert report['dropped'] == [] and report['rows'] == []
    assert any('nothing to sweep' in one for one in report['notes'])


def test_installed_paths_collects_every_entry(tmp_path):
    """The protection set is every `installPath` of the registry, resolved; a missing registry is
    an empty set with a note, a broken one is `None`.

    Search: registry installPath set, broken registry unsafe.
    """
    first, second = tmp_path / 'a', tmp_path / 'b'
    registry = tmp_path / 'plugins' / 'installed_plugins.json'
    registry.parent.mkdir(parents=True)
    registry.write_text(json.dumps({'plugins': {
        'w@acme': [{'installPath': str(first)}], 'z@acme': [{'installPath': str(second)}, 'junk'],
        'skipped': 'not-a-list'}}), encoding='utf-8')
    paths, note = pc.deploy_plugin_cache_installed_paths(tmp_path)
    assert paths == {first.resolve(), second.resolve()} and note == ''
    registry.unlink()
    paths, note = pc.deploy_plugin_cache_installed_paths(tmp_path)
    assert paths == set() and 'no installed_plugins.json' in note
    registry.write_text('[1,2]', encoding='utf-8')
    paths, note = pc.deploy_plugin_cache_installed_paths(tmp_path)
    assert paths is None and 'no `plugins` table' in note


def test_apply_moves_ten_old_copies_to_the_trash_and_they_come_back(tmp_path):
    """Ten old copies beyond the kept three: `--apply` puts exactly them in the sandbox trash,
    with a `.trashinfo` each, and moving each back by its recorded path restores the cache."""
    installed = _version(tmp_path, 'acme', 'widget', 'installed', 200)
    others = [_version(tmp_path, 'acme', 'widget', f'old{i}', 40 * (i + 1)) for i in range(12)]
    _registry(tmp_path, installed)
    trash = tmp_path / 'Trash'
    report = pc.deploy_plugin_cache_sweep(claude_home=tmp_path, apply=True, now=NOW,
                                          trash_dir=trash)
    assert sorted(report['dropped']) == sorted(str(one) for one in others[2:])
    assert len(report['dropped']) == 10
    assert all(one.is_dir() for one in [installed, *others[:2]])
    assert not any(one.exists() for one in others[2:])
    assert sorted(one.name for one in (trash / 'files').iterdir()) == \
        sorted(one.name for one in others[2:])
    assert sorted(one.name for one in (trash / 'info').iterdir()) == \
        sorted(f'{one.name}.trashinfo' for one in others[2:])
    for trashed in others[2:]:
        info = (trash / 'info' / f'{trashed.name}.trashinfo').read_text(encoding='utf-8')
        assert f'Path={trashed}' in info and 'DeletionDate=' in info
    for trashed in others[2:]:                                   # put them back, by hand
        info = (trash / 'info' / f'{trashed.name}.trashinfo').read_text(encoding='utf-8')
        original = Path(info.splitlines()[1].removeprefix('Path='))
        shutil.move(str(trash / 'files' / trashed.name), str(original))
        assert trashed.is_dir()
    assert list((trash / 'files').iterdir()) == []


def test_apply_without_gio_uses_the_freedesktop_folder(tmp_path, monkeypatch):
    """With no `gio` on the path the move is the freedesktop folder itself, `.trashinfo` and all."""
    installed, others = _tree(tmp_path)
    monkeypatch.setattr(dt.shutil, 'which', lambda _name: None)
    trash = tmp_path / 'Trash'
    report = pc.deploy_plugin_cache_sweep(claude_home=tmp_path, apply=True, now=NOW,
                                          trash_dir=trash)
    assert sorted(report['dropped']) == sorted(str(one) for one in others[2:])
    assert not any(one.exists() for one in others[2:])
    assert sorted(one.name for one in (trash / 'files').iterdir()) == \
        sorted(one.name for one in others[2:])
    for one in others[2:]:
        info = (trash / 'info' / f'{one.name}.trashinfo').read_text(encoding='utf-8')
        assert f'Path={one}' in info
        assert info.splitlines()[2].startswith('DeletionDate=2023-11-14T22:13:20')  # NOW in UTC
    assert installed.is_dir() and others[0].is_dir() and others[1].is_dir()


def test_apply_with_no_trash_available_moves_nothing_and_is_a_fault(tmp_path):
    """A trash that cannot open: the fault says so, every version stays, nothing is counted."""
    installed, others = _tree(tmp_path)
    blocker = tmp_path / 'blocked'
    blocker.write_text('a file, not a folder', encoding='utf-8')
    report = pc.deploy_plugin_cache_sweep(claude_home=tmp_path, apply=True, now=NOW,
                                          trash_dir=blocker / 'Trash')
    assert report['error'] and report['dropped'] == [] and report['bytes'] == 0
    assert all(one.is_dir() for one in [installed, *others])
    assert report['kept'] == 5


def _version(root: Path, market: str, plugin: str, name: str, age_hours: float) -> Path:
    """One cached version directory: a file inside, both touched `age_hours` ago from NOW."""
    one = root / 'plugins' / 'cache' / market / plugin / name
    one.mkdir(parents=True)
    payload = one / 'plugin.json'
    payload.write_text('{}', encoding='utf-8')
    stamp = NOW - age_hours * 3600
    os.utime(payload, (stamp, stamp))
    os.utime(one, (stamp, stamp))
    return one


def _registry(root: Path, keep: Path):
    """A registry naming `keep` the installed version of `acme/widget`; the file lands where it lives."""
    registry = root / 'plugins' / 'installed_plugins.json'
    registry.parent.mkdir(parents=True, exist_ok=True)
    registry.write_text(json.dumps(
        {'plugins': {'widget@acme': [{'installPath': str(keep), 'version': 'z'}]}}), encoding='utf-8')
    return registry


def _tree(root: Path):
    """`installed` at 200 h, four others aged 40 h to 160 h (all past the fresh window)."""
    installed = _version(root, 'acme', 'widget', 'installed', 200)
    others = [_version(root, 'acme', 'widget', f'old{i}', 40 * i) for i in range(1, 5)]
    _registry(root, installed)
    return installed, others
