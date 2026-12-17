# The test-sandbox gate — a pytest run that does not go through the sandbox is held

> There is no `pre-test` event in Claude Code: for hooks a test run is an ordinary `Bash` launch,
> indistinguishable from `ls`. The gate stands at every `Bash`, looks at **the command's text** and
> wakes only on the pytest marks. A pytest run that does not go through the sandbox is held, and the
> right command is shown.

## 1. The order, not a list of functions

The gate answers in milliseconds — otherwise it will be removed together with the benefit: it does not
run the suite, does not look at the test code.

     a command without a pytest mark  → instant exit, silently
     a run through the wrapper        → code 0, the agent noticed nothing
     a run, opted out                 → code 0, the agent noticed nothing
     a run, released by the valve     → code 0, an `allow` answer naming the valve
     a run, not through the wrapper   → code 2, the command does not run, the right command in stderr

## 2. A "pytest run" is not a mention of pytest

The gate must tell a run apart from a mention. `pytest src/` runs the suite; `pip install pytest` or
`which pytest` only names the tool. Two regexes carry this:

* a pytest mark that is a **run**: `pytest` or `py.test` standing as a command word
  (`claude_hook_gate_test_sandbox_runs`);
* and not merely named by a verb before it (`install`, `show`, `which`, `cat`, … — the mention regex).

⚠ A command that both mentions and runs pytest (`pip install pytest && pytest src/`) is a run — the
mention regex only removes the runs that are nothing but a naming, so a false negative here is
harmless: the auto re-exec in `clacoto.tests_.tests_sandbox` still sandboxes the plain run.

## 3. The valve, in either of its two forms

Only the valve releases a held run (see `claude_hook_gate.md`):

    CLAUDE_GATE_TEST_SANDBOX_PASS=1 in the session environment        # the human's own setting
    CLAUDE_GATE_TEST_SANDBOX_PASS=1 pytest src/                       # the agent's one-pass prefix

⚠⚠ The prefix form is the one an agent can actually reach: the hook process inherits the Claude Code
process environment, not the command's, so the prefix never arrives through `os.environ` — the gate
reads it from the command text. A release by the valve is reported in the hook's `allow` output, so
the transcript shows the bypass; the environment form keeps its silent pass.

## Rakes

1. **Code `2`, not `1`**: for a hook one means "the hook itself broke", and the call passes with it —
   the remark will not reach the agent.
2. **A mark wider than needed** climbs into every second command; **narrower than needed** lets a test
   run leave unwarned. The marks are kept short and checkable.

## How to check

```bash
echo '{"tool_name":"Bash","tool_input":{"command":"pytest src/"}}' \
  | python3 hooks/claude_hook/gate/claude_hook_gate_test_sandbox.py        # exit 2, the right command in stderr
echo '{"tool_name":"Bash","tool_input":{"command":"ls"}}' \
  | python3 hooks/claude_hook/gate/claude_hook_gate_test_sandbox.py        # exit 0, silent
python3 -m pytest hooks/claude_hook/gate/claude_hook_gate_test_sandbox_test.py
```

## See also

* [`tests_sandbox.md`](../../tests_sandbox.md) — the sandbox itself.
* `hooks/claude_hook/gate/claude_hook_gate_test_sandbox.py` — the gate module.