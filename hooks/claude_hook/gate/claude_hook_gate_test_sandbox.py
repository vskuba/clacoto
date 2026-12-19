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

The gate must tell a run apart from a mention, and it does it on the **argv words**, not on
substrings. The command is cut into segments on the shell separators (`;`, `&&`, `||`, `|`, `&`,
newlines), each segment is tokenized with quotes honoured, and the first word that is neither an
option, an assignment, a redirection, nor a launcher is the program. pytest is a run when it is
that program word — `pytest src/`, `FOO=1 pytest`, `cd repo && pytest -q`,
`systemd-run -q -p MemoryMax=3G python -m pytest` (launchers are translucent, their options and
`NAME=value` settings skipped) — or when an interpreter (`python`, `python3.12`, `pypy3`, …)
carries `-m pytest`, or a shell's `-c` text does.

Everything else is a mention: `pip install pytest`, `which pytest`, `pip freeze | grep pytest`,
`mypytest src/` (a longer word, not pytest), a heredoc body (`cat <<'EOF'` with `pytest -q`
inside — data, not a command), a grep pattern (`git log --grep=pytest`, `rg pytest .`), a comment
(`# pytest runs tests`). A command that both mentions and runs pytest (`pip install pytest &&
pytest src/`) is a run — the segments judge for themselves.

⚠ The misses are cheap: a false negative is harmless — the auto re-exec in
`clacoto.tests_.tests_sandbox` still sandboxes a plain pytest run. A false hold is the expensive
side: the gate would climb into commands that never run the suite.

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

# The program words that are a pytest run, matched as whole argv words: `mypytest` is not among
# them. A run is pytest standing as the program of a command segment (see `_tests_sandbox_program`).
_TESTS_SANDBOX_PYTEST_WORDS = frozenset({'pytest', 'py.test'})

# Translucent launchers: the program they run stands after them, with its own options and settings
# between — `systemd-run -q -p MemoryMax=3G python -m pytest` has `python` as its program.
_TESTS_SANDBOX_LAUNCHERS = frozenset({
    'command', 'doas', 'env', 'exec', 'nohup', 'nice', 'pkexec', 'sudo', 'stdbuf', 'systemd-run',
    'time', 'timeout', 'watch', 'xargs'})

# Shells that take a command text with `-c` (or a short cluster ending in `c`: `-lc`, `-ec`): the
# text inside is analyzed like the command itself.
_TESTS_SANDBOX_SHELLS = frozenset({'bash', 'csh', 'dash', 'fish', 'ksh', 'sh', 'tcsh', 'zsh'})

# An interpreter program that can carry `-m pytest`: `python`, `python3.12`, `pypy3`, …
_TESTS_SANDBOX_INTERPRETER_RE = re.compile(r'^(?:python|pypy)[\d.]*$', re.IGNORECASE)

# A leading assignment (`FOO=1`, the gate's own valve, a systemd-run `-p` property): a setting,
# never a program.
_TESTS_SANDBOX_ASSIGN_RE = re.compile(r'^[A-Za-z_][A-Za-z0-9_]*=')

# A heredoc — `<<TAG`, `<<'TAG'`, `<<"TAG"`, `<<-TAG`: the body up to the terminator line is data,
# not a command, and is cut out before the segments are read.
_TESTS_SANDBOX_HEREDOC_RE = re.compile(r"<<-?\s*['\"]?(\w+)['\"]?[\s\S]*?\n[ \t]*\1(?![\w-])")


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
        bool: True when a segment of the command has pytest as its program word, or an
        interpreter carrying `-m pytest`, or a shell whose `-c` text does.

    ⚠ pytest as an argv word, not a substring: `mypytest`, a heredoc body, a grep pattern and a
    comment are mentions, not runs. The misses are cheap — the auto re-exec in
    `clacoto.tests_.tests_sandbox` still sandboxes a plain pytest run; a false hold is the
    expensive side.

    Search: test sandbox runs pytest detection, is this command a pytest run
    """
    text = _TESTS_SANDBOX_HEREDOC_RE.sub(' ', str(command or ''))

    return any(_tests_sandbox_segment_runs(segment) for segment in re.split(r'[;|&\n]+', text))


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


def _tests_sandbox_segment_runs(segment) -> bool:
    """One command segment: pytest as the program word, an interpreter with `-m pytest`, or a shell with `-c`."""
    words = _tests_sandbox_words(segment)

    if '--' in words:
        # A bare `--` ends the options: what stands after it is a command of its own — the
        # sandbox wrapper `python -m clacoto.tests_.tests_sandbox -- pytest src/` carries the
        # pytest run behind it, and the wrapper command itself is no run.
        i = words.index('--')
        return (_tests_sandbox_words_run(words[:i]) or _tests_sandbox_words_run(words[i + 1:]))

    return _tests_sandbox_words_run(words)


def _tests_sandbox_words_run(words) -> bool:
    """Whether these words carry pytest as the program word — or an interpreter with `-m pytest`, or a shell with `-c`."""
    program = _tests_sandbox_program(words)

    if not program:
        return False
    base = program.rsplit('/', 1)[-1]

    if base in _TESTS_SANDBOX_PYTEST_WORDS:
        return True
    if _TESTS_SANDBOX_INTERPRETER_RE.match(base):
        return any(one == '-m' and i + 1 < len(words)
                   and words[i + 1].rsplit('/', 1)[-1] in _TESTS_SANDBOX_PYTEST_WORDS
                   for i, one in enumerate(words))
    if base in _TESTS_SANDBOX_SHELLS:
        return any((one == '-c' or (one.startswith('-') and one.endswith('c') and len(one) > 2))
                   and i + 1 < len(words) and _tests_sandbox_segment_runs(words[i + 1])
                   for i, one in enumerate(words))
    return False


def _tests_sandbox_program(words) -> str:
    """The program word of a segment: the first word that is not an option, an assignment, a redirection, or a launcher."""
    for word in words:
        if not word:
            continue
        if word.startswith('-') or word[0] in '<>' or word[0].isdigit():
            continue
        if _TESTS_SANDBOX_ASSIGN_RE.match(word):
            continue
        if word.rsplit('/', 1)[-1] in _TESTS_SANDBOX_LAUNCHERS:
            continue
        return word
    return ''


def _tests_sandbox_words(segment) -> list:
    """The words of a segment with quotes honoured: `'a b'` is one word `a b`, `\"pytest\"` is one word `pytest`."""
    words = []
    buf = []
    quote = ''
    i = 0

    while i < len(segment):
        char = segment[i]
        if quote:
            if char == quote:
                quote = ''
            elif quote == '"' and char == '\\' and i + 1 < len(segment):
                buf.append(segment[i + 1])
                i += 1
            else:
                buf.append(char)
        elif char in ('"', "'"):
            quote = char
        elif char == '\\' and i + 1 < len(segment):
            buf.append(segment[i + 1])
            i += 1
        elif char.isspace():
            if buf:
                words.append(''.join(buf))
                buf = []
        else:
            buf.append(char)
        i += 1

    if buf:
        words.append(''.join(buf))
    return words


if __name__ == '__main__':
    import sys                                                      # noqa: E402 — stdlib, and only for the shim
    from pathlib import Path                                        # noqa: E402

    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))    # the layer root, when no launcher laid it
    import clacoto_path                                             # noqa: F401,E402 — lays src/, scripts/, hooks/ out
    clacoto_path.clacoto_path_demote(__file__)                      # this directory below the floors: the plumbing is a package

    from claude_hook.claude_hook import claude_hook_cli             # noqa: E402 — the pipe in, the answer out, the code

    raise SystemExit(claude_hook_cli(claude_hook_gate_test_sandbox, HOOK))