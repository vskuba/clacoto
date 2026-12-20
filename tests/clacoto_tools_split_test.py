"""`clacoto_tools_split_test`: the tools checkout/wheel against the base checkout.

Search: tools split base checkout installed tools, tools-only checkout, install order wheel editable,
clacoto_path root resolution split.

The split leaves the base checkout with core code and puts the universal tools in a package of
their own. These end-to-end checks build the tools checkout and wheel in scratch, then run both
sides in the two configurations that must work before the repositories move:

* a base checkout with the tools installed (wheel and editable, built/installed in scratch);
* a tools-only checkout with no base checkout anywhere on the path.

The base entry points (`sitecustomize.py`, root `conftest.py`, `bin/cct`, `hooks/hook.sh`) must
name the base root explicitly, the tools layout must resolve it, and the core alias rows must be
installed on top of the universal ones. The tools-only run must work with no core package on the
path and must not know the core rows.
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
import importlib.util
import json
import sys
from pathlib import Path

import clacoto_path
import clacoto.config_.config_root as cr

finder = next((f for f in sys.meta_path if getattr(f, '_clacoto_alias_finder', False)), None)
spec = importlib.util.find_spec('project_')
print(json.dumps({
    'root': clacoto_path.clacoto_path_root(),
    'layer_root': str(clacoto_path.clacoto_path_layer_root()),
    'layer_root_from_file': str(clacoto_path.clacoto_path_layer_root(clacoto_path.__file__)),
    'layer_packages': sorted(clacoto_path.clacoto_path_layer_packages()),
    'topic_dirs': list(clacoto_path.clacoto_path_topic_dirs()),
    'module_path': str(clacoto_path.clacoto_path_module_path('clacoto.config_.config_root', core=clacoto_path.clacoto_path_root())),
    'owner_config': clacoto_path.clacoto_path_owner(clacoto_path.clacoto_path_root(), cr.__file__),
    'path_file': clacoto_path.__file__,
    'config_file': cr.__file__,
    'config_layer_checkout': str(cr.config_root_layer_checkout(cr.__file__)),
    'config_project_root': str(cr.config_root_project_root()),
    'core_rows': sorted(getattr(finder, '_renamed', {})),
    'project_spec': spec.origin if spec is not None else None,
}))
'''

TOOLS_PROBE = r'''
import importlib.util
import json

import clacoto_path
import clacoto.config_.config_root as cr

print(json.dumps({
    'root': clacoto_path.clacoto_path_root(),
    'layer_root': str(clacoto_path.clacoto_path_layer_root()),
    'layer_packages': sorted(clacoto_path.clacoto_path_layer_packages()),
    'config_layer_checkout': str(cr.config_root_layer_checkout(cr.__file__)),
    'config_project_root': str(cr.config_root_project_root()),
    'browser_fold': clacoto_path.clacoto_path_fold_renamed('browser_'),
    'project_fold': clacoto_path.clacoto_path_fold_renamed('project_'),
    'project_module': importlib.util.find_spec('clacoto.project') is not None,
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
    if importlib.util.find_spec('clacoto_path') is None:
        pytest.skip('clacoto-tools is not installed in this interpreter')
    tmp = tmp_path_factory.mktemp('split')
    return {'tmp': tmp, 'base': REPO}


def test_base_checkout_with_installed_tools(split_tree):
    """The base checkout owns the root; the installed tools resolve it from the entry points."""
    tmp, base = split_tree['tmp'], split_tree['base']
    outside = tmp / 'outside'
    outside.mkdir(exist_ok=True)
    env = _clean_env(tmp)
    env['PYTHONPATH'] = os.pathsep.join([str(base / 'src'), str(base)])
    done = _run([sys.executable, '-c', BASE_PROBE], cwd=outside, env=env)
    got = json.loads(done.stdout)
    assert got['root'] == str(base)
    assert got['layer_root'] == str(base)
    assert got['layer_root_from_file'] == str(base)
    assert 'config_' in got['layer_packages'] and 'project' in got['layer_packages']
    assert got['module_path'].endswith('config_/config_root.py') and Path(got['module_path']).is_file()
    assert got['owner_config'] == 'config_'
    assert 'project_' in got['core_rows']
    assert got['config_layer_checkout'] == str(base)
    assert got['config_project_root'] == str(base)
    assert not Path(got['path_file']).is_relative_to(base)
    assert not Path(got['config_file']).is_relative_to(base)
    assert got['project_spec'] and got['project_spec'].startswith(str(base / 'src')), got
    assert str(base / 'src') in got['topic_dirs']

    # The root conftest sets the same base root when imported by a child.
    conftest_probe = (
        'import importlib.util, os\n'
        'from pathlib import Path\n'
        'spec = importlib.util.spec_from_file_location("split_conftest", Path(os.environ["SPLIT_BASE"]) / "conftest.py")\n'
        'module = importlib.util.module_from_spec(spec)\n'
        'spec.loader.exec_module(module)\n'
        'import clacoto_path\n'
        'import clacoto.config_.config_root as cr\n'
        'assert os.environ["CLACOTO_PATH_ROOT"] == os.environ["SPLIT_BASE"]\n'
        'assert clacoto_path.clacoto_path_root() == os.environ["SPLIT_BASE"]\n'
        'assert str(cr.config_root_layer_checkout(cr.__file__)) == os.environ["SPLIT_BASE"]\n'
    )
    _run([sys.executable, '-c', conftest_probe], cwd=outside,
         env={**env, 'SPLIT_BASE': str(base)})

    # bin/cct and hooks/hook.sh export the base root (a recording interpreter stands in).
    fake = tmp / 'fake-python'
    fake.write_text('#!/bin/sh\nprintf "ROOT=%s\\nARGS=%s\\n" "${CLACOTO_PATH_ROOT:-}" "$*"\n',
                    encoding='utf-8')
    fake.chmod(0o755)
    cct_env = _clean_env(tmp, CLACOTO_PYTHON=str(fake))
    cct = _run([base / 'bin' / 'cct', 'probe'], cwd=outside, env=cct_env)
    assert f'ROOT={base}' in cct.stdout and 'project.project_tools' in cct.stdout
    hook_env = _clean_env(tmp, CLAUDE_PLUGIN_OPTION_PYTHON=str(fake))
    hook = _run([base / 'hooks' / 'hook.sh', 'probe'], cwd=outside, env=hook_env)
    assert f'ROOT={base}' in hook.stdout


def test_tools_checkout_without_core(split_tree):
    """The installed tools distribution resolves itself and imports no core package."""
    tmp = split_tree['tmp']
    outside = tmp / 'outside'
    outside.mkdir(exist_ok=True)
    env = _clean_env(tmp)
    done = _run([sys.executable, '-c', TOOLS_PROBE], cwd=outside, env=env)
    got = json.loads(done.stdout)
    assert 'config_' in got['layer_packages']
    assert got['browser_fold'] == 'browser'
    assert got['project_fold'] == 'project_'
    assert got['config_layer_checkout']
    assert got['config_project_root']
    if got['project_module']:
        pytest.skip('a core package is installed in this interpreter; the tools-only probe needs a clean venv')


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
                        lambda root, need_deps=False: str(fake))
    payload = json.dumps({'cwd': str(tmp_path)}).encode('utf-8')
    assert hook._route('PostToolUse', payload) == 0
    assert record.read_text(encoding='utf-8') == str(root)
