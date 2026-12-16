"""`project__test`: interpreter, environment and the deprecated root aliases — offline, tmp folders only.

The root/layout half of the module moved to `config_.config_root` (its tests live in
`config_/config_root_test.py`); here stay the answers that did not move — which
Python runs, with what environment — and the proof that the old names are the very
objects of the new resolver. The venv search checks executability, not folder
existence; an inherited `PYTHONPATH` is appended at the tail, not overwritten. No
network, docker, or reading foreign `.env` files here.
"""
import os
import site
import sys
from pathlib import Path

import clacoto.config_.config_root as cr
import clacoto.project.project as mod


# ————— the old names are the new resolver's objects —————

def test_root_aliases_reexport_the_resolver():
    """Every deprecated root helper is the very same object as the config_root resolver's."""
    assert mod.project_root is cr.config_root_project_root
    assert mod.project_main_root is cr.config_root_main_root
    assert mod.project_layer_up is cr.config_root_layer_up
    assert mod.project_layer_checkout is cr.config_root_layer_checkout
    assert mod.project_root_of_checkout is cr.config_root_of_checkout
    assert mod.project_path_in_install is cr.config_root_in_install
    assert mod.project_git is cr.config_root_git
    assert mod.project_layout is cr.config_root_layout


def test_layout_constants_reexport_the_resolver():
    """Every layout constant in project equals the resolver's constant of the same name."""
    for name in ('CLACOTO_DIR', 'CLACOTO_TOOLS_NAME', 'CLACOTO_TOOLS_DIR',
                 'CLACOTO_SRC_LEGACY_NAME', 'CLACOTO_SRC_LEGACY_DIR', 'CLACOTO_LEGACY_DIR',
                 'CLACOTO_ARTIFACT_DIRS', 'PROJECT_LEGACY_TOOLS_DIR', 'CLACOTO_CORE_NAME',
                 'CLACOTO_SUBMODULE_HOME', 'CLACOTO_SUBMODULE_DIR', 'PROJECT_LEGACY_SUBMODULE_DIR',
                 'CLACOTO_SUBMODULE_DIRS', 'CLACOTO_ENTRY', 'CLACOTO_LEGACY_ENTRY',
                 'PROJECT_LEGACY_ENTRY', 'PROJECT_AI_DIR', 'PROJECT_AI_ENTRY',
                 'PROJECT_AI_ARTIFACT_DIRS', 'CLACOTO_MODULES_DIR', 'PROJECT_GIT_TIMEOUT'):
        assert getattr(mod, name) == getattr(cr, name), name


# ————— interpreter —————

def test_python_prefers_active_virtualenv(tmp_path, monkeypatch):
    active, root = tmp_path / 'active', tmp_path / 'proj'
    _venv(active)
    _venv(root / '.venv')
    monkeypatch.setenv('VIRTUAL_ENV', str(active))
    monkeypatch.setattr(mod, 'config_root_project_root', lambda: root)
    assert mod.project_python() == active / 'bin' / 'python'


def test_python_ignores_virtualenv_without_executable(tmp_path, monkeypatch):
    """A `VIRTUAL_ENV` without an executable `bin/python` is not a target, we move on."""
    root = tmp_path / 'proj'
    expected = _venv(root / '.venv')
    monkeypatch.setenv('VIRTUAL_ENV', str(tmp_path / 'ghost'))
    monkeypatch.setattr(mod, 'config_root_project_root', lambda: root)
    assert mod.project_python() == expected


def test_python_falls_from_venv_dot_to_venv(tmp_path, monkeypatch):
    root = tmp_path / 'proj'
    expected = _venv(root / 'venv')
    (root / '.venv').mkdir(parents=True)          # folder exists, no executable
    monkeypatch.delenv('VIRTUAL_ENV', raising=False)
    monkeypatch.setattr(mod, 'config_root_project_root', lambda: root)
    monkeypatch.setattr(mod, 'config_root_main_root', lambda root=None: root)
    assert mod.project_python() == expected


def test_python_falls_to_main_checkout_venv(tmp_path, monkeypatch):
    """The worktree has no `.venv` of its own — we take it from the main checkout."""
    bare, main = tmp_path / 'wt', tmp_path / 'main'
    expected = _venv(main / '.venv')
    monkeypatch.delenv('VIRTUAL_ENV', raising=False)
    monkeypatch.setattr(mod, 'config_root_project_root', lambda: bare)
    monkeypatch.setattr(mod, 'config_root_main_root', lambda root=None: main)
    assert mod.project_python() == expected


def test_python_falls_to_current_interpreter(tmp_path, monkeypatch):
    """No venv at all — the honest fallback: the current interpreter."""
    monkeypatch.delenv('VIRTUAL_ENV', raising=False)
    monkeypatch.setattr(mod, 'config_root_project_root', lambda: tmp_path / 'nowhere')
    monkeypatch.setattr(mod, 'config_root_main_root', lambda root=None: tmp_path / 'main')
    assert mod.project_python() == Path(sys.executable)


# ————— child process environment —————

def test_env_prepends_project_paths_and_keeps_inherited(tmp_path, monkeypatch):
    """Our own paths first, the inherited `PYTHONPATH` at the tail, not instead."""
    monkeypatch.setattr(mod, 'config_root_project_root', lambda: tmp_path)
    monkeypatch.setenv('PYTHONPATH', '/inherited')
    env = mod.project_env()
    # the layer in PYTHONPATH — where it really lies (checkout or submodule),
    # not a guessed path
    assert env['PYTHONPATH'] == os.pathsep.join(
        [str(tmp_path), str(mod.CLACOTO_MODULES_DIR), '/inherited'])
    assert env['PATH'] == os.environ['PATH']            # the rest is inherited


def test_env_coerces_extra_to_strings(tmp_path, monkeypatch):
    monkeypatch.setattr(mod, 'config_root_project_root', lambda: tmp_path)
    env = mod.project_env(extra={'N': 5, 'F': 1.5})
    assert env['N'] == '5' and env['F'] == '1.5'


def test_env_strips_named_and_prefixed_variables(tmp_path, monkeypatch):
    monkeypatch.setattr(mod, 'config_root_project_root', lambda: tmp_path)
    monkeypatch.setenv('NOISE', 'x')
    monkeypatch.setenv('AGENT_ONE', 'y')
    monkeypatch.setenv('AGENT_TWO', 'z')
    env = mod.project_env(strip=('NOISE', 'AGENT_*'))
    assert 'NOISE' not in env and 'AGENT_ONE' not in env and 'AGENT_TWO' not in env


def test_env_extra_survives_the_strip(tmp_path, monkeypatch):
    """`extra` applies after `strip`: whatever was stripped can be given back as a value."""
    monkeypatch.setattr(mod, 'config_root_project_root', lambda: tmp_path)
    monkeypatch.setenv('AGENT_ONE', 'y')
    env = mod.project_env(extra={'AGENT_ONE': 'clean'}, strip=('AGENT_*',))
    assert env['AGENT_ONE'] == 'clean'


def test_env_extra_can_override_pythonpath(tmp_path, monkeypatch):
    monkeypatch.setattr(mod, 'config_root_project_root', lambda: tmp_path)
    env = mod.project_env(extra={'PYTHONPATH': '/only'})
    assert env['PYTHONPATH'] == '/only'


def test_clacoto_dir(tmp_path):
    """Layer artifacts live in .clacoto/ inside the given root; the subfolder is appended."""
    assert mod.clacoto_dir(tmp_path) == tmp_path / mod.CLACOTO_DIR
    assert mod.clacoto_dir(tmp_path, 'report') == tmp_path / mod.CLACOTO_DIR / 'report'


# ————— the consumer test and the installed layer —————

def test_in_consumer_true_for_submodule(tmp_path, monkeypatch):
    monkeypatch.setattr(mod, 'CLACOTO_MODULES_DIR', tmp_path / 'p' / '.clacoto' / 'core')
    assert mod._project_in_consumer() is True


def test_in_consumer_true_for_pip(tmp_path, monkeypatch):
    _fake_install(monkeypatch, tmp_path)
    assert mod._project_in_consumer() is True


def test_in_consumer_false_for_standalone(tmp_path, monkeypatch):
    """A standalone layer checkout is not inside a consumer project."""
    monkeypatch.setattr(mod, 'CLACOTO_MODULES_DIR', tmp_path / 'clacoto')
    monkeypatch.setattr(cr, 'CLACOTO_MODULES_DIR', tmp_path / 'clacoto')
    assert mod._project_in_consumer() is False


def test_python_pip_is_the_running_interpreter(tmp_path, monkeypatch):
    """Installed layer: the venv is the running interpreter, not a probe under a root."""
    _fake_install(monkeypatch, tmp_path)
    monkeypatch.setenv('VIRTUAL_ENV', str(tmp_path / 'other'))
    assert mod.project_python() == Path(sys.executable)


def test_env_pip_omits_the_installed_layer(tmp_path, monkeypatch):
    """`site-packages/clacoto` never reaches PYTHONPATH; the project root and inherited stay."""
    _, _, layer, proj = _fake_install(monkeypatch, tmp_path)
    monkeypatch.chdir(proj)
    monkeypatch.setenv('PYTHONPATH', '/inherited')
    parts = mod.project_env()['PYTHONPATH'].split(os.pathsep)
    assert str(proj) in parts
    assert str(layer) not in parts
    assert '/inherited' in parts


# ————— helpers —————

def _venv(path: Path) -> Path:
    """Fake venv: `path/bin/python` is an executable file."""
    exe = path / 'bin' / 'python'
    exe.parent.mkdir(parents=True, exist_ok=True)
    exe.write_text('#!/bin/sh\n', encoding='utf-8')
    exe.chmod(0o755)
    return exe


def _fake_install(monkeypatch, tmp_path, marker='.clacoto'):
    """A pip-like layout: the layer inside a fake `site-packages`, a project beside it.

    The interpreter's prefix and site dirs are pointed at the fake venv so the layer
    counts as installed; both modules' `__file__` and `CLACOTO_MODULES_DIR` move into
    it too — `project.py` keeps its own consumer test, the resolver reads its own place.
    """
    venv = tmp_path / 'venv'
    sp = venv / 'lib' / 'python3.12' / 'site-packages'
    layer = sp / 'clacoto'
    (layer / 'tools' / 'dev' / 'project_').mkdir(parents=True)
    proj = tmp_path / 'proj'
    if marker == '.clacoto':
        (proj / '.clacoto' / 'tools').mkdir(parents=True)
    elif marker == '.git':
        (proj / '.git').mkdir(parents=True)
    else:
        proj.mkdir(parents=True)
    fake = str(layer / 'tools' / 'dev' / 'project_' / 'project_.py')
    for one in (mod, cr):
        monkeypatch.setattr(one, 'CLACOTO_MODULES_DIR', layer)
        monkeypatch.setattr(one, '__file__', fake)
    monkeypatch.setattr(sys, 'prefix', str(venv))
    monkeypatch.setattr(site, 'getsitepackages', lambda: [str(sp)])
    monkeypatch.delenv('CLACOTO_PROJECT_ROOT', raising=False)
    return venv, sp, layer, proj
