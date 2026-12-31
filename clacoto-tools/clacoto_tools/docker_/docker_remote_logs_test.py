"""`docker_remote_logs` tests: the command sent to the host, the filter and the refusals — no network."""
import re

import pytest

import clacoto_tools.docker_.docker_remote_logs as logs


def test_remote_logs_command_covers_both_streams_and_the_period(monkeypatch):
    """The period goes into docker flags, and stderr of the container is a part of the log."""
    sent = _host(monkeypatch)
    logs.docker_remote_logs('prod', 'worker', since='2h', until='1h', timeout=5)
    assert sent == [('prod', 'docker logs --timestamps --since 2h --until 1h -- worker 2>&1', 5)]


def test_remote_logs_values_cannot_add_a_command(monkeypatch):
    """A container name with shell characters stays one quoted word."""
    sent = _host(monkeypatch)
    logs.docker_remote_logs('prod', 'x; rm -rf /')
    assert "-- 'x; rm -rf /' 2>&1" in sent[0][1]


def test_remote_logs_filter_and_tail_keep_the_freshest(monkeypatch):
    """`total` counts every match, the answer keeps the last ones; tail 0 keeps all."""
    _host(monkeypatch, 'ERROR 1\nok\nERROR 2\nERROR 3\n')
    got = logs.docker_remote_logs('prod', 'worker', pattern='ERROR', tail=2)
    assert got == {'lines': ['ERROR 2', 'ERROR 3'], 'total': 3, 'error': ''}
    assert len(logs.docker_remote_logs('prod', 'worker', tail=0)['lines']) == 4


def test_remote_logs_refusal_is_not_a_log(monkeypatch):
    """Docker's refusal arrives in the merged output: it is an error, not a log line."""
    _host(monkeypatch, 'Error: No such container: worker\n', code=1)
    got = logs.docker_remote_logs('prod', 'worker')
    assert got == {'lines': [], 'total': 0, 'error': 'Error: No such container: worker'}


def test_remote_logs_silent_refusal_names_the_code(monkeypatch):
    """A trip that failed without a word still says something."""
    _host(monkeypatch, code=255)
    assert logs.docker_remote_logs('prod', 'worker')['error'] == 'ssh code 255'


def test_remote_logs_bad_pattern_does_not_reach_the_host(monkeypatch):
    """A broken pattern is refused before the trip."""
    sent = _host(monkeypatch)
    with pytest.raises(re.error):
        logs.docker_remote_logs('prod', 'worker', pattern='(')
    assert sent == []


def test_remote_logs_cli_prints_lines_and_the_count(monkeypatch, capsys):
    """The lines go to stdout, the count to stderr; a refusal gives code 1."""
    _host(monkeypatch, 'a\nb\n')
    assert logs._cli(['prod', 'worker', '--tail', '1']) == 0
    out = capsys.readouterr()
    assert out.out == 'b\n' and 'shown 1 of 2' in out.err
    _host(monkeypatch, code=1, error='refused')
    assert logs._cli(['prod', 'worker']) == 1
    assert capsys.readouterr().err == 'refused\n'


def _host(monkeypatch, output='', code=0, error=''):
    """Replace the trip to the host; returns the list of scripts sent there."""
    sent = []

    def trip(target, script, *, timeout):
        sent.append((target, script, timeout))
        return {'code': code, 'output': output, 'error': error}
    monkeypatch.setattr(logs, 'ssh_x', trip)
    return sent
