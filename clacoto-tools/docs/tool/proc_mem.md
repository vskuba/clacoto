# The machine's memory — from /proc without parsing the columns of free

> Read memory summary, top resident holders, and processes from `/proc` in bytes, without parsing procps columns.

Search: memory summary from proc, top memory processes, process list without ps, kill process on port, machine memory available

## 1. What it is for

`free -h` and `ps aux` are written for eyes: a column layout per procps version is a separate
parsing job. What is always asked is how much is free right now and who holds it. The answer lies
in `/proc/meminfo`, `/proc/<pid>/statm`, and `/proc/<pid>/stat`, in bytes, without columns and
without a dependency on the utility version.

## 2. Commands

```bash
PYTHONPATH=clacoto-tools python -m clacoto_tools.proc_.proc_mem
PYTHONPATH=clacoto-tools python -m clacoto_tools.proc_.proc_top -n 5
PYTHONPATH=clacoto-tools python -m clacoto_tools.proc_.proc_ps list --limit 20
PYTHONPATH=clacoto-tools python -m clacoto_tools.proc_.proc_ps find --pattern uvicorn
PYTHONPATH=clacoto-tools python -m clacoto_tools.proc_.proc_ps ports --port 8790
PYTHONPATH=clacoto-tools python -m clacoto_tools.proc_.proc_ps kill --port 8790
```

`proc_ps` subcommands are `list`, `find`, `stat`, `tree`, `ports`, and `kill`. `kill` prints the
targets by default; add `--now` to send the signal. `--root` points at another proc filesystem.

## 3. The summary

```python
from clacoto_tools.proc_.proc_mem import proc_mem_stat

m = proc_mem_stat()
# {'mem_total': ..., 'mem_available': ..., 'mem_used': ...,
#  'swap_total': ..., 'swap_free': ...}   # bytes
```

`mem_used` is total minus **available**: what is really taken from the work. An empty dictionary
means this is not Linux; `/proc` does not exist on macOS, and that is an answer, not an error.

## 4. The holders: proc_top_mem

```python
from clacoto_tools.proc_.proc_top import proc_top_mem

top = proc_top_mem(10)
# [{'pid': 1339689, 'name': 'python', 'rss': 4832464896}, ...]  # descending
```

The name is `comm`, truncated to 15 characters by the kernel. The weight is RSS in bytes. A
process that dies between listing and reading `statm` is skipped, not fatal to the walk.

## 5. Worked example

Find what holds a port, then see the heaviest processes:

```bash
PYTHONPATH=clacoto-tools python -m clacoto_tools.proc_.proc_ps ports --port 8790
PYTHONPATH=clacoto-tools python -m clacoto_tools.proc_.proc_top -n 5
```

`ports` resolves the listening socket to a pid and command. `kill` with the same port prints the
target; only `--now` sends the signal.

## 6. Pitfalls

- The free measure is `MemAvailable`, not `MemFree`. Page cache is given back for the work, and
  `MemFree` can look near zero while half the machine is reclaimable cache.
- RSS counts shared pages for every owner. Library megabytes are added to everyone who maps them,
  and the top's sum is larger than the machine's memory. The unique weight is `smaps_rollup`, and
  it is expensive on every pass.
- `comm` is the process name, not the command line. Uvicorn workers all look like `python`; tell
  them apart by pid and `cmdline`.
- The page size is asked of the kernel with `sysconf`, not remembered as a number.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          a44fbfc2
proc_mem      4b290128  unverified
proc_ps       57bf884c  unverified
proc_top      bd3ab87e  unverified
-->
