"""The video memory right now: how much is taken, how much is free, by whom it is taken.

Search: video memory right now, will the model fit into vram, who took the gpu memory, nvidia-smi for an agent
Documentation: gpu_vram

The question «will the model fit» and the question «who ate all the memory» — are one probe,
and until now it was written by hand every time: `nvidia-smi`, eyes on the table.
For an agent the table is inconvenient twice: the numbers in it come with units
(parsing — composing anew), and the processes are shown by a separate query
(`--query-compute-apps`), which is simply forgotten at the moment of debugging.

Both halves in one module on purpose: they have one transport, one CSV format
and one trap — the GB10 farm does **not give** the board counters at all, a zero
there is not «empty» but «the driver is silent»; the live numbers are held by `--query-compute-apps`.
"""
import subprocess

# The ceiling is short: nvidia-smi answers from the driver instantly; a long ceiling
# only hides that the machine does not answer at all.
GPU_VRAM_TIMEOUT = 30.0

# The model name — a field with possible commas, so it is last in the CSV:
# the numbers before it split reliably, and the tail stays whole.
GPU_VRAM_QUERY = 'index,memory.total,memory.used,memory.free,utilization.gpu,name'
GPU_PROCS_QUERY = 'pid,used_memory,process_name'


def gpu_vram_stat(gpu: int = None, *, host: str = '',
                  timeout: float = GPU_VRAM_TIMEOUT) -> dict:
    """Take the video memory state of all boards: taken, free, load.

    Search: how much vram is used and free, gpu load per board, video memory over ssh on the farm

    Args:
        gpu: keep only this board (the number from the answer); empty — all.
        host: the target in the `ssh_x` format; empty — own machine.
        timeout: the ceiling of seconds; exhausted — `code` = -1.

    Returns:
        {'code': rc, 'gpus': [{'index': int, 'total_mib': int, 'used_mib': int,
        'free_mib': int, 'util': int, 'name': str}], 'error': str}.

    ⚠ On GB10 (a unified memory pool) the board counters — are **zeros**: not «empty»,
    but «the driver does not show». The real weight of the holders — `gpu_vram_procs`,
    and how much in the whole pool — `proc_/proc_mem.py`.
    """
    query = (f'nvidia-smi --query-gpu={GPU_VRAM_QUERY} '
             '--format=csv,noheader,nounits')
    raw = _run(query, host, timeout)
    gpus = []
    for line in (raw['output'] or '').splitlines():
        parts = [p.strip() for p in line.split(', ', 5)]
        if len(parts) < 6:
            continue
        entry = {'index': _int(parts[0]), 'total_mib': _int(parts[1]),
                 'used_mib': _int(parts[2]), 'free_mib': _int(parts[3]),
                 'util': _int(parts[4]), 'name': parts[5]}
        if gpu is None or entry['index'] == gpu:
            gpus.append(entry)
    raw['gpus'] = gpus
    return raw


def gpu_vram_procs(*, host: str = '', timeout: float = GPU_VRAM_TIMEOUT) -> dict:
    """Who holds the video memory: the processes with pid and weight at the current instant.

    Search: which processes hold the gpu, per-process video memory, who ate the gpu memory

    Args:
        host: the target in the `ssh_x` format; empty — own machine.
        timeout: the ceiling of seconds; exhausted — `code` = -1.

    Returns:
        {'code': rc, 'procs': [{'pid': int, 'used_mib': int, 'name': str}],
        'error': str}.

    ⚠ Processes from a container are visible **with the pid of their own sandbox**: to understand
    which container it is, the pid must be checked against `/proc/<pid>/cgroup` on the same
    host. A container with a passthrough without a pid namespace will not be shown at all.
    """
    query = (f'nvidia-smi --query-compute-apps={GPU_PROCS_QUERY} '
             '--format=csv,noheader,nounits')
    raw = _run(query, host, timeout)
    procs = []
    for line in (raw['output'] or '').splitlines():
        parts = [p.strip() for p in line.split(', ', 2)]
        if len(parts) < 3:
            continue
        procs.append({'pid': _int(parts[0]), 'used_mib': _int(parts[1]),
                      'name': parts[2]})
    raw['procs'] = procs
    return raw


# ── implementation details ──

def _run(query: str, host: str, timeout: float) -> dict:
    """A query to nvidia-smi: own subprocess or a trip through ssh_x."""
    if host:
        from clacoto_tools.ssh_.ssh_x import ssh_x
        return ssh_x(host, query, timeout=timeout)
    try:
        r = subprocess.run(query.split(), capture_output=True, text=True,
                           encoding='utf-8', errors='replace', timeout=timeout)
        return {'code': r.returncode, 'output': r.stdout, 'error': r.stderr}
    except FileNotFoundError:
        return {'code': -1, 'output': '',
                'error': 'nvidia-smi not found — there is no NVIDIA driver here'}
    except subprocess.TimeoutExpired:
        return {'code': -1, 'output': '',
                'error': f'nvidia-smi did not answer in {timeout:g} s'}


def _int(text: str) -> int:
    try:
        return int(text)
    except ValueError:
        return 0


if __name__ == '__main__':
    import argparse
    import json
    ap = argparse.ArgumentParser(
        description='the video memory state: --procs will show the holders; '
                    'the output — JSON.')
    ap.add_argument('--gpu', type=int, default=None, help='keep board N')
    ap.add_argument('--procs', action='store_true', help='the processes instead of the boards')
    ap.add_argument('--host', default='', help='the target in the ssh_x format')
    ap.add_argument('--timeout', type=float, default=GPU_VRAM_TIMEOUT)
    ns = ap.parse_args()
    if ns.procs:
        out = gpu_vram_procs(host=ns.host, timeout=ns.timeout)
    else:
        out = gpu_vram_stat(ns.gpu, host=ns.host, timeout=ns.timeout)
    print(json.dumps(out, ensure_ascii=False))
    raise SystemExit(0 if out['code'] == 0 else 1)