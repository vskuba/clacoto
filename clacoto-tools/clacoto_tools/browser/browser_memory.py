"""Memory measurement of the browser container.

Search: memory measurement of the browser container, container memory by chromium process, how much ram the browser uses
Documentation: browser_control

It is needed not for monitoring but to answer the single question the whole
endeavor depends on: what one live page actually costs. Design estimates
(30-80 MB per page, up to 200 MB for a heavy SPA) are estimates; the session limit
is set by measurement, not by them.

We count two different numbers, and confusing them is not allowed:
  * `container_mb` — what the kernel (cgroup) asks of the container. It is exactly this
    number that runs into `mem_limit` and kills the container on OOM.
  * `chromium_pss_mb` — what Chromium processes take, with shared memory
    divided fairly among them. RSS lies here by a factor of two and more: Chromium renderers
    share the same code and data, and RSS counts them whole for each.
"""

import psutil

# cgroup v2 and v1 live in different places; which one the system has, we learn by trying to read.
BROWSER_MEMORY_CGROUP_V2_USAGE = '/sys/fs/cgroup/memory.current'
BROWSER_MEMORY_CGROUP_V2_LIMIT = '/sys/fs/cgroup/memory.max'
BROWSER_MEMORY_CGROUP_V1_USAGE = '/sys/fs/cgroup/memory/memory.usage_in_bytes'
BROWSER_MEMORY_CGROUP_V1_LIMIT = '/sys/fs/cgroup/memory/memory.limit_in_bytes'

# Browser process names: full Chromium is `chrome`; the headless-shell
# usually baked into the image is `headless_shell`.
BROWSER_MEMORY_PROCESS_NAMES = ('chrome', 'headless_shell')


def browser_memory_stat() -> dict:
    """The container's memory and the breakdown by Chromium processes.

    Search: container memory and breakdown by process, chromium memory stats, browser memory usage
    """
    usage, limit = _cgroup_memory()
    chromium_pss, chromium_rss, count = _chromium_memory()

    stat = {
        'container_mb': _mb(usage),
        'container_limit_mb': _mb(limit),
        'chromium_pss_mb': _mb(chromium_pss),
        'chromium_rss_mb': _mb(chromium_rss),
        'chromium_processes': count,
    }
    return stat


def _cgroup_memory() -> tuple[int, int]:
    """(used, limit) in bytes. A limit of 0 means unset."""
    usage = _file_int(BROWSER_MEMORY_CGROUP_V2_USAGE)
    limit_raw = _file_str(BROWSER_MEMORY_CGROUP_V2_LIMIT)
    if usage:
        # v2 writes `max` instead of a number when there is no limit.
        limit = int(limit_raw) if limit_raw.isdigit() else 0
        return usage, limit

    usage = _file_int(BROWSER_MEMORY_CGROUP_V1_USAGE)
    limit = _file_int(BROWSER_MEMORY_CGROUP_V1_LIMIT)
    # v1 without a limit writes not zero but "almost the whole machine memory" — a number of order
    # 2^63. Handing it out as a limit makes no sense.
    if limit > (1 << 50):
        limit = 0
    return usage, limit


def _chromium_memory() -> tuple[int, int, int]:
    """(PSS, RSS, process count) over all browser processes."""
    pss_total = 0
    rss_total = 0
    count = 0

    for process in psutil.process_iter(['name']):
        name = (process.info.get('name') or '').lower()
        if not any(marker in name for marker in BROWSER_MEMORY_PROCESS_NAMES):
            continue
        try:
            info = process.memory_full_info()
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            # Chromium processes are born and die constantly (one tab — one
            # renderer): one vanished between the sweep and the readout is the norm, not a failure.
            continue

        count += 1
        rss_total += info.rss
        # PSS exists on Linux only; fall back to RSS just in case.
        pss_total += getattr(info, 'pss', info.rss)

    return pss_total, rss_total, count


def _file_int(path: str) -> int:
    value = _file_str(path)
    return int(value) if value.isdigit() else 0


def _file_str(path: str) -> str:
    try:
        with open(path) as f:
            return f.read().strip()
    except OSError:
        return ''


def _mb(value: int) -> float:
    return round(value / 1024 / 1024, 1)
