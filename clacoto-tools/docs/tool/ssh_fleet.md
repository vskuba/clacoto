# SSH Fleet — several machines at once and a file onto a target

> `ssh_x` can talk to one machine, but we ask the farm: "are they all alive?",
> "where does this container spin?", "put the config on both nodes". Building a loop
> over `ssh_x` by hand is possible, but a sequential walk of four nodes digs through
> timeouts one by one, and a file transfer is composed anew each time —
> and each time without `--chmod`, so the file lives with foreign rights.

## 1. The fleet: one command to all targets, in parallel

```python
from ssh_.ssh_fleet import ssh_fleet_run

r = ssh_fleet_run(['node-1', 'node-2'], 'uptime -p', timeout=25.0)
# {'node-1': {'code': 0, 'output': 'up 3 weeks...', 'error': ''},
#  'node-2': {'code': -1, 'output': '', 'error': 'ssh: ...'}}
```

The answer's key — **the target's string exactly as passed**; a node you did not
reach is not thrown out of the dictionary, it arrives as a `code: -1` record:
the fleet answers with a roster, not an exception — otherwise one dead machine
eats the live ones' answers. The parallelism ceiling is `SSH_FLEET_PARALLEL` (8):
more already looks like flooding sshd.

Values into the script — the same way as `ssh_x`: arguments through `args=`, the script
goes over stdin, quotes intact.

```bash
PYTHONPATH=. python3 -m clacoto_tools.ssh_.ssh_fleet node-1 node-2 'uptime -p'   # targets are repeatable
# positional; output JSON; the exit code — the number of nodes that answered non-zero
```

## 2. A file onto a target: `ssh_put` with rights in one trip

```python
from ssh_.ssh_put import ssh_put

ssh_put('local/unit.service', 'node-2', '/tmp/unit.service', mode='644')
```

It goes `rsync -a --`, where there is no `rsync` — `scp`; the target form is exactly `ssh_x`'s
(`[flag...] user@host`), one host per call. `mode` — octal
digits: with `rsync` it lives in `--chmod`, with `scp` it is appended with a separate
`chmod` trip. The answer — the same `{'code', 'output', 'error'}` form as the whole ssh layer's;
a timeout — `code: -1`, not an exception.

⚠️ `dest` on a foreign machine is just a string for the remote shell: a path with
spaces without quotes will drift apart. Escape it yourself, and better do not house spaces
where they are not asked for.

## Pitfalls

1. **One dead target is not an exception but a record** with `code: -1`: the fleet
   is obliged to answer about each one; silence about a node is worse than lying about a node.
2. **The dictionary key is the target's string as passed**: `'user@host'` and `'alias'`
   for one node are two keys, and a "did they all answer" check by name will drift
   apart from the target list.
3. **`ssh_put` does not roll out directories recursively despite `rsync -a`** — we do not put
   a ban on this: a directory onto a target is also `rsync`, but a content
   reconciliation is already a bigger task. For now — files.
4. **Rights between the transfer and `chmod`**: on fallback to `scp` the file lives briefly with its own
   (the umask mask). For a public `/tmp` file that is seconds, for a secret — a reason not to carry
   a secret through `scp` at all.
5. **`ssh_x` is the fleet's transport**, and its silence on warnings
   (`Warning: Permanently added`) spreads here too: the first meeting
   with a new node will not ask for confirmation — the key's known-ness is decided by
   `ssh_config`, not this layer.
