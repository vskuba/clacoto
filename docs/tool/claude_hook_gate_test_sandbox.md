# Test-sandbox gate — hold a pytest run outside the sandbox

> There is no `pre-test` event. This `PreToolUse` gate stands on every `Bash`, reads the
> command as argv, and holds a pytest run that neither names the sandbox wrapper nor opts
> out. The wrapper gives the run a fresh HOME; the real home stays read-only.

Search: test sandbox gate, pytest outside sandbox, sandbox wrapper command, pytest run detection

## 1. Purpose

`src/clacoto/hook_/claude_hook/gate/claude_hook_gate_test_sandbox.py` makes a plain pytest run go
through `python -m clacoto_tools.tests_.tests_sandbox`. The gate does not run the suite, does
not inspect results and does not choose the sandbox shape. It only recognises a run and
shows the wrapper command. A mention of pytest in a package name, a grep pattern, a comment
or a heredoc body is not a run. The note is a widget
(`claude_hook_gate_test_sandbox_widget`) drawn plain by `widget_plain`.

## 2. Commands

```bash
PYTHONPATH=src:hooks:. python3 -m pytest src/clacoto/hook_/claude_hook/gate/claude_hook_gate_test_sandbox_test.py
echo '{"tool_name":"Bash","tool_input":{"command":"pytest src/"}}' | PYTHONPATH=src:hooks:. python3 src/clacoto/hook_/claude_hook/gate/claude_hook_gate_test_sandbox.py
```

Card: `PreToolUse` on `Bash`, budget 100 ms, valve
`CLAUDE_GATE_TEST_SANDBOX_PASS`.

## 3. How it works

### 3.1 A run, not a mention

The command is split by `claude_hook_argv_split` into segments, each tokenized with quotes
honoured. `claude_hook_gate_test_sandbox_runs` is the predicate. pytest is a run when `pytest` or
`py.test` is the program word, when an interpreter (`python`, `python3.12`, `pypy3`, …)
carries `-m pytest`, or when a shell's
`-c` text does. A launcher (`systemd-run`, `sudo`, `env`, …) is translucent, so the
program after it is judged. If a segment contains `--`, both halves are checked as their
own commands. A command with several segments is a run if any segment runs pytest. A longer
word such as `mypytest` is not a run.

### 3.2 What passes

The gate checks in this order: not a pytest run; the valve
`CLAUDE_GATE_TEST_SANDBOX_PASS` in the environment or as a leading assignment on a segment;
the wrapper substring `tests_sandbox` anywhere in the command; the opt-out substring
`CLACOTO_TESTS_SANDBOX_OFF` anywhere in the command. The first matching case passes. A
valve release and the wrapper/opt-out cases return `{}` and print nothing.

The refusal is:

`a pytest run outside the sandbox. Run the suite through the sandbox wrapper — it gives the run a fresh HOME (the real home stays read-only) and re-executes the same arguments:`

then a code block with
`python -m clacoto_tools.tests_.tests_sandbox -- <your pytest command>`, then
`To opt out for one run, prefix the command with CLACOTO_TESTS_SANDBOX_OFF=1.`
A held run returns `{'permissionDecision': 'deny', 'permissionDecisionReason': ...}`.
The shared valve rules are in [`claude_hook_gate.md`](claude_hook_gate.md).

## 4. Known problems

- The wrapper and opt-out checks are substring searches over the whole command, not argv
  checks; a mention in a comment or string can pass a real run.
- A false negative is harmless because the sandbox re-executes a plain pytest; a false hold
  is the expensive side, so the parser stays narrow.
- The gate does not see a pytest started by a script file or a dynamically built command.
- See the sandbox itself in
  [`tests_sandbox.md`](../../clacoto-tools/docs/tool/tests_sandbox.md).

<!-- docs_lint:synced — written by docs_lint, do not edit
page          f1ec3d13
claude_hook_gate_test_sandbox 61b3ce02
-->
