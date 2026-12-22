"""`clacoto_pack_test`: the pip distribution — sdist, wheel, install, runtime, editable.

Hermetic, no network: the source is copied to tmp, the sdist is built (`setup.py sdist`),
and the wheel is built FROM the sdist (`pip wheel --no-deps --no-build-isolation --no-index`).
The sdist step is what drops the tests: MANIFEST.in's `global-exclude *_test.py` removes them
from the sdist, and the wheel built from it inherits that (setuptools has no declarative
per-module exclude for a direct `pip wheel .`). The wheel is installed `--no-deps` into a
fresh `python -m venv --system-site-packages` and checked from an unrelated cwd: the package
imports, `config_root_project_root()` by the cwd markers, and the `cct` console script in a fake project
whose own top-level `config` must win over the layer's (the measured console_scripts hazard).
A second fresh venv takes `pip install -e` and must import straight from the source tree.

The install venv keeps the real HOME and inherits the system/user site: the wheel is a plain
package now (no `clacoto.pth`, no `sitecustomize`, no path bootstrap), so it lays no plugin
floors and reads no registry — but its modules still import their declared third-party
dependencies (pymysql and friends), which come from the environment, not the wheel.
Skips cleanly when the build tooling (setuptools, wheel) is not reachable.

The whole file is end-to-end by nature — real sdist, real wheel, real venvs — so it carries the
`e2e` marker: land's runs deselect it (the budget plan adds `-m "not e2e"` — see `tests_budget`);
every other full run builds the package and checks it.
"""
import importlib.metadata
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tarfile
import zipfile
from pathlib import Path

import pytest

from clacoto.clacoto.code_.code_deps_graph import CODE_DEPS_CORE

# Every test here pays for a real build and two real venvs — the file-level mark, not per test.
pytestmark = pytest.mark.e2e

# The tree under test: this repository — the test file lives in `tests/`, one floor under it.
PACK_REPO = Path(__file__).resolve().parents[1]
# What the source copy never carries: the heavy and the generated, not the shipped.
PACK_COPY_IGNORE = shutil.ignore_patterns(
    '.git', '.venv', 'venv', '__pycache__', '*.pyc', 'node_modules', 'build', 'dist',
    '*.egg-info', '.pytest_cache', '.idea', '.vscode', '.*-shell')
# The data files the shipped code reads at runtime, as wheel paths under `clacoto/`.
# A wheel without them breaks; the repo-level floors (hooks/, scripts/, docs/, config/)
# and the path bootstrap are NOT part of the pip package and must not appear.
PACK_DATA_FILES = (
    'clacoto/cct.py',
    'clacoto/project/bin/cct_setup',
    # The entry of the old name (`bin/project_ai_setup`) is a door of the alias registry, not a
    # path this guard pins: `bin.sh.tmpl` is what the shipped setup reads at runtime.
    'clacoto/project/template/bin.sh.tmpl',
    'clacoto/project/template/conftest.py.tmpl',
    'clacoto/tool_/tool_find_synonyms.txt',
    'clacoto/tool_/tool_find_ru_en.txt',
    'clacoto/tool_/tool_find_cyrillic_allow.txt',
    'clacoto/code_/code_overengineering_php_dump.php',
    'clacoto/docs/readme.md',
)
# The core package directories the base wheel ships; the universal ones come from clacoto-tools.
# One list with the dependency check: a new core package is named there and nowhere else.
PACK_CORE_PACKAGES = {'clacoto'} | {
    name for name in CODE_DEPS_CORE if (PACK_REPO / 'src' / 'clacoto' / name).is_dir()}
# The import check from an unrelated cwd: the package must import and every module must
# resolve into the install, not into a checkout.
PACK_IMPORT_CHECK = '''
import json
import clacoto
import clacoto_tools.mysql_.mysql_query
import clacoto.tool_.tool_find
import clacoto.project.project
import clacoto_tools.config_.config_
print(json.dumps({'clacoto_file': clacoto.__file__,
                  'query_file': clacoto_tools.mysql_.mysql_query.__file__,
                  'find_file': clacoto.tool_.tool_find.__file__,
                  'project_file': clacoto.project.project.__file__,
                  'config_file': clacoto_tools.config_.config_.__file__}))
'''
# The fake project's tool: prints which `config` package the entry resolved.
PACK_PROBE_TOOL = '''"""Print which config package the entry resolved."""
import config


def probe_config_main() -> None:
    print('CONFIG_FILE=' + config.__file__)
    print('CONFIG_ORIGIN=' + getattr(config, 'CONFIG_ORIGIN', 'layer'))


if __name__ == '__main__':
    probe_config_main()
'''


@pytest.fixture(scope='module')
def pack(tmp_path_factory):
    """The built sdist + wheel, the install venv and the clean child environment."""
    tmp = tmp_path_factory.mktemp('pack')
    repo = tmp / 'repo'
    shutil.copytree(PACK_REPO, repo, ignore=PACK_COPY_IGNORE)
    # The guard the distribution must survive: a machine file next to the checkout — the
    # sdist and the wheel built from it must not carry it (see the test below).
    (repo / '.clacoto').mkdir(exist_ok=True)
    (repo / '.clacoto' / '.env').write_text('LLM_API_KEY=pack-secret\n', encoding='utf-8')
    buildvenv = tmp / 'buildvenv'
    _run([sys.executable, '-m', 'venv', '--system-site-packages', str(buildvenv)], cwd=tmp)
    buildpy = buildvenv / 'bin' / 'python'
    if not _tooling(buildpy):
        pytest.skip('build tooling (setuptools, wheel) not reachable')
    # sdist first — MANIFEST.in drops the tests; the wheel is built from the sdist.
    sdist_dir = tmp / 'sdist'
    _run([str(buildpy), 'setup.py', 'sdist', '--dist-dir', str(sdist_dir)], cwd=repo)
    sdist = next(iter(sdist_dir.glob('clacoto-*.tar.gz')), None)
    assert sdist is not None, 'the sdist was not built'
    dist = tmp / 'dist'
    _run([str(buildpy), '-m', 'pip', 'wheel', '--no-deps', '--no-build-isolation',
          '--no-index', str(sdist), '-w', str(dist)], cwd=tmp)
    wheel = next(iter(dist.glob('clacoto-*.whl')), None)
    assert wheel is not None, 'the wheel was not built'
    venv = tmp / 'venv'
    _run([sys.executable, '-m', 'venv', '--system-site-packages', str(venv)], cwd=tmp)
    python = venv / 'bin' / 'python'
    _run([str(python), '-m', 'pip', 'install', '--no-deps', '--no-index', str(wheel)], cwd=tmp)
    sp = venv / 'lib' / f'python{sys.version_info.major}.{sys.version_info.minor}' / 'site-packages'
    _install_tools(sp)
    # The child environment: no inherited PYTHONPATH/CLACOTO_* (the wheel needs none);
    # HOME stays real so the declared third-party deps resolve from the user site.
    env = {k: v for k, v in os.environ.items()
           if not k.startswith(('PYTHONPATH', 'CLACOTO_', 'PROJECT_AI_'))}
    return {'tmp': tmp, 'repo': repo, 'sdist': sdist, 'wheel': wheel, 'venv': venv,
            'python': python, 'cct': venv / 'bin' / 'cct', 'env': env, 'sp': sp}


def test_wheel_ships_the_package_without_tests_or_floors(pack):
    """The wheel is the single `clacoto` package: the data files present, no tests, no floors."""
    # The dist-info directory carries the version, which moves with every release — derive it from
    # the wheel name (clacoto-<version>-<tags>.whl) instead of hard-coding a version that goes stale.
    dist_info = '-'.join(pack['wheel'].stem.split('-')[:2]) + '.dist-info'
    with zipfile.ZipFile(pack['wheel']) as zf:
        names = set(zf.namelist())
        entries = zf.read(f'{dist_info}/entry_points.txt').decode('utf-8')
    assert 'cct = clacoto.cct:cct_main' in entries
    for rel in PACK_DATA_FILES:
        assert rel in names, f'the wheel lost a runtime file: {rel}'
    assert not [n for n in names if n.endswith('_test.py')], 'a test leaked into the wheel'
    assert not [n for n in names if n.endswith('/conftest.py') or n == 'conftest.py']
    assert not [n for n in names if n.endswith('.pth')], 'the path bootstrap is gone'
    # the repo-level floors and the removed bootstrap modules never ship
    for gone in ('clacoto_boot.py', 'clacoto_cct.py', 'sitecustomize.py'):
        assert f'clacoto/{gone}' not in names, f'{gone} must not ship'
    assert 'clacoto/__init__.py' in names, 'the core package is regular and ships its initializer'
    tops = {n.split('/')[0] for n in names}
    assert tops == {'clacoto', dist_info}, f'foreign top-level entries: {tops}'
    for floor in ('hooks', 'scripts', 'config', 'tools'):
        assert f'clacoto/{floor}/' not in names, f'the {floor} floor must not ship'
    docs = [n for n in names if n.startswith('clacoto/docs/')]
    for one in docs:
        parts = one.split('/')
        assert len(parts) >= 3, one
        if parts[2] != 'readme.md':
            assert parts[2] in ('guide', 'rule', 'tool', 'reference'), one
    pkgs = {n.split('/')[1] for n in names if n.startswith('clacoto/') and len(n.split('/')) > 2}
    pkgs.discard('docs')
    assert pkgs == PACK_CORE_PACKAGES, f'the wheel packages are not the core set: {sorted(pkgs)}'


def test_sdist_excludes_tests_and_carries_the_build_inputs(pack):
    """The sdist drops the tests and carries what rebuilds the wheel: src + build inputs."""
    with tarfile.open(pack['sdist']) as tf:
        names = tf.getnames()
    assert not [n for n in names if n.endswith('_test.py')], 'a test leaked into the sdist'
    for need in ('src/clacoto/cct.py', 'pyproject.toml', 'setup.py', 'requirements.txt'):
        assert any(n.endswith(need) for n in names), f'the sdist lost {need}'


def test_sdist_carries_no_tools_member(pack):
    """The monorepo: the core sdist grafts `src` only — the workspace member stays a sibling.

    The member ships as its own wheel (`clacoto-tools`), built from `clacoto-tools/`; a core
    sdist that carried the subtree twice would build two competing install faces.
    """
    with tarfile.open(pack['sdist']) as tf:
        names = tf.getnames()
    leaked = [n for n in names if '/clacoto-tools/' in n or n.endswith('/clacoto-tools')]
    assert not leaked, f'the tools member leaked into the core sdist: {leaked[:5]}'


def test_sdist_and_wheel_carry_no_machine_file(pack):
    """The project machine file never ships: neither the sdist nor the wheel know `.clacoto`."""
    with tarfile.open(pack['sdist']) as tf:
        names = tf.getnames()
    assert not [n for n in names if '.clacoto' in n], 'the machine file leaked into the sdist'
    with zipfile.ZipFile(pack['wheel']) as zf:
        names = zf.namelist()
        assert not [n for n in names if '.clacoto' in n], 'the machine file leaked into the wheel'
        assert not any('pack-secret' in zf.read(n).decode('utf-8', 'replace')
                       for n in names if n.endswith('.py')), 'the machine secret rode into a module'


def test_installed_package_imports_from_unrelated_cwd(pack):
    """From a foreign cwd the package imports and every module resolves into the install."""
    done = _pack_child(pack, [str(pack['python']), '-c', PACK_IMPORT_CHECK], cwd=pack['tmp'])
    got = json.loads(done.stdout)
    assert got['clacoto_file'].startswith(str(pack['sp'] / 'clacoto')), got['clacoto_file']
    for key in ('query_file', 'find_file', 'project_file', 'config_file'):
        expected = pack['sp'] / ('clacoto_tools' if key in ('query_file', 'config_file') else 'clacoto')
        assert got[key].startswith(str(expected)), f'{key} escapes the install: {got[key]}'


def test_installed_config_root_project_root_by_cwd_markers(pack):
    """`config_root_project_root()` under pip finds the project by the cwd markers, not the distribution."""
    proj = pack['tmp'] / 'proj'
    (proj / '.clacoto').mkdir(parents=True)
    deep = proj / 'sub'
    deep.mkdir()
    done = _pack_child(pack, [str(pack['python']), '-c',
                              'from clacoto_tools.config_.config_root import config_root_project_root; '
                              'print(config_root_project_root())'], cwd=deep)
    assert done.stdout.strip() == str(proj)


def test_cct_project_config_wins_over_layer(pack):
    """The console entry resolves the project's own `config`, not the layer's same-named one."""
    proj = pack['tmp'] / 'cctproj'
    tool_dir = proj / '.clacoto' / 'tools' / 'probe_'
    tool_dir.mkdir(parents=True)
    (tool_dir / 'probe_config.py').write_text(PACK_PROBE_TOOL, encoding='utf-8')
    (proj / 'config').mkdir()
    (proj / 'config' / '__init__.py').write_text('CONFIG_ORIGIN = "project"\n', encoding='utf-8')
    done = _pack_child(pack, [str(pack['cct']), 'probe_config'], cwd=proj)
    assert 'CONFIG_ORIGIN=project' in done.stdout
    assert f'CONFIG_FILE={proj / "config" / "__init__.py"}' in done.stdout


def test_editable_install_imports_from_source(pack):
    """`pip install -e` works natively (PEP 660) and imports straight from the source tree."""
    venv = pack['tmp'] / 'editable'
    _run([sys.executable, '-m', 'venv', '--system-site-packages', str(venv)], cwd=pack['tmp'])
    python = venv / 'bin' / 'python'
    _run([str(python), '-m', 'pip', 'install', '--no-deps', '--no-index',
          '--no-build-isolation', '-e', str(pack['repo'])], cwd=pack['tmp'])
    sp = venv / 'lib' / f'python{sys.version_info.major}.{sys.version_info.minor}' / 'site-packages'
    _install_tools(sp)
    done = _pack_child(pack, [str(python), '-c',
                              'import clacoto, clacoto.project.project as p; '
                              'print(clacoto.__file__); print(p.__file__)'], cwd=pack['tmp'])
    first, second = done.stdout.strip().splitlines()
    assert first.startswith(str(pack['repo'] / 'src' / 'clacoto')), first
    assert second.startswith(str(pack['repo'] / 'src' / 'clacoto')), second


def _install_tools(sp):
    """Put the installed clacoto-tools distribution into a fresh venv's site-packages.

    The base wheel declares clacoto-tools as a dependency; a hermetic pack test has no index,
    so it copies the dependency already installed in the running interpreter (files + dist-info)
    and leaves the base wheel's own files untouched.
    """
    try:
        dist = importlib.metadata.distribution('clacoto-tools')
    except importlib.metadata.PackageNotFoundError:
        pytest.skip('clacoto-tools is not installed in this interpreter')
    root = Path(sp)
    spec = importlib.util.find_spec('clacoto_tools')
    package_root = Path(spec.origin).parent if spec and spec.origin else None
    if package_root is None:
        pytest.skip('clacoto-tools package is not importable')
    shutil.copytree(package_root, root / 'clacoto_tools', dirs_exist_ok=True,
                    ignore=shutil.ignore_patterns('__pycache__', '*.pyc'))
    dist_info = Path(getattr(dist, '_path', ''))
    if dist_info.is_dir():
        shutil.copytree(dist_info, root / dist_info.name, dirs_exist_ok=True)


def _tooling(python) -> bool:
    """Whether the build tooling is reachable from the given interpreter (the skip decision)."""
    done = subprocess.run([str(python), '-c',
                           'import importlib.util as u; '
                           'print(bool(u.find_spec("setuptools")) and bool(u.find_spec("wheel")))'],
                          capture_output=True, text=True, timeout=60)
    return done.returncode == 0 and done.stdout.strip() == 'True'


def _run(cmd, cwd, env=None, timeout=900):
    """Run a build/install step; a refusal fails the test with the whole output, not a bare code."""
    done = subprocess.run([str(c) for c in cmd], cwd=str(cwd), capture_output=True,
                          text=True, timeout=timeout, env=env)
    assert done.returncode == 0, (f'{cmd} failed ({done.returncode}):\n'
                                  f'{done.stdout[-3000:]}\n{done.stderr[-3000:]}')
    return done


def _pack_child(pack, args, cwd, timeout=120):
    """Run the install venv's python (or its cct) from the given cwd with the clean environment."""
    done = subprocess.run([str(a) for a in args], cwd=str(cwd), capture_output=True,
                          text=True, timeout=timeout, env=pack['env'])
    assert done.returncode == 0, (f'{args} failed ({done.returncode}):\n'
                                  f'{done.stdout[-3000:]}\n{done.stderr[-3000:]}')
    return done
