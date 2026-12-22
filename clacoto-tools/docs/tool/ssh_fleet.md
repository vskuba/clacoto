# SSH Fleet — several machines at once and a file onto a target

> Run one script on many hosts in parallel and put a file on a target with permissions in one trip.

Search: run command on several hosts in parallel, ssh fleet answer per host, upload file with chmod over ssh, rsync fallback scp, ssh target string key

## 1. What it is for

`ssh_x` talks to one machine. The fleet asks the farm: are they all alive, where does this
container run, put the config on both nodes. A hand-written loop over `ssh_x` digs through
timeouts one by one, and a file transfer composed anew each time often forgets the mode, so the
file lives with foreign rights.

## 2. Commands

```bash
PYTHONPATH=clacoto-tools python -m clacoto_tools.ssh_.ssh_fleet node-1 node-2 'uptime -p'
PYTHONPATH=clacoto-tools python -m clacoto_tools.ssh_.ssh_put local/unit.service node-2 /tmp/unit.service --mode 644
PYTHONPATH=clacoto-tools python -m clacoto_tools.ssh_.ssh_x node-1 'uptime -p' --timeout 25
```

`ssh_fleet` takes repeatable hosts and a script; `-` reads the script from stdin. `--container`
runs inside a stack container on each host; `--var NAME=value` exports at the top of the script
(a value starting with `$` is read from the local environment). `--timeout` is per host.
`ssh_put` takes `--mode` and `--timeout`.

## 3. The fleet: one command to all targets, in parallel

```python
from clacoto_tools.ssh_.ssh_fleet import ssh_fleet_run

r = ssh_fleet_run(['node-1', 'node-2'], 'uptime -p', timeout=25.0)
# {'node-1': {'code': 0, 'output': 'up 3 weeks...', 'error': ''},
#  'node-2': {'code': 255, 'output': '', 'error': 'ssh: ...'}}
```

The answer's key is the target's string exactly as passed. A node that was not reached is not
dropped; it arrives as a record with ssh's own nonzero code (often 255), while a timeout or a
missing ssh gives `code: -1`. The fleet answers with a roster, not an exception, otherwise one
dead machine eats the live ones' answers. The parallelism ceiling is `SSH_FLEET_PARALLEL` (8);
more already looks like flooding sshd.

Values go through `args=`, and the script goes over stdin, so quotes stay intact.

## 4. A file onto a target: ssh_put with rights in one trip

```python
from clacoto_tools.ssh_.ssh_put import ssh_put

ssh_put('local/unit.service', 'node-2', '/tmp/unit.service', mode='644')
```

The transfer uses `rsync -a --`; the target's ssh flags are passed to rsync as its transport
command (`-e 'ssh -i key -p 2222'`), never as rsync flags. If the local `rsync` binary is missing,
or if rsync exits 127/12 with "command not found" (rsync absent on the remote side), it falls back
to `scp`; no other rsync failure falls back. `scp` receives the same ssh flags as its own options,
with the ssh port flag `-p` translated to scp's `-P`. The target form is parsed like `ssh_x`'s:
flags and key in one string, one host per call. `mode` is octal digits and is set by a separate
`chmod` trip over `ssh_x` after the transfer, whichever transport moved the file. One timeout
deadline covers both the transfer and the permissions, so the second trip gets only the time left;
a timeout is `code: -1`, not an exception. The answer is the same `{'code', 'output', 'error'}`
form as the ssh layer.

## 5. Worked example

Check every node's uptime, then put a unit file on one node:

```python
from clacoto_tools.ssh_.ssh_fleet import ssh_fleet_run
from clacoto_tools.ssh_.ssh_put import ssh_put

answers = ssh_fleet_run(['node-1', 'node-2'], 'uptime -p')
print({target: row['code'] for target, row in answers.items()})
print(ssh_put('local/unit.service', 'node-2', '/tmp/unit.service', mode='644'))
```

A record with a nonzero code marks a host that did not finish: a timeout or missing ssh is `-1`,
ssh's own connection failure is its exit code (often 255), and a script that exits nonzero keeps
that code. The fleet CLI exits with the number of nonzero records. The file transfer returns its
own code and output.

## 6. Pitfalls

- One dead target is a record with its code (often 255), not an exception; a timeout or missing
  ssh is `code: -1`. The fleet must answer about each target; silence about a node is worse than a
  record.
- The dictionary key is the target string as passed. `user@host` and an alias for the same node
  are two keys; a "did they all answer" check must use the target list.
- `ssh_put` is meant for one file; a directory is not a supported input (the `scp` fallback has
  no `-r`).
- The file briefly lives with whatever mode the transport gave it (`rsync -a` preserves the
  source mode) until the separate `chmod` trip. Do not carry a secret without accounting for that
  window.
- `ssh_put` sends the target's flags to rsync's transport command and to scp as options; the
  port flag is `-p` for ssh/rsync and `-P` for scp. A target with `-i key` is safe with both
  transports.
- `ssh_x` is the fleet's transport, and its warning silence (`Warning: Permanently added`) spreads
  here. A new node is not confirmed interactively; key trust comes from `ssh_config`.
- A `dest` path is a string for the remote shell. Spaces need quoting; better avoid spaces.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          c61e7f1b
ssh_fleet     23f187fd
ssh_put       506cddd9
ssh_x         4c3994b3
-->
