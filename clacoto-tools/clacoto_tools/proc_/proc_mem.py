"""The machine's memory as a whole: how much there is, how much is left, what is taken.

Search: machine memory as numbers, free memory without parsing free -h, what took the ram
Documentation: proc_mem

`free -h` is read by a human's eye, not by an agent: parsing its columns for every
procps version is a separate job, and the question is always the same: how much is
free **now** and can the next model be stuffed in. The answer lies in `/proc/meminfo`
in kilobytes and without columns — read in six lines, without a shell and without a
dependency on the utility's version.

The holder processes are half of `proc_top_mem`: this module answers "how much in
total", not "who".
"""

# The `/proc/meminfo` fields we take; the answer names are without memfs camelCase
# but recognizable: the same word as in the file, only with an underscore.
_PROC_MEM_FIELDS = {'MemTotal': 'mem_total', 'MemAvailable': 'mem_available',
                    'SwapTotal': 'swap_total', 'SwapFree': 'swap_free'}


def proc_mem_stat() -> dict:
    """A summary of the machine's memory from `/proc/meminfo`: total, available, used, swap.

    Search: how much RAM is left; how much free memory; how much memory the machine
    has; is there enough memory for the next task.

    Returns:
        {'mem_total': int, 'mem_available': int, 'mem_used': int,
        'swap_total': int, 'swap_free': int} — bytes; an empty dict means
        not Linux (the file does not exist on macOS). `mem_used` — total minus
        available, that is what is really taken from the work, not "not empty".

    ⚠ `MemAvailable`, not `MemFree`, is the free measure: page cache is handed over
    for the work, and "free" by `MemFree` frightens with a zero where half the
    machine is ready-to-return cached trifle.
    """
    out = {}
    try:
        with open('/proc/meminfo', 'r', encoding='utf-8') as handle:
            for line in handle:
                key, _, rest = line.partition(':')
                if key in _PROC_MEM_FIELDS:
                    out[_PROC_MEM_FIELDS[key]] = int(rest.split()[0]) * 1024
    except (OSError, ValueError, IndexError):
        return {}
    if 'mem_total' in out:
        out['mem_used'] = out['mem_total'] - out.get('mem_available', 0)
    return out


if __name__ == '__main__':
    import argparse
    import json
    ap = argparse.ArgumentParser(
        description='machine memory summary from /proc/meminfo; output is JSON.')
    ns = ap.parse_args()
    result = proc_mem_stat()
    print(json.dumps(result, ensure_ascii=False))
    raise SystemExit(0 if result else 1)