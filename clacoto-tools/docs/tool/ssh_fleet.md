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
runs inside a stack container on each host; `--var NAME=value` exports at the top of the script.
`--timeout` is per host. `ssh_put` takes `--mode` and `--timeout`.

## 3. The fleet: one command to all targets, in parallel

```python
from clacoto_tools.ssh_.ssh_fleet import ssh_fleet_run

r = ssh_fleet_run(['node-1', 'node-2'], 'uptime -p', timeout=25.0)
# {'node-1': {'code': 0, 'output': 'up 3 weeks...', 'error': ''},
#  'node-2': {'code': -1, 'output': '', 'error': 'ssh: ...'}}
```

The answer's key is the target's string exactly as passed. A node that was not reached is not
dropped; it arrives as a `code: -1` record. The fleet answers with a roster, not an exception,
otherwise one dead machine eats the live ones' answers. The parallelism ceiling is
`SSH_FLEET_PARALLEL` (8); more already looks like flooding sshd.

Values go through `args=`, and the script goes over stdin, so quotes stay intact.

## 4. A file onto a target: ssh_put with rights in one trip

```python
from clacoto_tools.ssh_.ssh_put import ssh_put

ssh_put('local/unit.service', 'node-2', '/tmp/unit.service', mode='644')
```

The transfer uses `rsync -a --`; where there is no `rsync`, it falls back to `scp`. The target
form is exactly `ssh_x`'s: flags and key in one string, one host per call. `mode` is octal
digits and is set by a separate `chmod` trip over `ssh_x` after the transfer, whichever
transport moved the file. The answer is the same `{'code', 'output', 'error'}` form as the ssh
layer; a timeout is `code: -1`, not an exception.

## 5. Worked example

Check every node's uptime, then put a unit file on one node:

```python
from clacoto_tools.ssh_.ssh_fleet import ssh_fleet_run
from clacoto_tools.ssh_.ssh_put import ssh_put

answers = ssh_fleet_run(['node-1', 'node-2'], 'uptime -p')
print({target: row['code'] for target, row in answers.items()})
print(ssh_put('local/unit.service', 'node-2', '/tmp/unit.service', mode='644'))
```

A nonzero count of `code: -1` records names the unreachable targets. The file transfer returns
its own code and output.

## 6. Pitfalls

- One dead target is a record with `code: -1`, not an exception. The fleet must answer about each
  target; silence about a node is worse than a record.
- The dictionary key is the target string as passed. `user@host` and an alias for the same node
  are two keys; a "did they all answer" check must use the target list.
- `ssh_put` is meant for one file; a directory is not a supported input (the `scp` fallback has
  no `-r`).
- The file briefly lives with the umask mode between the transfer and the separate `chmod` trip,
  whichever transport moved it. Do not carry a secret without accounting for that window.
- `ssh_x` is the fleet's transport, and its warning silence (`Warning: Permanently added`) spreads
  here. A new node is not confirmed interactively; key trust comes from `ssh_config`.
- A `dest` path is a string for the remote shell. Spaces need quoting; better avoid spaces.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          8af7b9f3
ssh_fleet     23f187fd  unverified
ssh_put       634a837b  unverified
ssh_x         fd9f7fad  unverified
-->
