# The machine's memory — from `/proc` without parsing the columns of `free`

> `free -h` and `ps aux` are written for eyes: a column per procps version is a separate
> parsing job, and what is always asked is one thing: how much is free
> **right now** and **who** holds it. The answer lies in `/proc/meminfo` and
> `/proc/<pid>/statm` — in kilobytes, without columns and without a dependency on the
> utility's version.

## 1. The summary

```python
from proc_.proc_mem import proc_mem_stat

m = proc_mem_stat()
# {'mem_total': 33353359360, 'mem_available': 3880071168, 'mem_used': 29473288192,
#  'swap_total': ..., 'swap_free': ...}      # bytes
```

`mem_used` — total minus **available**: what is really taken from the work.
An empty dictionary — not Linux (`/proc` does not exist on macOS), and this is an answer, not an error.

## 2. The holders: `proc_top_mem`

```python
from proc_.proc_top import proc_top_mem

top = proc_top_mem(10)
# [{'pid': 1339689, 'name': 'python', 'rss': 4832464896}, ...]  # descending
```

The name — `comm` (15 characters, the kernel truncates), the weight — RSS in bytes. Between
the pid list and the `statm` read a process may have died — such a line is simply
skipped, not crashing the walk.

```bash
PYTHONPATH=. python3 -m clacoto_tools.proc_.proc_mem             # the JSON summary
PYTHONPATH=. python3 -m clacoto_tools.proc_.proc_top -n 5        # the five heaviest
```

## Pitfalls

1. **The free measure is `MemAvailable`, not `MemFree`**: the page cache is
   given back for the work, and "free" by `MemFree` scares with a zero where half the
   machine is ready-to-hand cached change.
2. **RSS counts the shared pages to every owner**: the library megabytes
   are added to everyone who maps them, and the top's sum is bigger than the machine's memory.
   The unique weight — `smaps_rollup`, and it is expensive on every pass.
3. **`comm` is the process name, not the command line**: the uvicorn workers are all alike
   `python`/`uvicorn`; telling them apart — only by pid and `cmdline`.
4. **The page size is asked of the kernel** (`sysconf`), not remembered as a number:
   on exotic builds it is not obliged to be a multiple of a megabyte.
