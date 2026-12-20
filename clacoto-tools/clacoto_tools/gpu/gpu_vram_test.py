"""`gpu_vram` tests: the CSV parsing from nvidia-smi, the board filter, the transport — offline.

There are no video cards and no farm here: `subprocess.run` and `ssh_x` are fakes. What is checked
is the real logic — slicing the fields from the CSV (a model name with a comma must not smear
the numbers), the filter by board number, the «no driver» and «timeout» codes, the CLI JSON output.
"""
import json
import runpy
import subprocess
import sys
from types import SimpleNamespace

import pytest

import clacoto_tools.gpu.gpu_vram as gpu_vram
import clacoto_tools.ssh_.ssh_x as ssh_x_module
from clacoto_tools.gpu.gpu_vram import gpu_vram_procs, gpu_vram_stat

STAT_TWO_GPUS = (
    '0, 24576, 100, 24476, 0, NVIDIA GeForce RTX 4090\n'
    '1, 95852, 812, 95040, 33, NVIDIA GH200 480GB, HBM3e\n'
)

PROCS_ROWS = (
    '12345, 12000, python\n'
    '7, 64, /usr/bin/python3, batch worker\n'
)


# ————— the boards: the command and the parsing —————

def test_stat_query_is_full_nvidia_smi_command(monkeypatch):
    """The command is built from the constant: the fields, csv without units, the ceiling reaches run."""
    runner = _Run()
    _local(monkeypatch, runner)
    gpu_vram_stat()
    argv, kwargs = runner.calls[0]
    assert argv == ['nvidia-smi', '--query-gpu=' + gpu_vram.GPU_VRAM_QUERY,
                    '--format=csv,noheader,nounits']
    assert kwargs['timeout'] == gpu_vram.GPU_VRAM_TIMEOUT
    assert kwargs['capture_output'] is True and kwargs['text'] is True


def test_stat_parses_every_field_of_every_board(monkeypatch):
    """Two boards — six fields each; the raw `code`/`output`/`error` stay in the answer."""
    _local(monkeypatch, _Run(out=STAT_TWO_GPUS))
    out = gpu_vram_stat()
    assert out['code'] == 0 and out['error'] == ''
    assert out['gpus'] == [
        {'index': 0, 'total_mib': 24576, 'used_mib': 100, 'free_mib': 24476,
         'util': 0, 'name': 'NVIDIA GeForce RTX 4090'},
        {'index': 1, 'total_mib': 95852, 'used_mib': 812, 'free_mib': 95040,
         'util': 33, 'name': 'NVIDIA GH200 480GB, HBM3e'},
    ]


def test_stat_model_name_with_comma_does_not_shift_numbers(monkeypatch):
    """The model name — the last field exactly for this reason: a comma inside it does not shift the numbers."""
    _local(monkeypatch, _Run(out='1, 95852, 812, 95040, 33, NVIDIA GH200 480GB, HBM3e\n'))
    [board] = gpu_vram_stat()['gpus']
    assert board['total_mib'] == 95852 and board['util'] == 33
    assert board['name'] == 'NVIDIA GH200 480GB, HBM3e'


def test_stat_filter_keeps_only_requested_board(monkeypatch):
    """`gpu=1` — only the board with index 1 in the answer, the rest cut out."""
    _local(monkeypatch, _Run(out=STAT_TWO_GPUS))
    boards = gpu_vram_stat(1)['gpus']
    assert [b['index'] for b in boards] == [1]


def test_stat_filter_without_match_gives_empty_list(monkeypatch):
    """No board N — an empty list with a live query, not an invented zero."""
    _local(monkeypatch, _Run(out=STAT_TWO_GPUS))
    out = gpu_vram_stat(7)
    assert out['code'] == 0 and out['gpus'] == []


def test_stat_skips_lines_that_are_not_records(monkeypatch):
    """Empty lines and human text from the driver instead of board rows — past, the valid one — in business."""
    _local(monkeypatch, _Run(out='\nNo devices were found\n0, 100, 200\n0, 1, 2, 3, 4, OK GPU\n'))
    boards = gpu_vram_stat()['gpus']
    assert [b['index'] for b in boards] == [0]


def test_stat_silent_counters_become_zero_not_crash(monkeypatch):
    """The driver silence (`[N/A]`, GB10) — zeros in the numbers, the name is read whole."""
    _local(monkeypatch,
           _Run(out='0, [N/A], 0, 0, [Not Supported], NVIDIA GB10 (Granite River) DRAM\n'))
    [board] = gpu_vram_stat()['gpus']
    assert board['total_mib'] == 0 and board['util'] == 0
    assert board['name'] == 'NVIDIA GB10 (Granite River) DRAM'


# ————— the memory holders —————

def test_procs_query_and_parsing(monkeypatch):
    """`--query-compute-apps` with its own fields; pid and MiB — numbers, the name holds commas."""
    runner = _Run(out=PROCS_ROWS)
    _local(monkeypatch, runner)
    out = gpu_vram_procs()
    argv, _ = runner.calls[0]
    assert argv == ['nvidia-smi', '--query-compute-apps=' + gpu_vram.GPU_PROCS_QUERY,
                    '--format=csv,noheader,nounits']
    assert out['procs'] == [
        {'pid': 12345, 'used_mib': 12000, 'name': 'python'},
        {'pid': 7, 'used_mib': 64, 'name': '/usr/bin/python3, batch worker'},
    ]


def test_procs_skips_junk_lines(monkeypatch):
    """A message line instead of a process list — not a record, does not climb into `procs`."""
    _local(monkeypatch, _Run(out='No running processes found\n\n42, 8, x\n'))
    assert gpu_vram_procs()['procs'] == [{'pid': 42, 'used_mib': 8, 'name': 'x'}]


# ————— the transport errors —————

def test_stat_without_driver_returns_minus_one(monkeypatch):
    """No `nvidia-smi` — `code` = -1 and a clear word, not an exception outward."""
    _local(monkeypatch, _Run(raises=FileNotFoundError('nvidia-smi')))
    out = gpu_vram_stat()
    assert out['code'] == -1 and 'nvidia-smi' in out['error']
    assert out['gpus'] == []


def test_stat_timeout_returns_minus_one_with_limit(monkeypatch):
    """The ceiling expired — `code` = -1, the limit itself named in `error`."""
    _local(monkeypatch, _Run(raises=subprocess.TimeoutExpired('nvidia-smi', 7)))
    out = gpu_vram_stat(timeout=7)
    assert out['code'] == -1 and out['gpus'] == []
    assert '7' in out['error']


def test_stat_nonzero_rc_and_stderr_pass_through(monkeypatch):
    """The driver answered not with zero — the code and stderr are visible to the caller as is."""
    _local(monkeypatch, _Run(rc=1, err='GPU is lost'))
    out = gpu_vram_stat()
    assert out['code'] == 1 and out['error'] == 'GPU is lost' and out['gpus'] == []


def test_procs_without_driver_returns_minus_one(monkeypatch):
    """The processes without a driver — the same contract: -1 and empty, without an exception."""
    _local(monkeypatch, _Run(raises=FileNotFoundError('nvidia-smi')))
    out = gpu_vram_procs()
    assert out['code'] == -1 and out['procs'] == []


# ————— the trip to the farm —————

def test_stat_with_host_goes_through_ssh_x_not_local(monkeypatch):
    """`host` set — the command leaves whole into `ssh_x`, there is no local subprocess."""
    calls = _ssh({'code': 0, 'output': STAT_TWO_GPUS, 'error': ''}, monkeypatch)
    _local(monkeypatch, _Run(raises=AssertionError('with host the trip goes through ssh_x, not subprocess')))
    out = gpu_vram_stat(host='user@farm', timeout=12)
    target, script, kwargs = calls[0]
    assert target == 'user@farm'
    assert script == ('nvidia-smi --query-gpu=' + gpu_vram.GPU_VRAM_QUERY +
                      ' --format=csv,noheader,nounits')
    assert kwargs['timeout'] == 12
    assert [b['index'] for b in out['gpus']] == [0, 1]


def test_procs_host_answer_is_parsed_like_local(monkeypatch):
    """The answer from the farm is parsed by the same rules as the local one."""
    _ssh({'code': 0, 'output': PROCS_ROWS, 'error': ''}, monkeypatch)
    _local(monkeypatch, _Run(raises=AssertionError('with host the trip goes through ssh_x, not subprocess')))
    out = gpu_vram_procs(host='user@farm')
    assert out['code'] == 0 and len(out['procs']) == 2


# ————— the CLI —————

def test_cli_prints_json_and_exits_zero(monkeypatch, capsys):
    """The CLI without flags: JSON with the `gpus` field, the return code 0; `--gpu` cuts the selection."""
    code = _cli(monkeypatch, _Run(out=STAT_TWO_GPUS), ['gpu_vram', '--gpu', '1'])
    assert code == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload['code'] == 0
    assert [b['index'] for b in payload['gpus']] == [1]


def test_cli_procs_flag_queries_holders(monkeypatch, capsys):
    """`--procs` — a query about the processes, in the JSON the `procs` field, not `gpus`."""
    code = _cli(monkeypatch, _Run(out=PROCS_ROWS), ['gpu_vram', '--procs'])
    assert code == 0
    payload = json.loads(capsys.readouterr().out)
    assert [p['pid'] for p in payload['procs']] == [12345, 7]
    assert 'gpus' not in payload


def test_cli_driver_error_exits_one(monkeypatch, capsys):
    """The driver is silent — JSON with `code` = -1 is printed anyway, the exit with one."""
    code = _cli(monkeypatch, _Run(raises=FileNotFoundError('nvidia-smi')), ['gpu_vram'])
    assert code == 1
    payload = json.loads(capsys.readouterr().out)
    assert payload['code'] == -1 and payload['gpus'] == []


# ————— the fakes —————

def _cli(monkeypatch, runner, argv):
    """The CLI as is: the module is executed anew, subprocess faked, argv prepared."""
    monkeypatch.setattr(subprocess, 'run', runner)
    monkeypatch.delitem(sys.modules, 'clacoto_tools.gpu.gpu_vram', raising=False)
    monkeypatch.setattr(sys, 'argv', argv)
    with pytest.raises(SystemExit) as exc:
        runpy.run_module('clacoto_tools.gpu.gpu_vram', run_name='__main__')
    return exc.value.code


class _Run:
    """A fake `subprocess.run`: remembers argv with kwargs, gives the prepared result."""

    def __init__(self, out='', rc=0, err='', raises=None):
        self.calls = []
        self._out, self._rc, self._err, self._raises = out, rc, err, raises

    def __call__(self, argv, **kwargs):
        self.calls.append((argv, kwargs))
        if self._raises is not None:
            raise self._raises
        return SimpleNamespace(returncode=self._rc, stdout=self._out, stderr=self._err)


def _local(monkeypatch, runner):
    """The module subprocess — through the fake, the stdlib `subprocess` is not touched."""
    monkeypatch.setattr(gpu_vram, 'subprocess',
                        SimpleNamespace(run=runner, TimeoutExpired=subprocess.TimeoutExpired))


def _ssh(result, monkeypatch):
    """A fake `ssh_x`: remembers the calls, gives a copy of `result`."""
    calls = []

    def fake(target, script, **kwargs):
        calls.append((target, script, kwargs))
        return dict(result)

    monkeypatch.setattr(ssh_x_module, 'ssh_x', fake)
    return calls