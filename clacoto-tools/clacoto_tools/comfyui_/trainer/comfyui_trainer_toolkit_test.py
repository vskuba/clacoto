"""Trainer verdict tests — offline: `subprocess` is substituted, ssh and grep are not live.

The verdict is arithmetic of three farm numbers: encoders patch 2/2, unpatched
places 0, base symlinks 2/2. The check must name WHAT dropped off — otherwise
the night build silently yields a generic face. A separate test covers a bug:
the module calls `comfyui_trainer_wrap` without importing it.
"""
import os
import subprocess
import sys
from pathlib import Path

import pytest

import clacoto_tools.comfyui_.trainer.comfyui_trainer_toolkit as tkl
from clacoto_tools.comfyui_.trainer.comfyui_trainer_base import comfyui_trainer_wrap

REPO = Path(__file__).resolve().parents[3]
WHOLE = '2 0 2'


# ————— the verdict —————

def test_verdict_ok_when_everything_intact(monkeypatch):
    """Everything in place — the verdict is "intact" with no word about trouble: it decides whether to train."""
    verdict, _ = _check(monkeypatch, WHOLE)
    assert verdict == 'the trainer is intact: encoders patch 2/2, base symlinks 2/2'
    assert 'dropped off' not in verdict


def test_verdict_names_lost_encoder_patch_count(monkeypatch):
    """No patch (0/2) — the verdict has the number and the marker: without it the model builds from the default config."""
    verdict, _ = _check(monkeypatch, '0 0 2')
    assert verdict.startswith('dropped off: ')
    assert 'encoders patch' in verdict and '0/2' in verdict
    assert tkl.COMFYUI_TRAINER_TOOLKIT_PATCH_MARKER in verdict


def test_verdict_names_unpatched_sites(monkeypatch):
    """Unpatched places (3) — name the number: there from_pretrained runs without `config=`."""
    verdict, _ = _check(monkeypatch, '2 3 2')
    assert 'dropped off' in verdict and 'unpatched places' in verdict and ' 3 ' in verdict
    assert tkl.COMFYUI_TRAINER_TOOLKIT_UNPATCHED in verdict


def test_verdict_names_missing_base_symlinks(monkeypatch):
    """A base symlink is missing (1/2) — the loader demands it, and the verdict says so."""
    verdict, _ = _check(monkeypatch, '2 0 1')
    assert 'dropped off' in verdict and 'symlinks' in verdict and '1/2' in verdict


def test_verdict_lists_every_broken_part(monkeypatch):
    """Everything dropped at once — the verdict carries all three ailments, not the first: fixed in one visit."""
    verdict, _ = _check(monkeypatch, '1 1 0')
    assert verdict.startswith('dropped off: ')
    parts = verdict.removeprefix('dropped off: ').split('; ')
    assert len(parts) == 3
    assert [p for p in parts if 'patch' in p] and [p for p in parts if 'unpatched places' in p]
    assert [p for p in parts if 'symlinks' in p]


# ————— how the query is built —————

def test_probe_greps_toolkit_file_and_base_links(monkeypatch):
    """One ssh with greps over the trainer file and both base encoders; the `-i` flag for input."""
    _, calls = _check(monkeypatch)
    assert calls[0]['cmd'] == ['ssh', 'u@farm', 'docker exec -i comfyui bash -s']
    probe = calls[0]['input']
    assert probe.count('/opt/aitk/toolkit/stable_diffusion_model.py') == 2   # both greps
    assert 'for d in text_encoder text_encoder_2' in probe                    # both encoders
    assert '/opt/base/$d/model.safetensors' in probe
    assert tkl.COMFYUI_TRAINER_TOOLKIT_PATCH_MARKER in probe
    assert probe.count(tkl.COMFYUI_TRAINER_TOOLKIT_UNPATCHED) == 1


def test_probe_bounded_by_its_own_timeout(monkeypatch):
    """A hung ssh to a sleeping farm must not hold the caller until the kernel TCP timeout."""
    _, calls = _check(monkeypatch)
    assert calls[0]['timeout'] == tkl.COMFYUI_TRAINER_TOOLKIT_TIMEOUT == 120.0
    assert calls[0]['check'] is True


def test_probe_without_container_greps_on_the_host(monkeypatch):
    """Empty container — the greps on the host, without `docker exec` (else an empty argument and noise)."""
    _, calls = _check(monkeypatch, container='')
    assert calls[0]['cmd'] == ['ssh', 'u@farm', 'bash -s']


def test_farm_failure_is_not_swallowed(monkeypatch):
    """SSH broke — a `CalledProcessError` goes out, not an "intact" verdict on empty output."""
    with pytest.raises(subprocess.CalledProcessError):
        _check(monkeypatch, raises=subprocess.CalledProcessError(255, ['ssh']))


def test_cli_help_names_farm_options():
    """Smoke: the `--help` CLI does not touch the farm and lists the parameters."""
    proc = subprocess.run([sys.executable, '-m', 'clacoto_tools.comfyui_.trainer.comfyui_trainer_toolkit',
                           '--help'], cwd=REPO, env={'HOME': os.environ['HOME'], 'PYTHONPATH': str(REPO)},
                          capture_output=True, text=True, timeout=30)
    assert proc.returncode == 0, proc.stderr
    assert '--farm-ssh' in proc.stdout and '--farm-container' in proc.stdout
    assert '--toolkit' in proc.stdout and '--base' in proc.stdout


def test_check_runs_on_its_own_imports(monkeypatch):
    """The module must work on its own: the verdict is unreachable without substituting the name from outside."""
    _ssh(monkeypatch, WHOLE)
    assert tkl.comfyui_trainer_toolkit_check(toolkit='/opt/aitk', base='/opt/base',
                                             farm_ssh='u@farm',
                                             farm_container='comfyui') == 'the trainer is intact: encoders patch 2/2, base symlinks 2/2'


def _ssh(monkeypatch, out=WHOLE, raises=None):
    """The `subprocess.run` substitute: the greps answer goes out, the calls — as a list.

    `raises` throws on every run, like `check=True` on a broken ssh.
    """
    calls = []

    def fake(cmd, **kw):
        calls.append({'cmd': cmd, 'input': kw.get('input', ''), 'timeout': kw.get('timeout'),
                      'check': kw.get('check', False)})
        if raises:
            raise raises
        return subprocess.CompletedProcess(cmd, 0, stdout=out, stderr='')

    monkeypatch.setattr(tkl.subprocess, 'run', fake)
    return calls


def _check(monkeypatch, out=WHOLE, container='comfyui', raises=None):
    """The verdict with a substituted farm.

    The name `comfyui_trainer_wrap` is smeared into the module: the module does not import it itself, see `test_check_runs_on_its_own_imports`.
    """
    monkeypatch.setattr(tkl, 'comfyui_trainer_wrap', comfyui_trainer_wrap, raising=False)
    calls = _ssh(monkeypatch, out, raises=raises)
    return tkl.comfyui_trainer_toolkit_check(toolkit='/opt/aitk', base='/opt/base',
                                            farm_ssh='u@farm', farm_container=container), calls
