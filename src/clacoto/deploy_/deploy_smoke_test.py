"""Tests for `deploy_smoke`: the probe runner, the applies/skips detection, the CLI — and one real smoke.

The unit part feeds the probe runner fake commands (a success, a failure with stderr, a hang)
and checks the shapes; no layer call is involved. The pip-layout probes are tested against the
real `bin/cct`: the synthetic projects are built here, the dispatch is the live one. The
end-to-end part runs the whole smoke over the current checkout and expects zero `stop` findings
— the slow one (a dozen seconds), so it is named `e2e` and can be deselected with `-k "not e2e"`.
"""
import subprocess
import sys
import time

from pathlib import Path

from clacoto.deploy_.deploy_smoke import (DEPLOY_SMOKE_STOP, _deploy_smoke_probe_cct_pip_entry,
                                          _deploy_smoke_probe_cct_pip_nested, _deploy_smoke_verdict,
                                          deploy_smoke, deploy_smoke_applies,
                                          deploy_smoke_clean_env, deploy_smoke_probe, main)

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


def test_probe_timeout_is_a_result_not_a_hang(tmp_path):
    """A probe that overruns: `timed_out`, no exit code, and the run does not wait for the sleep."""
    started = time.monotonic()
    result = deploy_smoke_probe('fake_slow', [sys.executable, '-c', 'import time; time.sleep(30)'],
                                tmp_path, timeout=1)
    assert result['timed_out'] and result['rc'] is None
    assert time.monotonic() - started < 10


def test_clean_env_drops_the_callers_names_and_keeps_the_rest(monkeypatch):
    """The probe env: `PYTHONPATH` and `CLACOTO_*` gone, an explicit `PYTHONPATH` back, the rest kept."""
    monkeypatch.setenv('PYTHONPATH', '/somewhere')
    monkeypatch.setenv('CLACOTO_PLUGIN_PYTHON', '/venv')
    monkeypatch.setenv('HOME', '/home/x')
    env = deploy_smoke_clean_env({'PYTHONPATH': '/fresh'})
    assert env['PYTHONPATH'] == '/fresh' and 'CLACOTO_PLUGIN_PYTHON' not in env
    assert env['HOME'] == '/home/x'


def test_verdict_carries_the_command_and_the_stderr_tail():
    """The stop finding of a failed probe: the command quoted, the reason, the last stderr lines."""
    result = {'name': 'x', 'argv': ['bash', '/a b/cct', 'list'], 'rc': 1, 'timed_out': False,
              'out': '', 'err': 'line one\nline two\n'}
    found = _deploy_smoke_verdict(result, 'exited 1')
    assert found['level'] == DEPLOY_SMOKE_STOP and found['where'] == 'x'
    assert 'line two' in found['what'] and 'cct' in found['what']


def test_applies_only_to_the_layer_structure(tmp_path):
    """The structural signs: `src/clacoto/cct.py` and `hooks/claude_hook` — a plain dir is not the layer."""
    assert not deploy_smoke_applies(tmp_path)
    (tmp_path / 'src' / 'clacoto').mkdir(parents=True)
    (tmp_path / 'src' / 'clacoto' / 'cct.py').write_text('')
    assert not deploy_smoke_applies(tmp_path)                 # one sign is not enough
    (tmp_path / 'hooks' / 'claude_hook').mkdir(parents=True)
    assert deploy_smoke_applies(tmp_path)


def test_non_layer_repo_is_skipped_with_a_note(tmp_path):
    """A repo that is not the layer: one note, no probes, nothing held."""
    found = deploy_smoke(str(tmp_path))
    assert len(found) == 1 and found[0]['level'] == '' and 'skipped' in found[0]['what']


def test_cli_on_a_broken_layer_reports_and_exits_one(tmp_path, monkeypatch, capsys):
    """A layer-shaped dir without the entry points: the CLI prints the stops and exits 1."""
    (tmp_path / 'src' / 'clacoto').mkdir(parents=True)
    (tmp_path / 'src' / 'clacoto' / 'cct.py').write_text('')
    (tmp_path / 'hooks' / 'claude_hook').mkdir(parents=True)
    monkeypatch.setattr(sys, 'argv', ['deploy_smoke', str(tmp_path)])

    assert main() == 1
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


def test_probe_cct_pip_entry_is_green_on_the_live_entry_point(tmp_path):
    """The smoke probe itself, run against this checkout's `bin/cct`: no findings."""
    assert _deploy_smoke_probe_cct_pip_entry(REPO, tmp_path, 20) == []


def test_probe_cct_pip_nested_is_green_on_the_live_entry_point(tmp_path):
    """The nested probe itself, run against this checkout's `bin/cct`: no findings."""
    assert _deploy_smoke_probe_cct_pip_nested(REPO, tmp_path, 20) == []


def test_e2e_smoke_on_the_current_checkout():
    """The whole smoke over this checkout: zero `stop` findings. Slow-ish — `-k "not e2e"` deselects."""
    root = Path(__file__).resolve().parents[3]
    found = deploy_smoke(str(root))
    stops = [one for one in found if one['level'] == DEPLOY_SMOKE_STOP]
    assert not stops, '\n'.join(one['what'] for one in stops)


# ————— internals —————

def _bin_cct(args, cwd, home):
    """`bin/cct` of this checkout as an outside caller runs it: clean env, our interpreter pinned."""
    return subprocess.run(['bash', str(REPO / 'bin' / 'cct'), *args], cwd=str(cwd),
                          env={'HOME': str(home), 'PATH': '/usr/bin:/bin',
                               'CLACOTO_PYTHON': sys.executable},
                          capture_output=True, text=True, timeout=120)