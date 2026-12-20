"""Trainer base assembly tests — offline: `subprocess` is substituted, no farm, ssh or network.

The decisions are checked, not the fakes' calls: "the container is empty — the
tool sits ON THE HOST", the substitution of paths and the mirror into the
converter's text, the run order (upload the script → assemble → erase), the VAE
name markup in the converter's text, and that a farm failure is not swallowed.
"""
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

import clacoto_tools.comfyui_.trainer.comfyui_trainer_base as base_mod
from clacoto_tools.comfyui_.trainer.comfyui_trainer_base import (COMFYUI_TRAINER_BASE_REPO,
                                                   comfyui_trainer_base,
                                                   comfyui_trainer_wrap)

REPO = Path(__file__).resolve().parents[3]


# ————— the farm command wrapper —————

def test_wrap_puts_command_into_named_container():
    """The container is named — the command goes via `docker exec`, without `-i` on empty input."""
    assert comfyui_trainer_wrap('comfyui', 'nvidia-smi') == 'docker exec comfyui nvidia-smi'


def test_wrap_stdin_needs_the_interactive_flag():
    """The script is fed over stdin: without `-i` docker closes the input and `bash -s` is empty."""
    assert comfyui_trainer_wrap('comfyui', 'bash -s', stdin=True) == 'docker exec -i comfyui bash -s'


@pytest.mark.parametrize('container', ['', '   ', None])
def test_wrap_without_container_runs_command_on_host(container):
    """An empty container — the tool on the host: `docker` never enters the command at all.

    ⚠ The earlier variant gave `docker exec -i  bash -s`: docker complained about
    the empty argument, and it looked like "the farm is unavailable".
    """
    cmd = comfyui_trainer_wrap(container, 'bash -s', stdin=True)
    assert cmd == 'bash -s'
    assert 'docker' not in cmd


def test_script_carries_src_dst_and_mirror(monkeypatch):
    """The script flies to the farm without placeholders: the paths and the mirror are written into the text."""
    calls = _farm(monkeypatch)
    _base(repo='https://mirror.example/FLUX.1-dev-diffusers/resolve/main')
    script = calls[0]['input'].decode()
    assert "SRC = '/f/flux1-dev.safetensors'" in script
    assert "DST = Path('/f/flux1-diffusers')" in script
    assert "REPO = 'https://mirror.example/FLUX.1-dev-diffusers/resolve/main'" in script
    for stub in ('__SRC__', '__DST__', '__REPO__'):
        assert stub not in script, stub


def test_default_mirror_is_ungated_repo(monkeypatch):
    """Without an own `repo` — the default mirror: a gated repository gives 401 on the configs."""
    calls = _farm(monkeypatch)
    _base()
    assert f"REPO = '{COMFYUI_TRAINER_BASE_REPO}'" in calls[0]['input'].decode()
    assert COMFYUI_TRAINER_BASE_REPO.startswith('https://huggingface.co/')


def test_script_uploads_through_interactive_exec(monkeypatch):
    """The script upload — `bash -c \"cat > …\"` with `-i`: without the stdin flag the file would come out empty."""
    calls = _farm(monkeypatch)
    _base()
    assert calls[0]['cmd'] == ['ssh', 'user@farm',
                              'docker exec -i comfyui bash -c "cat > /tmp/comfyui_trainer_base.py"']


def test_ssh_address_is_split_into_flags(monkeypatch):
    """The address carries flags: `-i key -o …` go as separate arguments, not one piece."""
    calls = _farm(monkeypatch)
    _base(farm_ssh='-i /keys/farm -o StrictHostKeyChecking=no root@10.0.0.9')
    assert calls[0]['cmd'][:5] == ['ssh', '-i', '/keys/farm',
                                  '-o', 'StrictHostKeyChecking=no']
    assert calls[0]['cmd'][5] == 'root@10.0.0.9'


def test_converter_is_wiped_after_the_run(monkeypatch):
    """The farm is not a warehouse: after assembly the script is erased, and the caller gets back the base catalog."""
    calls = _farm(monkeypatch)
    assert _base() == '/f/flux1-diffusers'
    assert 'rm -f /tmp/comfyui_trainer_base.py' in calls[-1]['cmd'][-1]
    assert 'docker exec comfyui rm -f' in calls[-1]['cmd'][-1]
    assert 'aitk/bin/python /tmp/comfyui_trainer_base.py' in calls[1]['cmd'][-1]


def test_every_farm_run_is_checked(monkeypatch):
    """All runs with `check=True`: otherwise a failed conversion would silently return the base path."""
    calls = _farm(monkeypatch)
    _base()
    assert calls and all(c['check'] is True for c in calls)


def test_farm_failure_is_not_swallowed(monkeypatch):
    """SSH broke on a run — a `CalledProcessError` with the farm's word goes out."""
    _farm(monkeypatch, fails='aitk/bin/python')
    with pytest.raises(subprocess.CalledProcessError) as err:
        _base()
    assert err.value.returncode == 255


def test_host_mode_runs_converter_on_the_host(monkeypatch):
    """An empty container — the converter and the cleanup without docker, the same command as the upload."""
    calls = _farm(monkeypatch)
    _base(farm_container='')
    assert calls[0]['cmd'][-1] == 'bash -c "cat > /tmp/comfyui_trainer_base.py"'
    for c in calls[1:]:
        assert 'docker exec' not in c['cmd'][-1], c['cmd'][-1]


@pytest.fixture(scope='module')
def subs():
    return _converter_func('subs')


@pytest.mark.parametrize('comfy, diffusers', [
    ('encoder.down.2.block.0.conv1', 'encoder.down_blocks.2.resnets.0.conv1'),
    ('encoder.down.1.downsample.conv', 'encoder.down_blocks.1.downsamplers.0.conv'),
    ('decoder.up.2.block.1.nin_shortcut', 'decoder.up_blocks.1.resnets.1.conv_shortcut'),
    ('decoder.up.0.upsample.conv', 'decoder.up_blocks.3.upsamplers.0.conv'),
    ('decoder.mid.block_2.norm1', 'decoder.mid_block.resnets.1.norm1'),
    ('decoder.mid.attn_1.q', 'decoder.mid_block.attentions.0.to_q'),
    ('decoder.mid.attn_1.proj_out', 'decoder.mid_block.attentions.0.to_out.0'),
    ('decoder.norm_out.conv', 'decoder.conv_norm_out.conv'),
    ('quant_conv.weight', 'quant_conv.weight'),
])
def test_converter_maps_comfy_vae_names_to_diffusers(subs, comfy, diffusers):
    """The monolith's VAE names — into the diffusers layout: the `up` numbers expand, `block_2` → `resnets.1`.

    An error here silently maims the base: the weights land in the wrong layers, and the trainer gets "not covered N" or, worse, assembles and trains on garbage.
    """
    assert subs(comfy) == diffusers


# ————— CLI —————

def test_cli_help_names_farm_options():
    """Smoke: the `--help` CLI does not touch the farm and lists the mandatory farm parameters."""
    proc = subprocess.run([sys.executable, '-m', 'clacoto_tools.comfyui_.trainer.comfyui_trainer_base', '--help'],
                          cwd=REPO, env={'HOME': os.environ['HOME'], 'PYTHONPATH': str(REPO)}, capture_output=True,
                          text=True, timeout=30)
    assert proc.returncode == 0, proc.stderr
    assert '--farm-ssh' in proc.stdout and '--farm-container' in proc.stdout
    assert '--repo' in proc.stdout


# ————— the base folder assembly —————

def _farm(monkeypatch, *, stdout='done: /f/base', fails=None):
    """The `subprocess.run` substitute: commands go to a list, `fails` — a substring of the trap command.

    The trap throws `CalledProcessError`, like a real `check=True`: the farm's
    failure is visible by the fact, not by the fake having agreed to stay silent.
    """
    calls = []

    def fake(cmd, **kw):
        calls.append({'cmd': cmd, 'input': kw.get('input'), 'check': kw.get('check', False)})
        if fails and fails in ' '.join(cmd):
            raise subprocess.CalledProcessError(255, cmd, b'', b'Connection closed by remote host')
        return subprocess.CompletedProcess(cmd, 0, stdout=stdout, stderr='')

    monkeypatch.setattr(base_mod.subprocess, 'run', fake)
    return calls


def _base(**over):
    kw = dict(src='/f/flux1-dev.safetensors', dst='/f/flux1-diffusers',
              farm_ssh='user@farm', farm_container='comfyui')
    kw.update(over)
    return comfyui_trainer_base(**kw)


# ————— the name markup in the converter's text —————

def _converter_func(name: str):
    """A function from the converter's text, lifted without torch: `subs` depends only on `re`.

    The name markup is the converter's only decision checkable offline (the rest needs torch, diffusers and 17 GiB of weights), and it can be extracted without faking anything.
    """
    lines = base_mod.COMFYUI_TRAINER_BASE_SCRIPT.splitlines()
    start = next((i for i, line in enumerate(lines) if line.startswith(f'def {name}(')), None)
    if start is None:
        pytest.fail(f'the converter text has no function {name}: did the name markup move?')
    body = [lines[start]]
    for line in lines[start + 1:]:
        if line.strip() and not line.startswith((' ', '\t')):
            break
        body.append(line)
    ns: dict = {'re': re}
    exec('\n'.join(body), ns)
    return ns[name]
