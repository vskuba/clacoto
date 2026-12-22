# GPU — video memory: how much, free or not, held by whom

> "Will the model fit" and "who ate all the memory" are one probe, but `nvidia-smi`
> answers with a table with units and hides the processes in a separate
> query `--query-compute-apps`, which one forgets while debugging.
> Both halves live in `clacoto_tools/gpu/gpu_vram.py`: numbers as numbers, processes as processes.

Search: video memory right now, will the model fit into vram, who holds gpu memory, nvidia-smi processes and free memory

## 1. Purpose

Report GPU video memory, what is free and which processes hold it.

## 2. Commands

```bash
PYTHONPATH=. python3 -m clacoto_tools.gpu.gpu_vram                # JSON per board
PYTHONPATH=. python3 -m clacoto_tools.gpu.gpu_vram --procs --host node-2
```

The CLI prints JSON and exits 0 when `code` is 0, 1 otherwise.

## 3. How it works

### 3.1 Boards

```python
from clacoto_tools.gpu.gpu_vram import gpu_vram_stat

g = gpu_vram_stat()                    # all boards of one's machine
# {'code': 0, 'gpus': [{'index': 0, 'total_mib': 8188, 'used_mib': 3921,
#    'free_mib': 3888, 'util': 0, 'name': 'NVIDIA GeForce RTX 4060...'}], 'error': ''}
g = gpu_vram_stat(0, host='node-2')    # one board, remotely via ssh_x
```

`gpu=` keeps a board by number; the fields are MiB, as the driver gives them,
there is deliberately no conversion to bytes (the driver has a different unit, and
inventing it breeds drift).

### 3.2 Holders

```python
from clacoto_tools.gpu.gpu_vram import gpu_vram_procs

p = gpu_vram_procs()
# {'code': 0, 'procs': [{'pid': 3143934, 'used_mib': 60897,
#    'name': '/path/bin/llama-server'}], 'error': ''}
```

A snapshot of the current instant: between two calls a holder could have changed; this
is not a watcher, but the question "right now".

```bash
PYTHONPATH=. python3 -m clacoto_tools.gpu.gpu_vram                # JSON per board
PYTHONPATH=. python3 -m clacoto_tools.gpu.gpu_vram --procs --host node-2
```

## 4. Known problems

1. **GB10 (a unified memory pool) gives zeros per board**: `total/used/free` —
   not "empty" but "the driver does not show" (`--query-gpu` is silent about a unified
   pool). The holders' live weights — `gpu_vram_procs`, how much in the whole
   pool — `clacoto_tools/proc_/proc_mem.py`. Verified on a live GB10: the boards — zeros,
   the llama process — 59 GiB as if nothing had happened.
2. **The model name may contain commas**, so in the query it goes last
   and is split with `maxsplit`: a greedy `split(',')` would cut "RTX 4090, Lite".
3. **Processes from a container are visible with their sandbox pid**: to understand
   which container it is, the pid is matched against `/proc/<pid>/cgroup` on the same host;
   a container without its own pid namespace will not be shown at all.
4. **No driver — not a crash but `code: -1`** with "nvidia-smi not found":
   on a machine without a GPU the probe answers with the fact of absence, not a traceback.
5. **`free` here is "free per the driver"**, not "allocatable":
   pool fragmentation and other contexts' reservations are not in this number.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          e613ce86
gpu_vram      36b25972
-->
