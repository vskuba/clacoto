"""Lora training driver tests — offline: `subprocess` and `_sh` are substituted, no farm and no GPU.

The driver's decisions are checked, not the fakes' calls: the ai-toolkit config
from parameters, the refusal on free memory, "do not start a second one",
recovery after a broken start, the tqdm progress parse, the trainer dying before
the weights and the lora pull (an empty file is not a lora, the farm untouched).
The clocks are substituted: no 20–30 s pauses in the test.
"""
import os
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

import clacoto_tools.comfyui_.trainer.comfyui_trainer_lora as lora_mod
from clacoto_tools.comfyui_.trainer.comfyui_trainer_lora import (COMFYUI_TRAINER_MEM_MARGIN,
                                                   comfyui_trainer_lora,
                                                   comfyui_trainer_lora_alive,
                                                   comfyui_trainer_lora_progress)

REPO = Path(__file__).resolve().parents[3]
OUT_DIR = '/opt/ComfyUI/output/train'
TOOLKIT = '/opt/ComfyUI/tools/ai-toolkit'
WEIGHTS = f'{OUT_DIR}/nova/nova-000001.safetensors'
_CLOCKS = []


@pytest.fixture(autouse=True)
def stopped_clock(monkeypatch):
    """Clocks substituted for ALL tests of the file: no run sleeps 20–30 s for real."""
    clock = _Clock()
    _CLOCKS.clear()
    _CLOCKS.append(clock)
    monkeypatch.setattr(lora_mod, 'time', clock)


# ————— progress parse —————

def test_progress_reads_steps_and_seconds_from_tqdm_line():
    """`1212/1500 [3:03:00<38:10, …]` — step 1212 of 1500, 10980 s passed, 2290 s left."""
    got = comfyui_trainer_lora_progress(
        '1212/1500 [3:03:00<38:10,  7.95s/it, lora:0.05, loss:0.01]')
    assert got == {'step': 1212, 'total': 1500, 'passed': 3 * 3600 + 3 * 60, 'left': 2290}


def test_progress_plain_seconds_are_counted_as_seconds():
    """Colon-separated minutes are minutes: `left` from `1:30` equals 90 s."""
    got = comfyui_trainer_lora_progress('5/1500 [0:00:05<1:30,  1.20s/it, loss:0.02]')
    assert got['passed'] == 5 and got['left'] == 90


def test_progress_unknown_left_is_none_not_zero():
    """tqdm without an ETA (`?`) — None: a zero would look like "ending now"."""
    got = comfyui_trainer_lora_progress('5/1500 [0:00:05<?, ?it/s, loss:0.02]')
    assert got['step'] == 5 and got['total'] == 1500 and got['left'] is None


@pytest.mark.parametrize('text', ['', None, 'loading checkpoint', 'step 12 of 1500',
                                 '12/1500 3:03:00<38:10'])
def test_progress_without_tqdm_line_is_none(text):
    """No progress line (empty log, garbage, another format) — None, not a half-dict."""
    assert comfyui_trainer_lora_progress(text) is None


# ————— is the trainer alive —————

def test_alive_yes_when_process_listed(monkeypatch):
    farm = _farm(monkeypatch, {'pgrep': 'alive'})
    assert comfyui_trainer_lora_alive('nova', 'u@farm', 'comfyui') is True
    # the pattern with `[r]` — so pgrep does not find its own command line
    assert "[r]un.py config/nova.yaml" in farm[0]


def test_alive_no_when_process_absent(monkeypatch):
    _farm(monkeypatch, {'pgrep': 'dead'})
    assert comfyui_trainer_lora_alive('nova', 'u@farm', '') is False


def test_alive_retries_dropped_ssh_instead_of_saying_no(monkeypatch):
    """An ssh failure is a retry, not "no": otherwise the caller would have `rm -rf`'d a live training."""
    clock = _clock()
    _farm(monkeypatch, {'pgrep': [_drop(), _drop(), 'alive']})
    assert comfyui_trainer_lora_alive('nova', 'u@farm', 'comfyui', tries=5) is True
    assert clock.slept == [30.0, 30.0]        # the pause between attempts, without live 30 s


def test_alive_gives_up_with_last_error_not_false(monkeypatch):
    """All attempts broke — the exception goes out: "I do not know" is decided by the caller, not False."""
    _clock()
    _farm(monkeypatch, {'pgrep': [_drop(), _drop(), _drop()]})
    with pytest.raises(subprocess.CalledProcessError):
        comfyui_trainer_lora_alive('nova', 'u@farm', '', tries=3)


# ————— the run: config, memory, start, polling, pulling —————

def test_lora_refuses_empty_buckets(monkeypatch, tmp_path):
    """Empty buckets — a `ValueError` before any trip to the farm: nothing to train on."""
    farm, spawns = _farm(monkeypatch, {}), _spawns(monkeypatch, b'')
    with pytest.raises(ValueError, match='buckets is empty'):
        _lora(tmp_path, farm, spawns=spawns, buckets=[])
    assert farm == [] and spawns['cmds'] == []


def test_config_carries_the_call_parameters(monkeypatch, tmp_path):
    """The ai-toolkit yaml assembled from arguments: net, steps, lr, seed, buckets as integers."""
    out = _out(tmp_path)
    spawns = _spawns(monkeypatch, b'lf' * 8)
    farm = _farm(monkeypatch, _ok_answers())
    got = _lora(tmp_path, farm, spawns=spawns, out_dir=out, rank=32, alpha=8, lr=3e-4,
                steps=4000, seed=13, buckets=('512', '768'))
    [proc] = yaml.safe_load(spawns['yml'])['config']['process']
    assert yaml.safe_load(spawns['yml'])['job'] == 'extension'
    assert proc['type'] == 'sd_trainer' and proc['training_folder'] == OUT_DIR
    assert proc['network'] == {'type': 'lora', 'linear': 32, 'linear_alpha': 8}
    assert proc['train']['steps'] == 4000 and proc['train']['lr'] == 3e-4
    assert proc['train']['seed'] == 13 and proc['save']['save_every'] == 4000
    assert proc['datasets'][0]['resolution'] == [512, 768]
    assert all(isinstance(b, int) for b in proc['datasets'][0]['resolution'])
    assert got == f'{out}/nova.safetensors'


def test_config_keeps_encoders_frozen_and_latents_cached(monkeypatch, tmp_path):
    """The encoders do not train, latents cache to disk, the base is flux with explicit paths."""
    spawns = _spawns(monkeypatch, b'lf' * 8)
    farm = _farm(monkeypatch, _ok_answers())
    _lora(tmp_path, farm, spawns=spawns, base='/f/flux1-diffusers', vae='/f/ae.safetensors',
          quantize=False)
    [proc] = yaml.safe_load(spawns['yml'])['config']['process']
    assert proc['train']['train_text_encoder'] is False
    assert proc['datasets'][0]['cache_latents_to_disk'] is True
    assert proc['model'] == {'name_or_path': '/f/flux1-diffusers', 'is_flux': True,
                             'quantize': False, 'vae_path': '/f/ae.safetensors'}


def test_config_uploaded_by_name_under_toolkit(monkeypatch, tmp_path):
    """The config goes to `{toolkit}/config/{name}.yaml`; the farm address split by flags."""
    spawns = _spawns(monkeypatch, b'lf' * 8)
    farm = _farm(monkeypatch, _ok_answers())
    _lora(tmp_path, farm, spawns=spawns, farm_ssh='-i /keys/farm root@10.0.0.9',
          toolkit='/opt/aitk')
    assert spawns['args'][0] == ['ssh', '-i', '/keys/farm', 'root@10.0.0.9',
                                 'docker exec -i comfyui bash -c '
                                 '"cat > /opt/aitk/config/nova.yaml"']


def test_lora_refuses_when_farm_memory_short(monkeypatch, tmp_path):
    """Free memory below the margin — refusal before start: GB10 unified memory, OOM for the whole farm."""
    spawns = _spawns(monkeypatch, b'')
    farm = _farm(monkeypatch, {'MemAvailable': _gib(COMFYUI_TRAINER_MEM_MARGIN - 2)})
    with pytest.raises(RuntimeError, match='not sending'):
        _lora(tmp_path, farm, spawns=spawns)
    # the config did get sent (the order is that), the farm was asked exactly once and the run was not sent
    assert len(farm) == 1 and 'MemAvailable' in farm[0]
    assert len(spawns['cmds']) == 1 and 'cat > ' in spawns['cmds'][0]


def test_lora_does_not_start_second_trainer(monkeypatch, tmp_path):
    """A live trainer — we do not raise a second one (two copies of ~35 GiB will flatten the farm)."""
    farm = _farm(monkeypatch, _ok_answers(alive='alive'))
    _lora(tmp_path, farm, spawns=_spawns(monkeypatch, b'lf' * 8))
    assert not any('setsid' in c for c in farm)


def test_lora_recovers_when_launch_dropped_but_trainer_alive(monkeypatch, tmp_path):
    """An ssh break at start is not a failure yet: the trainer may have come up, and polling continues."""
    clock = _clock()
    answers = _ok_answers(alive=['dead', 'alive'])   # alive by the check after the break
    answers['setsid'] = subprocess.CalledProcessError(255, ['ssh'])
    farm = _farm(monkeypatch, answers)
    got = _lora(tmp_path, farm, spawns=_spawns(monkeypatch, b'lf' * 8))
    assert clock.slept[0] == 20 and got.endswith('nova.safetensors')


def test_lora_reports_steps_to_callback_and_survives_it(monkeypatch, tmp_path):
    """`on_step` goes every poll round; a falling indicator must not drop the training."""
    _clock()
    answers = _ok_answers(poll=['alive\n1212/1500 [3:03:00<38:10,  7.95s/it, loss:0.01]',
                               f'alive\n{WEIGHTS}'])
    farm = _farm(monkeypatch, answers)
    seen = []

    def on_step(step):
        seen.append(step)
        raise RuntimeError('the indicator fell')

    got = _lora(tmp_path, farm, spawns=_spawns(monkeypatch, b'lf' * 8), on_step=on_step)
    assert seen == [{'step': 1212, 'total': 1500, 'passed': 10980, 'left': 2290}]
    assert got.endswith('nova.safetensors')


def test_lora_fails_with_log_when_trainer_died(monkeypatch, tmp_path):
    """The trainer died before the weights — RuntimeError with the log's words, the run folder untouched."""
    _clock()
    answers = _ok_answers(poll='dead')
    answers['tail'] = 'CUDA out of memory. Tried to allocate 20.00 GiB'
    farm = _farm(monkeypatch, answers)
    with pytest.raises(RuntimeError, match='out of memory'):
        _lora(tmp_path, farm, spawns=_spawns(monkeypatch, b''))
    assert not any('rm -rf' in c for c in farm)


def test_lora_gives_up_while_trainer_alive_at_deadline(monkeypatch, tmp_path):
    """The trainer is alive but no weights by the deadline — a `TimeoutError`, not endless polling."""
    _clock()
    farm = _farm(monkeypatch, _ok_answers(poll='alive'))
    with pytest.raises(TimeoutError, match='did not reach the weights'):
        _lora(tmp_path, farm, spawns=_spawns(monkeypatch, b''), timeout=45)
    assert "[r]un.py config/nova.yaml" in farm[-1]   # the poll asks about liveness too


def test_lora_takes_the_newest_weights_of_the_folder(monkeypatch, tmp_path):
    """Two sets in the run folder — the last one is taken: the previous is a step-save."""
    _clock()
    older, newer = (f'{OUT_DIR}/nova/nova-000001.safetensors',
                    f'{OUT_DIR}/nova/nova-000002.safetensors')
    farm = _farm(monkeypatch, _ok_answers(poll=f'alive\n{older}\n{newer}'))
    spawns = _spawns(monkeypatch, b'lf' * 8)
    assert _lora(tmp_path, farm, spawns=spawns).endswith('nova.safetensors')
    assert [c for c in spawns['cmds'] if ' cat ' in c] == [
        f'ssh u@farm docker exec comfyui cat {newer}']


def test_lora_poll_survives_dropped_ssh_mid_training(monkeypatch, tmp_path):
    """An ssh failure on a poll round — the round is skipped, a live training is not declared a failure."""
    _clock()
    answers = _ok_answers()
    answers['ls '] = [_drop(), f'alive\n{WEIGHTS}']
    farm = _farm(monkeypatch, answers)
    got = _lora(tmp_path, farm, spawns=_spawns(monkeypatch, b'lf' * 8))
    assert got.endswith('nova.safetensors')


# ————— pulling the lora —————

def test_pull_takes_weights_and_clears_the_farm_folder(monkeypatch, tmp_path):
    """A non-empty pull — the file in the project under the persona's name, the run folder erased on the farm."""
    farm = _farm(monkeypatch, {'rm -rf': ''})
    spawns = _spawns(monkeypatch, b'safetensors-bytes')
    out = _out(tmp_path)
    got = lora_mod._pull('u@farm', 'comfyui', WEIGHTS, out, 'nova')
    assert got == f'{out}/nova.safetensors'
    assert Path(got).stat().st_size == len(b'safetensors-bytes')
    assert farm[-1] == f'rm -rf {OUT_DIR}/nova'
    # the lora goes through stdout, stderr — to a file: otherwise `cat` silently finds no weights
    assert 'cat ' in spawns['cmds'][0] and 'docker exec comfyui cat ' in spawns['cmds'][0]


def test_pull_keeps_weights_on_farm_when_file_came_empty(monkeypatch, tmp_path):
    """An empty pull — a failure AND no cleanup: the farm stays the only place the weights are."""
    farm = _farm(monkeypatch, {'rm -rf': ''})
    _spawns(monkeypatch, b'')
    out = _out(tmp_path)
    with pytest.raises(RuntimeError, match='came off empty'):
        lora_mod._pull('u@farm', '', WEIGHTS, out, 'nova')
    assert not any('rm -rf' in c for c in farm)
    assert Path(out, 'nova.safetensors').stat().st_size == 0


def test_cli_help_names_farm_options():
    """Smoke: the `--help` CLI does not touch the farm and lists the run parameters."""
    proc = subprocess.run([sys.executable, '-m', 'clacoto_tools.comfyui_.trainer.comfyui_trainer_lora', '--help'],
                          cwd=REPO, env={'HOME': os.environ['HOME'], 'PYTHONPATH': str(REPO)}, capture_output=True,
                          text=True, timeout=60)
    assert proc.returncode == 0, proc.stderr
    assert '--farm-ssh' in proc.stdout and '--dataset' in proc.stdout and '--buckets' in proc.stdout


def _clock():
    """The current test's clocks (`stopped_clock` installs them)."""
    return _CLOCKS[0]


# ————— fakes —————

class _Clock:
    """The substituted `time`: `sleep` moves the clock without sleeping; `monotonic` is that same clock.

    The counter in `monotonic` is a guard: a poll round without a pause freezes the clock and spins forever, and the test must fail, not hang.
    """

    LIMIT = 10_000

    def __init__(self, start=1000.0):
        self.now = start
        self.slept = []
        self.ticks = 0

    def sleep(self, seconds):
        self.slept.append(seconds)
        self.now += seconds

    def monotonic(self):
        self.ticks += 1
        if self.ticks > self.LIMIT:
            raise RuntimeError('the clock is not moving: the poll loop lost its pause')
        return self.now


def _gib(gib):
    """What the farm returns for `grep MemAvailable … | tr -cd 0-9\\n`: kibibytes as a number."""
    return f'{int(gib * 2 ** 20)}'


def _drop():
    """A stall value: `_sh` throws on such an answer, like a real broken ssh."""
    return subprocess.CalledProcessError(255, ['ssh'], b'', b'Connection timed out')


_MARKERS = ('MemAvailable', 'ls ', 'setsid', 'rm -rf', 'pgrep', 'tail')


def _farm(monkeypatch, answers):
    """The `_sh` substitute: an answer by the first recognized command marker; a value list goes by rounds.

    An unrecognized command — a test failure, not an empty answer: otherwise a new
    farm query would quietly get "nothing" and the test would lie about the driver's behavior.

    Returns the list of shell strings that went to the farm: the decisions are checked by them.
    """
    calls = []
    round_ = {}

    def fake(host, container, sh):
        calls.append(sh)
        for marker in _MARKERS:
            if marker not in sh or marker not in answers:
                continue
            val = answers[marker]
            if isinstance(val, list):
                i = round_.get(marker, 0)
                round_[marker] = i + 1
                val = val[min(i, len(val) - 1)]
            if isinstance(val, Exception):
                raise val
            return val
        raise AssertionError(f'the farm does not know what to answer: {sh!r}')

    monkeypatch.setattr(lora_mod, '_sh', fake)
    return calls


def _ok_answers(alive='dead', poll=None):
    """A farm ready for the run: memory with margin, no trainer, weights pulled by the very first round."""
    return {'MemAvailable': _gib(120), 'pgrep': alive, 'setsid': 'started',
            'ls ': poll if poll is not None else f'alive\n{WEIGHTS}', 'rm -rf': '', 'tail': ''}


def _spawns(monkeypatch, weights):
    """The module's `subprocess.run` substitute: the config — into `input`, the lora — straight into the file from `stdout`.

    Like the real `subprocess`, the fake does not tolerate `capture_output` next to
    `stdout`: the weight pull always fell on this combination.
    """
    seen = {'yml': None, 'cmds': [], 'args': []}

    def fake(cmd, **kw):
        seen['cmds'].append(' '.join(cmd))
        seen['args'].append(cmd)
        if kw.get('input'):
            seen['yml'] = kw['input'].decode()
        if 'stdout' in kw and kw.get('capture_output'):
            raise ValueError('stdout and stderr arguments may not be used with capture_output')
        if 'stdout' in kw:
            kw['stdout'].write(weights)
        return subprocess.CompletedProcess(cmd, 0, stdout=b'', stderr=b'')

    monkeypatch.setattr(lora_mod.subprocess, 'run', fake)
    return seen


def _out(tmp_path):
    out = tmp_path / 'loras'
    out.mkdir(parents=True, exist_ok=True)
    return str(out)


def _lora(tmp_path, farm, *, spawns=None, out_dir=None, **over):
    """A run with substituted farm and clocks. `farm` — the call list from `_farm`: it is also a guard.

    The farm must be substituted in advance: without that `_sh` would go to a real ssh.
    """
    assert isinstance(farm, list), 'the farm must be substituted (_farm)'
    assert spawns is not None, 'subprocess.run must be substituted (_spawns)'
    kw = dict(name='nova', dataset='/f/frames', base='/f/flux1-diffusers',
              vae='/f/ae.safetensors', rank=16, alpha=16, lr=4e-4, steps=1500,
              seed=7, out=out_dir or _out(tmp_path), farm_ssh='u@farm',
              farm_container='comfyui', toolkit=TOOLKIT, output_dir=OUT_DIR,
              buckets=(512, 768), timeout=600)
    kw.update(over)
    return comfyui_trainer_lora(kw.pop('name'), kw.pop('dataset'), **kw)
