"""`project__test`: root, interpreter, environment — offline, tmp folders and local git only.

Everything the module answers without leaving the checkout: the root is computed
from the module's place, not from the working directory; the venv search checks
executability, not folder existence; an inherited `PYTHONPATH` is appended at the
tail, not overwritten. No network, docker, or reading foreign `.env` files here:
git is called only locally and only for reference (`rev-parse`).
"""
import os
import re
import site
import sys
from pathlib import Path

import pytest

import clacoto.project.project as mod


# ————— root —————

def test_root_is_derived_from_module_place_not_from_cwd(tmp_path, monkeypatch):
    """The root comes from the module's place; a cwd without markers takes no part."""
    monkeypatch.chdir(tmp_path)
    assert mod.project_root() == Path(mod.__file__).resolve().parents[3]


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


def test_root_clacoto_project_root_override_wins(tmp_path, monkeypatch):
    """An absolute `CLACOTO_PROJECT_ROOT` beats every other rule, whatever the cwd."""
    forced = tmp_path / 'forced'
    forced.mkdir()
    monkeypatch.setenv('CLACOTO_PROJECT_ROOT', str(forced))
    monkeypatch.chdir(tmp_path)
    assert mod.project_root() == forced


def test_root_clacoto_project_root_relative_is_ignored(tmp_path, monkeypatch):
    """A relative override is not an absolute path — the normal rule applies unchanged."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv('CLACOTO_PROJECT_ROOT', 'relative/path')
    got = mod.project_root()
    monkeypatch.delenv('CLACOTO_PROJECT_ROOT')
    assert got == mod.project_root()


def test_root_clacoto_root_is_not_the_project_override(tmp_path, monkeypatch):
    """`CLACOTO_ROOT` means the LAYER root (clacoto-dsh sets it) — it must not move the project."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv('CLACOTO_PROJECT_ROOT', raising=False)
    baseline = mod.project_root()
    monkeypatch.setenv('CLACOTO_ROOT', str(tmp_path / 'some-layer-checkout'))
    assert mod.project_root() == baseline


def test_root_submodule_layout_by_place(tmp_path, monkeypatch):
    """`<root>/.clacoto/core` — the root is two floors above the layer, cwd takes no part."""
    root = tmp_path / 'consumer'
    core = root / '.clacoto' / 'core'
    fake = core / 'tools' / 'dev' / 'project_' / 'project_.py'
    fake.parent.mkdir(parents=True)
    monkeypatch.setattr(mod, '__file__', str(fake))
    monkeypatch.setattr(mod, 'CLACOTO_MODULES_DIR', core)
    monkeypatch.delenv('CLACOTO_PROJECT_ROOT', raising=False)
    monkeypatch.chdir(tmp_path)
    assert mod.project_root() == root


def test_root_standalone_checkout_by_place(tmp_path, monkeypatch):
    """A standalone checkout (not installed, not a submodule) — its own root, not its parent."""
    checkout = tmp_path / 'clacoto'
    fake = checkout / 'tools' / 'dev' / 'project_' / 'project_.py'
    fake.parent.mkdir(parents=True)
    fake.write_text('', encoding='utf-8')             # the marker file itself must be on disk
    monkeypatch.setattr(mod, '__file__', str(fake))
    monkeypatch.setattr(mod, 'CLACOTO_MODULES_DIR', checkout)
    monkeypatch.delenv('CLACOTO_PROJECT_ROOT', raising=False)
    bare = tmp_path / 'nowhere'
    bare.mkdir()
    monkeypatch.chdir(bare)                            # a bare cwd: no marker anywhere
    assert mod.project_root() == checkout


def test_root_checkout_runs_its_own_code(tmp_path, monkeypatch):
    """The checkout runs its own code — the root is the checkout, not the folder above it."""
    checkout, fake = _fake_checkout(tmp_path)
    monkeypatch.setattr(mod, 'CLACOTO_MODULES_DIR', checkout)
    monkeypatch.setattr(mod, '__file__', str(fake))
    monkeypatch.delenv('CLACOTO_PROJECT_ROOT', raising=False)
    monkeypatch.chdir(checkout)
    assert mod.project_root() == checkout


def test_root_borrowed_layer_finds_consumer_by_cwd(tmp_path, monkeypatch):
    """`PYTHONPATH=<checkout>/src cct …` inside a project: the code is borrowed — the
    consumer found by the cwd wins, never the folder the borrowed checkout sits in."""
    checkout, fake = _fake_checkout(tmp_path)
    proj = tmp_path / 'proj'
    (proj / '.clacoto').mkdir(parents=True)
    monkeypatch.setattr(mod, 'CLACOTO_MODULES_DIR', checkout)
    monkeypatch.setattr(mod, '__file__', str(fake))
    monkeypatch.delenv('CLACOTO_PROJECT_ROOT', raising=False)
    monkeypatch.chdir(proj)
    assert mod.project_root() == proj


def test_root_borrowed_layer_falls_back_to_the_checkout(tmp_path, monkeypatch):
    """Borrowed code, a cwd with no markers — the checkout itself, never the borrowed-from folder."""
    checkout, fake = _fake_checkout(tmp_path)
    monkeypatch.setattr(mod, 'CLACOTO_MODULES_DIR', checkout)
    monkeypatch.setattr(mod, '__file__', str(fake))
    monkeypatch.delenv('CLACOTO_PROJECT_ROOT', raising=False)
    bare = tmp_path / 'nowhere'
    bare.mkdir()
    monkeypatch.chdir(bare)
    assert mod.project_root() == checkout


def test_root_pip_finds_clacoto_project_from_deep_cwd(tmp_path, monkeypatch):
    """Installed layer: the first cwd ancestor holding `.clacoto/` is the project."""
    _, _, _, proj = _fake_install(monkeypatch, tmp_path, '.clacoto')
    deep = proj / 'a' / 'b'
    deep.mkdir(parents=True)
    monkeypatch.chdir(deep)
    assert mod.project_root() == proj


def test_root_pip_falls_back_to_git(tmp_path, monkeypatch):
    """No `.clacoto/` anywhere — the first ancestor holding `.git`."""
    _, _, _, proj = _fake_install(monkeypatch, tmp_path, '.git')
    sub = proj / 'sub'
    sub.mkdir()
    monkeypatch.chdir(sub)
    assert mod.project_root() == proj


def test_root_pip_no_marker_returns_cwd(tmp_path, monkeypatch):
    """Neither marker above the cwd — the working directory itself."""
    _, _, _, proj = _fake_install(monkeypatch, tmp_path, None)
    monkeypatch.chdir(proj)
    assert mod.project_root() == proj


def test_root_pip_never_returns_a_directory_inside_site_packages(tmp_path, monkeypatch):
    """A decoy `.clacoto/` inside the distribution is skipped; an outer `.git` wins."""
    _, _, layer, _ = _fake_install(monkeypatch, tmp_path, '.clacoto')
    (layer / '.clacoto').mkdir()                       # decoy inside site-packages
    (tmp_path / '.git').mkdir()                        # real marker outside the install
    monkeypatch.chdir(layer / 'tools' / 'dev')         # cwd inside the distribution
    assert mod.project_root() == tmp_path


def test_in_consumer_true_for_submodule(tmp_path, monkeypatch):
    monkeypatch.setattr(mod, 'CLACOTO_MODULES_DIR', tmp_path / 'p' / '.clacoto' / 'core')
    assert mod._project_in_consumer() is True


def test_in_consumer_true_for_pip(tmp_path, monkeypatch):
    _fake_install(monkeypatch, tmp_path)
    assert mod._project_in_consumer() is True


def test_in_consumer_false_for_standalone(tmp_path, monkeypatch):
    monkeypatch.setattr(mod, 'CLACOTO_MODULES_DIR', tmp_path / 'clacoto')
    assert mod._project_in_consumer() is False


def test_path_in_install_detects_the_prefix(tmp_path, monkeypatch):
    venv = tmp_path / 'venv'
    sp = venv / 'lib' / 'site-packages'
    pkg = sp / 'clacoto'
    pkg.mkdir(parents=True)
    monkeypatch.setattr(sys, 'prefix', str(venv))
    monkeypatch.setattr(site, 'getsitepackages', lambda: [str(sp)])
    assert mod.project_path_in_install(pkg) is True
    assert mod.project_path_in_install(tmp_path / 'elsewhere') is False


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


def test_layer_up_src_layout_is_three_floors(tmp_path):
    root, file = _checkout_tree(tmp_path)
    assert mod.project_layer_up(file) == 3
    assert file.resolve().parents[mod.project_layer_up(file)] == root


def test_layer_up_wheel_is_one_floor_to_the_package(tmp_path):
    """A wheel: one floor up is the package directory itself, never `lib/pythonX`."""
    pkg, file = _wheel_tree(tmp_path)
    assert mod.project_layer_up(file) == 1
    assert file.resolve().parents[mod.project_layer_up(file)] == pkg


def test_layer_checkout_src_layout_returns_the_repo_root(tmp_path):
    root, file = _checkout_tree(tmp_path)
    assert mod.project_layer_checkout(file) == root


def test_layer_checkout_wheel_returns_none(tmp_path):
    _, file = _wheel_tree(tmp_path)
    assert mod.project_layer_checkout(file) is None


def test_layer_checkout_flat_legacy_marker(tmp_path):
    """The former flat layout: the root `clacoto_path.py` is the checkout marker."""
    root = tmp_path / 'layer'
    file = root / 'tool_' / 'tool_catalog.py'
    file.parent.mkdir(parents=True)
    file.write_text('', encoding='utf-8')
    (root / 'clacoto_path.py').write_text('', encoding='utf-8')
    assert mod.project_layer_checkout(file) == root


def test_layer_checkout_tools_legacy_marker(tmp_path):
    """The former tools layout: `tools/dev/project_/project_.py` is the checkout marker."""
    root = tmp_path / 'repo'
    file = root / 'tools' / 'dev' / 'tool_' / 'tool_catalog.py'
    file.parent.mkdir(parents=True)
    file.write_text('', encoding='utf-8')
    marker = root / 'tools' / 'dev' / 'project_' / 'project_.py'
    marker.parent.mkdir(parents=True)
    marker.write_text('', encoding='utf-8')
    assert mod.project_layer_checkout(file) == root


def test_layer_checkout_default_is_this_checkout():
    assert mod.project_layer_checkout() == mod.CLACOTO_MODULES_DIR


def _venv(path: Path) -> Path:
    """Fake venv: `path/bin/python` is an executable file."""
    exe = path / 'bin' / 'python'
    exe.parent.mkdir(parents=True, exist_ok=True)
    exe.write_text('#!/bin/sh\n', encoding='utf-8')
    exe.chmod(0o755)
    return exe


def _git_answer(monkeypatch, answer: str):
    monkeypatch.setattr(mod, 'project_git', lambda cwd, *args: answer)


# ————— the root rule: CLACOTO_PROJECT_ROOT / submodule / pip install / standalone —————

def _fake_install(monkeypatch, tmp_path, marker='.clacoto'):
    """A pip-like layout: the layer inside a fake `site-packages`, a project beside it.

    The interpreter's prefix and site dirs are pointed at the fake venv so the layer
    counts as installed; `mod.__file__` and `CLACOTO_MODULES_DIR` move into it too, so
    `project_root()` resolves the layer by the fake place, not the real checkout.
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
    monkeypatch.setattr(mod, 'CLACOTO_MODULES_DIR', layer)
    monkeypatch.setattr(mod, '__file__', str(layer / 'tools' / 'dev' / 'project_' / 'project_.py'))
    monkeypatch.setattr(sys, 'prefix', str(venv))
    monkeypatch.setattr(site, 'getsitepackages', lambda: [str(sp)])
    monkeypatch.delenv('CLACOTO_PROJECT_ROOT', raising=False)
    return venv, sp, layer, proj


def _fake_checkout(tmp_path):
    """A fake src-layout checkout standing aside of everything: the module file inside it."""
    checkout = tmp_path / 'elsewhere' / 'checkout'
    fake = checkout / 'src' / 'clacoto' / 'project' / 'project.py'
    fake.parent.mkdir(parents=True)
    fake.write_text('', encoding='utf-8')
    return checkout, fake


# ————— layer checkout root —————

def _checkout_tree(tmp_path):
    """A fake src-layout checkout: the module file and the `src/clacoto` marker under the root."""
    root = tmp_path / 'repo'
    file = root / 'src' / 'clacoto' / 'tool_' / 'tool_catalog.py'
    file.parent.mkdir(parents=True)
    file.write_text('', encoding='utf-8')
    return root, file


def _wheel_tree(tmp_path):
    """A fake wheel install: the package inside site-packages, no repository around it."""
    pkg = tmp_path / 'venv' / 'lib' / 'python3.12' / 'site-packages' / 'clacoto'
    file = pkg / 'tool_' / 'tool_catalog.py'
    file.parent.mkdir(parents=True)
    file.write_text('', encoding='utf-8')
    return pkg, file
