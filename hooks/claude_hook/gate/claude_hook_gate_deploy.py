"""
The gate before a deploy: recognize the deploy command and not let it through with failed checks.

Runs as a Claude Code hook, common to all projects, and by the same command — by hand:

    echo '{"tool_name":"Bash","tool_input":{"command":"./deploy.sh"},"cwd":"."}' \\
      | python3 hooks/claude_hook/gate/claude_hook_gate_deploy.py

## ⚠⚠ There is no `pre_deploy` event in Claude Code, and this is a device, not a workaround

Hooks there hang on **their own** events: `PreToolUse`, `PostToolUse`,
`UserPromptSubmit`, `Stop` and the rest. A deploy for them is an ordinary `Bash` run,
in no way distinguishable from `ls`. So "before a deploy" here comes out like this:
the gate stands on every `Bash`, looks at the **command text** and wakes only on
the deploy marks (`CLAUDE_HOOK_GATE_DEPLOY_MARKS`). To everything else it answers instantly
and silently.

⚠ Hence the price of a mistake in the marks: a mark wider than needed — the gate climbs into every
second command; narrower than needed — the deploy leaves unchecked. The list is kept
short and checkable: `claude_hook_gate_deploy_marks` shows which one fired.

## How it answers

| Outcome | Code | What the agent sees |
|-------|-----|-----------------|
| not a deploy | 0 | nothing |
| a deploy, the checks are clean | 0 | nothing |
| a deploy, there is a `stop` | 2 | a report in stderr — and **the command does not run** |

Code `2` is the Claude Code contract: the call is cancelled, and stderr goes to the agent as
a note. Not `1`: a one for a hook means "the hook itself broke", and the call goes through.

## ⚠⚠ The gate can be bypassed, and this is deliberate

`CLAUDE_HOOK_GATE_DEPLOY_PASS` in the environment lifts the check entirely. A deploy can be urgent —
fixing prod at three in the morning must not bump into the order of functions. But the bypass
is **visible**: it is written down here, it must be named explicitly, and it does not happen by itself.

⚠ What the gate does not do: it does not run the suite, does not look at prod, does not go to the database.
It is obliged to answer in seconds — otherwise it will be taken down together with its use.

⚠ Memory of nitpicks this gate has deliberately none: a deploy is repeated until success, and
"the second time we let it through" would mean "deploy unchecked from the second attempt".

Search: deploy gate before push precheck stop findings, bash command deploy marks
"""
import re
import subprocess
from pathlib import Path

HOOK = {'event': 'PreToolUse', 'matcher': 'Bash', 'kind': 'gate',
        'budget_ms': 4000, 'valve': 'CLAUDE_GATE_DEPLOY_PASS'}

# The check names — in place only after the first real deploy: `deploy_precheck`
# drags `tool_find` with httpx along for 0.11 s, and the gate stands on EVERY `Bash`, and
# on a non-deploy these checks are never called. The test substitutes the names right here —
# the loader touches only the unfilled.
deploy_precheck = deploy_precheck_stopped = deploy_precheck_format = None

# The environment variable that lifts the gate. ⚠ The name is its own and long: the valve is a contract
# with the human, it is written in the documentation and needed at three in the morning. A foreign short name
# will one day turn out set in the shared environment for a foreign purpose, and the gate will fall silent
# forever.
CLAUDE_HOOK_GATE_DEPLOY_PASS = 'CLAUDE_GATE_DEPLOY_PASS'

# The tools the gate is set on.
CLAUDE_HOOK_GATE_DEPLOY_TOOLS = ('Bash',)

# The deploy marks in the command text.
#
# ⚠⚠ Only what after it the code ends up **on prod** lands here. A commit is not
# here: it deploys nothing, and a gate on every commit is a gate that will be
# taken down by lunch.
#
# ⚠ A push to a remote repository — is here, and not only because of prod itself: these
# projects carry `clacoto` as a submodule, and the order of pushes matters (first the shared layer,
# then the project). The check at this point is the last where an edit is still cheap.
CLAUDE_HOOK_GATE_DEPLOY_MARKS = (
    r'\./deploy\.sh',
    r'make\s+deploy\b',
    r'git\s+(?:-C\s+\S+\s+)?push\b',
    r'docker\s+compose[^\n]*\bup\b[^\n]*-d',
    r'ssh\s+\S*prod\S*[^\n]*docker\s+compose',
)

# The start of a command: the whole line, or after a shell command separator.
#
# ⚠⚠ The marks are searched **only in the command position**, not anywhere in the text. Without this
# the gate caught itself: a line with a mark inside a string argument is an `echo`, not
# a deploy, and the very first check of the gate turned out blocked by its own
# mark. Quotes are not parsed along the way (there will be no full shell parsing here),
# but "a deploy inside an argument" is cut off precisely by the position.
CLAUDE_HOOK_GATE_DEPLOY_HEAD = r'(?:^|\n|;|&&|\|\||\|)\s*(?:[A-Z_]+=\S+\s+)*'

# Shell command separators: the command is cut into segments so that a directory change
# is searched before the push, not after it (`git push && cd other` — the push is in the session
# directory, not in `other`).
CLAUDE_HOOK_GATE_DEPLOY_SEGMENTS = r'\n|;|&&|\|\||\|'

# A directory change in the command position: `cd <dir>` or `pushd <dir>` — both behave
# the same, and the gate is obliged to read both.
CLAUDE_HOOK_GATE_DEPLOY_STEP = re.compile(r'\s*(?:[A-Z_]+=\S+\s+)*(?:cd|pushd)\s+([^\s&;|]+)')

# A push with an explicitly named repository: `git -C <dir> push`. `-C` without `push`
# (`git -C a status && git push`) — the directory is only for status, and does not change the push.
CLAUDE_HOOK_GATE_DEPLOY_PUSH = re.compile(
    r'\s*(?:[A-Z_]+=\S+\s+)*git\s+(?:-C\s+([^\s&;|]+)\s+)?push\b', re.IGNORECASE)

# Checks the gate does not run. ⚠ `pages` demands parsing all the routers, and
# on untouched templates answers with noise; on a deploy it is called by hand.
CLAUDE_HOOK_GATE_DEPLOY_SKIP = ()


def claude_hook_gate_deploy(event: dict) -> dict:
    """The gate's answer on the command about to run.

    Args:
        event: the hook input — `tool_input.command` and the session `cwd`.

    Returns:
        dict: a `deny` answer with the findings report on a held deploy; `{}` — pass.

    Search: deploy gate hook answer, deny the deploy command with findings
    """
    data = event or {}
    verdict = claude_hook_gate_deploy_verdict(
        (data.get('tool_input') or {}).get('command', ''), data.get('cwd') or '.')

    return ({} if not verdict['stopped']
            else {'permissionDecision': 'deny',
                  'permissionDecisionReason': claude_hook_gate_deploy_format(verdict)})


def claude_hook_gate_deploy_verdict(command, root='.') -> dict:
    """Whether to let this command through.

    Args:
        command: the command text about to be run.
        root: the directory it runs from — for the hook this is the **session** directory.

    Returns:
        dict: `{deploy, stopped, found, why, root}` — whether it is a deploy, how many
        findings hold it, the findings themselves, the decision line, and the repository
        actually checked. `deploy` false — the other fields are empty, and this is the
        most common answer.

    ⚠ The checks run **only** on deploy marks: the gate stands on every `Bash`, and two
    extra seconds on `ls` would be noticed at once by both the human and the agent.

    ⚠⚠ The repository checked is the one the command **actually runs in**, not the session
    directory. The hook gets the session `cwd`, and a step into a submodule before a push
    would be checked against the project: the first push of the shared layer would stand
    blocked by another repository's debt, unrelated to the deploy.

    Search: deploy command verdict precheck stop findings
    """
    from claude_hook.gate.claude_hook_gate import claude_hook_gate_off       # the plumbing: at call time

    text = str(command or '')
    mark = _mark_of(text)

    if not mark:
        return {'deploy': False, 'stopped': 0, 'found': [], 'why': '', 'root': ''}

    where = _root_of(text, root)

    if claude_hook_gate_off(CLAUDE_HOOK_GATE_DEPLOY_PASS):
        return {'deploy': True, 'stopped': 0, 'found': [], 'root': where,
                'why': f'gate released via {CLAUDE_HOOK_GATE_DEPLOY_PASS}'}

    _precheck()  # only a deploy reaches here: the names are not needed on the other exits
    found = deploy_precheck(where, skip=CLAUDE_HOOK_GATE_DEPLOY_SKIP)
    stopped = deploy_precheck_stopped(found)

    return {'deploy': True, 'stopped': stopped, 'found': found, 'root': where,
            'why': f'deploy mark: {mark} (checked {where})'}


def claude_hook_gate_deploy_format(verdict) -> str:
    """The note for the agent: why the deploy did not go and what to do about it.

    Search: deploy held note what to fix valve named
    """
    if not verdict.get('stopped'):
        return ''

    _precheck()  # stop findings present — a deploy; load the formatter
    return '\n'.join((
        f"Deploy held by the gate: stop findings — {verdict['stopped']}.",
        f"({verdict['why']})",
        '',
        deploy_precheck_format(verdict['found']),
        '',
        'Fix the findings and retry. If the deploy is urgent and the fix must wait — '
        f'run with {CLAUDE_HOOK_GATE_DEPLOY_PASS}=1 and tell the human.',
    ))


def claude_hook_gate_deploy_marks(command) -> str:
    """Which deploy mark was found in the command. Empty — not a deploy.

    ⚠ Put outside for checking the marks themselves: the list is short, but a mistake in it
    either deafens the gate or gets in the way of every second command.
        Search: deploy command marks patterns, recognise a deploy command
    """
    return _mark_of(str(command or ''))


def _precheck() -> None:
    """Fill in the check names; what is substituted (by a test) is not touched."""
    if all(one is not None for one in (deploy_precheck, deploy_precheck_stopped,
                                       deploy_precheck_format)):
        return

    import clacoto.deploy_.deploy_precheck as dp                         # the layer: at call time

    for name in ('deploy_precheck', 'deploy_precheck_stopped', 'deploy_precheck_format'):
        if globals()[name] is None:
            globals()[name] = getattr(dp, name)


def _root_of(text: str, cwd) -> str:
    """The repository the deploy command will actually run in.

    The command is cut into segments by the shell separators and walked left to right:
    `cd <dir>` / `pushd <dir>` lead the working directory (a relative one — against
    the hook's directory), `git -C <dir> push` names the repository of the push itself,
    then we rise to the root of the git tree. Nothing found — the session directory
    stays.

    ⚠ The **last** directory change **before the push** is taken: having gone into a submodule
    before the push, the command will run there, and that is what must be checked. Changes after
    the push (`git push && cd other`) no longer influence the choice — the push happened in the
    session directory.

    ⚠ The git root is searched by `rev-parse`, not by looking for `.git` up the tree: a
    submodule's `.git` is a file with a link, and a naive search would give the parent.
    """
    here = Path(str(cwd or '.'))

    for one in re.split(CLAUDE_HOOK_GATE_DEPLOY_SEGMENTS, text):
        step = CLAUDE_HOOK_GATE_DEPLOY_STEP.match(one)
        if step:
            here = _place_of(here, step.group(1))

        push = CLAUDE_HOOK_GATE_DEPLOY_PUSH.match(one)
        if push:
            if push.group(1):
                here = _place_of(here, push.group(1))

            break

        if _mark_of(one):
            break

    got = subprocess.run(['git', '-C', str(here), 'rev-parse', '--show-toplevel'],
                         capture_output=True, text=True, check=False)

    return got.stdout.strip() if got.returncode == 0 else str(here)


def _place_of(here: Path, word: str) -> Path:
    """The directory from the command argument: quotes and `~` stripped, a relative one — against `here`."""
    place = Path(word.strip('\'"')).expanduser()
    return place if place.is_absolute() else here / place


def _mark_of(text: str) -> str:
    """The first deploy mark standing in the command position — it is also the explanation."""
    for one in CLAUDE_HOOK_GATE_DEPLOY_MARKS:
        if re.search(CLAUDE_HOOK_GATE_DEPLOY_HEAD + one, text, re.IGNORECASE):
            return one

    return ''


if __name__ == '__main__':
    import sys                                                      # noqa: E402 — stdlib, and only for the shim
    from pathlib import Path                                        # noqa: E402

    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))    # the layer root, when no launcher laid it
    import clacoto_path                                             # noqa: F401,E402 — lays src/, scripts/, hooks/ out
    clacoto_path.clacoto_path_demote(__file__)                      # this directory below the floors: the plumbing is a package

    from claude_hook.claude_hook import claude_hook_cli             # noqa: E402 — the pipe in, the answer out, the code

    raise SystemExit(claude_hook_cli(claude_hook_gate_deploy, HOOK))