"""The fault matrix: every release step x every break, on a fake machine.

Each case first releases the old version, then bumps it and runs the new release
in a real child process with one fault injected at one step. After each case the
machine state (`_ship_machine_state`) must be wholly old or wholly new — never a
mix, except the named cases between the switch and the end, where `--resume`
must then reach wholly new or wholly old. A second plain run must succeed.
"""
import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path
import pytest
import clacoto.deploy_.deploy_ship as ds
from clacoto.deploy_.deploy_ship_test_helpers import *  # noqa: F401,F403

_STEPS = ('release_list', 'build', 'check', 'switch', 'restart', 'live_check', 'publish')
_KINDS = ('fail', 'timeout', 'kill_before', 'kill_middle', 'kill_after')

_DRIVER = r'''
import json, os, signal, sys, time, types
from pathlib import Path
root = Path(os.environ['SHIP_ROOT'])
for one in (root, root / 'src', root / 'scripts', root / 'hooks', root / 'clacoto-tools'):
    if str(one) not in sys.path:
        sys.path.insert(0, str(one))
import clacoto.deploy_.deploy_ship as ds
import clacoto.deploy_.deploy_ship_release as dl
import clacoto.pipeline_.pipeline_step_check as dcheck
import clacoto.pipeline_.pipeline_step_cleanup as dcleanup
import clacoto.pipeline_.pipeline_step_list as dlist
import clacoto.pipeline_.pipeline_step_publish as dpublish
import clacoto.pipeline_.pipeline_step_restart as drestart
import clacoto.pipeline_.pipeline_switch_time as switch_time
import clacoto.deploy_.deploy_service_apply as dapply
import clacoto.deploy_.deploy_service_live as dlive

STEP, KIND = os.environ.get('SHIP_STEP', ''), os.environ.get('SHIP_KIND', '')
GATE_DIR = Path(os.environ.get('SHIP_GATE_DIR') or '')
clock = {'now': 0.0}

def advance(seconds):
    clock['now'] += seconds

def fake_sleep(seconds):
    clock['now'] += seconds

switch_time.time = types.SimpleNamespace(monotonic=lambda: clock['now'], sleep=fake_sleep)

def gate(stage):
    if not GATE_DIR or not KIND.startswith('kill') or KIND.rsplit('_', 1)[-1] != stage:
        return
    (GATE_DIR / 'entered').write_text(stage, encoding='utf-8')
    deadline = time.monotonic() + 90
    while not (GATE_DIR / 'go').exists() and time.monotonic() < deadline:
        time.sleep(0.02)

def fake_build(data_dir, release, timeout=None):
    gate('before') if STEP == 'build' else None
    runtime = Path(data_dir) / 'venvs' / release['stamp'] / 'bin'
    if STEP == 'build' and KIND == 'kill_middle':
        runtime.mkdir(parents=True, exist_ok=True)
        (runtime / 'partial').write_text('half a build', encoding='utf-8')
        gate('middle')
    if STEP == 'build' and KIND == 'fail':
        return {'ok': False, 'error': 'matrix build fault'}
    if STEP == 'build' and KIND == 'timeout':
        advance(1801)
    runtime.mkdir(parents=True, exist_ok=True)
    for name in ('python', 'true'):
        script = runtime / name
        if not script.exists():
            if name == 'python':
                script.write_text(
                    f'#!{sys.executable}\nimport sys\n'
                    'if len(sys.argv) > 1 and sys.argv[1] == "-c":\n'
                    '    code = sys.argv[2]\n'
                    '    if "systemd_service_record_discover" in code:\n'
                    '        print(\'{"records": [], "errors": []}\')\n'
                    '    elif "checks_record_package_discover" in code:\n'   # the packages of this machine are not the fake's
                    '        print(\'{"checks": [], "data": [], "errors": []}\')\n'
                    '    else:\n'
                    '        sys.argv = ["-c"] + sys.argv[3:]\n'
                    '        exec(compile(code, "<ship>", "exec"), {"__name__": "__main__"})\n'
                    '        sys.exit(0)\n'
                    'print(\'{"records": [], "errors": []}\')\n', encoding='utf-8')
            else:
                script.write_text('#!/bin/sh\nexit 0\n', encoding='utf-8')
            script.chmod(0o755)
    if STEP == 'build':
        gate('after')
    return {'ok': True, 'stamp': release['stamp'], 'python': str(runtime / 'python')}

def fake_switch(data_dir, stamp):
    if STEP == 'switch' and KIND == 'kill_before':
        gate('before')
    if STEP == 'switch' and KIND == 'fail':
        return {'ok': False, 'error': 'matrix switch fault'}
    if STEP == 'switch' and KIND == 'timeout':
        advance(31)
    data = Path(data_dir)
    venvs = data / 'venvs'
    venvs.mkdir(parents=True, exist_ok=True)
    (venvs / str(stamp) / 'bin').mkdir(parents=True, exist_ok=True)
    previous = ''
    link = venvs / 'current'
    try:
        if link.is_symlink():
            previous = Path(os.readlink(link)).name
    except OSError:
        previous = ''
    temp = venvs / f'.current-{os.getpid()}'
    try:
        if temp.exists() or temp.is_symlink():
            temp.unlink()
        os.symlink(str(stamp), temp)
    except OSError:
        pass
    if STEP == 'switch' and KIND == 'kill_middle':
        gate('middle')
    try:
        os.replace(temp, link)
    except OSError:
        pass
    if STEP == 'switch':
        gate('after')
    return {'ok': True, 'previous': previous}

def fake_probe(python, timeout=None, isolated=False):
    if STEP == 'check':
        gate('before')
    if STEP == 'check' and KIND == 'fail':
        return {'ok': False, 'detail': 'matrix check fault'}
    if STEP == 'check' and KIND == 'timeout':
        advance(11)
    result = {'ok': True, 'detail': ''}
    if STEP == 'check':
        gate('middle')
    return result

dl.claude_plugin_venv_release_build = fake_build
dl.claude_plugin_venv_release_switch = fake_switch
dl.claude_plugin_venv_probe = fake_probe
dl.claude_plugin_venv_python_path = lambda data: Path(data) / 'venvs' / 'current' / 'bin' / 'python'
if STEP == 'release_list':
    real_ranges = dlist._ship_check_ranges
    def ranges(roots, merged):
        if KIND == 'kill_before':
            gate('before')
        if KIND == 'fail':
            return 'matrix release_list fault'
        result = real_ranges(roots, merged)
        if KIND in ('kill_middle', 'kill_after'):
            gate('after' if KIND == 'kill_after' else 'middle')
        return result
    dlist._ship_check_ranges = ranges

if STEP == 'check':
    real_check = dcheck._ship_check_step
    def check_step(*args, **kwargs):
        result = real_check(*args, **kwargs)
        if KIND == 'kill_after':
            gate('after')
        return result
    dcheck._ship_check_step = check_step

if STEP == 'restart':
    real_apply = dapply._ship_service_apply
    def apply(*args, **kwargs):
        if KIND == 'kill_before':
            gate('before')
        if KIND == 'fail':
            return [], 'matrix restart fault'
        if KIND == 'timeout':
            return [], 'matrix restart timed out after 30 s'
        result = real_apply(*args, **kwargs)
        if KIND == 'kill_middle':
            gate('middle')
        return result
    dapply._ship_service_apply = apply
    real_restart = drestart._ship_restart_step
    def restart_step(*args, **kwargs):
        result = real_restart(*args, **kwargs)
        if KIND == 'kill_after':
            gate('after')
        return result
    drestart._ship_restart_step = restart_step

if STEP == 'live_check':
    real_live = dlive._ship_service_live
    def live(*args, **kwargs):
        if KIND == 'kill_before':
            gate('before')
        if KIND == 'fail':
            return 'matrix live_check fault', []
        if KIND == 'timeout':
            return 'matrix live_check timed out after 30 s', []
        result = real_live(*args, **kwargs)
        if KIND == 'kill_middle':
            gate('middle')
        return result
    dlive._ship_service_live = live
    real_after = dcleanup._ship_after_switch
    def after_switch(*args, **kwargs):
        result = real_after(*args, **kwargs)
        if KIND == 'kill_after':
            gate('after')
        return result
    dcleanup._ship_after_switch = after_switch

if STEP == 'publish':
    real_run = dpublish.deploy_integrate_shared_run
    calls = {'seen': False}
    def run(argv, *args, **kwargs):
        if argv and argv[1:3] == ['plugin', 'update'] and KIND == 'kill_middle':
            gate('middle')
        if argv and argv[1:3] == ['plugin', 'update'] and KIND == 'timeout':
            return {'rc': None, 'out': f'timed out after {kwargs["timeout"]:g} s', 'timeout': True}
        if argv and argv[1:3] == ['plugin', 'update'] and KIND == 'fail':
            return {'rc': 3, 'out': 'matrix publish fault', 'timeout': False}
        return real_run(argv, *args, **kwargs)
    dpublish.deploy_integrate_shared_run = run
    real_publish = dpublish._ship_publish_step
    def publish_step(*args, **kwargs):
        if KIND == 'kill_before':
            gate('before')
        result = real_publish(*args, **kwargs)
        if KIND == 'kill_after':
            gate('after')
        return result
    dpublish._ship_publish_step = publish_step

res = ds.deploy_ship(os.environ['SHIP_REPO'], update=True,
                     worktree_root=os.environ['SHIP_WORKTREE_ROOT'],
                     claude_home=os.environ.get('SHIP_CLAUDE_HOME') or None,
                     data_dir=os.environ.get('SHIP_DATA_DIR') or '')
Path(os.environ['SHIP_RESULT']).write_text(json.dumps(res), encoding='utf-8')
'''


@pytest.mark.parametrize('step, kind', [
    (step, kind) for kind in _KINDS for step in _STEPS
    if (step, kind) != ('release_list', 'timeout')])     # the list is a file written at once: no limit
def test_fault_matrix(tmp_path, monkeypatch, step, kind):
    """One break at one step: the machine ends wholly old or wholly new, then a plain run wins."""
    repo, _remote = _make_repo(tmp_path, plugin=True)
    claude = tmp_path / 'claude'
    _registry(claude, 'demo@demo', '0' * 40, '0.9.0')
    _fake_bins(tmp_path, monkeypatch)
    monkeypatch.setenv('FAKE_TOOL_LOG', str(tmp_path / 'tool.log'))
    monkeypatch.setenv('FAKE_CLAUDE_REPO', str(repo))
    first = ds.deploy_ship(repo, update=True, worktree_root=tmp_path / 'base',
                           claude_home=claude)
    assert first['ok'], first['error']
    data = Path(first['data_dir'])
    old_stamp = first['release']['stamp']
    old_head = _git(repo, 'rev-parse', 'master')
    new_head = _bump(repo)
    new_stamp = None
    driver = tmp_path / 'driver.py'
    driver.write_text(_DRIVER, encoding='utf-8')
    gate_dir = tmp_path / 'gate'
    gate_dir.mkdir()
    result_path = tmp_path / 'result.json'
    env = {**os.environ, 'SHIP_ROOT': str(Path(__file__).resolve().parents[4]),
           'SHIP_REPO': str(repo), 'SHIP_WORKTREE_ROOT': str(tmp_path / 'base'),
           'SHIP_CLAUDE_HOME': str(claude), 'SHIP_DATA_DIR': str(data),
           'SHIP_STEP': step, 'SHIP_KIND': kind, 'SHIP_GATE_DIR': str(gate_dir),
           'SHIP_RESULT': str(result_path)}
    proc = subprocess.Popen([sys.executable, str(driver)], env=env,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    if kind.startswith('kill'):
        deadline = time.monotonic() + 90
        while not (gate_dir / 'entered').exists() and time.monotonic() < deadline:
            if proc.poll() is not None:      # it ended before the break: say why, do not wait
                break
            time.sleep(0.02)
        assert (gate_dir / 'entered').exists(), (step, kind, 'gate never entered',
                                                 _driver_error(result_path))
        proc.kill()
        out, err = proc.communicate()
        assert proc.returncode == -signal.SIGKILL, (step, kind, proc.returncode, out, err)
    else:
        out, err = proc.communicate(timeout=60)
        assert proc.returncode == 0, (step, kind, out, err)
        if kind == 'fail':                   # the break itself stopped it, not something earlier
            assert f'matrix {step} fault' in _driver_error(result_path), (step, kind)
    state = _ship_machine_state(data, claude)
    if state['current'].get('target') not in ('', old_stamp):
        new_stamp = state['current']['target']
    if new_stamp is None and (data / 'releases').is_dir():
        for path in sorted((data / 'releases').glob('*.json')):
            if path.stem != old_stamp:
                new_stamp = path.stem
    assert state['current']['target'] in (old_stamp, new_stamp), (step, kind, state)
    assert _plugin_commit(state) in (old_head, new_head), (step, kind, state)
    # Never a mix of the old order: the new copy on the old environment.
    assert not (state['current']['target'] == old_stamp and _plugin_commit(state) == new_head), (step, kind, state)
    # The new environment without a finished publish is the named intermediate case.
    if state['current']['target'] == new_stamp:
        assert state['releases'][new_stamp]['result'] in ('checked', 'failed', 'live'), (step, kind, state)
        if _plugin_commit(state) == old_head:
            assert step in ('switch', 'restart', 'live_check', 'publish') or kind.startswith('kill'), (step, kind, state)
    if state['current']['target'] == new_stamp and state['releases'][new_stamp]['result'] in ('checked', 'failed'):
        resumed = ds.deploy_ship(repo, update=True, resume=True,
                                 worktree_root=tmp_path / 'base', claude_home=claude)
        assert resumed['ok'], (step, kind, resumed['error'])
        state = _ship_machine_state(data, claude)
    assert state['current']['target'] in (old_stamp, new_stamp), (step, kind, state)
    assert (_plugin_commit(state) == new_head) == (state['current']['target'] == new_stamp), (step, kind, state)
    plain = ds.deploy_ship(repo, update=True, worktree_root=tmp_path / 'base',
                           claude_home=claude)
    assert plain['ok'], (step, kind, plain['error'])
    state = _ship_machine_state(data, claude)
    assert state['current']['target'] == new_stamp, (step, kind, state)
    assert _plugin_commit(state) == new_head, (step, kind, state)
    assert state['releases'][new_stamp]['result'] == 'live', (step, kind, state)


def _driver_error(result_path):
    """What the broken release answered; empty when it never came to an answer."""
    if not result_path.is_file():
        return ''
    return json.dumps(json.loads(result_path.read_text(encoding='utf-8')))


def _bump(repo, new_version='0.2.0'):
    """A second version as a release wants it: the same number everywhere, committed and pushed."""
    _bump_core_version(repo, new=new_version)
    _git(repo, 'add', '-A')
    _git(repo, 'commit', '-qm', 'second version')
    _git(repo, 'push', '-q', 'origin', 'master')
    return _git(repo, 'rev-parse', 'master')


def _plugin_commit(state, key='demo@demo'):
    entries = state['plugins'].get(key) or []
    return entries[0].get('commit') if entries else ''
