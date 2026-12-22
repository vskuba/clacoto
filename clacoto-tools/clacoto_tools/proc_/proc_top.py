"""The machine's heavy processes: resident memory from `/proc`, without `ps`.

Search: who ate the memory right now, heaviest processes by resident memory, top memory consumers without ps
Documentation: proc_mem

The question "who ate the memory" after `proc_mem_stat` is the second half of the
same probe: the summary said there is little free, but not who is to blame.
`ps aux --sort=-rss` is no good for an agent either, just like `free`: columns for
every procps version are a separate parsing job, while `VmRSS` in `/proc/<pid>/statm`
is the second number of the line, read directly.

Standing next to `gpu_vram_procs` is deliberate, but it does not merge with it:
resident memory and video memory are different scales, a process may have both, and
mixing them into one output means multiplying the question "which bytes are these".
"""
import os

# The page accounting unit: ask the kernel instead of remembering the number — on
# exotic builds it is not required to be a multiple of a megabyte.
_PROC_PAGE = None


def proc_top_mem(limit: int = 10) -> list:
    """Name the resident-memory holder processes: the heavy ones first.

    Search: heaviest processes by resident memory, biggest memory holders sorted, top memory consumers on the machine

    Args:
        limit: how many processes to return.

    Returns:
        [{'pid': int, 'name': str, 'rss': int}] — bytes, descending; an empty
        list means not Linux.

    ⚠ `rss` counts **the full pages to each owner**: library megabytes are added to
    everyone who maps them, and the top's sum is more than the machine's memory.
    The unique weight is smaps, and it is expensive on every round.
    """
    page = _page_size()
    rows = []
    try:
        pids = [d for d in os.listdir('/proc') if d.isdigit()]
    except OSError:
        return []
    for pid in pids:
        try:
            with open(f'/proc/{pid}/statm', 'r', encoding='utf-8') as handle:
                rss = int(handle.read().split()[1]) * page
            with open(f'/proc/{pid}/comm', 'r', encoding='utf-8') as handle:
                name = handle.read().strip()
        except (OSError, IndexError, ValueError):
            continue
        rows.append({'pid': int(pid), 'name': name, 'rss': rss})
    rows.sort(key=lambda row: -row['rss'])
    return rows[:max(0, limit)]


# ── implementation details ──

def _page_size() -> int:
    global _PROC_PAGE
    if _PROC_PAGE is None:
        try:
            _PROC_PAGE = os.sysconf('SC_PAGE_SIZE')
        except (OSError, ValueError):
            _PROC_PAGE = 4096
    return _PROC_PAGE


if __name__ == '__main__':
    import argparse
    import json
    ap = argparse.ArgumentParser(
        description='resident-memory holder processes, the heavy ones first; '
                    'output is JSON.')
    ap.add_argument('-n', '--limit', type=int, default=10, help='how many processes')
    ns = ap.parse_args()
    rows = proc_top_mem(ns.limit)
    print(json.dumps(rows, ensure_ascii=False))
    raise SystemExit(0 if rows else 1)