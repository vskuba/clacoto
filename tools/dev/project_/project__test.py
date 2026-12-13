"""`project__test`: root, interpreter, environment — offline, tmp folders and local git only.

Everything the module answers without leaving the checkout: the root is computed
from the module's place, not from the working directory; the venv search checks
executability, not folder existence; an inherited `PYTHONPATH` is appended at the
tail, not overwritten. No network, docker, or reading foreign `.env` files here:
git is called only locally and only for reference (`rev-parse`).
"""
import os
import re
import sys
from pathlib import Path

import pytest

import project_.project_ as mod


def _venv(path: Path) -> Path:
    """Fake venv: `path/bin/python` is an executable file."""
    exe = path / 'bin' / 'python'
    exe.parent.mkdir(parents=True, exist_ok=True)
    exe.write_text('#!/bin/sh\n', encoding='utf-8')
    exe.chmod(0o755)
    return exe


def _git_answer(monkeypatch, answer: str):
    monkeypatch.setattr(mod, 'project_git', lambda cwd, *args: answer)


# ————— root —————

def test_root_is_derived_from_module_place_not_from_cwd(tmp_path, monkeypatch):
    """The root comes from the module's place; walking up from the working directory takes no part."""
    monkeypatch.chdir(tmp_path)
    assert mod.project_root() == Path(mod.__file__).resolve().parents[4]


@pytest.mark.parametrize('common, expect', [
    ('', 'base'),                     # outside git — the same root
    ('.git', 'base'),                 # ordinary copy: a relative `.git`
    ('sub/.git', 'sub'),              # a relative common dir inside the checkout
], ids=['no-git', 'plain-git', 'nested-relative'])
def test_main_root_without_absolute_common_dir(tmp_path, monkeypatch, common, expect):
    _git_answer(monkeypatch, common)
    got = mod.project_main_root(root=tmp_path)
    assert got == (tmp_path / 'sub').resolve() if expect == 'sub' else tmp_path


def test_main_root_of_a_worktree_is_the_main_checkout(tmp_path, monkeypatch):
    """A worktree: `--git-common-dir` answers the main checkout's absolute `.git` — that is what we return."""
    main = tmp_path / 'main'
    _git_answer(monkeypatch, str(main / '.git'))
    assert mod.project_main_root(root=tmp_path / 'wt') == main


def test_main_root_ignores_common_dir_not_named_git(tmp_path, monkeypatch):
    """No `.git` at the tail — we do not guess a parent, we return base."""
    _git_answer(monkeypatch, str(tmp_path / 'gitdir'))
    assert mod.project_main_root(root=tmp_path) == tmp_path


# ————— interpreter —————

def test_python_prefers_active_virtualenv(tmp_path, monkeypatch):
    active, root = tmp_path / 'active', tmp_path / 'proj'
    _venv(active)
    _venv(root / '.venv')
    monkeypatch.setenv('VIRTUAL_ENV', str(active))
    monkeypatch.setattr(mod, 'project_root', lambda: root)
    assert mod.project_python() == active / 'bin' / 'python'


def test_python_ignores_virtualenv_without_executable(tmp_path, monkeypatch):
    """A `VIRTUAL_ENV` without an executable `bin/python` is not a target, we move on."""
    root = tmp_path / 'proj'
    expected = _venv(root / '.venv')
    monkeypatch.setenv('VIRTUAL_ENV', str(tmp_path / 'ghost'))
    monkeypatch.setattr(mod, 'project_root', lambda: root)
    assert mod.project_python() == expected


def test_python_falls_from_venv_dot_to_venv(tmp_path, monkeypatch):
    root = tmp_path / 'proj'
    expected = _venv(root / 'venv')
    (root / '.venv').mkdir(parents=True)          # folder exists, no executable
    monkeypatch.delenv('VIRTUAL_ENV', raising=False)
    monkeypatch.setattr(mod, 'project_root', lambda: root)
    monkeypatch.setattr(mod, 'project_main_root', lambda root=None: root)
    assert mod.project_python() == expected


def test_python_falls_to_main_checkout_venv(tmp_path, monkeypatch):
    """The worktree has no `.venv` of its own — we take it from the main checkout."""
    bare, main = tmp_path / 'wt', tmp_path / 'main'
    expected = _venv(main / '.venv')
    monkeypatch.delenv('VIRTUAL_ENV', raising=False)
    monkeypatch.setattr(mod, 'project_root', lambda: bare)
    monkeypatch.setattr(mod, 'project_main_root', lambda root=None: main)
    assert mod.project_python() == expected


def test_python_falls_to_current_interpreter(tmp_path, monkeypatch):
    """No venv at all — the honest fallback: the current interpreter."""
    monkeypatch.delenv('VIRTUAL_ENV', raising=False)
    monkeypatch.setattr(mod, 'project_root', lambda: tmp_path / 'nowhere')
    monkeypatch.setattr(mod, 'project_main_root', lambda root=None: tmp_path / 'main')
    assert mod.project_python() == Path(sys.executable)


# ————— child process environment —————

def test_env_prepends_project_paths_and_keeps_inherited(tmp_path, monkeypatch):
    """Our own paths first, the inherited `PYTHONPATH` at the tail, not instead."""
    monkeypatch.setattr(mod, 'project_root', lambda: tmp_path)
    monkeypatch.setenv('PYTHONPATH', '/inherited')
    env = mod.project_env()
    # the layer in PYTHONPATH — where it really lies (checkout or submodule),
    # not a guessed path
    assert env['PYTHONPATH'] == os.pathsep.join(
        [str(tmp_path), str(mod.CLACOTO_MODULES_DIR), '/inherited'])
    assert env['PATH'] == os.environ['PATH']            # the rest is inherited


def test_env_coerces_extra_to_strings(tmp_path, monkeypatch):
    monkeypatch.setattr(mod, 'project_root', lambda: tmp_path)
    env = mod.project_env(extra={'N': 5, 'F': 1.5})
    assert env['N'] == '5' and env['F'] == '1.5'


def test_env_strips_named_and_prefixed_variables(tmp_path, monkeypatch):
    monkeypatch.setattr(mod, 'project_root', lambda: tmp_path)
    monkeypatch.setenv('NOISE', 'x')
    monkeypatch.setenv('AGENT_ONE', 'y')
    monkeypatch.setenv('AGENT_TWO', 'z')
    env = mod.project_env(strip=('NOISE', 'AGENT_*'))
    assert 'NOISE' not in env and 'AGENT_ONE' not in env and 'AGENT_TWO' not in env


def test_env_extra_survives_the_strip(tmp_path, monkeypatch):
    """`extra` applies after `strip`: whatever was stripped can be given back as a value."""
    monkeypatch.setattr(mod, 'project_root', lambda: tmp_path)
    monkeypatch.setenv('AGENT_ONE', 'y')
    env = mod.project_env(extra={'AGENT_ONE': 'clean'}, strip=('AGENT_*',))
    assert env['AGENT_ONE'] == 'clean'


def test_env_extra_can_override_pythonpath(tmp_path, monkeypatch):
    monkeypatch.setattr(mod, 'project_root', lambda: tmp_path)
    env = mod.project_env(extra={'PYTHONPATH': '/only'})
    assert env['PYTHONPATH'] == '/only'


# ————— one question to git —————

def test_git_answers_from_the_real_repo():
    """A local `rev-parse` in this repository — 40 hex chars, no network."""
    assert re.fullmatch(r'[0-9a-f]{40}', mod.project_git(Path(mod.__file__).resolve().parents[3],
                                                         'rev-parse', 'HEAD'))


def test_git_is_silent_outside_a_repository(tmp_path):
    assert mod.project_git(tmp_path, 'rev-parse', 'HEAD') == ''


def test_git_is_silent_when_command_fails():
    root = Path(mod.__file__).resolve().parents[4]
    assert mod.project_git(root, 'rev-parse', '--verify', 'definitely-missing-ref') == ''


def test_git_is_silent_on_missing_directory():
    """No such directory — `FileNotFoundError` from `subprocess` does not escape."""
    assert mod.project_git('/no/such/dir-at-all', 'rev-parse', 'HEAD') == ''


def test_clacoto_dir(tmp_path):
    """Layer artifacts live in .clacoto/ inside the given root; the subfolder is appended."""
    assert mod.clacoto_dir(tmp_path) == tmp_path / mod.CLACOTO_DIR
    assert mod.clacoto_dir(tmp_path, 'report') == tmp_path / mod.CLACOTO_DIR / 'report'
