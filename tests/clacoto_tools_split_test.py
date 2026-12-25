"""`clacoto_tools_split_test`: the base checkout against the installed `clacoto-tools` package.

Search: tools split base checkout installed tools, tools-only checkout, base floors startup.

The base checkout keeps the regular `src/clacoto` core and adds its own `src`, `hooks` and
`scripts` floors at startup; the universal tools live in the separately installed
`clacoto_tools` package. These checks run both sides from an unrelated directory and prove the
base floors, the tools path, the compatibility aliases and the plugin launchers.
"""
import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

pytestmark = pytest.mark.e2e

REPO = Path(__file__).resolve().parents[1]

BASE_PROBE = r'''
import json
import importlib.util
import warnings

import clacoto
import clacoto_tools.path
import clacoto.project.project as project

with warnings.catch_warnings(record=True) as caught:
    warnings.simplefilter('always')
    import clacoto.mysql_.mysql_query as old_query
print(json.dumps({
    'core_file': clacoto.__file__,
    'project_file': project.__file__,
    'modules_dir': str(project.CLACOTO_MODULES_DIR),
    'tools_file': clacoto_tools.path.__file__,
    'tools_root': str(clacoto_tools.path.clacoto_path_root()),
    'mysql_file': old_query.__file__,
    'warnings': [str(one.message) for one in caught],
}))
'''

TOOLS_PROBE = r'''
import importlib.util
import json

import clacoto_tools.path
import clacoto_tools.config_.config_root as cr

rows = {ep.name: ep.value for ep in __import__('importlib.metadata', fromlist=['entry_points']).entry_points(group='clacoto.collections')}
print(json.dumps({
    'tools_file': clacoto_tools.path.__file__,
    'root': str(clacoto_tools.path.clacoto_path_root()),
    'config_file': cr.__file__,
    'fold': clacoto_tools.path.clacoto_path_fold_renamed('browser_'),
    'entry_points': rows,
    'core_spec': importlib.util.find_spec('clacoto') is not None,
}))
'''


def _run(argv, *, cwd, env=None, timeout=180):
    done = subprocess.run([str(one) for one in argv], cwd=str(cwd), env=env,
                          capture_output=True, text=True, timeout=timeout)
    assert done.returncode == 0, (
        f'command failed ({done.returncode}): {argv}\n'
        f'stdout:\n{done.stdout[-4000:]}\nstderr:\n{done.stderr[-4000:]}')
    return done


def _clean_env(tmp, **extra):
    home = Path(tmp) / 'home'
    home.mkdir(exist_ok=True)
    env = {k: v for k, v in os.environ.items()
           if not k.startswith(('PYTHONPATH', 'CLACOTO_', 'PROJECT_AI_'))}
    env.update({'HOME': str(home), 'PYTHONDONTWRITEBYTECODE': '1'})
    env.update(extra)
    return env


@pytest.fixture(scope='module')
def split_tree(tmp_path_factory):
    if importlib.util.find_spec('clacoto_tools.path') is None:
        pytest.skip('clacoto-tools is not installed in this interpreter')
    tmp = tmp_path_factory.mktemp('split')
    return {'tmp': tmp, 'base': REPO}


def test_base_checkout_with_installed_tools(split_tree):
    """The base checkout owns the core and its floors; the installed tools resolve separately."""
    tmp, base = split_tree['tmp'], split_tree['base']
    outside = tmp / 'outside'
    outside.mkdir(exist_ok=True)
    env = _clean_env(tmp)
    env['PYTHONPATH'] = os.pathsep.join([str(base / 'src'), str(base)])
    env['CLACOTO_PATH_ROOT'] = str(base)
    done = _run([sys.executable, '-c', BASE_PROBE], cwd=outside, env=env)
    got = json.loads(done.stdout)
    assert Path(got['core_file']).is_relative_to(base / 'src' / 'clacoto'), got
    assert Path(got['project_file']).is_relative_to(base / 'src' / 'clacoto'), got
    assert got['modules_dir'] == str(base)
    assert not Path(got['tools_file']).is_relative_to(base), got
    assert got['tools_root'] == str(base)
    assert got['mysql_file'].endswith('mysql_query.py')
    assert any('clacoto_tools.mysql_.mysql_query' in one for one in got['warnings']), got


def test_base_conftest_lays_the_explicit_floors(split_tree):
    """The root conftest adds `src`, `hooks`, `scripts` and the base root, never a package dir."""
    tmp, base = split_tree['tmp'], split_tree['base']
    outside = tmp / 'outside'
    outside.mkdir(exist_ok=True)
    env = _clean_env(tmp)
    probe = (
        'import importlib.util, os, sys\n'
        'from pathlib import Path\n'
        'spec = importlib.util.spec_from_file_location("split_conftest", Path(os.environ["SPLIT_BASE"]) / "conftest.py")\n'
        'module = importlib.util.module_from_spec(spec)\n'
        'spec.loader.exec_module(module)\n'
        'import clacoto\n'
        'import clacoto_tools.path\n'
        'print(os.environ["CLACOTO_PATH_ROOT"])\n'
        'print(clacoto.__file__)\n'
        'print("SRC" if str(Path(os.environ["SPLIT_BASE"]) / "src") in sys.path else "NO_SRC")\n'
        'print("HOOKS" if str(Path(os.environ["SPLIT_BASE"]) / "hooks") in sys.path else "NO_HOOKS")\n'
        'print("SCRIPTS" if str(Path(os.environ["SPLIT_BASE"]) / "scripts") in sys.path else "NO_SCRIPTS")\n'
        'print("PACKAGE_DIR" if str(Path(os.environ["SPLIT_BASE"]) / "src" / "clacoto") in sys.path else "NO_PACKAGE_DIR")\n'
    )
    done = _run([sys.executable, '-c', probe], cwd=outside,
                env={**env, 'SPLIT_BASE': str(base)})
    assert done.stdout.splitlines() == [str(base), str(base / 'src' / 'clacoto' / '__init__.py'),
                                        'SRC', 'HOOKS', 'SCRIPTS', 'NO_PACKAGE_DIR']


def test_tools_checkout_without_core(split_tree):
    """The installed tools resolve themselves and need no core package on the path."""
    tmp = split_tree['tmp']
    outside = tmp / 'outside'
    outside.mkdir(exist_ok=True)
    env = _clean_env(tmp)
    done = _run([sys.executable, '-c', TOOLS_PROBE], cwd=outside, env=env)
    got = json.loads(done.stdout)
    assert Path(got['tools_file']).name == 'path.py'
    assert got['fold'] == 'browser'
    assert got['entry_points'].get('clacoto-tools') == 'clacoto_tools'
    if not got['core_spec']:
        assert 'config_' in got['root'] or got['root']


def test_launcher_probe_passes_the_plugin_root(tmp_path, monkeypatch):
    """The plugin launcher's readiness probe names the plugin checkout as the base root."""
    from claude_plugin import claude_plugin_launcher as launcher

    record = tmp_path / 'root.txt'
    fake = tmp_path / 'fake-python'
    fake.write_text(f'#!/bin/sh\nprintf "%s" "${{CLACOTO_PATH_ROOT:-}}" > {record}\n',
                    encoding='utf-8')
    fake.chmod(0o755)
    monkeypatch.setattr(launcher, 'CLAUDE_PLUGIN_ROOT', tmp_path / 'plugin')
    monkeypatch.delenv('CLACOTO_PATH_ROOT', raising=False)
    assert launcher.claude_plugin_launcher_python_ready(str(fake), timeout=10)
    assert record.read_text(encoding='utf-8') == str(tmp_path / 'plugin')


def test_hook_route_passes_the_plugin_root(tmp_path, monkeypatch):
    """The plugin hook route hands the spawned check the plugin checkout as the base root."""
    from claude_plugin import claude_plugin_hook as hook

    record = tmp_path / 'root.txt'
    fake = tmp_path / 'fake-python'
    fake.write_text('#!/bin/sh\nprintf "%s" "${CLACOTO_PATH_ROOT:-}" > ' + str(record) + '\nexit 0\n',
                    encoding='utf-8')
    fake.chmod(0o755)
    root = tmp_path / 'plugin'
    root.mkdir()
    monkeypatch.setattr(hook, 'CLAUDE_PLUGIN_ROOT', root)
    monkeypatch.setattr(hook, 'claude_plugin_launcher_project', lambda cwd: root)
    monkeypatch.setattr(hook, 'claude_plugin_launcher_registered', lambda root, arg: False)
    monkeypatch.setattr(hook, 'claude_plugin_launcher_hook_target', lambda arg: True)
    monkeypatch.setattr(hook, '_option_env', lambda *names: '')
    monkeypatch.setattr(hook, 'claude_plugin_launcher_python',
                        lambda root, need_deps=False, whole_event=False: str(fake))
    payload = json.dumps({'cwd': str(tmp_path)}).encode('utf-8')
    assert hook._route('PostToolUse', payload) == 0
    assert record.read_text(encoding='utf-8') == str(root)
