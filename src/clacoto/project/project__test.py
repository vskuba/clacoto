"""`project__test`: interpreter, environment, the root aliases, the conventions predicate.

The root/layout half of the module moved to `config_.config_root` (its tests live in
`config_/config_root_test.py`); here stay the answers that did not move — which
Python runs, with what environment — and the proof that the old names are the very
objects of the new resolver. The venv search checks executability, not folder
existence; an inherited `PYTHONPATH` is appended at the tail, not overwritten.
`project_is_clacoto` is checked on the shapes the deploy gate meets: a standalone
repository, a dependency naming the layer, a vendored checkout, an explicit
`clacoto_conventions` answer in the profile — both directions. Offline, tmp folders
only: no network, no docker, no reading of foreign `.env` files.
"""
import os
import site
import sys
from itertools import count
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


# ————— whose conventions a repository owes —————

def test_is_clacoto_true_for_the_layer_checkout():
    """This very repository is the layer: `src/clacoto/` and the root launcher decide."""
    assert mod.project_is_clacoto(Path(mod.__file__).resolve().parents[3]) is True


def test_is_clacoto_false_for_a_standalone_repo(tmp_path):
    """⚠ The reported hold: a repository with its own `pyproject.toml`, its own `src/` and
    its own tests is not a Clacoto project — the layer is named nowhere in it."""
    repo = _standalone_repo(tmp_path)

    assert mod.project_is_clacoto(repo) is False


def test_is_clacoto_true_for_a_dependency_on_the_layer(tmp_path):
    """The ecosystem sign that travels: a declared dependency on the layer's distribution."""
    repo = _standalone_repo(tmp_path)
    (repo / 'pyproject.toml').write_text('[project]\ndependencies = ["clacoto>=0.1.0"]\n',
                                         encoding='utf-8')

    assert mod.project_is_clacoto(repo) is True


def test_is_clacoto_true_for_any_dependency_file(tmp_path):
    """The sign is read wherever the dependency is written: the pinned export, the legacy
    setup, the submodule map. One reader for all of them, none of them a project name."""
    for name, body in (('requirements.txt', 'clacoto==0.1.27\n'),
                       ('setup.py', "install_requires=['clacoto']\n"),
                       ('.gitmodules', '[submodule "core"]\n\tpath = .clacoto/core\n'
                                       '\turl = https://github.com/x/clacoto.git\n')):
        repo = _standalone_repo(tmp_path)
        (repo / name).write_text(body, encoding='utf-8')

        assert mod.project_is_clacoto(repo) is True, name


def test_is_clacoto_true_for_the_layer_layout_on_disk(tmp_path):
    """The folders only the layer's layout creates: the project's tools on the layer, and the
    submodule home — no dependency line needed. A bare `.clacoto/` (a profile file and nothing
    else) is deliberately NOT a sign: that is how a standalone repo names its own test command.
    """
    for spot in (mod.CLACOTO_TOOLS_DIR, mod.CLACOTO_SRC_LEGACY_DIR, mod.CLACOTO_SUBMODULE_HOME,
                 mod.CLACOTO_LEGACY_DIR):
        repo = _standalone_repo(tmp_path)
        (repo / spot).mkdir(parents=True, exist_ok=True)

        assert mod.project_is_clacoto(repo) is True, spot

    bare = _standalone_repo(tmp_path)
    (bare / mod.CLACOTO_DIR).mkdir()
    (bare / mod.PROJECT_CLACOTO_PROFILE).write_text('{}', encoding='utf-8')
    assert mod.project_is_clacoto(bare) is False


def test_is_clacoto_true_for_a_vendored_layer(tmp_path):
    """A checkout of the layer under its former names counts only with the layer inside —
    the bare name `clacoto/` is too commonplace to carry the verdict."""
    for spot in ('clacoto', 'py_modules'):
        repo = _standalone_repo(tmp_path)
        (repo / spot).mkdir()
        assert mod.project_is_clacoto(repo) is False, spot

        (repo / spot / 'clacoto_path.py').write_text('', encoding='utf-8')
        assert mod.project_is_clacoto(repo) is True, spot


def test_is_clacoto_reads_the_name_as_a_word(tmp_path):
    """`myclacoto`, `clacoto_notes.py`, `clacotodb` are not the layer: a name glued to letters
    or to an underscore says nothing about an attachment to it."""
    repo = _standalone_repo(tmp_path)
    (repo / 'pyproject.toml').write_text(
        '[project]\nname = "myclacoto"\ndependencies = ["clacoto_notes", "clacotodb"]\n',
        encoding='utf-8')
    (repo / 'clacoto_notes.py').write_text('', encoding='utf-8')

    assert mod.project_is_clacoto(repo) is False


def test_is_clacoto_override_false_wins_over_the_structure(tmp_path):
    """⚠ The stated answer outranks the signs: a repository of the ecosystem may switch the
    conventions off in its own `.clacoto/dsh.json`."""
    repo = _standalone_repo(tmp_path)
    (repo / 'pyproject.toml').write_text('[project]\ndependencies = ["clacoto>=0.1"]\n',
                                         encoding='utf-8')
    (repo / '.clacoto').mkdir()
    (repo / '.clacoto' / 'dsh.json').write_text('{"clacoto_conventions": false}', encoding='utf-8')

    assert mod.project_is_clacoto(repo) is False


def test_is_clacoto_override_true_wins_over_the_absence(tmp_path):
    """The other direction: a repository in an unusual layout — the layer vendored without a
    single marker — states `true` and gets the whole set of house rules back."""
    repo = _standalone_repo(tmp_path)
    (repo / '.clacoto').mkdir()
    (repo / '.clacoto' / 'dsh.json').write_text('{"clacoto_conventions": true}', encoding='utf-8')

    assert mod.project_is_clacoto(repo) is True


def test_is_clacoto_override_must_be_a_boolean(tmp_path):
    """A key that is not `true`/`false` is not an answer: the structure decides, and a typo in
    the profile (`"false"` as a string) never silently switches the checks off."""
    for body, expected in (('{"clacoto_conventions": "false"}', False),
                           ('{"clacoto_conventions": 0}', False),
                           ('{"clacoto_conventions": null}', False),
                           ('{"other": true}', False),
                           ('{broken json', False),
                           ('[1, 2]', False)):
        repo = _standalone_repo(tmp_path)
        (repo / '.clacoto').mkdir()
        (repo / '.clacoto' / 'dsh.json').write_text(body, encoding='utf-8')

        assert mod.project_is_clacoto(repo) is expected, body


def test_is_clacoto_takes_a_string_root(tmp_path):
    """The predicate is called with a path from a config or a command line — a string works."""
    repo = _standalone_repo(tmp_path)

    assert mod.project_is_clacoto(str(repo)) is False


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

_STANDALONE_SEQ = count()                      # one folder per call: a test may need several repos


def _standalone_repo(tmp_path: Path) -> Path:
    """A repository that never asked for the layer: its own package, its own dependencies,
    a test file and a conftest without the isolation plugin — the shape the deploy gate
    used to hold for it.

    Search: a standalone repo fixture, a repository without the clacoto layer
    """
    repo = tmp_path / f'standalone-{next(_STANDALONE_SEQ)}'
    (repo / 'src' / 'standalone_app').mkdir(parents=True)
    (repo / 'src' / 'standalone_app' / 'notes.py').write_text('VALUE = 1\n', encoding='utf-8')
    (repo / 'src' / 'standalone_app' / 'notes_test.py').write_text(
        'def test_value():\n    assert 1\n', encoding='utf-8')
    (repo / 'conftest.py').write_text('# no shared-layer plugin adopted\n', encoding='utf-8')
    (repo / 'pyproject.toml').write_text(
        '[project]\nname = "standalone-app"\nversion = "0.1.0"\n'
        'dependencies = ["fastapi>=0.110"]\n', encoding='utf-8')
    (repo / 'requirements.txt').write_text('fastapi\nuvicorn\n', encoding='utf-8')
    return repo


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
