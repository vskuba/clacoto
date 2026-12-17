"""
The gate before a test run: a pytest command that does not go through the sandbox is held, and the right command is shown.

Runs as a Claude Code hook, common to all projects, and by the same command — by hand:

    echo '{"tool_name":"Bash","tool_input":{"command":"pytest src/"}}' \\
      | python3 hooks/claude_hook/gate/claude_hook_gate_test_sandbox.py

## ⚠⚠ There is no `pre-test` event, so the gate stands on every `Bash`

A test run for Claude Code is an ordinary `Bash` run, in no way distinguishable from `ls`. So
"before a test" here comes out like this: the gate stands on every `Bash`, looks at the **command
text** and wakes only on the pytest marks. To everything else it answers instantly and silently.

⚠ Hence the price of a mistake in the marks: a mark wider than needed — the gate climbs into every
second command; narrower than needed — a test run leaves unwarned. The marks are kept short and
checkable: `claude_hook_gate_test_sandbox_runs` shows which one fired.

## What a "pytest run" is, and what is only a mention of pytest

The gate must tell a run apart from a mention. `pytest src/` runs the suite; `pip install pytest`
or `which pytest` only names the tool. The two regexes carry this:

* `claude_hook_gate_test_sandbox_runs` — a pytest mark that is a **run**: `pytest` or `py.test`
  standing as a command word (`(?<![\\w./-])(?:pytest|py\\.test)(?=\\s|$)`), and not merely named
  by a verb before it (`install`, `show`, `which`, … — `claude_hook_gate_test_sandbox_mention`).

⚠ A command that both mentions and runs pytest (`pip install pytest && pytest src/`) is a run —
the mention regex only removes the runs that are nothing but a naming, so a false negative here is
harmless: the auto re-exec in `clacoto.tests_.tests_sandbox` still sandboxes the plain run.

## How it answers

| Outcome | Code | What the agent sees |
|-------|-----|-----------------|
| not a pytest run | 0 | nothing |
| a run through the wrapper, or opted out | 0 | nothing |
| a run, released by the valve | 0 | an `allow` answer naming the valve — the transcript shows the bypass |
| a run, not through the wrapper | 2 | a report in stderr — and **the command does not run** |

Code `2` is the Claude Code contract: the call is cancelled, and stderr goes to the agent as a
note. Not `1`: a one for a hook means "the hook itself broke", and the call goes through.

## ⚠⚠ The gate can be bypassed, and this is deliberate

`CLAUDE_GATE_TEST_SANDBOX_PASS` lifts the check entirely, in either of two forms: set in the
environment of the session, or carried by the command itself as a leading `CLAUDE_GATE_TEST_SANDBOX_PASS=1`
on the run segment. A test can be urgent — a one-line check at three in the morning must not bump
into the order of functions. But the bypass is **visible**: it is written down here, it must be
named explicitly, and it does not happen by itself.

⚠ The other way out is the sandbox's own opt-out: prefix the run with `CLACOTO_TESTS_SANDBOX_OFF=1`
and the suite runs unsandboxed — the gate lets it through because the run names the opt-out.

⚠ What the gate does not do: it does not run the suite, does not look at the results, does not
choose the sandbox shape. It is obliged to answer in seconds — otherwise it will be taken down
together with its use.

Search: test sandbox gate pytest command, hold a pytest run outside the sandbox, show the wrapper command
"""
import re

HOOK = {'event': 'PreToolUse', 'matcher': 'Bash', 'kind': 'gate', 'budget_ms': 100,
        'valve': 'CLAUDE_GATE_TEST_SANDBOX_PASS'}

# The gate's own valve. ⚠ Long and its own: a short one will someday be set in the common
# environment, and the gate will go quiet forever, with no way to notice it.
CLAUDE_HOOK_GATE_TEST_SANDBOX_PASS = 'CLAUDE_GATE_TEST_SANDBOX_PASS'

# The sandbox wrapper a pytest run should go through, and the sandbox's own opt-out. A run that
# names either is let through: it already knows about the sandbox.
CLAUDE_HOOK_GATE_TEST_SANDBOX_WRAPPER = 'tests_sandbox'
CLAUDE_HOOK_GATE_TEST_SANDBOX_OFF = 'CLACOTO_TESTS_SANDBOX_OFF'

# A pytest mark that is a run: `pytest` or `py.test` as a command word — not part of a longer
# word (`mypytest`), and followed by whitespace or the end of the command.
_TESTS_SANDBOX_RUN_RE = re.compile(r'(?<![\w./-])(?:pytest|py\.test)(?=\s|$)')

# A pytest mark that is only a naming: a verb before the tool (`install pytest`, `show pytest`,
# `which pytest`, …). The run regex still matches these, so the mention regex is what removes the
# naming-only commands from the runs.
_TESTS_SANDBOX_MENTION_RE = re.compile(
    r'(?:install|requires?|needs?|adds?|download|freeze|show|lists?|search|find|grep|egrep|fgrep|'
    r'cat|less|more|which|whereis|locate|whats?|describe|help|doc|docs)'
    r'\s+(?:-{1,2}\S+\s+)*(?:[\w.+/"<>!=~:-]+\s+)*(?:pytest|py\.test)(?=\s|$)')


def claude_hook_gate_test_sandbox(event: dict) -> dict:
    """The gate's answer on the command about to run.

    Args:
        event: the hook input — `tool_input.command` is the command text.

    Returns:
        dict: a `deny` answer with the wrapper note on a held pytest run; `{}` — silent pass.

    Search: test sandbox gate hook answer, deny a pytest run with the wrapper command
    """
    data = event or {}
    command = (data.get('tool_input') or {}).get('command', '')
    verdict = claude_hook_gate_test_sandbox_check(command)

    if verdict['block']:
        return {'permissionDecision': 'deny',
                'permissionDecisionReason': claude_hook_gate_test_sandbox_format(verdict)}

    return {}


def claude_hook_gate_test_sandbox_check(command) -> dict:
    """Whether this command is a pytest run that should go through the sandbox.

    Args:
        command: the command text about to be run.

    Returns:
        dict: `{block, why}` — whether to hold the run, and the one-line reason. A run is held
        when it runs pytest and neither names the wrapper nor opts the sandbox out; everything
        else passes.

    ⚠ The valve is read on the whole command: `CLAUDE_GATE_TEST_SANDBOX_PASS=1 pytest src/`
    releases the run, an assignment in an argument position (`echo CLAUDE_GATE_TEST_SANDBOX_PASS=1`)
    does not — `claude_hook_gate_off` reads the command position only.

    Search: test sandbox check verdict block why, hold a pytest run outside the sandbox
    """
    from claude_hook.gate.claude_hook_gate import claude_hook_gate_off    # the plumbing: at call time

    text = str(command or '')

    if not claude_hook_gate_test_sandbox_runs(text):
        return {'block': False, 'why': 'not a pytest run'}

    if claude_hook_gate_off(CLAUDE_HOOK_GATE_TEST_SANDBOX_PASS, command=text):
        return {'block': False, 'why': f'released by {CLAUDE_HOOK_GATE_TEST_SANDBOX_PASS}'}

    if CLAUDE_HOOK_GATE_TEST_SANDBOX_WRAPPER in text:
        return {'block': False, 'why': 'goes through the sandbox wrapper'}

    if CLAUDE_HOOK_GATE_TEST_SANDBOX_OFF in text:
        return {'block': False, 'why': 'the sandbox is opted out'}

    return {'block': True, 'why': 'a pytest run outside the sandbox'}


def claude_hook_gate_test_sandbox_runs(command) -> bool:
    """Whether the command runs pytest — as opposed to only mentioning it.

    Args:
        command: the command text about to be run.

    Returns:
        bool: True when the text carries a pytest mark that is a run and not a naming.

    ⚠ The run mark is the command word itself; the mention mark is a verb before it. A command
    with both is a run — the mention only removes the naming-only commands.

    Search: test sandbox runs pytest detection, is this command a pytest run
    """
    text = str(command or '')

    return bool(_TESTS_SANDBOX_RUN_RE.search(text)) and not bool(_TESTS_SANDBOX_MENTION_RE.search(text))


def claude_hook_gate_test_sandbox_format(verdict) -> str:
    """The note for the agent: why the pytest run was held and what to run instead.

    Args:
        verdict: the verdict of `claude_hook_gate_test_sandbox_check`.

    Returns:
        str: the deny reason — the wrapper command to run, and the opt-out for one run.

    Search: test sandbox format deny reason, the wrapper command note for the agent
    """
    return (
        f'{verdict["why"]}. Run the suite through the sandbox wrapper — it gives the run a fresh '
        'HOME (the real home stays read-only) and re-executes the same arguments:\n'
        '\n'
        '    python -m clacoto.tests_.tests_sandbox -- <your pytest command>\n'
        '\n'
        f'To opt out for one run, prefix the command with {CLAUDE_HOOK_GATE_TEST_SANDBOX_OFF}=1.')


if __name__ == '__main__':
    import sys                                                      # noqa: E402 — stdlib, and only for the shim
    from pathlib import Path                                        # noqa: E402

    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))    # the layer root, when no launcher laid it
    import clacoto_path                                             # noqa: F401,E402 — lays src/, scripts/, hooks/ out
    clacoto_path.clacoto_path_demote(__file__)                      # this directory below the floors: the plumbing is a package

    from claude_hook.claude_hook import claude_hook_cli             # noqa: E402 — the pipe in, the answer out, the code

    raise SystemExit(claude_hook_cli(claude_hook_gate_test_sandbox, HOOK))