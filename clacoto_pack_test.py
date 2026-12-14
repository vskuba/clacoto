"""`clacoto_pack_test`: the pip distribution — wheel, sdist, install, runtime, dev-mode boot.

Hermetic, no network: the wheel is built from a copy of this tree in tmp
(`pip wheel --no-deps --no-build-isolation --no-index`), installed with `--no-deps` into a
fresh `python -m venv --system-site-packages`, and checked from an unrelated cwd: the floor
imports, `CLACOTO_PATH_CORE` inside site-packages, `project_root()` by the cwd markers, and
the `cct` console script in a fake project whose own top-level `config` must win over the
layer's (the measured console_scripts hazard). The sdist is checked for the same exclusions
and rebuilt into an identical wheel. Child processes get a tmp HOME — no plugin floors,
no real cache. Skips cleanly when the build tooling (setuptools, wheel) is not reachable.

The boot and entry unit tests at the bottom need no build tooling and always run.
"""
import importlib
import json
import os
import shutil
import subprocess
import sys
import tarfile
import zipfile
from pathlib import Path

import pytest

import clacoto_boot
import clacoto_cct

# The tree under test: this repository (the test file lies at its root).
PACK_REPO = Path(__file__).resolve().parent
# What the source copy never carries: the heavy and the generated, not the shipped.
PACK_COPY_IGNORE = shutil.ignore_patterns(
    '.git', '.venv', 'venv', '__pycache__', '*.pyc', 'node_modules', 'build', 'dist',
    '*.egg-info', '.pytest_cache', '.idea', '.vscode', '.claude-shell')
# The data files the shipped code reads at runtime (recon §3): a wheel without them breaks.
PACK_DATA_FILES = (
    'clacoto/clacoto_path.py', 'clacoto/clacoto_boot.py', 'clacoto/clacoto_cct.py',
    'clacoto/requirements.txt', 'clacoto/requirements-tools.txt',
    'clacoto/requirements-doc.txt', 'clacoto/requirements-vision.txt',
    'clacoto/requirements-rerank.txt', 'clacoto/.spell-allow',
    'clacoto/config/layout.json', 'clacoto/docs/code_rules.md',
    'clacoto/tools/dev/project_/report/tool_report.html',
    'clacoto/tools/dev/project_/bin/cct_setup',
    'clacoto/tools/dev/project_/bin/project_ai_setup',
    'clacoto/tools/dev/project_/template/conftest.py.tmpl',
    'clacoto/tools/dev/tool_/tool_find_synonyms.txt',
    'clacoto/tools/dev/tool_/tool_find_ru_en.txt',
    'clacoto/tools/dev/tool_/tool_find_cyrillic_allow.txt',
    'clacoto/tools/data/opensearch_/logwatch_known.example.txt',
    'clacoto/tools/media/translate_/translate_falsefriend_ru_uk.json',
    'clacoto/tools/service/whatsapp_/bridge/package.json',
    'clacoto/tools/service/whatsapp_/bridge/listen.mjs',
    'clacoto/tools/dev/code_/code_overengineering_php_dump.php',
    'clacoto/hooks/hook.sh',
)
# The import check from an unrelated cwd: the floors must import and the core must point
# into the install, not into a checkout.
PACK_IMPORT_CHECK = '''
import json, sys
import clacoto_path
import project_.project_
import tool_.tool_find
import claude_hook
print(json.dumps({'core': clacoto_path.CLACOTO_PATH_CORE, 'path': sys.path,
                  'project_file': project_.project_.__file__,
                  'find_file': tool_.tool_find.__file__}))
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
    """The built wheel, the install venv and the fake project — once for the whole file."""
    base = tmp_path_factory.mktemp('pack')
    home = base / 'home'
    home.mkdir()
    env = _pack_env(home, base / 'cache')

    buildenv = base / 'buildenv'
    done = subprocess.run([sys.executable, '-m', 'venv', '--system-site-packages', str(buildenv)],
                          capture_output=True, text=True, timeout=180, env=env)
    if done.returncode != 0:
        pytest.skip(f'a venv cannot be created: {done.stderr.strip()[-200:]}')
    build_py = str(buildenv / 'bin' / 'python')
    probe = subprocess.run([build_py, '-c', 'import setuptools, wheel'],
                           capture_output=True, text=True, timeout=60, env=env)
    if probe.returncode != 0:
        pytest.skip('build tooling (setuptools, wheel) is not reachable from a '
                    '--system-site-packages venv')

    src = base / 'src'
    shutil.copytree(PACK_REPO, src, ignore=PACK_COPY_IGNORE)
    dist = base / 'dist'
    _pack_run([build_py, '-m', 'pip', 'wheel', '--no-deps', '--no-build-isolation',
               '--no-index', '-w', str(dist), str(src)], cwd=base, env=env, timeout=600)
    wheels = list(dist.glob('*.whl'))
    assert len(wheels) == 1, f'one wheel expected, got {wheels}'

    venv = base / 'venv'
    _pack_run([sys.executable, '-m', 'venv', '--system-site-packages', str(venv)],
              cwd=base, env=env, timeout=180)
    venv_py = str(venv / 'bin' / 'python')
    _pack_run([venv_py, '-m', 'pip', 'install', '--no-deps', '--no-index', str(wheels[0])],
              cwd=base, env=env, timeout=300)
    site = next(iter(sorted(venv.glob('lib/python*/site-packages'))))

    proj = base / 'proj'
    (proj / '.clacoto' / 'tools' / 'probe_').mkdir(parents=True)
    (proj / 'config').mkdir()
    (proj / 'deep' / 'sub').mkdir(parents=True)
    (proj / 'config' / '__init__.py').write_text('CONFIG_ORIGIN = "project"\n', encoding='utf-8')
    (proj / '.clacoto' / 'tools' / 'probe_' / '__init__.py').write_text('', encoding='utf-8')
    (proj / '.clacoto' / 'tools' / 'probe_' / 'probe_config.py').write_text(
        PACK_PROBE_TOOL, encoding='utf-8')
    (base / 'elsewhere').mkdir()

    return {'base': base, 'home': home, 'env': env, 'build_py': build_py, 'src': src,
            'wheel': wheels[0], 'venv': venv, 'venv_py': venv_py, 'site': site,
            'proj': proj, 'cct': str(venv / 'bin' / 'cct')}


def test_wheel_top_level_is_one_directory(pack):
    """The wheel root: clacoto/ + clacoto.pth + dist-info only — no hundred top-level packages."""
    names = zipfile.ZipFile(pack['wheel']).namelist()
    tops = {name.split('/')[0] for name in names}
    assert tops == {'clacoto', 'clacoto.pth', 'clacoto-0.1.0.dist-info'}
    forbidden = [name for name in names
                 if name.endswith('_test.py')
                 or name.rsplit('/', 1)[-1] == 'conftest.py'
                 or '/tests/' in name or '/skills/' in name
                 or 'sitecustomize.py' in name or 'node_modules' in name
                 or '__pycache__' in name or '.claude-plugin' in name
                 or '/.claude/' in name or '/.venv/' in name
                 or name in ('clacoto/setup.py', 'clacoto/pyproject.toml', 'clacoto/MANIFEST.in')]
    assert forbidden == [], forbidden[:10]


def test_wheel_carries_the_runtime_data(pack):
    """Every asset the shipped code reads at runtime is in the wheel (recon §3)."""
    names = set(zipfile.ZipFile(pack['wheel']).namelist())
    missing = [name for name in PACK_DATA_FILES if name not in names]
    assert missing == [], missing
    templates = [name for name in names if name.endswith('.tmpl')]
    assert len(templates) >= 13, templates


def test_pth_is_a_path_line_then_the_boot_import(pack):
    """The .pth: the relative path line, then the guarded boot — in the wheel and installed."""
    want = 'clacoto\nimport clacoto_boot\n'
    assert zipfile.ZipFile(pack['wheel']).read('clacoto.pth').decode() == want
    assert (pack['site'] / 'clacoto.pth').read_text(encoding='utf-8') == want


def test_metadata_pins_and_entry_point(pack):
    """Dependencies from requirements.txt, extras from the halves, pins as written; cct declared."""
    with zipfile.ZipFile(pack['wheel']) as wheel:
        meta = wheel.read('clacoto-0.1.0.dist-info/METADATA').decode()
        entries = wheel.read('clacoto-0.1.0.dist-info/entry_points.txt').decode()
    for pin in ('Pillow>=11', 'numpy>=2.1', 'cryptography>=44', 'pycryptodome>=3.21'):
        assert f'Requires-Dist: {pin}\n' in meta
    for extra in ('tools', 'doc', 'vision', 'rerank'):
        assert f'Provides-Extra: {extra}\n' in meta
    for pin in ('pytest-xdist>=3.6; extra == "tools"', 'pypdf>=6.17; extra == "doc"',
                'insightface>=1.0; extra == "vision"', 'httpx>=0.28; extra == "rerank"'):
        assert f'Requires-Dist: {pin}\n' in meta
    assert 'cct = clacoto_cct:clacoto_cct_main' in entries


def test_floors_import_from_an_unrelated_cwd(pack):
    """After the install: the floor packages import, the core points into site-packages."""
    done = _pack_child(pack, [pack['venv_py'], '-c', PACK_IMPORT_CHECK],
                       cwd=pack['base'] / 'elsewhere')
    got = json.loads(done.stdout.strip().splitlines()[-1])
    core = os.path.realpath(got['core'])
    assert core == os.path.realpath(str(pack['site'] / 'clacoto'))
    for floor in ('hooks', 'scripts', 'tools/dev', 'tools/data', 'tools/system'):
        assert os.path.join(core, *floor.split('/')) in got['path'], floor
    assert got['project_file'].startswith(core)
    assert got['find_file'].startswith(core)
    # the floors stand after the install's own site-packages entry — appended, not inserted
    assert got['path'].index(got['core']) > got['path'].index(str(pack['site']))


def test_project_root_comes_from_the_cwd_markers(pack):
    """A fake project with .clacoto/: project_root() is that dir from any depth; the override wins."""
    deep = pack['proj'] / 'deep' / 'sub'
    done = _pack_child(pack, [pack['venv_py'], '-c',
                              'from project_.project_ import project_root; print(project_root())'],
                       cwd=deep)
    assert done.stdout.strip() == str(pack['proj'])
    env = dict(pack['env'], CLACOTO_PROJECT_ROOT=str(pack['base'] / 'elsewhere'))
    done = subprocess.run([pack['venv_py'], '-c',
                           'from project_.project_ import project_root; print(project_root())'],
                          cwd=str(deep), capture_output=True, text=True, timeout=120, env=env)
    assert done.returncode == 0 and done.stdout.strip() == str(pack['base'] / 'elsewhere')


def test_cct_gives_the_projects_config_precedence(pack):
    """The console script in a project with its own top-level config: the project's wins.

    The measured hazard: a console_scripts entry has no cwd on sys.path, so the layer's
    config floor would shadow the project's. The entry puts the project root first.
    """
    want = str(pack['proj'] / 'config' / '__init__.py')
    for cwd in (pack['proj'], pack['proj'] / 'deep' / 'sub'):
        done = _pack_child(pack, [pack['cct'], 'probe_.probe_config'], cwd=cwd)
        assert f'CONFIG_FILE={want}' in done.stdout
        assert 'CONFIG_ORIGIN=project' in done.stdout


def test_python_c_config_wins_in_the_project(pack):
    """The plain interpreter in the project cwd: `import config` finds the project's package."""
    done = _pack_child(pack, [pack['venv_py'], '-c', 'import config; print(config.__file__)'],
                       cwd=pack['proj'])
    assert done.stdout.strip() == str(pack['proj'] / 'config' / '__init__.py')


def test_sdist_rules_and_wheel_roundtrip(pack):
    """The sdist: the same exclusions, the build files present; a wheel rebuilt from it is identical."""
    sdist_dir = pack['base'] / 'sdist'
    sdist_dir.mkdir()
    _pack_run([pack['build_py'], '-c',
               'from setuptools import build_meta; '
               f'print(build_meta.build_sdist({str(sdist_dir)!r}))'],
              cwd=pack['src'], env=pack['env'], timeout=300)
    tars = list(sdist_dir.glob('*.tar.gz'))
    assert len(tars) == 1
    with tarfile.open(tars[0]) as tar:
        names = tar.getnames()
        prefix = 'clacoto-0.1.0/'
        forbidden = [name for name in names
                     if name.endswith('_test.py') or name.endswith('/conftest.py')
                     or 'node_modules' in name or name.startswith(prefix + 'skills/')
                     or name.startswith(prefix + '.claude-plugin/')
                     or name.startswith(prefix + '.claude/')
                     or name.startswith(prefix + 'bin/')]
        assert forbidden == [], forbidden[:10]
        for need in ('setup.py', 'pyproject.toml', 'MANIFEST.in', 'clacoto_path.py',
                     'clacoto_boot.py', 'clacoto_cct.py', 'requirements.txt', '.spell-allow'):
            assert prefix + need in names, need
        tar.extractall(pack['base'] / 'fromsdist', filter='data')
    dist2 = pack['base'] / 'dist2'
    _pack_run([pack['build_py'], '-m', 'pip', 'wheel', '--no-deps', '--no-build-isolation',
               '--no-index', '-w', str(dist2), str(pack['base'] / 'fromsdist' / 'clacoto-0.1.0')],
              cwd=pack['base'], env=pack['env'], timeout=600)
    rebuilt = next(iter(dist2.glob('*.whl')))
    assert (sorted(zipfile.ZipFile(pack['wheel']).namelist())
            == sorted(zipfile.ZipFile(rebuilt).namelist()))


# ------------------------------------------------- unit: the boot and the entry, no build needed


def test_boot_pth_text_is_the_path_line_then_the_import():
    """The one place the .pth format lives: both install modes write the same two lines."""
    assert clacoto_boot.clacoto_boot_pth_text('clacoto') == 'clacoto\nimport clacoto_boot\n'
    assert (clacoto_boot.clacoto_boot_pth_text('/opt/clacoto')
            == '/opt/clacoto\nimport clacoto_boot\n')


def test_boot_swallows_a_broken_layer(monkeypatch):
    """A layer that cannot import must not break the interpreter: the boot import never raises."""
    monkeypatch.setitem(sys.modules, 'clacoto_path', None)   # `import clacoto_path` -> ImportError
    importlib.reload(clacoto_boot)                           # must not raise


def test_cct_project_first_moves_entries_without_duplicates(tmp_path, monkeypatch):
    """The entry's path step: root first, tool dirs after, an existing entry moved not doubled."""
    root = tmp_path / 'proj'
    tools = root / '.clacoto' / 'tools'
    tools.mkdir(parents=True)
    monkeypatch.setattr(sys, 'path', ['/usr/lib/python3', str(root), '/some/other'])
    clacoto_cct._clacoto_cct_project_first(root, [tools])
    assert sys.path[:3] == [str(root), str(tools), '/usr/lib/python3']
    assert sys.path.count(str(root)) == 1
    assert '/some/other' in sys.path


# ----------------------------------------------------------------------- below

def _pack_env(home, cache) -> dict:
    """A child environment without the caller's layer wiring: tmp HOME, no PYTHONPATH overrides."""
    env = dict(os.environ)
    for name in ('PYTHONPATH', 'VIRTUAL_ENV', 'CLAUDE_PLUGIN_DATA', 'CLAUDE_CONFIG_DIR',
                 'CLAUDE_PLUGIN_OPTION_PYTHON'):
        env.pop(name, None)
    for name in [k for k in env if k.startswith(('CLACOTO_', 'PROJECT_AI_'))]:
        env.pop(name)
    env.update(HOME=str(home), XDG_CACHE_HOME=str(cache),
               PIP_DISABLE_PIP_VERSION_CHECK='1', PYTHONDONTWRITEBYTECODE='1')
    return env


def _pack_run(cmd, cwd, env, timeout=120):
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
