"""Tests for `proc_ps`: the list, the tree, contacts, port holders, and the dry kill — from a fake `/proc`.

Every public function takes `root`, so a live `/proc` is not needed at all:
a `pid/comm|cmdline|stat|status|fd` tree is built under `tmp_path`, while the parsing,
the sorting, the ancestor walk, and the `kill` decisions are real. Mocks only where
the code looks at the real machine: `os.kill`, your own pid, the live `/proc` in the CLI.
"""
import os
import subprocess
import sys
from pathlib import Path

import pytest

from clacoto_tools.proc_ import proc_ps
from clacoto_tools.proc_.proc_ps import (proc_ps_ancestors, proc_ps_find, proc_ps_kill, proc_ps_list,
                           proc_ps_port_owners, proc_ps_stat, proc_ps_tree)

REPO = Path(__file__).resolve().parents[2]

TCP_HEADER = ('  sl  local_address rem_address   st tx_queue rx_queue '
              'tr tm->when retrnsmt   uid  timeout inode')


# ————— list —————

def test_list_sorts_pids_numerically_and_joins_cmdline(tmp_path):
    """`5` before `10` (numerically, not as a string); NULs in cmdline become spaces, comm without a newline."""
    root = _proc_tree(tmp_path / 'proc', {
        5: {'comm': 'worker', 'cmdline': ['python', '-m', 'pytest']},
        10: {'comm': 'logger', 'cmdline': ['tail', '-f', '/var/log/sys.log']},
    })
    rows, err = proc_ps_list(root=str(root))
    assert err is None
    assert [r['pid'] for r in rows] == [5, 10]
    assert rows[0] == {'pid': 5, 'comm': 'worker', 'cmdline': 'python -m pytest'}


def test_list_positive_limit_caps_from_the_lowest_pid(tmp_path):
    """`limit=2` — exactly two rows, and they are the youngest pids: the cut comes after the numeric sort."""
    root = _proc_tree(tmp_path / 'proc', {pid: {} for pid in (3, 11, 200, 4)})
    rows, err = proc_ps_list(limit=2, root=str(root))
    assert err is None and [r['pid'] for r in rows] == [3, 4]


def test_list_zero_and_negative_limit_return_everything(tmp_path):
    """`limit<=0` — "all processes" per the docstring, not an empty list."""
    root = _proc_tree(tmp_path / 'proc', {pid: {} for pid in (2, 3, 4)})
    for lim in (0, -1):
        rows, err = proc_ps_list(limit=lim, root=str(root))
        assert err is None and len(rows) == 3, lim


def test_list_skips_dead_processes_and_non_digit_entries(tmp_path):
    """No `comm` — the process died between listdir and reading: out of the result; `self` — not a pid."""
    root = _proc_tree(tmp_path / 'proc', {7: {}, 8: {'no_comm': True}})
    (root / 'self').mkdir()
    rows, err = proc_ps_list(root=str(root))
    assert err is None and [r['pid'] for r in rows] == [7]


def test_list_reports_error_when_root_missing(tmp_path):
    """No directory — `(None, error)` naming the root, not a silently empty list."""
    rows, err = proc_ps_list(root=str(tmp_path / 'nope'))
    assert rows is None and str(tmp_path / 'nope') in err


# ————— find —————

def test_find_matches_comm_or_cmdline_ignoring_case(tmp_path):
    """The substring is searched over comm and cmdline at once and case-insensitively."""
    root = _proc_tree(tmp_path / 'proc', {
        5: {'comm': 'python', 'cmdline': ['python', 'run.py']},
        6: {'comm': 'java', 'cmdline': ['java', '-jar', 'SERVER.jar']},
        7: {'comm': 'nginx', 'cmdline': ['nginx']},
    })
    hits, err = proc_ps_find('py', root=str(root))
    assert err is None and [h['pid'] for h in hits] == [5]          # by comm
    hits, err = proc_ps_find('server', root=str(root))
    assert err is None and [h['pid'] for h in hits] == [6]          # only in cmdline, in upper case
    hits, _ = proc_ps_find('PY', root=str(root))
    assert [h['pid'] for h in hits] == [5]                          # the pattern's case does not matter


def test_find_no_match_is_empty_list_not_error(tmp_path):
    """Nobody — an empty list with `err=None`: "no processes" is not "breakage"."""
    root = _proc_tree(tmp_path / 'proc', {5: {'comm': 'alive'}})
    rows, err = proc_ps_find('absent', root=str(root))
    assert rows == [] and err is None


def test_find_propagates_root_error(tmp_path):
    """An unreadable root — the same `(None, 'error')` pair as list."""
    rows, err = proc_ps_find('x', root=str(tmp_path / 'gone'))
    assert rows is None and err


# ————— stat —————

def test_stat_parses_jiffies_state_threads_rss_uid(tmp_path):
    """utime/stime/state/threads from stat, VmRSS and Uid from status — numbers, not strings."""
    root = _proc_tree(tmp_path / 'proc', {
        42: {'comm': 'app', 'ppid': 7, 'utime': 500, 'stime': 60,
             'threads': 3, 'state': 'R', 'VmRSS': 2048, 'uid': 1000},
    })
    info, err = proc_ps_stat(42, root=str(root))
    assert err is None
    assert info == {'utime_jiffies': 500, 'stime_jiffies': 60, 'state': 'R',
                    'threads': 3, 'rss_kb': 2048, 'uid': 1000}


def test_stat_survives_closing_paren_inside_comm(tmp_path):
    """A comm like `a)b`: the boundaries are found by the last `)` — the fields do not slide."""
    root = _proc_tree(tmp_path / 'proc', {
        7: {'comm': 'a)b', 'stat_raw': '7 (a)b) S 3 0 0 0 0 0 0 0 0 0 11 22 0 0 20 0 4 0 1234 0\n'},
    })
    info, err = proc_ps_stat(7, root=str(root))
    assert err is None and info['state'] == 'S'
    assert info['utime_jiffies'] == 11 and info['stime_jiffies'] == 22
    assert info['threads'] == 4


def test_stat_truncates_when_stat_line_is_short(tmp_path):
    """A truncated stat (fewer than 21 fields after `)`) — no jiffies, no traceback: info is empty, `err=None`."""
    root = _proc_tree(tmp_path / 'proc', {9: {'comm': 'zombie', 'stat_raw': '9 (zombie) Z 1\n'}})
    info, err = proc_ps_stat(9, root=str(root))
    assert err is None and 'utime_jiffies' not in info


def test_stat_survives_unreadable_status(tmp_path):
    """No `status` — the contacts from stat come through, rss/uid are simply absent."""
    root = _proc_tree(tmp_path / 'proc', {11: {'comm': 'no-status', 'utime': 5}})
    info, err = proc_ps_stat(11, root=str(root))
    assert err is None and info['utime_jiffies'] == 5 and 'rss_kb' not in info


def test_stat_reports_error_when_pid_gone(tmp_path):
    """The process is gone — `(None, 'error')` with the pid in the text."""
    rows, err = proc_ps_stat(4242, root=str(tmp_path))
    assert rows is None and '4242' in err


# ————— ancestors —————

def test_ancestors_chain_stops_before_init(tmp_path):
    """100←50←7←1: the chain is [50, 7], init is not included."""
    root = _proc_tree(tmp_path / 'proc', {
        100: {'ppid': 50}, 50: {'ppid': 7}, 7: {'ppid': 1}, 1: {'ppid': 0},
    })
    assert proc_ps_ancestors(100, root=str(root)) == [50, 7]


def test_ancestors_breaks_on_ppid_cycle(tmp_path):
    """The kernel lies and the ppid's form a ring (200→300→200): the walk breaks instead of spinning forever."""
    root = _proc_tree(tmp_path / 'proc', {200: {'ppid': 300}, 300: {'ppid': 200}})
    assert proc_ps_ancestors(200, root=str(root)) == [300, 200]   # ring: breaks on the repeat


def test_ancestors_empty_when_parent_is_init_or_gone(tmp_path):
    """The parent is init (1) or already dead (-1): an empty chain."""
    root = _proc_tree(tmp_path / 'proc', {310: {'ppid': 1}})
    assert proc_ps_ancestors(310, root=str(root)) == []
    assert proc_ps_ancestors(999999, root=str(root)) == []


def test_depth_cap_holds_chain_short(tmp_path):
    """`depth` is the length ceiling: a long chain is cut, not allowed to grow."""
    procs = {1: {'ppid': 0}}
    for pid in range(2, 14):
        procs[pid] = {'ppid': pid - 1}
    root = _proc_tree(tmp_path / 'proc', procs)
    assert len(proc_ps_ancestors(13, depth=4, root=str(root))) == 4


# ————— the tree of descendants —————

def test_tree_lists_direct_children_only(tmp_path):
    """The descendants of a pid are the direct ones (PPID == pid): grandchildren do not reach this list."""
    root = _proc_tree(tmp_path / 'proc', {
        10: {'comm': 'parent', 'ppid': 1},
        11: {'comm': 'kid', 'ppid': 10},
        12: {'comm': 'kid2', 'ppid': 10},
        13: {'comm': 'grandkid', 'ppid': 11},
    })
    rows, err = proc_ps_tree(10, root=str(root))
    assert err is None and sorted(r['pid'] for r in rows) == [11, 12]
    assert rows[0]['comm'] == 'kid'


def test_tree_propagates_root_error(tmp_path):
    """An unreadable root — `(None, 'error')` here too."""
    rows, err = proc_ps_tree(1, root=str(tmp_path / 'nope'))
    assert rows is None and err


# ————— port holders —————

def test_port_owners_finds_tcp_listener_via_socket_inode(tmp_path):
    """LISTEN on 8080 (hex 1F90, st 0A) → inode 999 → the owner by the symlink fd/socket:[999]."""
    root = _proc_tree(tmp_path / 'proc', {
        42: {'comm': 'uvicorn', 'fds': {'7': 'socket:[999]'}},
        43: {'comm': 'bystander', 'fds': {'3': 'socket:[555]'}},   # someone else's socket
        44: {'comm': 'nofds'},                                      # no fd directory
    })
    _net(root, tcp=[
        _tcp_row('00000000:1F90', '0A', '999'),                    # our LISTEN
        _tcp_row('0100007F:1F90', '01', '555'),                    # the same port, ESTABLISHED
        _tcp_row('00000000:2B31', '0A', '777'),                    # LISTEN on someone else's port
    ])
    rows, err = proc_ps_port_owners(8080, root=str(root))
    assert err is None and [r['pid'] for r in rows] == [42]


def test_port_owners_includes_udp_regardless_of_state(tmp_path):
    """UDP does not know LISTEN: the port's socket is already a holder, the state is not asked."""
    root = _proc_tree(tmp_path / 'proc', {50: {'comm': 'dnsmasq', 'fds': {'4': 'socket:[123]'}}})
    _net(root, udp=[_tcp_row('00000000:0035', '07', '123')])   # 53 = 0x0035
    rows, err = proc_ps_port_owners(53, root=str(root))
    assert err is None and [r['pid'] for r in rows] == [50]


def test_port_owners_finds_ipv6_listener(tmp_path):
    """A LISTEN in tcp6 (a 32-character hex address, the same port at the tail) counts too."""
    root = _proc_tree(tmp_path / 'proc', {60: {'comm': 'caddy', 'fds': {'5': 'socket:[313]'}}})
    _net(root, tcp6=[_tcp_row('00000000000000000000000000000000:1F90', '0A', '313')])
    rows, err = proc_ps_port_owners(8080, root=str(root))
    assert err is None and [r['pid'] for r in rows] == [60]


def test_port_owners_free_port_is_empty_list(tmp_path):
    """The port is free (the files exist, no records) — `([], None)`, the fd walk does not even start."""
    root = _proc_tree(tmp_path / 'proc', {70: {'comm': 'idle', 'fds': {'3': 'socket:[999]'}}})
    _net(root, tcp=[_tcp_row('00000000:2B31', '0A', '999')])
    rows, err = proc_ps_port_owners(8080, root=str(root))
    assert rows == [] and err is None


def test_port_owners_reports_error_when_net_unreadable(tmp_path):
    """Not a single `/proc/net/tcp*` — `(None, 'error')`: "not found" is not "free"."""
    root = _proc_tree(tmp_path / 'proc', {80: {'comm': 'x'}})
    rows, err = proc_ps_port_owners(8080, root=str(root))
    assert rows is None and 'net/tcp' in err


# ————— kill —————

def test_kill_requires_pattern_or_port():
    """No selector — empty targets and an `error`, no walk starts."""
    out = proc_ps_kill()
    assert out['targets'] == [] and 'error' in out


def test_kill_dry_run_skips_self_ancestors_and_init(tmp_path, monkeypatch):
    """Dry run: strangers are targets; yours (me, an ancestor) and pid<=1 go to skipped, no signal is sent."""
    root = _proc_tree(tmp_path / 'proc', {
        4200001: {'comm': 'job-self'}, 4200005: {'comm': 'job-parent'},
        4200002: {'comm': 'job-stranger'}, 1: {'comm': 'job-init'},
    })
    monkeypatch.setattr(proc_ps, '_proc_ps_me_and_ancestors',
                        lambda *_, **__: {4200001, 4200005})
    monkeypatch.setattr(proc_ps.os, 'kill', lambda *_: pytest.fail('a dry run sends no signals'))
    out = proc_ps_kill(pattern='job', kill=False, root=str(root))
    assert [t['pid'] for t in out['targets']] == [4200002]        # a stranger — a target
    assert out['killed'] == [] and out['failed'] == []
    assert {s['pid'] for s in out['skipped']} == {1, 4200001, 4200005}


def test_kill_sends_signals_and_records_failures(tmp_path, monkeypatch):
    """`kill=True`: a signal to every target; the unkillable goes to failed, the killed to killed."""
    root = _proc_tree(tmp_path / 'proc', {
        4200010: {'comm': 'job-a'}, 4200011: {'comm': 'job-b'},
    })
    sent = []

    def fake_kill(pid, sig):
        sent.append((pid, sig))
        if pid == 4200011:
            raise OSError(3, 'No such process')

    monkeypatch.setattr(proc_ps, '_proc_ps_me_and_ancestors', lambda *_, **__: set())
    monkeypatch.setattr(proc_ps.os, 'kill', fake_kill)
    out = proc_ps_kill(pattern='job', sig=9, kill=True, root=str(root))
    assert out['killed'] == [4200010]
    assert [f['pid'] for f in out['failed']] == [4200011] and 'No such process' in out['failed'][0]['error']
    assert sent == [(4200010, 9), (4200011, 9)]


def test_kill_dedupes_pid_matched_by_pattern_and_port(tmp_path, monkeypatch):
    """Caught by both pattern and port — one target and one signal, not two."""
    root = _proc_tree(tmp_path / 'proc', {
        4200020: {'comm': 'worker', 'fds': {'3': 'socket:[999]'}},
    })
    _net(root, tcp=[_tcp_row('00000000:1F90', '0A', '999')])
    sent = []
    monkeypatch.setattr(proc_ps, '_proc_ps_me_and_ancestors', lambda *_, **__: set())
    monkeypatch.setattr(proc_ps.os, 'kill', lambda pid, sig: sent.append(pid))
    out = proc_ps_kill(pattern='worker', port=8080, kill=True, root=str(root))
    assert [t['pid'] for t in out['targets']] == [4200020] and sent == [4200020]


def test_kill_propagates_port_error(tmp_path):
    """The port selector on an unreadable net — the `error` from port_owners, no targets."""
    root = _proc_tree(tmp_path / 'proc', {})
    out = proc_ps_kill(port=8080, root=str(root))
    assert out['targets'] == [] and 'error' in out


def test_kill_ancestor_chain_must_come_from_the_given_root(tmp_path, monkeypatch):
    """root=fake: the ancestor of your own pid (4200031←4200032) must be in skipped, not in targets."""
    root = _proc_tree(tmp_path / 'proc', {
        4200031: {'comm': 'job-main', 'ppid': 4200032},
        4200032: {'comm': 'job-wrapper', 'ppid': 1},
    })
    monkeypatch.setattr(proc_ps.os, 'getpid', lambda: 4200031)
    out = proc_ps_kill(pattern='job', kill=False, root=str(root))
    assert {s['pid'] for s in out['skipped']} == {4200031, 4200032}
    assert [t['pid'] for t in out['targets']] == []


# ————— CLI —————

def test_cli_list_prints_rows_from_the_given_root(tmp_path):
    """`-m proc_.proc_ps list --root fake` — pid and comm in stdout, code 0."""
    root = _proc_tree(tmp_path / 'proc', {5: {'comm': 'demo', 'cmdline': ['demo', '--run']}})
    proc = subprocess.run([sys.executable, '-m', 'clacoto_tools.proc_.proc_ps', 'list', '--root', str(root)],
                          cwd=REPO, env={'HOME': os.environ['HOME'], 'PYTHONPATH': str(REPO)},
                          capture_output=True, text=True, timeout=30)
    assert proc.returncode == 0, proc.stderr
    assert 'demo' in proc.stdout and '5' in proc.stdout


def test_cli_stat_without_pid_explains_and_exits_one():
    """`stat` without `--pid` — a clear error in stderr and code 1, not a traceback."""
    proc = subprocess.run([sys.executable, '-m', 'clacoto_tools.proc_.proc_ps', 'stat'],
                          cwd=REPO, env={'HOME': os.environ['HOME'], 'PYTHONPATH': str(REPO)},
                          capture_output=True, text=True, timeout=30)
    assert proc.returncode == 1 and '--pid' in proc.stderr


def _tcp_row(local_hex, st, inode):
    """A `/proc/net/tcp` line: `0100007F:1F90` + state + inode in field 10."""
    return f'   0: {local_hex} 00000000:0000 {st} 00000000:00000000 00:00000000 00000000  1000 0 {inode} 1'


def _proc_tree(root, procs):
    """A fake `/proc`: `{pid: {'comm','cmdline','ppid','utime','stime','threads','state',
    'VmRSS','uid','stat_raw','no_comm','fds'}}`."""
    root.mkdir(parents=True, exist_ok=True)
    for pid, p in procs.items():
        d = root / str(pid)
        d.mkdir(parents=True)
        comm = p.get('comm', f'p{pid}')
        if not p.get('no_comm'):
            (d / 'comm').write_text(comm + '\n', encoding='utf-8')
        argv = p.get('cmdline', [comm])
        (d / 'cmdline').write_bytes(b'\x00'.join(a.encode() for a in argv) + b'\x00')
        if p.get('stat_raw') is not None:
            (d / 'stat').write_text(p['stat_raw'], encoding='utf-8')
        else:
            (d / 'stat').write_text(
                f"{pid} ({comm}) {p.get('state', 'S')} {p.get('ppid', 1)} "
                + ' '.join(['0'] * 9)
                + f" {p.get('utime', 0)} {p.get('stime', 0)} 0 0 20 0 {p.get('threads', 1)}"
                + ' 0 0 0 0 0\n', encoding='utf-8')
        if 'VmRSS' in p or 'uid' in p:
            status = []
            if 'VmRSS' in p:
                status.append(f"VmRSS:\t{p['VmRSS']} kB")
            if 'uid' in p:
                status.append(f"Uid:\t{p['uid']}\t{p['uid']}\t{p['uid']}\t{p['uid']}")
            (d / 'status').write_text('\n'.join(status) + '\n', encoding='utf-8')
        for fd_name, link in (p.get('fds') or {}).items():
            (d / 'fd').mkdir(exist_ok=True)
            os.symlink(link, str(d / 'fd' / fd_name))
    return root


def _net(root, **files):
    """`/proc/net/{tcp,tcp6,udp,udp6}`: `tcp=['0: 0100007F:1F90 ... 999 1', ...]`."""
    net = root / 'net'
    net.mkdir()
    for name, rows in files.items():
        (net / name).write_text('\n'.join([TCP_HEADER] + rows) + '\n', encoding='utf-8')