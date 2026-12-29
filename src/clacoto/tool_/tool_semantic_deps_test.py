"""`tool_semantic_deps` tests: state from the encoder's probes, the install steps, the command line.

Search: semantic install test, stubbed semantic install subprocess, semantic state missing libraries model, semantic install --apply test

No real download and no real model: the encoder probes and the `subprocess` calls are
stubbed, and `TOOL_SEMANTIC_OWN_PY` points into a tmp tree. Public tests stand above
the private helpers at the end.
"""
import subprocess
from types import SimpleNamespace

import clacoto.tool_.tool_semantic_deps as install


def test_state_ready_when_both_probes_answer(monkeypatch):
    """Libraries and model both present: `ready` is their conjunction, nothing else is probed."""
    _stub_encoder(monkeypatch, python='/usr/bin/python', snapshot='/snapshots/one')
    assert install.tool_semantic_deps_state() == {'libraries': True, 'model': True, 'ready': True}


def test_state_names_missing_parts(monkeypatch):
    """Each missing part is reported separately, and `ready` follows only when both are there."""
    _stub_encoder(monkeypatch, python=None, snapshot=None)
    assert install.tool_semantic_deps_state() == {'libraries': False, 'model': False, 'ready': False}
    _stub_encoder(monkeypatch, python='/usr/bin/python', snapshot=None)
    assert install.tool_semantic_deps_state() == {'libraries': True, 'model': False, 'ready': False}
    _stub_encoder(monkeypatch, python=None, snapshot='/snapshots/one')
    assert install.tool_semantic_deps_state() == {'libraries': False, 'model': True, 'ready': False}


def test_run_on_ready_machine_does_nothing(monkeypatch, tmp_path):
    """A ready machine: no steps, no subprocess calls at all."""
    _stub_encoder(monkeypatch, python='/usr/bin/python', snapshot='/snapshots/one')
    calls = _stub_subprocess(monkeypatch, [0])
    assert install.tool_semantic_deps_run() == []
    assert calls == []


def test_run_with_uv_creates_installs_and_downloads(monkeypatch, tmp_path):
    """Missing both, `uv` present: uv venv, uv pip install, the environment downloads — in that order."""
    own_py = tmp_path / 'venv' / 'bin' / 'python'
    _stub_encoder(monkeypatch, python=None, snapshot=None)
    monkeypatch.setattr(install, 'TOOL_SEMANTIC_OWN_PY', own_py)
    monkeypatch.setattr(install.shutil, 'which',
                        lambda name: f'/{name}' if name in ('uv', 'hf') else None)       # an `hf` is not used
    calls = _stub_subprocess(monkeypatch, [0, 0, 0])
    steps = install.tool_semantic_deps_run()
    assert [step['name'] for step in steps] == ['libraries: create environment', 'libraries', 'model']
    assert all(step['ok'] for step in steps)
    assert calls[0] == ['uv', 'venv', str(tmp_path / 'venv')]
    assert calls[1] == ['uv', 'pip', 'install', '--python', str(own_py),
                        'onnxruntime>=1.20', 'tokenizers', 'huggingface_hub']
    assert calls[2][0] == str(own_py) and 'snapshot_download' in calls[2][2]


def test_run_without_uv_uses_python_venv_pip_and_hub(monkeypatch, tmp_path):
    """No `uv`: `python -m venv`, the environment's own pip, and its `huggingface_hub`."""
    import sys

    own_py = tmp_path / 'venv' / 'bin' / 'python'
    _stub_encoder(monkeypatch, python=None, snapshot=None)
    monkeypatch.setattr(install, 'TOOL_SEMANTIC_OWN_PY', own_py)
    monkeypatch.setattr(install.shutil, 'which', lambda name: None)
    calls = _stub_subprocess(monkeypatch, [0, 0, 0])
    steps = install.tool_semantic_deps_run()
    assert [step['name'] for step in steps] == ['libraries: create environment', 'libraries', 'model']
    assert all(step['ok'] for step in steps)
    assert calls[0] == [sys.executable, '-m', 'venv', str(tmp_path / 'venv')]
    assert calls[1] == [str(own_py), '-m', 'pip', 'install', 'onnxruntime>=1.20', 'tokenizers', 'huggingface_hub']
    assert calls[2][0] == str(own_py) and 'snapshot_download' in calls[2][2]
    assert 'gpahal/bge-m3-onnx-int8' in calls[2][2]


def test_run_makes_the_environment_when_the_libraries_stand_where_nothing_can_download(monkeypatch, tmp_path):
    """The libraries of another interpreter are enough to search, not to download: the own environment is made too."""
    own_py = tmp_path / 'venv' / 'bin' / 'python'
    _stub_encoder(monkeypatch, python='/usr/bin/python', snapshot=None)
    monkeypatch.setattr(install, 'TOOL_SEMANTIC_OWN_PY', own_py)
    monkeypatch.setattr(install.shutil, 'which', lambda name: '/uv' if name == 'uv' else None)
    calls = _stub_subprocess(monkeypatch, [0, 0, 0])
    steps = install.tool_semantic_deps_run()
    assert [step['name'] for step in steps] == ['libraries: create environment', 'libraries', 'model']
    assert all(step['ok'] for step in steps)
    assert calls[-1][0] == str(own_py) and 'snapshot_download' in calls[-1][2]


def test_run_skips_venv_creation_when_the_interpreter_exists(monkeypatch, tmp_path):
    """The environment is already there but the libraries are not: install only, no second venv."""
    own_py = tmp_path / 'venv' / 'bin' / 'python'
    own_py.parent.mkdir(parents=True)
    own_py.write_text('', encoding='utf-8')
    _stub_encoder(monkeypatch, python=None, snapshot=None)
    monkeypatch.setattr(install, 'TOOL_SEMANTIC_OWN_PY', own_py)
    monkeypatch.setattr(install.shutil, 'which', lambda name: None)
    calls = _stub_subprocess(monkeypatch, [0, 0])
    steps = install.tool_semantic_deps_run()
    assert [step['name'] for step in steps] == ['libraries', 'model']
    assert calls[0] == [str(own_py), '-m', 'pip', 'install', 'onnxruntime>=1.20', 'tokenizers', 'huggingface_hub']


def test_run_stops_at_failed_step_with_its_last_error_line(monkeypatch, tmp_path):
    """A failure stops the rest: one step, its reason the last error line."""
    own_py = tmp_path / 'venv' / 'bin' / 'python'
    _stub_encoder(monkeypatch, python=None, snapshot=None)
    monkeypatch.setattr(install, 'TOOL_SEMANTIC_OWN_PY', own_py)
    monkeypatch.setattr(install.shutil, 'which', lambda name: '/uv' if name == 'uv' else None)
    calls = _stub_subprocess(monkeypatch, [1], stderr='first line\nlast error line\n')
    steps = install.tool_semantic_deps_run()
    assert steps == [{'name': 'libraries: create environment', 'ok': False, 'reason': 'last error line'}]
    assert len(calls) == 1


def test_run_libraries_only_when_the_model_is_present(monkeypatch, tmp_path):
    """The model is there: only the libraries are done, no download command runs."""
    own_py = tmp_path / 'venv' / 'bin' / 'python'
    _stub_encoder(monkeypatch, python=None, snapshot='/snapshots/one')
    monkeypatch.setattr(install, 'TOOL_SEMANTIC_OWN_PY', own_py)
    monkeypatch.setattr(install.shutil, 'which', lambda name: '/uv' if name == 'uv' else None)
    calls = _stub_subprocess(monkeypatch, [0, 0])
    steps = install.tool_semantic_deps_run()
    assert [step['name'] for step in steps] == ['libraries: create environment', 'libraries']
    assert all(step['ok'] for step in steps)
    assert len(calls) == 2


def test_run_model_only_when_the_libraries_are_present(monkeypatch, tmp_path):
    """The own environment can download already: only the model is fetched, the environment is untouched."""
    own_py = tmp_path / 'python'
    own_py.write_text('', encoding='utf-8')
    _stub_encoder(monkeypatch, python=str(own_py), snapshot=None)
    monkeypatch.setattr(install, 'TOOL_SEMANTIC_OWN_PY', own_py)
    calls = _stub_subprocess(monkeypatch, [0, 0])
    assert install.tool_semantic_deps_run() == [{'name': 'model', 'ok': True, 'reason': 'downloaded'}]
    assert calls[0] == [str(own_py), '-c', 'import huggingface_hub'] and 'snapshot_download' in calls[1][2]


def test_plan_names_only_the_missing_parts(monkeypatch):
    """The plan lists the missing parts with their sizes and the command; ready gives no plan."""
    assert install.tool_semantic_deps_plan({'libraries': True, 'model': True, 'ready': True}) == ''
    plan = install.tool_semantic_deps_plan({'libraries': False, 'model': True, 'ready': False})
    assert 'libraries (about 160 MB)' in plan and 'model (about 560 MB)' not in plan
    assert 'about 160 MB in total' in plan
    assert install.TOOL_SEMANTIC_DEPS_COMMAND in plan
    plan = install.tool_semantic_deps_plan({'libraries': False, 'model': False, 'ready': False})
    assert 'about 720 MB in total' in plan


def test_main_plain_prints_state_and_plan_and_downloads_nothing(monkeypatch, capsys):
    """Without `--apply`: state, sizes and the exact command, exit 1, the run never called."""
    monkeypatch.setattr(install, 'tool_semantic_deps_state',
                        lambda: {'libraries': False, 'model': False, 'ready': False})
    monkeypatch.setattr(install, 'tool_semantic_deps_run',
                        lambda: (_ for _ in ()).throw(AssertionError('plain command downloaded')))
    assert install._main([]) == 1
    out = capsys.readouterr().out
    assert 'libraries: missing' in out and 'model: missing' in out and 'ready: no' in out
    assert 'about 160 MB' in out and 'about 560 MB' in out and 'about 720 MB in total' in out
    assert 'cct tool_.tool_semantic_deps --apply' in out


def test_main_plain_ready_exits_zero(monkeypatch, capsys):
    """Ready: the state says so and the exit code is 0, with no plan."""
    monkeypatch.setattr(install, 'tool_semantic_deps_state',
                        lambda: {'libraries': True, 'model': True, 'ready': True})
    assert install._main([]) == 0
    out = capsys.readouterr().out
    assert 'libraries: ready' in out and 'model: ready' in out
    assert 'would download' not in out


def test_main_apply_runs_steps_and_reports_ready(monkeypatch, capsys):
    """With `--apply`: the steps print, then the re-checked state decides the exit code."""
    states = iter([{'libraries': True, 'model': True, 'ready': True}])
    monkeypatch.setattr(install, 'tool_semantic_deps_state', lambda: next(states))
    monkeypatch.setattr(install, 'tool_semantic_deps_run',
                        lambda: [{'name': 'libraries', 'ok': True, 'reason': 'installed'},
                                 {'name': 'model', 'ok': True, 'reason': 'downloaded'}])
    assert install._main(['--apply']) == 0
    out = capsys.readouterr().out
    assert '✅ libraries — installed' in out and '✅ model — downloaded' in out
    assert out.rstrip().endswith('ready')


def test_main_apply_failed_step_exits_one(monkeypatch, capsys):
    """A failed step: the reason prints and the exit code is 1."""
    monkeypatch.setattr(install, 'tool_semantic_deps_state',
                        lambda: {'libraries': False, 'model': False, 'ready': False})
    monkeypatch.setattr(install, 'tool_semantic_deps_run',
                        lambda: [{'name': 'libraries', 'ok': False, 'reason': 'no network'}])
    assert install._main(['--apply']) == 1
    out = capsys.readouterr().out
    assert '❌ libraries — no network' in out and 'not ready yet' in out


# --- private helpers ---

def _stub_encoder(monkeypatch, python, snapshot):
    """The encoder probes in the installer's eyes: a python path (or None) and a snapshot (or None)."""
    from pathlib import Path

    monkeypatch.setattr(install.encoder, 'tool_semantic_encoder_python', lambda: python)
    monkeypatch.setattr(install.encoder, 'tool_semantic_encoder_model_snapshot',
                        lambda: Path(snapshot) if snapshot else None)


def _stub_subprocess(monkeypatch, codes, stderr=''):
    """A `subprocess.run` that records its calls and answers with the given exit codes in order."""
    calls = []
    results = iter(codes)

    def fake_run(argv, **kwargs):
        calls.append(list(argv))
        return SimpleNamespace(returncode=next(results), stdout='', stderr=stderr)

    monkeypatch.setattr(install.subprocess, 'run', fake_run)
    return calls
