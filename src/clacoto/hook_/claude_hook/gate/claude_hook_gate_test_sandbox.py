"""
The gate before a test run: a pytest command that does not go through the sandbox is held, and the right command is shown.

Runs as a Claude Code hook, common to all projects, and by the same command — by hand:

    echo '{"tool_name":"Bash","tool_input":{"command":"pytest src/"}}' \\
      | python3 src/clacoto/hook_/claude_hook/gate/claude_hook_gate_test_sandbox.py

## ⚠⚠ There is no `pre-test` event, so the gate stands on every `Bash`

A test run for Claude Code is an ordinary `Bash` run, in no way distinguishable from `ls`. So
"before a test" here comes out like this: the gate stands on every `Bash`, looks at the **command
text** and wakes only on the pytest marks. To everything else it answers instantly and silently.

⚠ Hence the price of a mistake in the marks: a mark wider than needed — the gate climbs into every
second command; narrower than needed — a test run leaves unwarned. The marks are kept short and
checkable: `claude_hook_gate_test_sandbox_runs` shows which one fired.

## What a "pytest run" is, and what is only a mention of pytest

The gate must tell a run apart from a mention, and it does it on the **argv words**, not on
substrings. The command is cut into segments on the shell separators (`;`, `&&`, `||`, `|`, `&`,
newlines), each segment is tokenized with quotes honoured, and the first word that is neither an
option, an assignment, a redirection, nor a launcher is the program. pytest is a run when it is
that program word — `pytest src/`, `FOO=1 pytest`, `cd repo && pytest -q`,
`systemd-run -q python -m pytest` (launchers are translucent, their options and
`NAME=value` settings skipped) — or when an interpreter (`python`, `python3.12`, `pypy3`, …)
carries `-m pytest`, or a shell's `-c` text does.

Everything else is a mention: `pip install pytest`, `which pytest`, `pip freeze | grep pytest`,
`mypytest src/` (a longer word, not pytest), a heredoc body (`cat <<'EOF'` with `pytest -q`
inside — data, not a command), a grep pattern (`git log --grep=pytest`, `rg pytest .`), a comment
(`# pytest runs tests`). A command that both mentions and runs pytest (`pip install pytest &&
pytest src/`) is a run — the segments judge for themselves.

⚠ The misses are cheap: a false negative is harmless — the auto re-exec in
`clacoto_tools.tests_.tests_sandbox` still sandboxes a plain pytest run. A false hold is the expensive
side: the gate would climb into commands that never run the suite.

## How it answers

| Outcome | Code | What the agent sees |
|-------|-----|-----------------|
| not a pytest run | 0 | nothing |
| a run through the wrapper, or opted out | 0 | nothing |
| a run, released by the valve | 0 | nothing — the valve is seen only in the command itself |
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
Documentation: claude_hook_gate_test_sandbox
"""

HOOK = {'event': 'PreToolUse', 'matcher': 'Bash', 'kind': 'gate', 'budget_ms': 100,
        'valve': 'CLAUDE_GATE_TEST_SANDBOX_PASS'}

# The gate's own valve. ⚠ Long and its own: a short one will someday be set in the common
# environment, and the gate will go quiet forever, with no way to notice it.
CLAUDE_HOOK_GATE_TEST_SANDBOX_PASS = 'CLAUDE_GATE_TEST_SANDBOX_PASS'

# The sandbox wrapper a pytest run should go through, and the sandbox's own opt-out. A run that
# names either is let through: it already knows about the sandbox.
CLAUDE_HOOK_GATE_TEST_SANDBOX_WRAPPER = 'tests_sandbox'
CLAUDE_HOOK_GATE_TEST_SANDBOX_OFF = 'CLACOTO_TESTS_SANDBOX_OFF'

# The program words that are a pytest run, matched as whole argv words: `mypytest` is not among
# them. A run is pytest standing as the program of a command segment (see `_tests_sandbox_program`).
_TESTS_SANDBOX_PYTEST_WORDS = frozenset({'pytest', 'py.test'})

# The argv reading — segments, words, the program word, shells and interpreters — is shared with
# the sibling gates in `clacoto.hook_.claude_hook.claude_hook_argv`; this module keeps only what is pytest's own.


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
        from clacoto.clacoto.clacoto_hook_widgets import clacoto_hook_widgets_stage
        from clacoto.hook_.claude_hook.gate.claude_hook_gate_answer import claude_hook_gate_answer
        clacoto_hook_widgets_stage(__name__, verdict, claude_hook_gate_test_sandbox_widget(verdict).state)
        return claude_hook_gate_answer('PreToolUse', claude_hook_gate_test_sandbox_widget(verdict),
                                       claude_hook_gate_test_sandbox_format(verdict))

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
    from clacoto.hook_.claude_hook.gate.claude_hook_gate import claude_hook_gate_off    # the plumbing: at call time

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
        bool: True when a segment of the command has pytest as its program word, or an
        interpreter carrying `-m pytest`, or a shell whose `-c` text does.

    ⚠ pytest as an argv word, not a substring: `mypytest`, a heredoc body, a grep pattern and a
    comment are mentions, not runs. The misses are cheap — the auto re-exec in
    `clacoto_tools.tests_.tests_sandbox` still sandboxes a plain pytest run; a false hold is the
    expensive side.

    Search: test sandbox runs pytest detection, is this command a pytest run
    """
    from clacoto.hook_.claude_hook.claude_hook_argv import claude_hook_argv_split    # shared argv reading: at call time

    return any(_tests_sandbox_segment_runs(segment) for segment in claude_hook_argv_split(command))


def claude_hook_gate_test_sandbox_widget(verdict) -> 'Widget':
    """The sandbox note as the three-line message: `TESTS [STOPPED] "pytest"`.

    Search: test sandbox widget, three-line message, wrapper note look

    The person sees the three lines; the full note for the agent is the
    `_agent_widget` below. The widget modules are imported here, not at the
    top, so a silent gate imports no more than before.
    """
    from clacoto.hook_.claude_hook.gate.claude_hook_gate_answer import claude_hook_gate_answer_failure_widget
    from clacoto.widget_.widget import Widget
    from clacoto.widget_.widget_message import widget_message

    verdict = verdict or {}
    if verdict.get('func'):
        return claude_hook_gate_answer_failure_widget(verdict)
    if not verdict.get('block'):
        return Widget(state='silent', parts=())
    return widget_message('TESTS', 'STOPPED', 'bad', 'pytest',
                          'the run is outside the sandbox',
                          'python -m clacoto_tools.tests_.tests_sandbox -- pytest …',
                          state='plain')


def claude_hook_gate_test_sandbox_format(verdict) -> str:
    """The note for the agent: why the pytest run was held and what to run instead, drawn plain.

    Args:
        verdict: the verdict of `claude_hook_gate_test_sandbox_check`.

    Returns:
        str: the deny reason — the wrapper command to run, and the opt-out for one run.

    Search: test sandbox format deny reason, the wrapper command note for the agent
    """
    from clacoto.widget_.widget_plain import widget_plain    # the draw: at call time

    return widget_plain(_claude_hook_gate_test_sandbox_agent_widget(verdict))


def _claude_hook_gate_test_sandbox_agent_widget(verdict) -> 'Widget':
    """The sandbox note as the agent's text: the warning, the wrapper command, and the opt-out.

    The wording is the one the note always carried, drawn plain by `*_format`.
    """
    from clacoto.widget_.widget import Command, Gap, Text, Widget

    verdict = verdict or {}
    if verdict.get('func'):
        from clacoto.clacoto.clacoto_hook_widgets import clacoto_hook_widgets_failure_format
        return Widget(state='failure', parts=[Text(text=clacoto_hook_widgets_failure_format(verdict))])
    if not verdict.get('block'):
        return Widget(state='silent', parts=())
    return Widget(state='plain', parts=[
        Text(text=f'{verdict["why"]}. Run the suite through the sandbox wrapper — it gives the run a fresh '
                  'HOME (the real home stays read-only) and re-executes the same arguments:'),
        Gap(),
        Command(text='python -m clacoto_tools.tests_.tests_sandbox -- <your pytest command>'),
        Gap(),
        Text(text=f'To opt out for one run, prefix the command with {CLAUDE_HOOK_GATE_TEST_SANDBOX_OFF}=1.'),
    ])


def _tests_sandbox_segment_runs(segment) -> bool:
    """One command segment: pytest as the program word, an interpreter with `-m pytest`, or a shell with `-c`."""
    words = _tests_sandbox_words(segment)

    if '--' in words:
        # A bare `--` ends the options: what stands after it is a command of its own — the
        # sandbox wrapper `python -m clacoto_tools.tests_.tests_sandbox -- pytest src/` carries the
        # pytest run behind it, and the wrapper command itself is no run.
        i = words.index('--')
        return (_tests_sandbox_words_run(words[:i]) or _tests_sandbox_words_run(words[i + 1:]))

    return _tests_sandbox_words_run(words)


def _tests_sandbox_words_run(words) -> bool:
    """Whether these words carry pytest as the program word — or an interpreter with `-m pytest`, or a shell with `-c`."""
    from clacoto.hook_.claude_hook.claude_hook_argv import (  # shared argv reading: at call time
        claude_hook_argv_c_texts, claude_hook_argv_is_interpreter, claude_hook_argv_is_shell)

    program = _tests_sandbox_program(words)

    if not program:
        return False
    base = program.rsplit('/', 1)[-1]

    if base in _TESTS_SANDBOX_PYTEST_WORDS:
        return True
    if claude_hook_argv_is_interpreter(base):
        return any(one == '-m' and i + 1 < len(words)
                   and words[i + 1].rsplit('/', 1)[-1] in _TESTS_SANDBOX_PYTEST_WORDS
                   for i, one in enumerate(words))
    if claude_hook_argv_is_shell(base):
        return any(_tests_sandbox_segment_runs(text) for text in claude_hook_argv_c_texts(words))
    return False


def _tests_sandbox_program(words) -> str:
    """The program word of a segment: the first word that is not an option, an assignment, a redirection, or a launcher."""
    from clacoto.hook_.claude_hook.claude_hook_argv import claude_hook_argv_program    # shared argv reading: at call time

    return claude_hook_argv_program(words)


def _tests_sandbox_words(segment) -> list:
    """The words of a segment with quotes honoured: `'a b'` is one word `a b`, `\"pytest\"` is one word `pytest`."""
    from clacoto.hook_.claude_hook.claude_hook_argv import claude_hook_argv_words    # shared argv reading: at call time

    return claude_hook_argv_words(segment)


if __name__ == '__main__':
    import sys                                                      # noqa: E402 — stdlib, and only for the shim
    from pathlib import Path                                        # noqa: E402

    import os                                                      # noqa: E402 — stdlib, and only for the shim
    if __package__ in (None, ''):         # started by its path: lay the floors of the checkout
        layer_root = str(Path(__file__).resolve().parents[5])
        sys.path.insert(0, layer_root)    # the layer root, when no launcher laid it
        sys.path.insert(0, layer_root + '/src')    # the core package floor
        sys.path.insert(0, layer_root + '/scripts')    # the plugin package floor
        os.environ.setdefault('CLACOTO_PATH_ROOT', layer_root)         # the base root around the installed tools
    import clacoto_tools.path                                             # noqa: F401,E402 — lays src/, scripts/, hooks/ out
    clacoto_tools.path.clacoto_path_demote(__file__)                      # this directory below the floors: the plumbing is a package

    from clacoto.hook_.claude_hook.claude_hook import claude_hook_cli             # noqa: E402 — the pipe in, the answer out, the code

    raise SystemExit(claude_hook_cli(claude_hook_gate_test_sandbox, HOOK))