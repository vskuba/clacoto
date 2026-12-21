"""`ssh_put` tests: rsync/scp transfer argv, permissions, timeouts — offline, `subprocess.run` and `ssh_x` replaced."""
import shlex
import subprocess

import pytest

import clacoto_tools.ssh_.ssh_x
from clacoto_tools.ssh_ import ssh_put as mod


# ————— transfer: argv and answer shape —————

def test_rsync_argv_and_stripped_answer(monkeypatch):
    """Transfer — `rsync -a -- src host:dest`; output stripped, timeout passed to subprocess."""
    seen = []
    monkeypatch.setattr(mod.subprocess, 'run', _recorder(seen, stdout=' ok \n', stderr='\n'))

    got = mod.ssh_put('/tmp/a', 'user@example.net', '/srv/a.sh')

    assert got == {'code': 0, 'output': 'ok', 'error': ''}
    [(argv, kw)] = seen
    assert argv == ['rsync', '-a', '--', '/tmp/a', 'user@example.net:/srv/a.sh']
    assert kw['timeout'] == mod.SSH_PUT_TIMEOUT


def test_rsync_failure_returned_as_is_without_chmod(monkeypatch):
    """A failed transfer — the rsync answer whole; no permissions trip after it."""
    seen = []
    monkeypatch.setattr(mod.subprocess, 'run', _recorder(seen, rc=23, stderr='rsync: denied'))
    monkeypatch.setattr(clacoto_tools.ssh_.ssh_x, 'ssh_x', _never('chmod after a dead transfer'))

    got = mod.ssh_put('/tmp/a', 'example.net', '/srv/a.sh', mode='0755')

    assert got == {'code': 23, 'output': '', 'error': 'rsync: denied'}


# ————— fallback and transport refusal —————

def test_scp_fallback_when_no_rsync(monkeypatch):
    """No `rsync` — the same transfer goes via `scp` with the same arguments."""
    seen = []
    monkeypatch.setattr(mod.subprocess, 'run', _fallback_scp(seen))

    got = mod.ssh_put('/tmp/a', 'user@example.net', '/srv/a.sh')

    assert got['code'] == 0
    [(first, _), (second, _)] = seen
    assert first[0] == 'rsync' and second[0] == 'scp'
    assert second == ['scp', '--', '/tmp/a', 'user@example.net:/srv/a.sh']


def test_neither_rsync_nor_scp_is_record(monkeypatch):
    """No transporter in PATH — a `code=-1` record with a clear word, not an exception."""
    def run(argv, **kw):
        raise FileNotFoundError(argv[0])

    monkeypatch.setattr(mod.subprocess, 'run', run)

    got = mod.ssh_put('/tmp/a', 'example.net', '/srv/a.sh')

    assert got['code'] == -1 and got['output'] == ''
    assert 'rsync' in got['error'] and 'scp' in got['error']


def test_rsync_timeout_is_code_minus_one(monkeypatch):
    """`rsync` missed the ceiling — `code=-1` and a word about the timeout in `error`."""
    def run(argv, **kw):
        raise subprocess.TimeoutExpired(argv, kw.get('timeout'))

    monkeypatch.setattr(mod.subprocess, 'run', run)

    got = mod.ssh_put('/tmp/a', 'example.net', '/srv/a.sh', timeout=5)

    assert got['code'] == -1 and got['output'] == ''
    assert 'rsync' in got['error'] and '5' in got['error']


def test_scp_timeout_is_code_minus_one(monkeypatch):
    """Timeout on the `scp` branch already — the same `code=-1` shape."""
    seen = []
    monkeypatch.setattr(mod.subprocess, 'run', _fallback_timeout(seen))

    got = mod.ssh_put('/tmp/a', 'example.net', '/srv/a.sh', timeout=7)

    assert got['code'] == -1 and 'scp' in got['error'] and '7' in got['error']


# ————— permissions —————

def test_mode_sets_permissions_in_separate_pass_and_move_answer_wins(monkeypatch):
    """Permissions — a separate `chmod` trip with a quoted path; on success the answer is about the transfer."""
    seen = []
    monkeypatch.setattr(mod.subprocess, 'run', _recorder(seen))
    calls = []

    def fake_ssh_x(target, script, **kw):
        calls.append((target, script, kw))
        return {'code': 0, 'output': '', 'error': ''}

    monkeypatch.setattr(clacoto_tools.ssh_.ssh_x, 'ssh_x', fake_ssh_x)
    dest = '/srv/a script.sh'

    got = mod.ssh_put('/tmp/a', 'user@example.net', dest, mode='0755', timeout=42)

    assert got['code'] == 0 and seen                      # the answer is the transfer, not chmod
    [(target, script, kw)] = calls
    assert target == 'user@example.net'
    assert script == f'chmod 0755 {shlex.quote(dest)}'   # the path with a space is quoted
    assert kw['timeout'] == 42


def test_chmod_failure_overshadows_move(monkeypatch):
    """Transferred but could not set permissions — the answer is about the failed permissions."""
    monkeypatch.setattr(mod.subprocess, 'run', _recorder([]))
    monkeypatch.setattr(clacoto_tools.ssh_.ssh_x, 'ssh_x', lambda *a, **kw:
                        {'code': 1, 'output': '', 'error': 'chmod: Operation not permitted'})

    got = mod.ssh_put('/tmp/a', 'example.net', '/srv/a.sh', mode='644')

    assert got == {'code': 1, 'output': '', 'error': 'chmod: Operation not permitted'}


def test_no_mode_means_no_chmod_pass(monkeypatch):
    """Permissions not requested — no second trip."""
    monkeypatch.setattr(mod.subprocess, 'run', _recorder([]))
    monkeypatch.setattr(clacoto_tools.ssh_.ssh_x, 'ssh_x', _never('chmod without requested permissions'))

    got = mod.ssh_put('/tmp/a', 'example.net', '/srv/a.sh')

    assert got['code'] == 0


def test_bad_mode_rejected_before_transfer(monkeypatch):
    """Permission format — `644`/`0755`; junk — `ValueError` before any transfer."""
    calls = []
    monkeypatch.setattr(mod.subprocess, 'run', _recorder(calls))
    monkeypatch.setattr(clacoto_tools.ssh_.ssh_x, 'ssh_x', lambda *a, **kw:
                        {'code': 0, 'output': '', 'error': ''})

    for mode in ('888', '77', 'rwx', '0x1ff', '755 '):
        with pytest.raises(ValueError):
            mod.ssh_put('/tmp/a', 'example.net', '/srv/a.sh', mode=mode)
    assert calls == []

    for mode in ('644', '0755', '755', '0644'):
        mod.ssh_put('/tmp/a', 'example.net', '/srv/a.sh', mode=mode)   # format accepted
    assert len(calls) == 4


def test_two_hosts_in_target_rejected(monkeypatch):
    """Two hosts in the target — `ValueError`, again before the transfer."""
    calls = []
    monkeypatch.setattr(mod.subprocess, 'run', _recorder(calls))

    with pytest.raises(ValueError):
        mod.ssh_put('/tmp/a', 'example.net gpu-4', '/srv/a.sh')
    assert calls == []


def test_target_with_key_flag_is_not_rejected(monkeypatch):
    """`ssh_x` travels by the target `-i key host`; `ssh_put` must transfer by the same target."""
    seen = []
    monkeypatch.setattr(mod.subprocess, 'run', _recorder(seen))

    got = mod.ssh_put('/tmp/a', '-i ~/.ssh/id user@example.net', '/srv/a.sh')

    assert got['code'] == 0 and seen[0][0][0] == 'rsync'


# ————— stand-ins —————

def _recorder(seen, rc=0, stdout='', stderr=''):
    """`subprocess.run` fake: records argv and kwargs in `seen`, returns a ready process."""
    def run(argv, **kw):
        seen.append((argv, kw))
        return subprocess.CompletedProcess(argv, rc, stdout, stderr)
    return run


def _fallback_scp(seen):
    """First call — `rsync` absent, everything after goes to `scp`."""
    def run(argv, **kw):
        seen.append((argv, kw))
        if argv[0] == 'rsync':
            raise FileNotFoundError('rsync')
        return subprocess.CompletedProcess(argv, 0, '', '')
    return run


def _fallback_timeout(seen):
    """`rsync` absent, `scp` misses the timeout."""
    def run(argv, **kw):
        seen.append((argv, kw))
        if argv[0] == 'rsync':
            raise FileNotFoundError('rsync')
        raise subprocess.TimeoutExpired(argv, kw.get('timeout'))
    return run


def _never(why):
    """An `ssh_x` whose call fails the test: there was no need to go there."""
    def boom(*a, **kw):
        raise AssertionError(f'extra trip: {why}')
    return boom
