"""
Checkpoint before a deploy: recognise the deploy command and not let it through with failing checks.

Works as a Claude Code hook, shared by all projects, and as the same command — by hand:

    echo '{"tool_name":"Bash","tool_input":{"command":"./deploy.sh"},"cwd":"."}' \\
      | python3 hooks/claude_hook/gate/claude_hook_gate_deploy.py

## ⚠⚠ There is no `pre_deploy` event in Claude Code, and this is a design, not a workaround

Hooks there are hung on **their own** events: `PreToolUse`, `PostToolUse`,
`UserPromptSubmit`, `Stop`, and others. A deploy for them is an ordinary `Bash` run,
indistinguishable from `ls`. So "before a deploy" is achieved here like this: the
checkpoint stands on every `Bash`, looks at the **command text**, and wakes only on the
deploy marks (`CLAUDE_HOOK_GATE_DEPLOY_MARKS`). To everything else it answers instantly
and silently.

⚠ Hence the price of a mistake in the marks: a mark wider than needed — the checkpoint
digs into every second command; narrower than needed — a deploy goes unchecked. The list is kept
short and checkable (`--marks`).

## How it answers

| Outcome | Code | What the agent sees |
|---------|------|---------------------|
| not a deploy | 0 | nothing |
| deploy, checks clean | 0 | nothing |
| deploy, has a `stop` | 2 | the report in stderr — and **the command is not run** |

Code `2` is the Claude Code contract: the call is cancelled, and stderr goes to the agent as a
remark. Not `1`: a one for a hook means "the hook itself broke", and the call passes.

## ⚠⚠ The checkpoint can be bypassed, and this is deliberate

`CLAUDE_HOOK_GATE_DEPLOY_PASS` in the environment releases the check entirely. A deploy can be urgent —
fixing prod at three in the morning must not bump into the function order. But the bypass is
**visible**: it is written here, it has to be named explicitly, and it does not happen by itself.

⚠ What the checkpoint does not do: does not run the suite, does not look at prod, does not go to the database.
It must answer in seconds — otherwise it will be removed together with its usefulness.

⚠ The nit memory is deliberately absent from this checkpoint: a deploy is repeated until it succeeds, and
"let it pass the second time" would mean "deploy unchecked from the second attempt onwards".
"""
import re
import subprocess
import sys
from pathlib import Path

# ⚠ Loading via `spec_from_file_location` (what the suite does) does not put the layer's root
# onto the search path itself, while running the file by path does, via sys.path[0].
sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
import clacoto_path  # noqa: F401,E402  — it lays out hooks/, scripts/, and tools/* onto the path itself
from claude_hook.claude_hook import claude_hook_run                     # noqa: E402
from claude_hook.gate.claude_hook_gate import claude_hook_gate_off                # noqa: E402

# The check names — filled only after the first real deploy: `deploy_precheck`
# drags in `tool_find` with httpx for 0.11 s, and the checkpoint stands on EVERY `Bash` and
# on a non-deploy these checks are never called. The test replaces the names right here —
# the loader touches only the unfilled ones.
deploy_precheck = deploy_precheck_stopped = deploy_precheck_format = None


def _precheck() -> None:
    """Fill the check names; do not touch a replaced one (by the test)."""
    if all(one is not None for one in (deploy_precheck, deploy_precheck_stopped,
                                       deploy_precheck_format)):
        return

    import deploy_.deploy_precheck as dp                         # noqa: PLC0415

    for name in ('deploy_precheck', 'deploy_precheck_stopped', 'deploy_precheck_format'):
        if globals()[name] is None:
            globals()[name] = getattr(dp, name)

# The environment variable releasing the checkpoint. ⚠ The name is its own and long: the valve is a deal with
# the human, it is written in the documentation and is needed at three in the morning. A foreign short name
# will someday turn out to be set in the common environment for a foreign purpose, and the checkpoint will go quiet
# forever.
CLAUDE_HOOK_GATE_DEPLOY_PASS = 'CLAUDE_GATE_DEPLOY_PASS'

# The tools the checkpoint is placed on.
CLAUDE_HOOK_GATE_DEPLOY_TOOLS = ('Bash',)

# Deploy marks in the command text.
#
# ⚠⚠ Only what ends with the code landing **on prod** belongs here. Commits are not here:
# a commit deploys nothing, and a checkpoint on every commit is a checkpoint that
# gets removed by lunchtime.
#
# ⚠ A push to a remote repository counts, and not only because of the prod itself: these
# projects have `clacoto` as a submodule, and the push order matters (the common layer first,
# then the project). The check at this point is the last one where a fix is still cheap.
CLAUDE_HOOK_GATE_DEPLOY_MARKS = (
    r'\./deploy\.sh',
    r'make\s+deploy\b',
    r'git\s+(?:-C\s+\S+\s+)?push\b',
    r'docker\s+compose[^\n]*\bup\b[^\n]*-d',
    r'ssh\s+\S*prod\S*[^\n]*docker\s+compose',
)

# The command head: a whole line, or after a shell command separator.
#
# ⚠⚠ The marks are searched **only in the command position**, not anywhere in the text. Without this
# the checkpoint caught itself: a line with a mark inside a string argument is an `echo`, not a
# deploy, and the checkpoint's very first check got blocked by its own mark. Quotes are not parsed
# (there will be no full shell parsing here), but "a deploy inside an argument" is cut off exactly by position.
CLAUDE_HOOK_GATE_DEPLOY_HEAD = r'(?:^|\n|;|&&|\|\||\|)\s*(?:[A-Z_]+=\S+\s+)*'

# Shell command separators: the command is cut into segments so the directory change
# is searched before the push, not after it (`git push && cd other` — the push happens in the
# session directory, not in `other`).
CLAUDE_HOOK_GATE_DEPLOY_SEGMENTS = r'\n|;|&&|\|\||\|'

# A directory change in the command position: `cd <dir>` or `pushd <dir>` — both behave
# the same, and the checkpoint must read both.
CLAUDE_HOOK_GATE_DEPLOY_STEP = re.compile(r'\s*(?:[A-Z_]+=\S+\s+)*(?:cd|pushd)\s+([^\s&;|]+)')

# A push with an explicitly named repository: `git -C <dir> push`. `-C` without `push`
# (`git -C a status && git push`) is a directory only for status and does not change the push.
CLAUDE_HOOK_GATE_DEPLOY_PUSH = re.compile(
    r'\s*(?:[A-Z_]+=\S+\s+)*git\s+(?:-C\s+([^\s&;|]+)\s+)?push\b', re.IGNORECASE)

# Checks the checkpoint does not run. ⚠ `pages` requires parsing all routers, and
# on untouched templates it answers with noise; on a deploy it is called by hand.
CLAUDE_HOOK_GATE_DEPLOY_SKIP = ()


def claude_hook_gate_deploy(command, root='.') -> dict:
    """Whether to let this command through.

    Args:
        command: the text of the command about to be run.
        root: the directory it is run from — for the hook this is the **session** directory.

    Returns:
        dict: `{deploy, stopped, found, why, root}` — whether it is a deploy, how many
        findings hold it, the findings themselves, a line about the decision, and the repository
        that is really checked. `deploy` false — the other fields are empty, and this is the
        most common answer.

    ⚠ The checks are run **only** on deploy marks: the checkpoint stands on every
    `Bash`, and two extra seconds on an `ls` will be noticed at once by both the human and the agent.

    ⚠⚠ The repository checked is the one the command **will really run in**, not the
    session directory. The hook gets the session `cwd`, and a step into a submodule before the push
    would be checked against the project: the first push of the common layer stalled because of the debt
    of a foreign repository that had nothing to do with the deploy.
    """
    text = str(command or '')
    mark = _mark_of(text)

    if not mark:
        return {'deploy': False, 'stopped': 0, 'found': [], 'why': '', 'root': ''}

    where = _root_of(text, root)

    if claude_hook_gate_off(CLAUDE_HOOK_GATE_DEPLOY_PASS):
        return {'deploy': True, 'stopped': 0, 'found': [], 'root': where,
                'why': f'checkpoint released via {CLAUDE_HOOK_GATE_DEPLOY_PASS}'}

    _precheck()  # only a deploy reaches here: on other exits the names are not needed
    found = deploy_precheck(where, skip=CLAUDE_HOOK_GATE_DEPLOY_SKIP)
    stopped = deploy_precheck_stopped(found)

    return {'deploy': True, 'stopped': stopped, 'found': found, 'root': where,
            'why': f'deploy mark: {mark} (checked {where})'}


def claude_hook_gate_deploy_format(verdict) -> str:
    """The remark for the agent: why the deploy did not go and what to do about it."""
    if not verdict.get('stopped'):
        return ''

    _precheck()  # there is a "stop" — so it is a deploy, the formatting is in place
    return '\n'.join((
        f"Deploy stopped by the checkpoint: \"stop\" findings — {verdict['stopped']}.",
        f"({verdict['why']})",
        '',
        deploy_precheck_format(verdict['found']),
        '',
        'Fix what was found and repeat. If the deploy is urgent and the fix can wait — '
        f'run with {CLAUDE_HOOK_GATE_DEPLOY_PASS}=1, naming it to the human.',
    ))


def claude_hook_gate_deploy_marks(command) -> str:
    """Which deploy mark was found in the command. Empty — not a deploy.

    ⚠ Exposed outward to check the marks themselves: the list is short, but a mistake in it
    either mutes the checkpoint or gets in the way of every second command.
    """
    return _mark_of(str(command or ''))


def main() -> int:
    """The `PreToolUse` hook: code 2 cancels the command, 0 lets it through.

    ⚠ Input parsing, return codes, and "pass on its own breakage" — in `claude_hook`;
    the valve — in `claude_hook_gate`. Here only `--marks` and the question about the command.
    """
    if len(sys.argv) > 1 and sys.argv[1] == '--marks':
        for one in CLAUDE_HOOK_GATE_DEPLOY_MARKS:
            print(one)

        return 0

    return claude_hook_run(CLAUDE_HOOK_GATE_DEPLOY_TOOLS, _look)


def _look(data: dict) -> str:
    """The remark for this command or empty. The check shape for `claude_hook_run`."""
    command = (data.get('tool_input') or {}).get('command', '')

    return claude_hook_gate_deploy_format(claude_hook_gate_deploy(command, data.get('cwd') or '.'))


def _root_of(text: str, cwd) -> str:
    """The repository the deploy command will really run in.

    The command is cut into segments by shell separators and goes left to right:
    `cd <dir>` / `pushd <dir>` move the working directory (a relative one — against
    the hook's directory), `git -C <dir> push` names the repository of the push itself,
    then we climb up to the git tree root. Nothing found — the session directory stays.

    ⚠ The **last** directory change **before the push** is taken: having stepped into a submodule before
    the push, the command runs there, and that one must be checked. Changes after the push
    (`git push && cd other`) no longer affect the choice — the push happened in the session directory.

    ⚠ The git root is searched by `rev-parse`, not by looking for `.git` up the tree: a
    submodule's `.git` is a file with a reference, and a naive search would hand back the parent.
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
    """The directory from the command's argument: quotes and `~` stripped, a relative one — against `here`."""
    place = Path(word.strip('\'"')).expanduser()
    return place if place.is_absolute() else here / place


def _mark_of(text: str) -> str:
    """The first deploy mark standing in the command position — it is also the explanation."""
    for one in CLAUDE_HOOK_GATE_DEPLOY_MARKS:
        if re.search(CLAUDE_HOOK_GATE_DEPLOY_HEAD + one, text, re.IGNORECASE):
            return one

    return ''


if __name__ == '__main__':
    sys.exit(main())