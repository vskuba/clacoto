"""Tests for `deploy_smoke`: the probe runner, the applies/skips detection, the CLI — and one real smoke.

The unit part feeds the probe runner fake commands (a success, a failure with stderr, a hang)
and checks the shapes; no layer call is involved. The `bin/cct` probes are tested against the
live entry point: the synthetic projects and the synthetic layer are built here, the dispatch is
the real one. The end-to-end part runs the whole smoke over the current checkout and expects zero
`stop` findings. The five tests that pay for a real entry point carry the `e2e` marker: land's
runs deselect them (the budget plan adds `-m "not e2e"` — see `tests_budget`), and land's own
`smoke` step runs the same probes; every other full run keeps them. Check the e2e smoke itself
serially (no `-n`): the budget is generous for a loaded machine, but parallel xdist workers are
exactly the load that made the live entry points miss their old timeout.
"""
import json
import os
import shutil
import subprocess
import sys

from pathlib import Path

import pytest

import clacoto.deploy_.deploy_smoke as smoke_module
from clacoto.deploy_.deploy_smoke import (DEPLOY_SMOKE_PROBE_TIMEOUT, DEPLOY_SMOKE_STOP,
                                          _deploy_smoke_probe_cct_no_project,
                                          _deploy_smoke_probe_cct_pip_entry,
                                          _deploy_smoke_probe_cct_pip_nested,
                                          _deploy_smoke_probe_cct_status, _deploy_smoke_verdict,
                                          deploy_smoke, deploy_smoke_applies,
                                          deploy_smoke_env_clean, deploy_smoke_probe, _main)

REPO = Path(__file__).resolve().parents[3]     # the checkout: bin/cct lives here


def test_probe_success_is_clean(tmp_path):
    """A probe that passes: exit 0, the stdout captured, stderr empty."""
    result = deploy_smoke_probe('fake_ok', [sys.executable, '-c', 'print("ok")'], tmp_path)
    assert result['rc'] == 0 and not result['timed_out']
    assert result['out'].strip() == 'ok' and result['err'] == ''


def test_probe_failure_captures_code_and_stderr(tmp_path):
    """A probe that fails: the exit code and the last stderr lines survive for the finding."""
    result = deploy_smoke_probe('fake_fail', [sys.executable, '-c',
                                              'import sys; sys.stderr.write("boom line\\n"); sys.exit(3)'],
                                tmp_path)
    assert result['rc'] == 3 and not result['timed_out']
    assert 'boom line' in result['err']


def test_probe_timeout_is_a_result_not_a_hang(tmp_path, monkeypatch):
    """A probe timeout is a result: the limit reaches subprocess.run and TimeoutExpired becomes it."""
    calls = []

    def fake_run(argv, **kwargs):
        calls.append((argv, kwargs))
        raise subprocess.TimeoutExpired(argv, kwargs['timeout'])

    monkeypatch.setattr(smoke_module.subprocess, 'run', fake_run)
    result = deploy_smoke_probe('fake_slow', ['fake-slow'], tmp_path, timeout=7)
    assert result['timed_out'] and result['rc'] is None
    assert result['err'] == 'timed out after 7 s'
    assert len(calls) == 1 and calls[0][0] == ['fake-slow']
    assert calls[0][1]['timeout'] == 7


def test_clean_env_drops_the_callers_names_and_keeps_the_rest(monkeypatch):
    """The probe env: `PYTHONPATH` and `CLACOTO_*` gone, an explicit `PYTHONPATH` back, the rest kept."""
    monkeypatch.setenv('PYTHONPATH', '/somewhere')
    monkeypatch.setenv('CLACOTO_PLUGIN_PYTHON', '/venv')
    monkeypatch.setenv('HOME', '/home/x')
    env = deploy_smoke_env_clean({'PYTHONPATH': '/fresh'})
    assert env['PYTHONPATH'] == '/fresh' and 'CLACOTO_PLUGIN_PYTHON' not in env
    assert env['HOME'] == '/home/x'


def test_clean_env_drops_the_pytest_marker_and_keeps_the_model_guard(monkeypatch):
    """A probe is an outside caller, not a pytest process: the catalog cache works under its
    temp home; the test model guard still reaches the child so no real encoder is spawned."""
    from clacoto_tools.tests_.tests_model_guard import CLACOTO_TESTS_NO_REAL_MODEL_ENV
    monkeypatch.setenv('PYTEST_CURRENT_TEST', 'deploy_smoke_test.py::test_x (call)')
    monkeypatch.setenv(CLACOTO_TESTS_NO_REAL_MODEL_ENV, '1')
    env = deploy_smoke_env_clean({'PYTHONPATH': '/fresh'})
    assert 'PYTEST_CURRENT_TEST' not in env
    assert env[CLACOTO_TESTS_NO_REAL_MODEL_ENV] == '1'


def test_clean_env_sets_the_model_guard_for_an_outside_smoke(monkeypatch):
    """A caller with no guard — an outside smoke, not a suite — still gets one:
    every probe carries `CLACOTO_TESTS_NO_REAL_MODEL=1`, so the shared encoder
    is never spawned from a smoke folder that will be deleted."""
    from clacoto_tools.tests_.tests_model_guard import CLACOTO_TESTS_NO_REAL_MODEL_ENV
    monkeypatch.delenv(CLACOTO_TESTS_NO_REAL_MODEL_ENV, raising=False)
    env = deploy_smoke_env_clean({'PYTHONPATH': '/fresh'})
    assert env[CLACOTO_TESTS_NO_REAL_MODEL_ENV] == '1'
    assert deploy_smoke_env_clean({CLACOTO_TESTS_NO_REAL_MODEL_ENV: ''})[CLACOTO_TESTS_NO_REAL_MODEL_ENV] == '1'


def test_smoke_run_leaves_no_child_process(tmp_path, monkeypatch):
    """A smoke run leaves no detached child behind: the probe script spawns one
    only when the model guard is off, so a caller without a guard still leaves
    the tree as it found it (the guard is set by `deploy_smoke_env_clean`)."""
    import clacoto.deploy_.deploy_smoke as ds
    from clacoto_tools.tests_.tests_model_guard import CLACOTO_TESTS_NO_REAL_MODEL_ENV
    monkeypatch.delenv(CLACOTO_TESTS_NO_REAL_MODEL_ENV, raising=False)
    pidfile = tmp_path / 'child.pid'

    def probe(base, tmp, timeout):
        script = tmp / 'spawn_if_unguarded.py'
        script.write_text(
            'import subprocess, sys\n'
            'from pathlib import Path\n'
            'from clacoto_tools.tests_.tests_model_guard import clacoto_model_guard_active\n'
            'if not clacoto_model_guard_active():\n'
            "    child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(30)'],\n"
            '                             start_new_session=True)\n'
            '    Path(sys.argv[1]).write_text(str(child.pid))\n', encoding='utf-8')
        env = deploy_smoke_env_clean(
            {'PYTHONPATH': f'{REPO}/src:{REPO}:{REPO}/clacoto-tools'})
        deploy_smoke_probe('fake_child', [sys.executable, str(script), str(pidfile)],
                           tmp, env=env, timeout=timeout)
        return []

    monkeypatch.setattr(ds, '_DEPLOY_SMOKE_PROBES', (probe,))
    monkeypatch.setattr(ds, '_deploy_smoke_is_layer', lambda base: True)
    monkeypatch.setattr(ds, 'deploy_smoke_applies', lambda base: True)
    try:
        assert deploy_smoke(str(tmp_path)) == []
        assert not pidfile.exists(), 'the smoke left a detached child process behind'
    finally:
        if pidfile.exists():                       # an old guard would leave one: reap it
            try:
                os.kill(int(pidfile.read_text()), 15)
            except (OSError, ValueError):
                pass


def test_clean_env_marks_probe_and_drops_every_session_name(monkeypatch, tmp_path):
    """The probe env sets `CLACOTO_USAGE_PROBE=1` and drops every session-id name the reader uses, so a
    child under it reads no session and is a probe — the smoke searches are not attributed to the human."""
    from clacoto.tool_.tool_usage import TOOL_USAGE_PROBE_ENV, TOOL_USAGE_SESSION_ENV
    for name in TOOL_USAGE_SESSION_ENV:
        monkeypatch.setenv(name, 'the-human-session')

    env = deploy_smoke_env_clean({'PYTHONPATH': str(REPO / 'src')})

    assert env[TOOL_USAGE_PROBE_ENV] == '1'
    for name in TOOL_USAGE_SESSION_ENV:
        assert name not in env
    # the probe mark survives an `extra` that sets unrelated names
    assert deploy_smoke_env_clean({'PYTHONPATH': '/fresh'})[TOOL_USAGE_PROBE_ENV] == '1'

    # a child under this env: the session reader sees nothing, the probe mark is on
    code = ('from clacoto.tool_.tool_usage import tool_usage_session_id, tool_usage_is_probe; '
            'print(repr(tool_usage_session_id()), tool_usage_is_probe())')
    done = subprocess.run([sys.executable, '-c', code], cwd=str(tmp_path), env=env,
                          capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stderr
    assert done.stdout.strip() == "'' True"


def test_the_smoke_probes_run_under_the_suite_home():
    """The probe env keeps the caller's `HOME` — under the suite the caller is the isolation
    plugin's temporary home, so a probe's `~/.cache` writes land there, not in the real `~`."""
    env = deploy_smoke_env_clean({'PYTHONPATH': str(REPO / 'src')})
    assert env['HOME'] == os.environ['HOME']
    assert Path(env['HOME']).name.startswith('clacoto-home')   # the plugin's per-test home


def test_verdict_carries_the_command_and_the_stderr_tail():
    """The stop finding of a failed probe: the command quoted, the reason, the last stderr lines."""
    result = {'name': 'x', 'argv': ['bash', '/a b/cct', 'list'], 'rc': 1, 'timed_out': False,
              'out': '', 'err': 'line one\nline two\n'}
    found = _deploy_smoke_verdict(result, 'exited 1')
    assert found['level'] == DEPLOY_SMOKE_STOP and found['where'] == 'x'
    assert 'line two' in found['what'] and 'cct' in found['what']


def test_applies_only_to_the_layer_structure(tmp_path):
    """The structural signs: `src/clacoto/cct.py` and `src/clacoto/hook_/claude_hook` — a plain dir is not the layer."""
    assert not deploy_smoke_applies(tmp_path)
    (tmp_path / 'src' / 'clacoto').mkdir(parents=True)
    (tmp_path / 'src' / 'clacoto' / 'cct.py').write_text('')
    assert not deploy_smoke_applies(tmp_path)                 # one sign is not enough
    (tmp_path / 'src' / 'clacoto' / 'hook_' / 'claude_hook').mkdir(parents=True)
    assert deploy_smoke_applies(tmp_path)


def test_non_layer_repo_is_skipped_with_a_note(tmp_path):
    """A repo that is not the layer: one note, no probes, nothing held."""
    found = deploy_smoke(str(tmp_path))
    assert len(found) == 1 and found[0]['level'] == '' and 'skipped' in found[0]['what']


def test_applies_to_a_plugin_repo(tmp_path):
    """A repo with `.claude-plugin/plugin.json`: the smoke applies there too, no layer signs needed."""
    assert not deploy_smoke_applies(tmp_path)
    (tmp_path / '.claude-plugin').mkdir(parents=True)
    (tmp_path / '.claude-plugin' / 'plugin.json').write_text('{"name": "demo"}', encoding='utf-8')
    assert deploy_smoke_applies(tmp_path)


def test_plugin_repo_runs_the_installed_copy_probe(tmp_path, monkeypatch):
    """A plugin repo runs `plugin_installed` only: the Claude home decides, findings carry the smoke name."""
    (tmp_path / '.claude-plugin').mkdir(parents=True)
    (tmp_path / '.claude-plugin' / 'plugin.json').write_text('{"name": "demo"}', encoding='utf-8')
    home = tmp_path / 'home'
    (home / 'plugins').mkdir(parents=True)
    (home / 'plugins' / 'installed_plugins.json').write_text(
        '{"version": 2, "plugins": {"demo@demo": [{"installPath": "%s"}]}}' % tmp_path, encoding='utf-8')
    monkeypatch.setenv('CLAUDE_CONFIG_DIR', str(home))

    found = deploy_smoke(str(tmp_path))
    assert found and all(one['check'] == 'smoke' for one in found)
    assert any('no git HEAD' in one['what'] for one in found)   # tmp_path is not a git repo


def test_cli_on_a_broken_layer_reports_and_exits_one(tmp_path, monkeypatch, capsys):
    """A layer-shaped dir without the entry points: the CLI prints the stops and exits 1."""
    (tmp_path / 'src' / 'clacoto').mkdir(parents=True)
    (tmp_path / 'src' / 'clacoto' / 'cct.py').write_text('')
    (tmp_path / 'src' / 'clacoto' / 'hook_' / 'claude_hook').mkdir(parents=True)
    monkeypatch.setattr(sys, 'argv', ['deploy_smoke', str(tmp_path)])

    assert _main() == 1
    out = capsys.readouterr().out
    assert 'Deploy is held' in out and 'smoke' in out


def test_pip_project_entry_is_execed_with_the_args_through(tmp_path):
    """A pip project (`.clacoto/`, no `core`): `bin/cct` execs its `.venv/bin/cct`, cwd and args as they are."""
    root = tmp_path / 'proj'
    (root / '.clacoto' / 'tools').mkdir(parents=True)
    entry = root / '.venv' / 'bin' / 'cct'
    entry.parent.mkdir(parents=True)
    entry.write_text('#!/bin/sh\necho PIP_STUB "$PWD" "$@"\n', encoding='utf-8')
    entry.chmod(0o755)

    done = _bin_cct(['find', 'hello world'], root, tmp_path / 'home')
    assert done.returncode == 0, done.stderr
    assert 'PIP_STUB' in done.stdout and 'find hello world' in done.stdout
    assert str(root) in done.stdout                       # the cwd is passed through, unchanged


def test_pip_project_under_a_submodule_checkout_does_not_climb(tmp_path):
    """The walk stops at the nearest `.clacoto/`: a pip worktree under a submodule checkout stays inside."""
    outer = tmp_path / 'main'
    (outer / '.clacoto').mkdir(parents=True)
    (outer / '.clacoto' / 'core').symlink_to(REPO, target_is_directory=True)
    inner = outer / '.claude' / 'worktrees' / 'one'
    (inner / '.clacoto' / 'tools').mkdir(parents=True)
    (inner / 'src').mkdir()
    entry = inner / '.venv' / 'bin' / 'cct'
    entry.parent.mkdir(parents=True)
    entry.write_text('#!/bin/sh\necho PIP_STUB\n', encoding='utf-8')
    entry.chmod(0o755)

    done = _bin_cct(['list'], inner / 'src', tmp_path / 'home')   # from a subdir of the worktree
    assert done.returncode == 0, done.stderr
    assert 'PIP_STUB' in done.stdout        # the outer submodule project's dispatcher never answered


def test_pip_project_without_console_script_falls_back_with_a_hint(tmp_path):
    """Pip layout without `.venv/bin/cct`: the plugin's layer runs against the root, stderr says how to install."""
    root = tmp_path / 'proj'
    (root / '.clacoto' / 'tools').mkdir(parents=True)
    (root / 'requirements-clacoto.txt').write_text('clacoto\n', encoding='utf-8')

    done = _bin_cct(['list'], root, tmp_path / 'home')
    assert done.returncode == 0, done.stderr
    assert 'has no .venv/bin/cct' in done.stderr
    assert f'{root}/.venv/bin/pip install -r requirements-clacoto.txt' in done.stderr


def test_pip_console_script_pointing_back_at_the_entry_is_skipped(tmp_path):
    """Recursion guard: a `.venv/bin/cct` that resolves to this very script is not execed — fallback instead."""
    root = tmp_path / 'proj'
    (root / '.clacoto' / 'tools').mkdir(parents=True)
    entry = root / '.venv' / 'bin' / 'cct'
    entry.parent.mkdir(parents=True)
    entry.symlink_to(REPO / 'bin' / 'cct')

    done = _bin_cct(['list'], root, tmp_path / 'home')
    assert done.returncode == 0, done.stderr
    assert 'has no .venv/bin/cct' in done.stderr          # the generic hint, no install line


def test_layer_console_script_answers_outside_a_project(tmp_path):
    """No project around and the layer installed next to the entry: `bin/cct` execs its own `.venv/bin/cct`."""
    layer = tmp_path / 'layer'
    (layer / 'bin').mkdir(parents=True)
    shutil.copy(REPO / 'bin' / 'cct', layer / 'bin' / 'cct')
    entry = layer / '.venv' / 'bin' / 'cct'
    entry.parent.mkdir(parents=True)
    entry.write_text('#!/bin/sh\necho LAYER_VENV "$PWD" "$@"\n', encoding='utf-8')
    entry.chmod(0o755)
    (tmp_path / 'nowhere').mkdir()

    done = _cct(layer / 'bin' / 'cct', ['find', 'hello'], tmp_path / 'nowhere', tmp_path / 'home',
                python=None)
    assert done.returncode == 0, done.stderr
    assert done.stdout.split() == ['LAYER_VENV', str(tmp_path / 'nowhere'), 'find', 'hello']


def test_layer_console_script_answers_through_the_machine_link(tmp_path):
    """The same call as a person types it — `~/.local/bin/cct`, a symlink, and a cwd with no project: the answer is a result."""
    link = tmp_path / 'home' / '.local' / 'bin' / 'cct'
    link.parent.mkdir(parents=True)
    link.symlink_to(REPO / 'bin' / 'cct')
    (tmp_path / 'nowhere').mkdir()

    done = _cct(link, ['find', 'query a database'], tmp_path / 'nowhere', tmp_path / 'home')
    assert done.returncode == 0, done.stderr
    assert done.stdout.strip() and 'No module named' not in done.stderr


def test_entry_without_project_and_without_layer_hints_and_exits_two(tmp_path):
    """No project, no installed console script, no layer beside the entry: one install hint, exit 2 — never the system python."""
    bare = tmp_path / 'bare'
    (bare / 'bin').mkdir(parents=True)
    shutil.copy(REPO / 'bin' / 'cct', bare / 'bin' / 'cct')
    (tmp_path / 'nowhere').mkdir()

    done = _cct(bare / 'bin' / 'cct', ['find', 'hello'], tmp_path / 'nowhere', tmp_path / 'home',
                python=None)
    assert done.returncode == 2
    assert 'python3 -m venv .venv && .venv/bin/pip install -e .' in done.stderr
    assert 'No module named' not in done.stderr


@pytest.mark.e2e
def test_probe_cct_pip_entry_is_green_on_the_live_entry_point(tmp_path):
    """The smoke probe itself, run against this checkout's `bin/cct`: no findings."""
    assert _deploy_smoke_probe_cct_pip_entry(REPO, tmp_path, DEPLOY_SMOKE_PROBE_TIMEOUT) == []


@pytest.mark.e2e
def test_probe_cct_pip_nested_is_green_on_the_live_entry_point(tmp_path):
    """The nested probe itself, run against this checkout's `bin/cct`: no findings."""
    assert _deploy_smoke_probe_cct_pip_nested(REPO, tmp_path, DEPLOY_SMOKE_PROBE_TIMEOUT) == []


@pytest.mark.e2e
def test_probe_cct_no_project_is_green_on_the_live_entry_point(tmp_path):
    """The no-project probe itself: straight from the checkout and through a link — no findings."""
    assert _deploy_smoke_probe_cct_no_project(REPO, tmp_path, DEPLOY_SMOKE_PROBE_TIMEOUT) == []


@pytest.mark.e2e
def test_probe_cct_status_is_green_on_the_live_entry_point(tmp_path):
    """The status probe itself, run against this checkout's `bin/cct`: no findings."""
    assert _deploy_smoke_probe_cct_status(REPO, tmp_path, DEPLOY_SMOKE_PROBE_TIMEOUT) == []


@pytest.mark.e2e
def test_e2e_smoke_on_the_current_checkout():
    """The whole smoke over this checkout: zero `stop` findings. Slow — the `e2e` marker keeps
    it out of land's runs, where the `smoke` step itself covers the same contract."""
    root = Path(__file__).resolve().parents[3]
    found = deploy_smoke(str(root))
    stops = [one for one in found if one['level'] == DEPLOY_SMOKE_STOP]
    assert not stops, '\n'.join(one['what'] for one in stops)


def test_pip_fallback_prefers_the_matching_data_venv_and_probes_it(tmp_path):
    """A pip project without `.venv`: the layer-matched plugin data venv that imports the tools wins.

    The neighbour sorting earlier lacks clacoto_tools and is rejected by the probe; the canonical
    `<name>-<name>` data directory is the one selected for the layer's dispatcher.
    """
    home = tmp_path / 'home'
    layer = _fake_layer(tmp_path, 'demo-plugin')
    data = home / '.claude' / 'plugins' / 'data'
    _fake_python(data / 'demo-plugin-aaa' / 'venv' / 'bin' / 'python', 'NEIGHBOUR', probe_ok=False)
    _fake_python(data / 'demo-plugin-demo-plugin' / 'venv' / 'bin' / 'python', 'OURS')

    done = _cct(layer / 'bin' / 'cct', ['find', 'hello'], _pip_project(tmp_path), home, python=None)

    assert done.returncode == 0, done.stderr
    assert done.stdout.startswith('OURS ')
    assert 'NEIGHBOUR' not in done.stdout
    assert 'has no .venv/bin/cct' in done.stderr


def test_pip_fallback_rejects_a_data_venv_without_tools_for_the_layer_venv(tmp_path):
    """A data venv without clacoto_tools is skipped: the layer checkout's own `.venv` answers."""
    home = tmp_path / 'home'
    layer = _fake_layer(tmp_path, 'demo-plugin')
    data = home / '.claude' / 'plugins' / 'data'
    _fake_python(data / 'demo-plugin-demo-plugin' / 'venv' / 'bin' / 'python', 'BAD', probe_ok=False)
    _fake_python(layer / '.venv' / 'bin' / 'python', 'LAYER')

    done = _cct(layer / 'bin' / 'cct', ['find', 'hello'], _pip_project(tmp_path), home, python=None)

    assert done.returncode == 0, done.stderr
    assert done.stdout.startswith('LAYER ')
    assert 'BAD' not in done.stdout


def test_pip_fallback_matches_the_layer_marketplace_data_venv(tmp_path):
    """A cached plugin layer selects its own `<name>-<marketplace>` data venv, not a sorting neighbour."""
    home = tmp_path / 'home'
    layer = home / '.claude' / 'plugins' / 'cache' / 'acme' / 'demo-plugin' / '1.0.0'
    (layer / 'bin').mkdir(parents=True)
    shutil.copy(REPO / 'bin' / 'cct', layer / 'bin' / 'cct')
    (layer / '.claude-plugin').mkdir()
    (layer / '.claude-plugin' / 'plugin.json').write_text(
        json.dumps({'name': 'demo-plugin', 'version': '1.0.0'}), encoding='utf-8')
    data = home / '.claude' / 'plugins' / 'data'
    _fake_python(data / 'demo-plugin-aaa' / 'venv' / 'bin' / 'python', 'NEIGHBOUR', probe_ok=False)
    _fake_python(data / 'demo-plugin-acme' / 'venv' / 'bin' / 'python', 'MATCHED')

    done = _cct(layer / 'bin' / 'cct', ['list'], _pip_project(tmp_path), home, python=None)

    assert done.returncode == 0, done.stderr
    assert done.stdout.startswith('MATCHED ')
    assert 'NEIGHBOUR' not in done.stdout


def test_pip_fallback_without_a_capable_interpreter_exits_two_with_one_hint(tmp_path):
    """No candidate imports clacoto_tools: exit 2, one install line on stderr, never a traceback."""
    home = tmp_path / 'home'
    layer = _fake_layer(tmp_path, 'demo-plugin')
    data = home / '.claude' / 'plugins' / 'data'
    _fake_python(data / 'demo-plugin-demo-plugin' / 'venv' / 'bin' / 'python', 'BAD', probe_ok=False)
    project = _pip_project(tmp_path)
    (project / 'requirements-clacoto.txt').write_text('clacoto\n', encoding='utf-8')

    done = _cct(layer / 'bin' / 'cct', ['find', 'hello'], project, home, python=None)

    assert done.returncode == 2, done.stderr
    lines = [line for line in done.stderr.splitlines() if line.strip()]
    assert len(lines) == 1, done.stderr
    assert 'install' in lines[0].lower()
    assert 'Traceback (most recent call last)' not in done.stderr
    assert 'No module named' not in done.stderr


def test_stale_plugin_cache_entry_hands_over_to_the_enabled_install(tmp_path):
    """A stale cache bin on PATH follows installed_plugins.json to the enabled layer's entry."""
    home = tmp_path / 'home'
    old = home / '.claude' / 'plugins' / 'cache' / 'clacoto' / 'clacoto' / '0.1.120'
    new = home / '.claude' / 'plugins' / 'cache' / 'clacoto' / 'clacoto' / '0.1.125'
    (old / 'bin').mkdir(parents=True)
    shutil.copy(REPO / 'bin' / 'cct', old / 'bin' / 'cct')
    (old / '.claude-plugin').mkdir()
    (old / '.claude-plugin' / 'plugin.json').write_text(
        json.dumps({'name': 'clacoto', 'version': '0.1.120'}), encoding='utf-8')
    (new / 'bin').mkdir(parents=True)
    entry = new / 'bin' / 'cct'
    entry.write_text('#!/bin/sh\necho NEW_LAYER "$@"\n', encoding='utf-8')
    entry.chmod(0o755)
    registry = home / '.claude' / 'plugins' / 'installed_plugins.json'
    registry.write_text(json.dumps({'version': 2, 'plugins': {
        'clacoto@clacoto': [{'installPath': str(new), 'version': '0.1.125'}]}}), encoding='utf-8')

    done = _cct(old / 'bin' / 'cct', ['find', 'hello'], _pip_project(tmp_path), home, python=None)

    assert done.returncode == 0, done.stderr
    assert done.stdout.split() == ['NEW_LAYER', 'find', 'hello']


def test_configured_env_python_without_tools_is_skipped_in_a_pip_project(tmp_path):
    """The userConfig python that cannot import the tools is skipped, with one note, in a pip project."""
    home = tmp_path / 'home'
    layer = _fake_layer(tmp_path, 'demo-plugin')
    data = home / '.claude' / 'plugins' / 'data'
    good = _fake_python(data / 'demo-plugin-demo-plugin' / 'venv' / 'bin' / 'python', 'DATA')
    bad = _fake_python(tmp_path / 'bad-env-python', 'ENV', probe_ok=False)

    done = _cct(layer / 'bin' / 'cct', ['find', 'hello'], _pip_project(tmp_path), home,
                python=None, env={'CLAUDE_PLUGIN_OPTION_PYTHON': bad})

    assert done.returncode == 0, done.stderr
    assert done.stdout.startswith('DATA ')
    assert done.stderr.count('the configured python') == 1, done.stderr
    assert str(bad) in done.stderr and str(good) in done.stderr
    assert "clear the plugin's `python` option" in done.stderr


def test_configured_env_python_without_tools_is_skipped_in_a_submodule_project(tmp_path):
    """The same probe in case 2a: the bad env answer falls to the project layer's own .venv."""
    home = tmp_path / 'home'
    layer = _fake_layer(tmp_path, 'demo-plugin')
    project = tmp_path / 'project'
    (project / '.clacoto' / 'tools').mkdir(parents=True)
    (project / '.clacoto' / 'core').symlink_to(layer, target_is_directory=True)
    good = _fake_python(layer / '.venv' / 'bin' / 'python', 'LAYER')
    bad = _fake_python(tmp_path / 'bad-env-python', 'ENV', probe_ok=False)

    done = _cct(layer / 'bin' / 'cct', ['find', 'hello'], project, home,
                python=None, env={'CLAUDE_PLUGIN_OPTION_PYTHON': bad})

    assert done.returncode == 0, done.stderr
    assert done.stdout.startswith('LAYER ')
    assert done.stderr.count('the configured python') == 1, done.stderr
    assert str(bad) in done.stderr and str(good) in done.stderr
    assert 'No module named' not in done.stderr


def test_configured_env_python_without_tools_uses_checkout_venv_in_case_three(tmp_path):
    """No project: a bad env answer falls to the checkout's .venv python in place, with no console script."""
    home = tmp_path / 'home'
    layer = _fake_layer(tmp_path, 'demo-plugin')
    good = _fake_python(layer / '.venv' / 'bin' / 'python', 'CHECKOUT')
    (tmp_path / 'nowhere').mkdir()
    bad = _fake_python(tmp_path / 'bad-env-python', 'ENV', probe_ok=False)

    assert not (layer / '.venv' / 'bin' / 'cct').exists()
    done = _cct(layer / 'bin' / 'cct', ['find', 'hello'], tmp_path / 'nowhere', home,
                python=None, env={'CLAUDE_PLUGIN_OPTION_PYTHON': bad})

    assert done.returncode == 0, done.stderr
    assert done.stdout.startswith('CHECKOUT ')
    assert done.stderr.count('the configured python') == 1, done.stderr
    assert str(bad) in done.stderr and str(good) in done.stderr
    assert 'No module named' not in done.stderr


def test_configured_env_python_without_tools_and_no_candidate_exits_two_with_one_line(tmp_path):
    """No interpreter passes anywhere: exit 2 with one install line and no configured-python note."""
    home = tmp_path / 'home'
    layer = _fake_layer(tmp_path, 'demo-plugin')
    (tmp_path / 'nowhere').mkdir()
    bad = _fake_python(tmp_path / 'bad-env-python', 'ENV', probe_ok=False)

    done = _cct(layer / 'bin' / 'cct', ['find', 'hello'], tmp_path / 'nowhere', home,
                python=None, env={'CLAUDE_PLUGIN_OPTION_PYTHON': bad})

    assert done.returncode == 2, done.stderr
    lines = [line for line in done.stderr.splitlines() if line.strip()]
    assert len(lines) == 1, done.stderr
    assert 'install' in lines[0].lower()
    assert 'the configured python' not in done.stderr
    assert 'Traceback (most recent call last)' not in done.stderr
    assert 'No module named' not in done.stderr


# ————— internals —————

def _pip_project(tmp_path):
    """A pip project root: `.clacoto/tools` and no `.venv` console script."""
    root = tmp_path / 'project'
    (root / '.clacoto' / 'tools').mkdir(parents=True)
    return root


def _fake_layer(tmp_path, name):
    """A fake plugin/layer checkout carrying this entry and a manifest named `name`."""
    root = tmp_path / 'layer'
    (root / 'bin').mkdir(parents=True)
    shutil.copy(REPO / 'bin' / 'cct', root / 'bin' / 'cct')
    (root / 'src' / 'clacoto').mkdir(parents=True)
    (root / '.claude-plugin').mkdir()
    (root / '.claude-plugin' / 'plugin.json').write_text(
        json.dumps({'name': name, 'version': '0.0.0'}), encoding='utf-8')
    return root


def _fake_python(path, marker, probe_ok=True):
    """An executable fake `python`: silent on probe `-c`, prints `marker` on the dispatch run."""
    path.parent.mkdir(parents=True, exist_ok=True)
    probe = 'exit 0' if probe_ok else 'exit 1'
    path.write_text(
        '#!/bin/sh\n'
        'if [ "$1" = "-c" ]; then ' + probe + '; fi\n'
        f'echo "{marker} $*"\n',
        encoding='utf-8')
    path.chmod(0o755)
    return path


def _bin_cct(args, cwd, home):
    """`bin/cct` of this checkout as an outside caller runs it: clean env, our interpreter pinned."""
    return _cct(REPO / 'bin' / 'cct', args, cwd, home)


def _cct(entry, args, cwd, home, python=sys.executable, env=None):
    """Any entry point, run the way the machine runs it: an empty environment, an interpreter by hand.

    `python=None` pins nothing — that is how a person on a bare machine calls `cct`, and the only
    way to see which interpreter the entry chose. Extra `env` entries model inherited configuration.
    """
    child = {'HOME': str(home), 'PATH': '/usr/bin:/bin'}
    if python:
        child['CLACOTO_PYTHON'] = str(python)
    if env:
        child.update({str(key): str(value) for key, value in env.items()})
    return subprocess.run(['bash', str(entry), *args], cwd=str(cwd), env=child,
                          capture_output=True, text=True, timeout=120)