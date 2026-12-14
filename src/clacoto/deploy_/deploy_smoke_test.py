"""Tests for `deploy_smoke`: the probe runner, the applies/skips detection, the CLI — and one real smoke.

The unit part feeds the probe runner fake commands (a success, a failure with stderr, a hang)
and checks the shapes; no layer call is involved. The end-to-end part runs the whole smoke over
the current checkout and expects zero `stop` findings — the slow one (a dozen seconds), so it is
named `e2e` and can be deselected with `-k "not e2e"`.
"""
import sys
import time

from pathlib import Path

from clacoto.deploy_.deploy_smoke import (DEPLOY_SMOKE_STOP, _deploy_smoke_verdict,
                                          deploy_smoke, deploy_smoke_applies,
                                          deploy_smoke_clean_env, deploy_smoke_probe, main)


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


def test_e2e_smoke_on_the_current_checkout():
    """The whole smoke over this checkout: zero `stop` findings. Slow-ish — `-k "not e2e"` deselects."""
    root = Path(__file__).resolve().parents[3]
    found = deploy_smoke(str(root))
    stops = [one for one in found if one['level'] == DEPLOY_SMOKE_STOP]
    assert not stops, '\n'.join(one['what'] for one in stops)