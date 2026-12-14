"""`compose_x` tests: the argv build, the account substitution, the noise and the timeout — offline, docker is substituted.

The strategy: `subprocess.run` — is the single door outward, it is substituted by monkeypatch.
Our own logic is checked: the order of the flags and the command, `$VARIABLE` from the environment,
bare flags, the noise filtering, the timeout branches and «docker not in PATH», the return code.
"""
import json
import runpy
import subprocess
import sys
from types import SimpleNamespace

import pytest

import clacoto.docker_.compose_x as cx

NOISE = '[Warning] Using a password on the command line interface can be insecure.'


def _fake_run(*, returncode=0, stdout='', stderr=''):
    """The `subprocess.run` substitute: remembers the calls, answers with a blank."""
    calls = []

    def fake(command, **kw):
        calls.append((command, kw))
        return SimpleNamespace(returncode=returncode, stdout=stdout, stderr=stderr)
    return fake, calls


# ————— the argv build —————


def test_compose_x_flags_come_before_command(monkeypatch):
    """The flags from `args` are inserted before the command to the container; a cmd string — one element."""
    monkeypatch.setenv('PERSONA_TEST_PWD_X', 's3cret')
    fake, calls = _fake_run()
    monkeypatch.setattr(cx.subprocess, 'run', fake)
    cx.compose_x('persona_mysql', 'mysql',
                 args={'-p': '$PERSONA_TEST_PWD_X', '--db': True, '-e': 'SELECT 1'})
    [argv, kw] = [calls[0][0], calls[0][1]]
    assert argv == ['docker', 'compose', 'exec', '-T', 'persona_mysql',
                    '-p', 's3cret', '--db', '-e', 'SELECT 1', 'mysql']
    assert kw['capture_output'] is True and kw['text'] is True


def test_compose_x_cmd_list_expands_in_order(monkeypatch):
    """A cmd list is laid out by elements and in its own order, without gluing."""
    fake, calls = _fake_run()
    monkeypatch.setattr(cx.subprocess, 'run', fake)
    cx.compose_x('svc', ['mysql', '-uroot', '--default-character-set=utf8mb4'])
    assert calls[0][0][-3:] == ['mysql', '-uroot', '--default-character-set=utf8mb4']


def test_compose_x_env_missing_becomes_empty(monkeypatch):
    """A `$NAME` that is not in the environment — an empty string, not a literal `$NAME`."""
    monkeypatch.delenv('PERSONA_TEST_ABSENT_X', raising=False)
    fake, calls = _fake_run()
    monkeypatch.setattr(cx.subprocess, 'run', fake)
    cx.compose_x('svc', 'cmd', args={'-p': '$PERSONA_TEST_ABSENT_X'})
    assert calls[0][0][-3:] == ['-p', '', 'cmd']


def test_compose_x_plain_value_passes_untouched(monkeypatch):
    """A value without `$` goes as is, even if it contains `$` not in the first place."""
    fake, calls = _fake_run()
    monkeypatch.setattr(cx.subprocess, 'run', fake)
    cx.compose_x('svc', 'cmd', args={'-e': "WHERE a='$b'"})
    assert calls[0][0][-2] == "WHERE a='$b'"


def test_compose_x_returncode_and_streams_pass_through(monkeypatch):
    """The rc and both streams — outward as is, the noise from each is cleaned out."""
    fake, _ = _fake_run(returncode=7, stdout=f'{NOISE}\nrow\n', stderr='warn me\n')
    monkeypatch.setattr(cx.subprocess, 'run', fake)
    got = cx.compose_x('svc', 'cmd')
    assert got == {'code': 7, 'output': 'row', 'error': 'warn me'}


# ————— the noise and its switch-off —————


def test_quiet_drops_mark_lines_keeps_the_rest():
    """A noise substring anywhere in the line — the line is dropped, the rest are intact."""
    assert cx._quiet(f'a\n{NOISE}\nb', ('[Warning]',)) == 'a\nb'
    assert cx._quiet('a\nb', ()) == 'a\nb'


def test_compose_x_quiet_off_keeps_everything(monkeypatch):
    """quiet=() — the output is given verbatim, not one line is lost."""
    fake, _ = _fake_run(stdout=f'{NOISE}\nvalue=1\n')
    monkeypatch.setattr(cx.subprocess, 'run', fake)
    got = cx.compose_x('svc', 'cmd', quiet=())
    assert got['output'] == f'{NOISE}\nvalue=1'


# ————— the timeout and the missing docker: an answer, not an accident —————


def test_compose_x_timeout_is_answer_not_exception(monkeypatch):
    """The service did not answer in time: code=-1 and a word about the service in error, without an exception."""
    def boom(command, **kw):
        raise subprocess.TimeoutExpired(command, 5)
    monkeypatch.setattr(cx.subprocess, 'run', boom)
    got = cx.compose_x('persona_mysql', 'mysql', timeout=5.0)
    assert got['code'] == -1 and got['output'] == ''
    assert 'did not answer in 5 s' in got['error'] and 'persona_mysql' in got['error']


def test_compose_x_docker_missing_reports_path(monkeypatch):
    """The daemon is not in PATH — the same answer format, `-1` and a clear word."""
    def boom(command, **kw):
        raise FileNotFoundError('docker')
    monkeypatch.setattr(cx.subprocess, 'run', boom)
    got = cx.compose_x('svc', 'cmd')
    assert got['code'] == -1 and 'docker not found' in got['error']


# ————— the CLI —————


def _cli(monkeypatch, capsys, argv, fake):
    """A run of the module as `__main__` (runpy), docker substituted globally."""
    sys.modules.pop('clacoto.docker_.compose_x', None)
    monkeypatch.setattr(subprocess, 'run', fake)
    monkeypatch.setattr(sys, 'argv', argv)
    with pytest.raises(SystemExit) as ex:
        runpy.run_module('clacoto.docker_.compose_x', run_name='__main__')
    return ex.value.code, capsys.readouterr().out


def test_cli_flags_and_no_quiet_reach_argv(monkeypatch, capsys):
    """`--arg=flag=value` is parsed into the flag and the value; `--no-quiet` does not hush the noise."""
    monkeypatch.setenv('PERSONA_TEST_PWD_X', 's3cret')
    fake, calls = _fake_run(stdout=f'{NOISE}\n{{"n": 1}}\n')
    code, out = _cli(monkeypatch, capsys,
                     ['compose_x', 'persona_mysql', '--arg=--db',
                      '--arg=-p=$PERSONA_TEST_PWD_X', 'mysql', '--no-quiet'], fake)
    assert code == 0
    assert calls[0][0] == ['docker', 'compose', 'exec', '-T', 'persona_mysql',
                           '--db', '-p', 's3cret', 'mysql']
    assert NOISE in out  # the noise is intact at --no-quiet
    assert json.loads(out)['code'] == 0


def test_cli_quiet_by_default_and_fail_exits_one(monkeypatch, capsys):
    """Without `--no-quiet` the noise is shaved; a nonzero rc of the container — the exit code 1."""
    fake, _ = _fake_run(returncode=5, stdout=f'{NOISE}\nvalue=1\n')
    code, out = _cli(monkeypatch, capsys,
                     ['compose_x', 'svc', 'mysql'], fake)
    assert code == 1
    assert json.loads(out)['output'] == 'value=1'