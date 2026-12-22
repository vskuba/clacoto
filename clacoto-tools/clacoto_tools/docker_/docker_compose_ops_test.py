"""`docker_compose_ops` tests: restart with confirmation, journal with `--since`, the filter — offline.

Docker — this is `subprocess.run`, it is substituted by routing on the command; the loop's clocks
(`time.monotonic`, `time.sleep`) are turned so the waiting branches pass instantly.
What is checked is the decision «is the service ready», the `--since` stamp format, the journal tail, and
that refusal messages are not mixed with journal lines.
"""
import itertools
import runpy
import subprocess
import sys
from types import SimpleNamespace

import pytest

import clacoto_tools.docker_.docker_compose_ops as ops


# ————— the container and the journal —————


def test_ops_container_id_takes_first_line(monkeypatch):
    """`ps -q` could have printed several ids — the first is taken, spaces trimmed."""
    fake, calls = _docker(cid='  abc123 \nextra\n')
    monkeypatch.setattr(ops.subprocess, 'run', fake)
    assert ops._container_id('svc', '/proj') == 'abc123'
    assert calls[0][0] == ['docker', 'compose', 'ps', '-q', 'svc']
    assert calls[0][1]['cwd'] == '/proj'


def test_ops_logs_since_epoch_becomes_utc_stamp(monkeypatch):
    """An epoch second turns into a GMT stamp `...Z` — docker understands only that."""
    fake, calls = _docker(logs=_ns(stdout='a\nb\n'))
    monkeypatch.setattr(ops.subprocess, 'run', fake)
    lines, err = ops._logs_since('cid', 0, tail=0)
    assert lines == ['a', 'b'] and err == ''
    assert calls[0][0] == ['docker', 'logs', '--since', '1970-01-01T00:00:00Z', 'cid']


def test_ops_logs_since_string_passes_verbatim(monkeypatch):
    """A ready docker duration (`10m`) is not reformatted."""
    fake, calls = _docker()
    monkeypatch.setattr(ops.subprocess, 'run', fake)
    ops._logs_since('cid', '10m', tail=0)
    assert calls[0][0] == ['docker', 'logs', '--since', '10m', 'cid']


def test_ops_logs_since_tail_keeps_last(monkeypatch):
    """tail=N — the last N lines, the original order."""
    fake, _ = _docker(logs=_ns(stdout='1\n2\n3\n4\n'))
    monkeypatch.setattr(ops.subprocess, 'run', fake)
    lines, _ = ops._logs_since('cid', '10m', tail=2)
    assert lines == ['3', '4']


def test_ops_logs_refusal_is_not_journal(monkeypatch):
    """A refusal to read (`rc!=0`) — an error, not a journal; a stock stderr does not squeeze into the lines."""
    fake, _ = _docker(logs=_ns(returncode=1, stderr='usage: --no-color unknown'))
    monkeypatch.setattr(ops.subprocess, 'run', fake)
    assert ops._logs_since('cid', '10m', tail=0) == ([], 'usage: --no-color unknown')

    fake, _ = _docker(logs=_ns(stdout='a\n', stderr='warn\n'))
    monkeypatch.setattr(ops.subprocess, 'run', fake)
    assert ops._logs_since('cid', '10m', tail=0) == (['a'], '')


# ————— the journal by regular expression —————


def test_logs_grep_no_container_says_so(monkeypatch):
    fake, _ = _docker(cid='')
    monkeypatch.setattr(ops.subprocess, 'run', fake)
    got = ops.docker_compose_logs_grep('app_uvicorn')
    assert got == {'lines': [], 'total': 0,
                   'error': 'the service container «app_uvicorn» is not found'}


def test_logs_grep_filters_counts_before_tail(monkeypatch):
    """total — how many matched the regular expression, lines — no more than tail of the last ones."""
    fake, calls = _docker(logs=_ns(stdout='err a\nok b\nerr c\nok d\n'))
    monkeypatch.setattr(ops.subprocess, 'run', fake)
    got = ops.docker_compose_logs_grep('svc', 'err', tail=1)
    assert got['lines'] == ['err c'] and got['total'] == 2 and got['error'] == ''
    assert calls[0][0] == ['docker', 'compose', 'ps', '-q', 'svc']
    log_call = next(c for c, _ in calls if c[:2] == ['docker', 'logs'])
    assert log_call[2:4] == ['--since', '10m']   # since reaches docker as a string


def test_logs_grep_blank_pattern_keeps_all(monkeypatch):
    fake, _ = _docker(logs=_ns(stdout='a\nb\n'))
    monkeypatch.setattr(ops.subprocess, 'run', fake)
    got = ops.docker_compose_logs_grep('svc')
    assert got['lines'] == ['a', 'b'] and got['total'] == 2


def test_logs_grep_passes_logs_error(monkeypatch):
    fake, _ = _docker(cid='cid\n', logs=_ns(returncode=1, stderr='no such container'))
    monkeypatch.setattr(ops.subprocess, 'run', fake)
    got = ops.docker_compose_logs_grep('svc')
    assert got == {'lines': [], 'total': 0, 'error': 'no such container'}


# ————— the restart with waiting —————


def test_restart_wait_failure_reports_stderr_or_fallback(monkeypatch):
    """An unsuccessful restart: a restart-failed answer with the word from stderr, and with an empty one — the template."""
    fake, _ = _docker(restart=_ns(returncode=1, stderr='no such service: web\n'))
    monkeypatch.setattr(ops.subprocess, 'run', fake)
    got = ops.docker_compose_restart_wait('web')
    assert got['ok'] is False and got['state'] == 'restart-failed'
    assert got['error'] == 'no such service: web'

    fake, _ = _docker(restart=_ns(returncode=1))
    monkeypatch.setattr(ops.subprocess, 'run', fake)
    assert 'web' in ops.docker_compose_restart_wait('web')['error']


def test_restart_wait_no_container(monkeypatch):
    fake, _ = _docker(cid='')
    monkeypatch.setattr(ops.subprocess, 'run', fake)
    got = ops.docker_compose_restart_wait('svc')
    assert got['ok'] is False and got['state'] == 'no-container'


def test_restart_wait_ready_regex_ends_wait_with_log_tail(monkeypatch):
    """A ready line in the journal after the restart — ok=True, state=ready, the tail no more than 15."""
    log = '\n'.join(f'line {i}' for i in range(20)) + '\nUvicorn running on http://0.0.0.0:8000\n'
    fake, calls = _docker(logs=_ns(stdout=log), inspect='')
    monkeypatch.setattr(ops.subprocess, 'run', fake)
    got = ops.docker_compose_restart_wait('svc', ready='Uvicorn running')
    assert got['ok'] is True and got['state'] == 'ready' and got['error'] == ''
    assert len(got['log']) == 15 and got['log'][-1].startswith('Uvicorn running')
    # inspect was not called: readiness is proven by the journal, the status has nothing to do with it here
    assert not [c for c, _ in calls if c[1] == 'inspect']


def test_restart_wait_journal_is_taken_since_restart(monkeypatch):
    """The journal is taken since the restart — otherwise a mark from the past life gives ok too early."""
    fake, calls = _docker()
    monkeypatch.setattr(ops.subprocess, 'run', fake)
    _clock(monkeypatch)
    ops.docker_compose_restart_wait('svc', ready='Uvicorn running', timeout=5)
    log_call = next(c for c, _ in calls if c[:2] == ['docker', 'logs'])
    stamp = log_call[3]
    assert stamp != '10m' and stamp.endswith('Z')      # not a duration, but a moment stamp


def test_restart_wait_status_running_without_ready(monkeypatch):
    """Without a ready regular expression we believe the status: running — it came up."""
    fake, _ = _docker(inspect='running\n')
    monkeypatch.setattr(ops.subprocess, 'run', fake)
    got = ops.docker_compose_restart_wait('svc')
    assert got['ok'] is True and got['state'] == 'running'


def test_restart_wait_exited_is_failure(monkeypatch):
    """After the restart the container fell — ok=False and a direct word about the fall."""
    fake, _ = _docker(inspect='exited\n')
    monkeypatch.setattr(ops.subprocess, 'run', fake)
    got = ops.docker_compose_restart_wait('svc')
    assert got['ok'] is False and got['state'] == 'exited' and 'fell' in got['error']


def test_restart_wait_timeout_with_ready_keeps_last_state(monkeypatch):
    """The ceiling with a regular expression: ok=False, state — the last seen status, in error — the regular expression itself."""
    fake, _ = _docker(logs=_ns(stdout='boot\n'), inspect='restarting\n')
    monkeypatch.setattr(ops.subprocess, 'run', fake)
    _clock(monkeypatch)
    got = ops.docker_compose_restart_wait('svc', ready='Uvicorn running', timeout=5)
    assert got['ok'] is False and got['state'] == 'restarting'
    assert 'did not say' in got['error'] and 'Uvicorn running' in got['error']


def test_restart_wait_timeout_without_ready_says_not_up(monkeypatch):
    """The ceiling without a regular expression and without a clear status: state=waiting, an honest «did not come up»."""
    fake, _ = _docker(inspect='')
    monkeypatch.setattr(ops.subprocess, 'run', fake)
    _clock(monkeypatch)
    got = ops.docker_compose_restart_wait('svc', timeout=5)
    assert got['ok'] is False and got['state'] == 'waiting'
    assert 'did not come up' in got['error']


def test_restart_wait_restart_timeout_is_answer_not_exception(monkeypatch):
    """The docstring promises a timeout as an answer; a hanging restart command throws outward."""
    def boom(command, **kw):
        raise subprocess.TimeoutExpired(command, 90)
    monkeypatch.setattr(ops.subprocess, 'run', boom)
    got = ops.docker_compose_restart_wait('svc', timeout=90)
    assert got['ok'] is False and 'svc' in got['error']


# ————— the CLI —————


def test_cli_logs_prints_filtered_lines(monkeypatch, capsys):
    """`logs svc --grep err`: the matching lines — to stdout, the exit without a code."""
    fake, _ = _docker(cid='cid\n', logs=_ns(stdout='err a\nok b\nerr c\n'))
    sys.modules.pop('clacoto_tools.docker_.docker_compose_ops', None)
    monkeypatch.setattr(subprocess, 'run', fake)
    monkeypatch.setattr(sys, 'argv', ['ops', 'logs', 'svc', '--grep', 'err'])
    runpy.run_module('clacoto_tools.docker_.docker_compose_ops', run_name='__main__')
    assert capsys.readouterr().out == 'err a\nerr c\n'


def test_cli_logs_missing_container_exits_one(monkeypatch, capsys):
    """No such service — a word to stderr and code 1, not an empty silent output."""
    fake, _ = _docker(cid='')
    sys.modules.pop('clacoto_tools.docker_.docker_compose_ops', None)
    monkeypatch.setattr(subprocess, 'run', fake)
    monkeypatch.setattr(sys, 'argv', ['ops', 'logs', 'ghost'])
    with pytest.raises(SystemExit) as ex:
        runpy.run_module('clacoto_tools.docker_.docker_compose_ops', run_name='__main__')
    assert ex.value.code == 1
    assert 'ghost' in capsys.readouterr().err


def _ns(returncode=0, stdout='', stderr=''):
    return SimpleNamespace(returncode=returncode, stdout=stdout, stderr=stderr)


def _docker(restart=None, cid='cid\n', logs=None, inspect='running'):
    """A router of docker commands: each answer — a blank, the calls are remembered."""
    calls = []

    def fake(command, **kw):
        calls.append((command, kw))
        if command[:3] == ['docker', 'compose', 'restart']:
            return restart or _ns()
        if command[:3] == ['docker', 'compose', 'ps']:
            return _ns(stdout=cid)
        if command[:2] == ['docker', 'logs']:
            return logs or _ns(stdout='boot\n')
        if command[1] == 'inspect':
            return _ns(stdout=inspect)
        raise AssertionError(f'unexpected command: {command}')
    return fake, calls


def _clock(monkeypatch, first_values=(0.0, 1.0)):
    """monotonic: the first values from the list, then — right past any deadline; sleep — empty."""
    seq = itertools.chain(iter(first_values), itertools.repeat(10 ** 9))
    monkeypatch.setattr(ops.time, 'monotonic', lambda: next(seq))
    monkeypatch.setattr(ops.time, 'sleep', lambda s: None)