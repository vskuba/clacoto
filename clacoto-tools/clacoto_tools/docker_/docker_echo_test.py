"""`docker_echo` tests: the path inside the container, the «does it see the edit» verdict, the exit code — offline.

`compose_x` — is the single door to docker, it is substituted. Our own is checked: the gluing
`app_dir + path`, parsing the grep stdout into a number/None by the return code, the answer to
a missing file, and that the CLI counts the marks the container did not see.
"""
import json
import runpy
import sys

import pytest

import clacoto_tools.docker_.compose_x as cx
import clacoto_tools.docker_.docker_echo as de


def test_echo_maps_project_path_into_container(monkeypatch):
    """The project path is placed under app_dir without double slashes; grep is called with -c -e."""
    fake, calls = _fake_x({'ge=1': {'code': 0, 'output': '2\n', 'error': ''}})
    monkeypatch.setattr(de, 'compose_x', fake)
    got = de.docker_echo('svc/pkg/model.py', ['ge=1'], service='app_uvicorn')
    assert got == {'file': 'svc/pkg/model.py', 'service': 'app_uvicorn',
                   'matches': {'ge=1': 2}}
    assert calls == [('app_uvicorn',
                      ['grep', '-c', '-e', 'ge=1', '/app/svc/pkg/model.py'])]


def test_echo_app_dir_trailing_slash_not_doubled(monkeypatch):
    """`app_dir='/srv/app/'` and a path with a leading `/` are glued into one normal path."""
    fake, calls = _fake_x({})
    monkeypatch.setattr(de, 'compose_x', fake)
    de.docker_echo('/model.py', ['x'], service='s', app_dir='/srv/app/')
    assert calls[0][1][-1] == '/srv/app/model.py'


# ————— the verdict from the return code and the grep stdout —————


def test_echo_no_match_counts_zero_not_none(monkeypatch):
    """grep rc=1 with «0» — the mark lives in the file, just zero matches: it is 0, not None."""
    fake, _ = _fake_x({'steps': {'code': 1, 'output': '0\n', 'error': ''}})
    monkeypatch.setattr(de, 'compose_x', fake)
    assert de.docker_echo('a.py', ['steps'], service='s')['matches'] == {'steps': 0}


def test_echo_missing_file_is_null(monkeypatch):
    """grep rc=2 («no such file») — the edit is invisible: null, not zero."""
    fake, _ = _fake_x({'x': {'code': 2, 'output': '', 'error': 'No such file'}})
    monkeypatch.setattr(de, 'compose_x', fake)
    assert de.docker_echo('gone.py', ['x'], service='s')['matches'] == {'x': None}


def test_echo_timeout_is_null_not_garbage_number(monkeypatch):
    """rc=-1 (timeout/no docker) and a non-numeric stdout — null; a number from junk is not invented."""
    fake, _ = _fake_x({'x': {'code': -1, 'output': '', 'error': 'did not answer'}})
    monkeypatch.setattr(de, 'compose_x', fake)
    assert de.docker_echo('a.py', ['x'], service='s')['matches'] == {'x': None}

    fake, _ = _fake_x({'x': {'code': 0, 'output': 'Binary file matches\n', 'error': ''}})
    monkeypatch.setattr(de, 'compose_x', fake)
    assert de.docker_echo('a.py', ['x'], service='s')['matches'] == {'x': None}


def test_echo_counts_every_marker_independently(monkeypatch):
    """Several marks — the counters are separate, the key order as in the request."""
    fake, _ = _fake_x({'a': {'code': 0, 'output': '3\n', 'error': ''},
                       'b': {'code': 2, 'output': '', 'error': 'gone'}})
    monkeypatch.setattr(de, 'compose_x', fake)
    got = de.docker_echo('a.py', ['a', 'b'], service='s')
    assert got['matches'] == {'a': 3, 'b': None}
    assert list(got['matches']) == ['a', 'b']


def test_cli_exit_counts_unseen_markers(monkeypatch, capsys):
    """The exit code — how many marks the container did not see (0 and null both count as invisible)."""
    code, out = _cli(monkeypatch, capsys,
                     ['app/model.py', '--must', 'ge=1', '--must', 'steps',
                      '--must', 'gone', '--service', 'app_uvicorn'],
                     {'ge=1': {'code': 0, 'output': '2\n', 'error': ''},
                      'steps': {'code': 0, 'output': '0\n', 'error': ''},
                      'gone': {'code': 2, 'output': '', 'error': 'No such file'}})
    assert code == 2                       # steps=0 and gone=null were not seen
    assert json.loads(out)['matches'] == {'ge=1': 2, 'steps': 0, 'gone': None}


def test_cli_all_markers_seen_exits_zero(monkeypatch, capsys):
    fake_code = {'code': 0, 'output': '1\n', 'error': ''}
    code, out = _cli(monkeypatch, capsys,
                     ['app/model.py', '--must', 'ge=1', '--service', 'svc'],
                     {'ge=1': fake_code})
    assert code == 0
    assert json.loads(out) == {'file': 'app/model.py', 'service': 'svc',
                               'matches': {'ge=1': 1}}


def _fake_x(responses):
    """The `compose_x` substitute: the answer by mark from cmd; remembers the calls (service, cmd)."""
    calls = []

    def fake(service, cmd, **kw):
        calls.append((service, cmd))
        marker = cmd[3]
        return responses.get(marker, {'code': 0, 'output': '0\n', 'error': ''})
    return fake, calls


# ————— the CLI —————


def _cli(monkeypatch, capsys, argv, responses):
    """A runpy run of the module: patching `compose_x` at the import source, docker is not needed."""
    fake, _ = _fake_x(responses)
    sys.modules.pop('clacoto_tools.docker_.docker_echo', None)
    # the runpy copy does `from docker_.compose_x import compose_x` — let it import
    # exactly the patched instance, even if someone cleaned the sys.modules cache before us
    monkeypatch.setitem(sys.modules, 'clacoto_tools.docker_.compose_x', cx)
    monkeypatch.setattr(cx, 'compose_x', fake)
    monkeypatch.setattr(sys, 'argv', ['docker_echo'] + argv)
    with pytest.raises(SystemExit) as ex:
        runpy.run_module('clacoto_tools.docker_.docker_echo', run_name='__main__')
    return ex.value.code, capsys.readouterr().out