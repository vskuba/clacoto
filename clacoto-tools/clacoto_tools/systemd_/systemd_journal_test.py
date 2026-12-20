"""`systemd_journal_tail` tests: selection assembly, tail and error paths — offline.

Neither `journalctl` nor `ssh` is touched: `subprocess.run` and `ssh_x` are replaced.
The value is in the real logic: which flags go into argv, how `grep` narrows the
tail after the deepened scan, how a timeout and "journalctl not found" turn into
`code`/`error`, and that `-f` (the eternal process) is never started.
"""
import subprocess

import clacoto_tools.ssh_.ssh_x as ssh_mod
import clacoto_tools.systemd_.systemd_journal as journal_mod
from clacoto_tools.systemd_.systemd_journal import SYSTEMD_JOURNAL_SCAN, systemd_journal_tail


# ————— what narrows the selection —————

def test_neither_unit_nor_pid_answered_without_call(monkeypatch):
    """Whose journal is not stated: code -1 with a word, journalctl is not started at all."""
    def never(argv, **kwargs):
        raise AssertionError('journalctl started when it was not requested')

    monkeypatch.setattr(subprocess, 'run', never)
    out = systemd_journal_tail()
    assert out['code'] == -1
    assert 'unit' in out['error'] and 'pid' in out['error']
    assert out['lines'] == []


def test_unit_flag_and_default_tail_in_argv(monkeypatch):
    """Own host: argv = journalctl -q -u UNIT -n 50 --no-pager -a — no following."""
    seen = []
    monkeypatch.setattr(subprocess, 'run', _fake_run(seen, output='x\n'))
    out = systemd_journal_tail('app.service')
    assert seen[0] == ['journalctl', '-q', '-u', 'app.service',
                       '-n', '50', '--no-pager', '-a']
    assert out['code'] == 0 and out['lines'] == ['x']


def test_pid_match_replaces_unit_when_name_unknown(monkeypatch):
    """No unit — selection by the journald field `_PID`, the `-u` flag takes no part."""
    seen = []
    monkeypatch.setattr(subprocess, 'run', _fake_run(seen, output='p\n'))
    out = systemd_journal_tail('', pid=4242)
    assert '_PID=4242' in seen[0]
    assert '-u' not in seen[0]
    assert out['code'] == 0


def test_unit_and_pid_filters_combine(monkeypatch):
    """Unit and pid combine: the process's lines inside the unit."""
    seen = []
    monkeypatch.setattr(subprocess, 'run', _fake_run(seen))
    systemd_journal_tail('cron.service', pid=7)
    argv = seen[0]
    assert argv[argv.index('-u') + 1] == 'cron.service'
    assert '_PID=7' in argv


def test_user_scope_flag_before_match(monkeypatch):
    """`--user`: the user manager, the flag stands before the matches and `-n`."""
    seen = []
    monkeypatch.setattr(subprocess, 'run', _fake_run(seen))
    systemd_journal_tail('svc.service', user=True)
    argv = seen[0]
    assert argv[1] == '--user' and argv[0] == 'journalctl'


def test_since_goes_to_local_argv_unquoted(monkeypatch):
    """`since` arrives as the pair `--since <value>` — argv needs no quotes."""
    seen = []
    monkeypatch.setattr(subprocess, 'run', _fake_run(seen))
    systemd_journal_tail('svc.service', since='1 hour ago')
    argv = seen[0]
    assert argv[argv.index('--since') + 1:] == ['1 hour ago']


def test_tail_never_below_one_line(monkeypatch):
    """`lines=0` need not mean "everything": `-n` still gets at least 1."""
    seen = []
    monkeypatch.setattr(subprocess, 'run', _fake_run(seen, output='a\nb\n'))
    out = systemd_journal_tail('svc.service', lines=0)
    argv = seen[0]
    assert argv[argv.index('-n') + 1] == '1'
    assert out['lines'] == ['b']


def test_follow_flag_never_present(monkeypatch):
    """No `-f`: a following process does not terminate and would hang until the timeout."""
    seen = []
    monkeypatch.setattr(subprocess, 'run', _fake_run(seen, output='a\n'))
    systemd_journal_tail('svc.service')
    assert '-f' not in seen[0] and '--follow' not in seen[0]


# ————— filter and tail on our side —————

def test_grep_scans_deep_and_filters_case_insensitively(monkeypatch):
    """With a filter journalctl is pulled wide, only lines with the substring remain."""
    seen = []
    raw = 'ERR boot\nquiet\nErr again\nquiet too\n'
    monkeypatch.setattr(subprocess, 'run', _fake_run(seen, output=raw))
    out = systemd_journal_tail('svc.service', grep='err')
    assert out['lines'] == ['ERR boot', 'Err again']
    argv = seen[0]
    assert argv[argv.index('-n') + 1] == str(SYSTEMD_JOURNAL_SCAN)


def test_grep_tail_counts_after_filter(monkeypatch):
    """`lines` with grep — how many lines AFTER the filter, not the last ones overall."""
    seen = []
    raw = 'a\nERROR x\nb\nERROR y\nc\n'
    monkeypatch.setattr(subprocess, 'run', _fake_run(seen, output=raw))
    out = systemd_journal_tail('svc.service', grep='error', lines=1)
    assert out['lines'] == ['ERROR y']


def test_empty_journal_is_clean_zero_not_error(monkeypatch):
    """Empty output with code 0 — the journal is truly clean, error is empty."""
    seen = []
    monkeypatch.setattr(subprocess, 'run', _fake_run(seen, output=''))
    out = systemd_journal_tail('svc.service')
    assert out == {'code': 0, 'lines': [], 'error': ''}


def test_nonzero_exit_keeps_code_and_error(monkeypatch):
    """Access denied (no `adm` group): rc and stderr reach the caller as is."""
    seen = []
    err = 'Permission denied reading journal'
    monkeypatch.setattr(subprocess, 'run', _fake_run(seen, output='', code=1, error=err))
    out = systemd_journal_tail('other.service')
    assert out['code'] == 1 and out['error'] == err and out['lines'] == []


def test_journalctl_missing_is_named(monkeypatch):
    """A machine without systemd: `journalctl not found`, not a traceback."""
    def missing(argv, **kwargs):
        raise FileNotFoundError('journalctl')

    monkeypatch.setattr(subprocess, 'run', missing)
    out = systemd_journal_tail('svc.service')
    assert out['code'] == -1 and 'not found' in out['error']
    assert out['lines'] == []


def test_journalctl_hang_returns_timeout_error(monkeypatch):
    """Ceiling exhausted: code -1 and the seconds named in error, no trace of the hang."""
    def hang(argv, **kwargs):
        raise subprocess.TimeoutExpired(argv, timeout=7.5)

    monkeypatch.setattr(subprocess, 'run', hang)
    out = systemd_journal_tail('svc.service', timeout=7.5)
    assert out['code'] == -1
    assert '7.5' in out['error'] and out['lines'] == []


# ————— trip to the farm —————

def test_remote_script_carries_same_flags(monkeypatch):
    """From a farm host — the same set of flags in one line; `-f` still absent."""
    seen = []
    monkeypatch.setattr(ssh_mod, 'ssh_x', _fake_ssh(seen, output='r1\nr2\n'))
    out = systemd_journal_tail('svc.service', host='example.net', user=True)
    [host, script, kwargs] = seen[0]
    assert host == 'example.net' and kwargs['timeout']
    assert script.startswith('journalctl --user -q -u svc.service -n 50 --no-pager -a')
    assert '-f' not in script.split()
    assert out['lines'] == ['r1', 'r2']


def test_remote_since_is_quoted(monkeypatch):
    """`since` is escaped in the trip line: spaces do not split the argument."""
    seen = []
    monkeypatch.setattr(ssh_mod, 'ssh_x', _fake_ssh(seen))
    systemd_journal_tail('svc.service', host='example.net', since='1 hour ago')
    assert "--since '1 hour ago'" in seen[0][1]


def test_remote_pid_match_without_unit(monkeypatch):
    """Selection by pid works on the farm too: `_PID` in the script, no `-u`."""
    seen = []
    monkeypatch.setattr(ssh_mod, 'ssh_x', _fake_ssh(seen, output='x\n'))
    out = systemd_journal_tail('', pid=99, host='example.net')
    assert '_PID=99' in seen[0][1] and '-u' not in seen[0][1].split()
    assert out['code'] == 0


def test_remote_error_and_code_pass_through(monkeypatch):
    """A trip error (journal access denied) is not hidden: code and error as in ssh_x."""
    seen = []
    monkeypatch.setattr(ssh_mod, 'ssh_x',
                        _fake_ssh(seen, output='', code=1, error='no access'))
    out = systemd_journal_tail('other.service', host='example.net')
    assert out['code'] == 1 and out['error'] == 'no access' and out['lines'] == []


def test_remote_null_output_becomes_no_lines(monkeypatch):
    """ssh_x returns output=None (empty) — that is an empty tail, not a crash."""
    seen = []
    monkeypatch.setattr(ssh_mod, 'ssh_x', _fake_ssh(seen, output=None))
    out = systemd_journal_tail('svc.service', host='example.net')
    assert out['lines'] == [] and out['code'] == 0


def _fake_run(seen, output='', code=0, error=''):
    """journalctl fake: returns the given stdout/stderr, records argv."""
    def fake(argv, **kwargs):
        seen.append(argv)
        return subprocess.CompletedProcess(argv, code, output, error)
    return fake


def _fake_ssh(seen, output='', code=0, error=''):
    """Trip to the farm: the script is recorded, the answer is the given dict."""
    def fake(host, script, **kwargs):
        seen.append((host, script, kwargs))
        return {'code': code, 'output': output, 'error': error}
    return fake
