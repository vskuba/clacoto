# Machine memory — from `/proc` without parsing `free`'s columns

> `free -h` and `ps aux` are written for the eye: columns per each procps
> version — a separate parsing job, and what is always asked is one thing: how much is free
> **now** and **who** holds it. The answer lies in `/proc/meminfo` and
> `/proc/<pid>/statm` — in kilobytes, without columns and without a dependency
> on the utility's version.

## 1. The summary

```python
from proc_.proc_mem import proc_mem_stat

m = proc_mem_stat()
# {'mem_total': 33353359360, 'mem_available': 3880071168, 'mem_used': 29473288192,
#  'swap_total': ..., 'swap_free': ...}      # bytes
```

`mem_used` — total minus **available**: what is really taken away from the work.
An empty dictionary — not Linux (on macOS there is no `/proc`), and that is an answer, not an error.

## 2. The holders: `proc_top_mem`

```python
from proc_.proc_top import proc_top_mem

top = proc_top_mem(10)
# [{'pid': 1339689, 'name': 'python', 'rss': 4832464896}, ...]  # by descending
```

The name — `comm` (15 characters, the kernel trims it), the weight — RSS in bytes. Between
the pid list and the `statm` read a process could have died — such a line is simply
skipped, and does not drop the walk.

```bash
PYTHONPATH=. python3 -m proc_.proc_mem             # the summary JSON
PYTHONPATH=. python3 -m proc_.proc_top -n 5        # the heaviest five
```

## Rakes

1. **The free measure is `MemAvailable`, not `MemFree`**: the page cache
   is given up for the work, and "free" by `MemFree` scares with a zero where
   half of the machine — cache-ready small stuff.
2. **RSS counts shared pages to every owner**: library megabytes
   are added to everyone who maps them, and the top's sum is bigger than the machine's memory.
   The unique weight — `smaps_rollup`, and it is expensive on every lap.
3. **`comm` is a process's name, not the command line**: uvicorn workers are all
   as one `python`/`uvicorn`; to tell them apart — only by pid and `cmdline`.
4. **The page size is asked of the kernel** (`sysconf`), not remembered as a number:
   on exotic builds it is not obliged to be a multiple of a megabyte.