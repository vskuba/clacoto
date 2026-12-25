# Shared-temp gate — refuse a delete that sweeps other sessions' test roots

> `/tmp` is one directory for every session on the machine, and its top level holds live
> test roots. This `PreToolUse` gate reads a `Bash` command as argv and refuses a delete of
> the shared temp family; it never deletes anything itself.

Search: shared temp gate, delete test roots, /tmp family delete, temp scratch gate

## 1. Purpose

`src/clacoto/hook_/claude_hook/gate/claude_hook_gate_shared_tmp.py` protects the shared temp roots
from a cleanup that reaches another session's live runs. The families are
`clacoto-tests-sandbox-*` and `pytest-of-*`; the roots are `/tmp`, `/var/tmp` and the
machine's `tempfile.gettempdir()`. The gate shows the session's own scratch instead of
sweeping the shared one. Its note is a
widget (`claude_hook_gate_shared_tmp_widget`) drawn plain by `widget_plain`.

## 2. Commands

```bash
PYTHONPATH=src:hooks:. python3 -m pytest src/clacoto/hook_/claude_hook/gate/claude_hook_gate_shared_tmp_test.py
echo '{"tool_name":"Bash","tool_input":{"command":"rm -rf /tmp/clacoto-tests-sandbox-*"}}' | PYTHONPATH=src:hooks:. python3 src/clacoto/hook_/claude_hook/gate/claude_hook_gate_shared_tmp.py
```

On the hook card: event `PreToolUse`, matcher `Bash`, 100 ms, valve
`CLAUDE_GATE_SHARED_TMP_PASS`.

## 3. How it works

### 3.1 A delete is an argv fact

The command is read through `claude_hook_argv_split` from
`src/clacoto/hook_/claude_hook/claude_hook_argv.py`: heredoc bodies are cut, segments are
split on shell separators with quotes honoured, and the program word skips options,
assignments, redirections and launchers. A delete is `rm`, `rmdir` or `unlink`; `find`
with `-delete` or `-exec`; a shell's `-c` text; or interpreter `-c` code containing
`shutil.rmtree`, `os.remove`, `os.unlink` or `os.rmdir`. A mention in `echo`, a comment, a
grep pattern or a heredoc body is not a delete.

### 3.2 What counts as shared

A target is expanded from any `$VAR` or `${VAR}` in the hook environment and from `~`, then
judged against the session's own scratch and the shared roots. The own scratch is `TMPDIR`,
`TEMP` or `TMP` of the hook environment plus the `temp_scratch` hook extension answer for
this `session_id`; any name at any depth under an own root is free. The shared roots are
`/tmp`, `/var/tmp` and the machine temp root.

Refused under a shared root: the root itself; any path component starting a family name;
a glob in the first component (`/tmp/*`, `/var/tmp/build*`); the scratchpad root
`claude-<uid>` itself. A file under `claude-<uid>/` such as `claude-<uid>/x` is allowed
unless a path component is a family name. A literal ordinary path such as `/tmp/my-build`
is allowed. `find /tmp -name 'clacoto-tests-sandbox-*' -delete` is refused as a family
sweep.

### 3.3 What the refusal says

The reason starts `a delete of shared temp dirs of other sessions: <paths>.` and explains
that the shared temp roots hold live run roots (`clacoto-tests-sandbox-*`, `pytest-of-*`),
names the incident, and says `Instead, <where>.` The where line is either
`clean only inside your own scratch — <scratch[0]>` or
`give the run its own scratch first (\`TMPDIR=$(mktemp -d)\`), write temp files there, and clean only there`.
It ends with the valve instruction
`To run the command once anyway, prefix it with CLAUDE_GATE_SHARED_TMP_PASS=1.`

The valve is read in both forms: the environment or a leading assignment on the command.
The gate returns `{'permissionDecision': 'deny', 'permissionDecisionReason': ...}` on a
block. The shared valve and memory policy are in
[`claude_hook_gate.md`](claude_hook_gate.md).

## 4. Known problems

- Targets arriving through stdin (`xargs rm < list`), a script file (`bash cleanup.sh`) or
  a variable whose value is not in the hook environment are invisible.
- A family name under the scratchpad is refused even when the path also looks like a
  personal scratch file, because the family check runs first.
- A literal path outside a family is allowed; the gate does not look inside ordinary work.
- The environment roots are read from the hook process, not from the command's future
  environment.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          1a5fea1b
claude_hook_gate_shared_tmp 8c3a0323
-->
