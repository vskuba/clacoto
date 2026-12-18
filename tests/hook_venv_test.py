"""`hook_venv_test`: the hook launcher picks its interpreter by its OWN manifest name.

The launcher (`hooks/hook.sh`) must never name an extension: when neither an explicit
interpreter nor the project's `.venv` is at hand, it picks the plugin venv from the data
directory belonging to THIS plugin — the name read from `.claude-plugin/plugin.json`, not a
hardcoded neighbour to skip. These scenes raise a fake plugin root and a fake HOME with fake
venv "python" markers, so the choice is observed without touching the real HOME or any model.
"""
import json
import shutil
import subprocess
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
CLEAN = {'PATH': '/usr/bin:/bin'}


def _marker(path: Path, text: str) -> Path:
    """An executable fake `python` that prints a marker and exits — the chosen interpreter."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f'#!/bin/sh\necho "{text}"\n', encoding='utf-8')
    path.chmod(0o755)
    return path


def _root(tmp_path: Path, name: str | None) -> Path:
    """A fake plugin root carrying the real launcher and a manifest with the given name."""
    root = tmp_path / 'plugin'
    (root / 'hooks').mkdir(parents=True)
    shutil.copy(REPO / 'hooks' / 'hook.sh', root / 'hooks' / 'hook.sh')
    (root / 'scripts' / 'claude_plugin').mkdir(parents=True)
    # A stdlib stub the launcher execs once an interpreter is chosen (the python3 fallback path).
    (root / 'scripts' / 'claude_plugin' / 'claude_plugin_hook.py').write_text(
        'print("LAUNCHER-RAN")\n', encoding='utf-8')
    if name is not None:
        (root / '.claude-plugin').mkdir(parents=True)
        (root / '.claude-plugin' / 'plugin.json').write_text(
            json.dumps({'name': name, 'version': '0.0.0'}), encoding='utf-8')
    return root


def _run(root: Path, home: Path, cwd: Path, extra: dict | None = None):
    env = {**CLEAN, 'HOME': str(home), **(extra or {})}
    return subprocess.run(['bash', str(root / 'hooks' / 'hook.sh'), 'Stop'],
                          cwd=str(cwd), env=env, input='{}', capture_output=True,
                          text=True, timeout=30)


def test_picks_own_canonical_venv_even_when_a_neighbour_sorts_first(tmp_path):
    """The exact `<name>-<name>` data dir wins over a neighbour whose name merely starts with
    ours and sorts earlier — the choice is by identity, not alphabetical luck or a named skip."""
    root = _root(tmp_path, 'clacoto')
    home = tmp_path / 'home'
    data = home / '.claude' / 'plugins' / 'data'
    _marker(data / 'clacoto-aaa-clacoto-aaa' / 'venv' / 'bin' / 'python', 'NEIGHBOUR')
    _marker(data / 'clacoto-clacoto' / 'venv' / 'bin' / 'python', 'OURS')
    cwd = tmp_path / 'project'
    cwd.mkdir()
    done = _run(root, home, cwd)
    assert done.returncode == 0, done.stderr
    assert done.stdout.strip() == 'OURS'


def test_picks_own_venv_by_manifest_name_with_another_marketplace(tmp_path):
    """A generic plugin name and a different marketplace: the glob by its own name finds its
    venv, and an unrelated plugin's data directory is never picked."""
    root = _root(tmp_path, 'demo-plugin')
    home = tmp_path / 'home'
    data = home / '.claude' / 'plugins' / 'data'
    _marker(data / 'other-plugin-mkt' / 'venv' / 'bin' / 'python', 'OTHER')
    _marker(data / 'demo-plugin-mkt' / 'venv' / 'bin' / 'python', 'OURS')
    cwd = tmp_path / 'project'
    cwd.mkdir()
    done = _run(root, home, cwd)
    assert done.returncode == 0, done.stderr
    assert done.stdout.strip() == 'OURS'


def test_no_data_venv_falls_back_to_python3(tmp_path):
    """No matching data directory — the launcher settles for python3 and runs the logic."""
    root = _root(tmp_path, 'demo-plugin')
    home = tmp_path / 'home'
    (home / '.claude' / 'plugins' / 'data').mkdir(parents=True)
    cwd = tmp_path / 'project'
    cwd.mkdir()
    done = _run(root, home, cwd)
    assert done.returncode == 0, done.stderr
    assert done.stdout.strip() == 'LAUNCHER-RAN'


def test_explicit_env_interpreter_wins_over_the_data_venv(tmp_path):
    """The legacy explicit interpreter is honoured before any data-directory search."""
    root = _root(tmp_path, 'demo-plugin')
    home = tmp_path / 'home'
    data = home / '.claude' / 'plugins' / 'data'
    _marker(data / 'demo-plugin-mkt' / 'venv' / 'bin' / 'python', 'DATA-VENV')
    explicit = _marker(tmp_path / 'bin' / 'python', 'EXPLICIT')
    cwd = tmp_path / 'project'
    cwd.mkdir()
    done = _run(root, home, cwd, {'CLACOTO_PYTHON': str(explicit)})
    assert done.returncode == 0, done.stderr
    assert done.stdout.strip() == 'EXPLICIT'
