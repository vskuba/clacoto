"""`docker_compose_python` tests: the coroutine wrapper, the indent, stdin and the timeout answer — offline.

The single door outward — `subprocess.run`, it is substituted. Our own is checked:
the generated source (the 5-line header, the body indent, the JSON tail), the argv `python -`,
the `cwd`, the timeout and «docker missing» branches, and how the CLI parses stdin and the exit code.
"""
import io
import runpy
import subprocess
import sys
from types import SimpleNamespace

import pytest

import clacoto_tools.docker_.docker_compose as dc


# ————— the source wrapper —————


def test_python_code_wrapped_into_coroutine_with_indent(monkeypatch):
    """The piece is indented into the coroutine body; the generated source — valid Python."""
    fake, calls = _fake_run()
    monkeypatch.setattr(dc.subprocess, 'run', fake)
    dc.docker_compose_python('svc', 'x = 1\n\nreturn {"x": x}')
    source = calls[0][1]['input']
    compile(source, '<t>', 'exec')          # the wrapper syntax is not broken
    lines = source.splitlines()
    assert lines[5] == '    x = 1'
    assert lines[6] == '    '              # the blank line of the piece also gets the indent
    assert lines[7] == '    return {"x": x}'
    assert '_json.dumps(_got, ensure_ascii=False, default=str)' in source


def test_python_traceback_offset_is_exactly_five_lines(monkeypatch):
    """The first line of the piece — the sixth in the source: the traceback shift is constant and equals 5."""
    fake, calls = _fake_run()
    monkeypatch.setattr(dc.subprocess, 'run', fake)
    dc.docker_compose_python('svc', 'return 1')
    assert calls[0][1]['input'].splitlines()[5] == '    return 1'


def test_python_empty_code_gets_pass(monkeypatch):
    """An empty piece — a body of `pass`, otherwise the coroutine is syntactically empty."""
    fake, calls = _fake_run()
    monkeypatch.setattr(dc.subprocess, 'run', fake)
    dc.docker_compose_python('svc', '')
    assert '    pass' in calls[0][1]['input'].splitlines()


# ————— the container call —————


def test_python_runs_interpreter_via_stdin(monkeypatch):
    """`exec -T <svc> python -` and the text on stdin: no heredoc from outside."""
    fake, calls = _fake_run()
    monkeypatch.setattr(dc.subprocess, 'run', fake)
    dc.docker_compose_python('cyber_worker', 'return 1')
    command, kw = calls[0]
    assert command == ['docker', 'compose', 'exec', '-T', 'cyber_worker', 'python', '-']
    assert kw['text'] is True and 'input' in kw


def test_python_root_becomes_cwd_empty_means_none(monkeypatch):
    """root goes into cwd; an empty root — None (the current directory of the process)."""
    fake, calls = _fake_run()
    monkeypatch.setattr(dc.subprocess, 'run', fake)
    dc.docker_compose_python('svc', 'return 1', root='/proj')
    assert calls[0][1]['cwd'] == '/proj'
    dc.docker_compose_python('svc', 'return 1', root='')
    assert calls[1][1]['cwd'] is None


def test_python_streams_and_rc_pass_through(monkeypatch):
    """The rc, stdout and stderr of the container — outward without edits."""
    fake, _ = _fake_run(returncode=2, stdout='{"a": 1}\n', stderr='Traceback...\n')
    monkeypatch.setattr(dc.subprocess, 'run', fake)
    got = dc.docker_compose_python('svc', 'return 1')
    assert got == {'code': 2, 'output': '{"a": 1}\n', 'error': 'Traceback...\n'}


# ————— the timeout and the missing docker —————


def test_python_timeout_is_answer_not_exception(monkeypatch):
    """The ceiling expired: code=-1 and the service name in error, the call does not tear."""
    def boom(command, **kw):
        raise subprocess.TimeoutExpired(command, 12)
    monkeypatch.setattr(dc.subprocess, 'run', boom)
    got = dc.docker_compose_python('app_uvicorn', 'return 1', timeout=12.0)
    assert got['code'] == -1 and got['output'] == ''
    assert 'did not answer in 12 s' in got['error'] and 'app_uvicorn' in got['error']


def test_python_docker_missing_reports_path(monkeypatch):
    def boom(command, **kw):
        raise FileNotFoundError('docker')
    monkeypatch.setattr(dc.subprocess, 'run', boom)
    got = dc.docker_compose_python('svc', 'return 1')
    assert got['code'] == -1 and 'docker not found' in got['error']


def test_cli_reads_code_from_stdin_on_dash(monkeypatch, capsys):
    """The code «-» — read from stdin; the wrapped source of the piece goes into the container."""
    fake, calls = _fake_run()
    code, _, _ = _cli(monkeypatch, capsys, ['dc', 'svc', '-'], fake,
                      stdin_text='return {"x": 1}')
    assert code == 0
    assert '    return {"x": 1}' in calls[0][1]['input']


def test_cli_exit_code_follows_container(monkeypatch, capsys):
    """The rc=3 of the container — the same 3 outside; the container's stderr reaches the stderr."""
    fake, _ = _fake_run(returncode=3, stdout='ok\n', stderr='boom\n')
    code, out, err = _cli(monkeypatch, capsys, ['dc', 'svc', 'print(1)'], fake)
    assert code == 3 and out == 'ok\n' and err == 'boom\n'


def test_cli_negative_code_exits_one(monkeypatch, capsys):
    """-1 (timeout/no docker) does not go outward — the CLI fixes it to 1."""
    def boom(command, **kw):
        raise subprocess.TimeoutExpired(command, 120)
    code, _, err = _cli(monkeypatch, capsys, ['dc', 'svc', 'print(1)'], boom)
    assert code == 1 and 'did not answer' in err


def _fake_run(*, returncode=0, stdout='', stderr=''):
    """The `subprocess.run` substitute: remembers the calls, answers with a blank."""
    calls = []

    def fake(command, **kw):
        calls.append((command, kw))
        return SimpleNamespace(returncode=returncode, stdout=stdout, stderr=stderr)
    return fake, calls


# ————— the CLI —————


def _cli(monkeypatch, capsys, argv, fake, stdin_text=''):
    """A run of the module as `__main__` (runpy), docker substituted globally."""
    sys.modules.pop('clacoto_tools.docker_.docker_compose', None)
    monkeypatch.setattr(subprocess, 'run', fake)
    monkeypatch.setattr(sys, 'argv', argv)
    if stdin_text:
        monkeypatch.setattr(sys, 'stdin', io.StringIO(stdin_text))
    with pytest.raises(SystemExit) as ex:
        runpy.run_module('clacoto_tools.docker_.docker_compose', run_name='__main__')
    cap = capsys.readouterr()
    return ex.value.code, cap.out, cap.err