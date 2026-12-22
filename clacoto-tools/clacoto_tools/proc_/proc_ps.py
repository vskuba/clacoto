"""
The machine's processes without `ps`: the list and the tree from `/proc/<pid>/`, CPU ticks from `/proc/<pid>/stat`.

Search: process list from proc without ps, process tree for an agent, ps aux parsing replaced, who holds a tcp port
Documentation: proc_mem

`ps aux` is no good for an agent either, just like `free`: parsing columns for every
procps version is a separate job, while the process list is read straight from
`/proc/<pid>/` without a shell and without a dependency on the utility. Here —
"who is there" and "who eats what in processor time"; memory — at `proc_mem`.
"""
import os

# ── the module's public API ──


def proc_ps_list(limit: int = 30, root: str = '/proc') -> tuple:
    """The process list: pid, comm, cmdline — from the top of the list (the earliest pid is the oldest).

    Search: list processes with pid and command, all running processes from proc, oldest processes first

    Args:
        limit: how many processes to return; 0 or less — all processes.
        root: the root of the proc filesystem (a different one inside a container).

    Returns:
        ([{'pid': int, 'comm': str, 'cmdline': str}], None) or (None, 'error').
    """
    rows = []
    try:
        pids = sorted((d for d in os.listdir(root) if d.isdigit()), key=int)
    except OSError as err:
        return None, f'process list could not be read ({root}): {err}'
    for pid in pids:
        comm, cmdline = _proc_ps_read_cmdline(root, pid)
        if comm is None:
            continue
        rows.append({'pid': int(pid), 'comm': comm, 'cmdline': cmdline})
        if 0 < limit <= len(rows):
            break
    return rows, None


def proc_ps_find(pattern: str, root: str = '/proc') -> tuple:
    """Find processes by substring in comm/cmdline: pgrep-style without procps.

    Search: find a process by substring of its command, pgrep without procps, is my process running

    Args:
        pattern: the substring (case is not touched); searches comm and cmdline at once.
        root: the root of the proc filesystem.

    Returns:
        ([{'pid', 'comm', 'cmdline'}], None) or (None, 'error').
    """
    rows, err = proc_ps_list(limit=0, root=root)
    if err:
        return None, err
    needle = pattern.lower()
    return ([row for row in rows if needle in row['comm'].lower()
             or needle in row['cmdline'].lower()], None)


def proc_ps_stat(pid: int, root: str = '/proc') -> tuple:
    """The process's ticks and resident size: utime/stime from stat, VmRSS from status.

    Search: cpu ticks and resident size of a process, utime stime and vmrss by pid, how much cpu does this pid take

    Args:
        pid: the process identifier.
        root: the root of the proc filesystem.

    Returns:
        ({'utime_jiffies', 'stime_jiffies', 'rss_kb', 'threads', 'state', 'uid'}, None)
        or (None, 'error').
    """
    info = {}
    try:
        stat = open(f'{root}/{pid}/stat', 'r', encoding='utf-8', errors='ignore').read()
    except OSError as err:
        return None, f'process {pid} cannot be read: {err}'
    body = stat[stat.rfind(')') + 2:]
    fields = body.split()
    if len(fields) > 20:
        info['utime_jiffies'] = int(fields[11])
        info['stime_jiffies'] = int(fields[12])
        info['state'] = fields[0]
        info['threads'] = int(fields[17]) if len(fields) > 17 else None
    try:
        for line in open(f'{root}/{pid}/status', 'r', encoding='utf-8'):
            if line.startswith(('VmRSS', 'Uid')):
                if line.startswith('VmRSS'):
                    info['rss_kb'] = int(line.split()[1])
                else:
                    info['uid'] = int(line.split()[1])
    except (OSError, ValueError):
        pass
    return info, None


def proc_ps_ancestors(pid: int, depth: int = 16, root: str = '/proc') -> list:
    """The chain of the process's ancestors — from the parent upward: who started it (terminal, IDE, tmux).

    Search: chain of parent processes, who started this process, terminal ide or tmux that launched it

    Returns:
        `[parent pid, grandparent pid, …]` without init (1); a vanished process — the chain breaks.
    """
    chain, current = [], int(pid)
    for _ in range(depth):
        current = _proc_ps_ppid(root, current)
        if current <= 1 or current in chain:
            break                       # init — the chain is over; a cycle — an early stop
        chain.append(current)
    return chain


def proc_ps_tree(pid: int, root: str = '/proc') -> tuple:
    """The direct children of pid: processes whose PPID is pid, from `/proc/<pid>/stat`.

    Search: direct children of a process, who was born from this pid, child processes of a pid

    Args:
        pid: the parent's identifier.
        root: the root of the proc filesystem.

    Returns:
        ([{'pid', 'comm', 'cmdline'}], None) or (None, 'error').
    """
    rows, err = proc_ps_list(limit=0, root=root)
    if err:
        return None, err
    return ([row for row in rows if _proc_ps_ppid(root, row['pid']) == pid], None)


def proc_ps_port_owners(port: int, root: str = '/proc') -> tuple:
    """Who holds a TCP or UDP port: the socket's inode from `/proc/net/{tcp,tcp6,udp,udp6}` → the owner from fd/.

    Search: who holds a tcp or udp port, owner of a bound socket, port in use by which process

    Args:
        port: the port number.
        root: the root of the proc filesystem.

    Returns:
        ([{'pid', 'comm', 'cmdline'}], None) or (None, 'error').
    """
    inodes, err = _proc_ps_port_inodes(root, port)
    if err:
        return None, err
    if not inodes:
        return [], None
    owners = []
    for pid in sorted((d for d in os.listdir(root) if d.isdigit()), key=int):
        fd_dir = os.path.join(root, pid, 'fd')
        try:
            for fd in os.listdir(fd_dir):
                try:
                    link = os.readlink(os.path.join(fd_dir, fd))
                except OSError:
                    continue  # the fd may have died between listdir and readlink — just skip the process
                if link.startswith('socket:[') and link[8:-1] in inodes:
                    comm, cmdline = _proc_ps_read_cmdline(root, pid)
                    owners.append({'pid': int(pid), 'comm': comm, 'cmdline': cmdline})
                    break
        except OSError:
            continue
    return owners, None


def proc_ps_kill(pattern: str = '', port: int = 0, sig: int = 15,
                 kill: bool = False, root: str = '/proc') -> dict:
    """Kill what was found by substring or by port holder — without touching yourself.

    Search: kill processes by command substring, free a port by killing its owner, kill dry run of found processes

    Dry run by default: without `kill=True`, only the list of who would be killed.
    The targets exclude your own pid and the whole chain of ancestors: `kill $(pgrep -f pattern)`
    from a shell also drops the shell itself and its wrapper — the pattern lives in their own
    cmdline (verified: the bash wrapper died by SIGTERM before the server).

    Args:
        pattern: comm/cmdline substring, like in `proc_ps_find`.
        port: whom to kill by the TCP-port holder (`proc_ps_port_owners`).
        sig: the signal number (15 — polite, 9 — now).
        kill: False — targets only (dry), True — send the signal.
        root: the root of the proc filesystem.

    Returns:
        {'targets': [targets with pid/comm/cmdline], 'killed': [pid],
         'failed': [{'pid', 'error'}], 'skipped': [{'pid', 'why'}]} —
         skipped explains each dropped target (self, ancestor);
         at least one selector is required, otherwise `targets` is empty and `error`.
    """
    out: dict = {'targets': [], 'killed': [], 'failed': [], 'skipped': []}
    rows: list = []
    if not pattern and not port:
        out['error'] = 'pattern or port is required'
        return out
    if port:
        got, err = proc_ps_port_owners(port, root)
        if err:
            out['error'] = err
            return out
        rows += got or []
    if pattern:
        got, err = proc_ps_find(pattern, root)
        if err:
            out['error'] = err
            return out
        rows += got or []
    kin = _proc_ps_me_and_ancestors(root)
    mine = {row['pid'] for row in rows}
    for pid in sorted(mine):
        if pid <= 1:
            out['skipped'].append({'pid': pid, 'why': 'kernel/init'})
            continue
        if pid in kin:
            out['skipped'].append({'pid': pid, 'why': 'me or my ancestor'})
            continue
        comm, cmdline = _proc_ps_read_cmdline(root, str(pid))
        out['targets'].append({'pid': pid, 'comm': comm, 'cmdline': cmdline})
        if kill:
            try:
                os.kill(pid, sig)
                out['killed'].append(pid)
            except OSError as err:
                out['failed'].append({'pid': pid, 'error': str(err)})
    return out


# ── implementation details ──


def _proc_ps_me_and_ancestors(root: str = '/proc') -> set:
    """Your own pid and the whole chain of ancestors — killing them is by definition not allowed."""
    kin, pid = {os.getpid()}, os.getpid()
    while True:
        pid = _proc_ps_ppid(root, pid)
        if pid <= 0 or pid in kin:
            return kin
        kin.add(pid)


def _proc_ps_read_cmdline(root: str, pid: str) -> tuple:
    """The process's comm and cmdline; `(None, '')` — the process died between listdir and reading."""
    try:
        comm = open(f'{root}/{pid}/comm', 'r', encoding='utf-8').read().strip()
        raw = open(f'{root}/{pid}/cmdline', 'rb').read()
        return comm, raw.replace(b'\x00', b' ').decode('utf-8', 'ignore').strip()
    except OSError:
        return None, ''


def _proc_ps_ppid(root: str, pid: int) -> int:
    """The process's PPID from /proc/<pid>/stat (field 4, the name in parentheses breaks split)."""
    try:
        stat = open(f'{root}/{pid}/stat', 'r', encoding='utf-8', errors='ignore').read()
        return int(stat[stat.rfind(')') + 2:].split()[1])
    except (OSError, ValueError, IndexError):
        return -1


def _proc_ps_port_inodes(root: str, port: int) -> tuple:
    """The inodes of the sockets bound on port: parsing hex ports from /proc/net/{tcp,tcp6,udp,udp6}."""
    inodes = set()
    hex_port = f'{port:04X}'
    found_any = False
    for proto in ('tcp', 'tcp6', 'udp', 'udp6'):
        try:
            lines = open(f'{root}/net/{proto}', 'r', encoding='utf-8').readlines()[1:]
        except OSError:
            continue
        found_any = True
        for line in lines:
            fields = line.split()
            if len(fields) > 9 and fields[1].endswith(':' + hex_port) and \
                    (proto.startswith('udp') or fields[3] == '0A'):
                inodes.add(fields[9])
    if not found_any:
        return None, f'{root}/net/tcp cannot be read: LISTEN sockets not found'
    return inodes, None


if __name__ == '__main__':
    import argparse
    import sys

    _P = argparse.ArgumentParser(description=__doc__.split('\n')[1])
    _P.add_argument('cmd', choices=('list', 'find', 'stat', 'tree', 'ports', 'kill'),
                    help='what to show from /proc')
    _P.add_argument('--pattern', default='', help='comm/cmdline substring for find')
    _P.add_argument('--pid', type=int, default=None, help='pid for stat/tree')
    _P.add_argument('--port', type=int, default=None, help='port for ports')
    _P.add_argument('--limit', type=int, default=30, help='how many rows to print')
    _P.add_argument('--root', default='/proc', help='root of the proc filesystem')
    _P.add_argument('--sig', type=int, default=15, help='signal for kill')
    _P.add_argument('--now', action='store_true',
                    help='for kill: not just a list, but send the signal')
    _C = _P.parse_args()
    if _C.cmd == 'kill':
        _res = proc_ps_kill(_C.pattern, _C.port or 0, _C.sig, _C.now, _C.root)
        if 'error' in _res:
            print(f"error: {_res['error']}", file=sys.stderr)
            raise SystemExit(1)
        for _t in _res['targets']:
            print(f"  target pid={_t['pid']} {_t['comm'][:24]}: {_t['cmdline'][:64]}")
        for _s in _res['skipped']:
            print(f"  skipped pid={_s['pid']}: {_s['why']}")
        if not _res['targets'] and not _res['skipped']:
            print('no targets')
        for _f in _res['failed']:
            print(f"  failed pid={_f['pid']}: {_f['error']}", file=sys.stderr)
        print(('killed: ' + ', '.join(map(str, _res['killed']))) if _C.now
              else 'dry run: add --now')
        raise SystemExit(1 if _res['failed'] else 0)
    if _C.cmd == 'list':
        _rows, _err = proc_ps_list(_C.limit, _C.root)
    elif _C.cmd == 'find':
        if not _C.pattern:
            print('error: find needs --pattern', file=sys.stderr)
            raise SystemExit(1)
        _rows, _err = proc_ps_find(_C.pattern, _C.root)
    elif _C.cmd == 'tree':
        if _C.pid is None:
            print('error: tree needs --pid', file=sys.stderr)
            raise SystemExit(1)
        _rows, _err = proc_ps_tree(_C.pid, _C.root)
    elif _C.cmd == 'stat':
        if _C.pid is None:
            print('error: stat needs --pid', file=sys.stderr)
            raise SystemExit(1)
        _row, _err = proc_ps_stat(_C.pid, _C.root)
        if _row is None:
            print(f'error: {_err}', file=sys.stderr)
            raise SystemExit(1)
        print(f"pid={_C.pid} " + ' '.join(f'{k}={v}' for k, v in _row.items()))
        raise SystemExit(0)
    else:
        if _C.port is None:
            print('error: ports needs --port', file=sys.stderr)
            raise SystemExit(1)
        _rows, _err = proc_ps_port_owners(_C.port, _C.root)
    if _rows is None:
        print(f'error: {_err}', file=sys.stderr)
        raise SystemExit(1)
    for _r in (_rows or [])[:_C.limit]:
        if _C.cmd in ('stat', 'tree'):
            print(f"pid={_r['pid']} {str(_r.get('comm', _r.get('cmdline', '')) or '')[:56]}")
        elif _C.cmd == 'ports':
            print(f"pid={_r['pid']} {_r['comm']}: {_r['cmdline'][:72]}")
        else:
            print(f"{_r['pid']:>8} {_r['comm'][:24]:<24} {_r['cmdline'][:64]}")
    raise SystemExit(0)