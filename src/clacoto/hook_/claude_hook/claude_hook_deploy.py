"""
The gate before a deploy: recognize the deploy command and not let an unchecked commit through.

Runs as a Claude Code hook, common to all projects, and by the same command — by hand:

    echo '{"tool_name":"Bash","tool_input":{"command":"./deploy.sh"},"cwd":"."}' \\
      | python3 src/clacoto/hook_/claude_hook/gate/claude_hook_gate_deploy.py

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
| a deploy, the commit is recorded as checked and clean | 0 | nothing |
| a deploy, the repository is not a Clacoto project | 0 | nothing |
| a deploy, the command valve released it | 0 | an `allow` answer naming the valve — the transcript shows the bypass |
| a deploy, the record holds findings | 2 | the findings in stderr — and **the command does not run** |
| a deploy, nobody checked this commit | 2 | the command that checks it — and **the command does not run** |

Code `2` is the Claude Code contract: the call is cancelled, and stderr goes to the agent as
a note. Not `1`: a one for a hook means "the hook itself broke", and the call goes through.

## ⚠⚠ The gate can be bypassed, and this is deliberate

`CLAUDE_HOOK_GATE_DEPLOY_PASS` lifts the check entirely, in either of two forms: set in the
environment of the session, or carried by the command itself as a leading `CLAUDE_GATE_DEPLOY_PASS=1`
on the deploy segment. A deploy can be urgent — fixing prod at three in the morning must not bump
into the order of functions. But the bypass is **visible**: it is written down here, it must be named
explicitly, and it does not happen by itself.

⚠⚠ The command form is the one an agent can actually reach: the hook process inherits the
environment of the Claude Code process, not of the command about to run, so a `NAME=1 git push`
prefix never arrives through `os.environ` — the gate reads it from the command text
(`claude_hook_gate_command_valve`), on the same segment as the matched deploy. A release by the
command valve is reported in the hook's `allow` output, so the transcript shows it.

## ⚠⚠ The gate runs no checks

A hook reads, the checks are run by a landing (`deploy_integrate`) or by hand
(`cct deploy_.deploy_precheck`); both keep their outcome for the commit in `clacoto.deploy_.deploy_verdict`.
Until 25.12.2026 the gate ran the whole set itself at every push, up to 43 seconds for checks the landing
had just finished.

A record belongs to the content of a commit, so an amended commit has to be checked again. A push carries
commits, and uncommitted changes in the folder do not matter to it; every other deploy command carries
the folder itself, so there they count as unchecked.

⚠ A repository outside the Clacoto ecosystem has nobody to write such records: the gate lets it through.

Search: deploy gate before push, was the commit checked before the push, bash command deploy marks
Documentation: claude_hook_gate_deploy
"""
import re
import subprocess
from pathlib import Path

HOOK = {'event': 'PreToolUse', 'matcher': 'Bash', 'kind': 'gate',
        'budget_ms': 100, 'valve': 'CLAUDE_GATE_DEPLOY_PASS'}

# The environment variable that lifts the gate. ⚠ The name is its own and long: the valve is a contract
# with the human, it is written in the documentation and needed at three in the morning. A foreign short name
# will one day turn out set in the shared environment for a foreign purpose, and the gate will fall silent
# forever.
CLAUDE_HOOK_GATE_DEPLOY_PASS = 'CLAUDE_GATE_DEPLOY_PASS'

# The tools the gate is set on.
CLAUDE_HOOK_GATE_DEPLOY_TOOLS = ('Bash',)

# A value token of a command option: bare characters and quoted chunks mixed —
# `-c user.name='A B'` carries spaces inside the quotes, and the quotes belong to the token.
CLAUDE_HOOK_GATE_DEPLOY_VALUE = r'(?:[^\s&;|\'"]|\'[^\']*\'|"[^"]*")+'

# Git global options before the subcommand: any number, in any order —
# `git -c a=b -C dir --no-pager push` is a push exactly like `git push`.
#
# ⚠ Only the global options git(1) documents are listed, not "any dash token": a permissive
# option would recognize `git checkout -b push` as a deploy — a branch named push is not a push.
CLAUDE_HOOK_GATE_DEPLOY_GIT_OPT = (
    r'(?:-c\s+' + CLAUDE_HOOK_GATE_DEPLOY_VALUE +
    r'|-C\s+' + CLAUDE_HOOK_GATE_DEPLOY_VALUE +
    r'|--(?:git-dir|work-tree|namespace|super-prefix|config-env)'
    r'(?:=' + CLAUDE_HOOK_GATE_DEPLOY_VALUE + r'|\s+' + CLAUDE_HOOK_GATE_DEPLOY_VALUE + r')' +
    r'|--exec-path(?:=' + CLAUDE_HOOK_GATE_DEPLOY_VALUE + r')?' +
    r'|--(?:no-pager|paginate|bare|no-replace-objects|no-optional-locks'
    r'|literal-pathspecs|glob-pathspecs|noglob-pathspecs|icase-pathspecs'
    r'|html-path|man-path|info-path)' +
    r'|-[Pp])\s+'
)

# Make options before the target: `make -C dir deploy`, `make -j4 deploy`, and a variable
# override `make FOO=1 deploy` — all of them reach the same `deploy` target.
CLAUDE_HOOK_GATE_DEPLOY_MAKE_OPT = (
    r'(?:(?:-[CfIoW]|--(?:directory|file|makefile|include-dir|old-file|assume-old'
    r'|what-if|new-file|assume-new))(?:=' + CLAUDE_HOOK_GATE_DEPLOY_VALUE +
    r'|\s+' + CLAUDE_HOOK_GATE_DEPLOY_VALUE + r')'
    r'|(?:-[jloO]|--(?:jobs|load-average|output-sync|shuffle))'
    r'(?:=' + CLAUDE_HOOK_GATE_DEPLOY_VALUE + r'|\s+' + CLAUDE_HOOK_GATE_DEPLOY_VALUE +
    r'|' + CLAUDE_HOOK_GATE_DEPLOY_VALUE + r')?'
    r'|--(?:always-make|environment-overrides|ignore-errors|keep-going|no-builtin-rules'
    r'|no-builtin-variables|no-print-directory|print-directory|check-symlink-times'
    r'|silent|quiet|trace)'
    r'|-[BeiknpqrstvwhdS]'
    r'|[A-Za-z_][A-Za-z0-9_]*=' + CLAUDE_HOOK_GATE_DEPLOY_VALUE + r')'
)

# Docker global options before the subcommand: `docker --context prod compose up -d`.
CLAUDE_HOOK_GATE_DEPLOY_DOCKER_OPT = (
    r'(?:(?:--(?:config|context|host|log-level|tlscacert|tlscert|tlskey)|-[Hl])'
    r'(?:=' + CLAUDE_HOOK_GATE_DEPLOY_VALUE + r'|\s+' + CLAUDE_HOOK_GATE_DEPLOY_VALUE + r')'
    r'|--(?:debug|tls|tlsverify)'
    r'|-D)'
)

# Ssh options before the destination: `ssh -p 2222 -i key user@prod docker compose …`.
# The common options are listed; `-M`/`-S` may carry a control-socket value.
CLAUDE_HOOK_GATE_DEPLOY_SSH_OPT = (
    r'(?:-[bcDEeFIiJLlmOoPpQRWw]\s+' + CLAUDE_HOOK_GATE_DEPLOY_VALUE +
    r'|-[MS](?:\s+' + CLAUDE_HOOK_GATE_DEPLOY_VALUE + r')?'
    r'|-[46AaCfGgKkNnqstTVvXxYy])'
)

# The deploy marks in the command text.
#
# ⚠⚠ Only what after it the code ends up **on prod** lands here. A commit is not
# here: it deploys nothing, and a gate on every commit is a gate that will be
# taken down by lunch.
#
# ⚠ A push to a remote repository — is here, and not only because of prod itself: these
# projects carry `clacoto` as a submodule, and the order of pushes matters (first the shared layer,
# then the project). The check at this point is the last where an edit is still cheap.
#
# ⚠⚠ Every mark lets the command's own options stand between the name and the act:
# `git -c push.default=current push` slipped past the former `git push` mark — an option
# is not a reason to deploy unchecked.
CLAUDE_HOOK_GATE_DEPLOY_MARKS = (
    r'\./deploy\.sh',
    r'make\s+(?:' + CLAUDE_HOOK_GATE_DEPLOY_MAKE_OPT + r'\s+)*deploy\b',
    r'git\s+(?:' + CLAUDE_HOOK_GATE_DEPLOY_GIT_OPT + r')*push\b',
    r'docker\s+(?:' + CLAUDE_HOOK_GATE_DEPLOY_DOCKER_OPT + r'\s+)*compose[^\n]*\bup\b[^\n]*-d',
    r'ssh\s+(?:' + CLAUDE_HOOK_GATE_DEPLOY_SSH_OPT + r'\s+)*\S*prod\S*[^\n]*docker\s+compose',
)

# The start of a command: the whole line, or after a shell command separator.
#
# ⚠⚠ The marks are searched **only in the command position**, not anywhere in the text. Without this
# the gate caught itself: a line with a mark inside a string argument is an `echo`, not
# a deploy, and the very first check of the gate turned out blocked by its own
# mark. Quotes are not parsed along the way (there will be no full shell parsing here),
# but "a deploy inside an argument" is cut off precisely by the position.
# ⚠ The assignment value may be empty (`FOO= git push` is a push too): `\S*`, not `\S+`.
CLAUDE_HOOK_GATE_DEPLOY_HEAD = r'(?:^|\n|;|&&|\|\||\|)\s*(?:[A-Z_]+=\S*\s+)*'

# Shell command separators: the command is cut into segments so that a directory change
# is searched before the push, not after it (`git push && cd other` — the push is in the session
# directory, not in `other`).
CLAUDE_HOOK_GATE_DEPLOY_SEGMENTS = r'\n|;|&&|\|\||\|'

# A directory change in the command position: `cd <dir>` or `pushd <dir>` — both behave
# the same, and the gate is obliged to read both.
CLAUDE_HOOK_GATE_DEPLOY_STEP = re.compile(r'\s*(?:[A-Z_]+=\S*\s+)*(?:cd|pushd)\s+([^\s&;|]+)')

# A push with an explicitly named repository: `git -C <dir> push`, and the same through any
# global options (`git -c a=b --git-dir=… push`). `-C` without `push`
# (`git -C a status && git push`) — the directory is only for status, and does not change the push.
# Group 1 — the whole run of global options; the repository is read out of it by `_repo_of`.
CLAUDE_HOOK_GATE_DEPLOY_PUSH = re.compile(
    r'\s*(?:[A-Z_]+=\S*\s+)*git\s+((?:' + CLAUDE_HOOK_GATE_DEPLOY_GIT_OPT + r')*)push\b',
    re.IGNORECASE)

# The options that name a place: `-C <dir>` moves the directory, `--work-tree` names the tree
# the checks read, `--git-dir` names the repository itself.
# ⚠ Case-sensitive, unlike the mark: git tells `-C` (directory) from `-c` (config) by case,
# and an IGNORECASE read would take `-c a=b` for a directory named `a=b`.
CLAUDE_HOOK_GATE_DEPLOY_PLACE = re.compile(
    r'-C\s+(' + CLAUDE_HOOK_GATE_DEPLOY_VALUE + r')'
    r'|--git-dir(?:=|\s+)(' + CLAUDE_HOOK_GATE_DEPLOY_VALUE + r')'
    r'|--work-tree(?:=|\s+)(' + CLAUDE_HOOK_GATE_DEPLOY_VALUE + r')')

# The command that checks a commit and keeps the outcome; the note names it when there is no record.
CLAUDE_HOOK_GATE_DEPLOY_CHECK = 'cct deploy_.deploy_precheck {root}'


def claude_hook_gate_deploy(event: dict) -> dict:
    """The gate's answer on the command about to run.

    Args:
        event: the hook input — `tool_input.command` and the session `cwd`.

    Returns:
        dict: a `deny` answer with the kept findings, or with the command that checks the commit; an `allow` answer
        naming the command valve when the command itself released the gate; `{}` — silent pass.

    Search: deploy gate hook answer, deny the deploy command with findings
    """
    data = event or {}
    verdict = claude_hook_gate_deploy_verdict(
        (data.get('tool_input') or {}).get('command', ''), data.get('cwd') or '.')

    if verdict['stopped']:
        from clacoto.clacoto.clacoto_hook_widgets import clacoto_hook_widgets_stage
        from clacoto.hook_.claude_hook.gate.claude_hook_gate_answer import claude_hook_gate_answer
        clacoto_hook_widgets_stage(__name__, verdict, claude_hook_gate_deploy_widget(verdict).state)
        return claude_hook_gate_answer('PreToolUse', claude_hook_gate_deploy_widget(verdict),
                                       claude_hook_gate_deploy_format(verdict))

    if verdict.get('valve') == 'command':
        # The release is visible in the transcript: an `allow` reason is shown to the human,
        # so a bypass never looks like an ordinary clean deploy.
        return {'hookSpecificOutput': {
            'hookEventName': 'PreToolUse',
            'permissionDecision': 'allow',
            'permissionDecisionReason': (
                f'Deploy gate released by the command valve {CLAUDE_HOOK_GATE_DEPLOY_PASS}=1 '
                'on the deploy segment — the checks were skipped. Tell the human.')}}

    return {}


def claude_hook_gate_deploy_verdict(command, root='.') -> dict:
    """Whether to let this command through.

    Args:
        command: the command text about to be run.
        root: the directory it runs from — for the hook this is the **session** directory.

    Returns:
        dict: `{deploy, stopped, why, root, valve, report, checked}` — whether it is a deploy, how many
        findings hold it, the decision line, the repository the command runs in, which valve form
        released the gate (`'env'`, `'command'`, `''` — not released), the kept text of the findings, and
        whether the commit has a record at all. No record holds the deploy with `stopped` 1. `deploy`
        false — the other fields are empty, and this is the most common answer.

    ⚠⚠ The repository checked is the one the command **actually runs in**, not the session
    directory. The hook gets the session `cwd`, and a step into a submodule before a push
    would be checked against the project: the first push of the shared layer would stand
    blocked by another repository's debt, unrelated to the deploy.

    ⚠⚠ The command valve is read on the **deploy segment only**: `CLAUDE_GATE_DEPLOY_PASS=1 ls
    && git push` does not release the push — the assignment leads another command, not this one.

    Search: deploy command verdict, kept findings of the commit
    """
    from clacoto.hook_.claude_hook.gate.claude_hook_gate import (claude_hook_gate_command_valve,  # the plumbing: at call time
                                                   claude_hook_gate_off)

    text = str(command or '')
    mark = _mark_of(text)

    if not mark:
        return {'deploy': False, 'stopped': 0, 'why': '', 'root': '', 'valve': '', 'report': '', 'checked': False}

    where = _root_of(text, root)
    passed = {'deploy': True, 'stopped': 0, 'root': where, 'valve': '', 'report': '', 'checked': False}

    if claude_hook_gate_off(CLAUDE_HOOK_GATE_DEPLOY_PASS):
        return {**passed, 'valve': 'env', 'why': f'gate released via {CLAUDE_HOOK_GATE_DEPLOY_PASS}'}

    if claude_hook_gate_command_valve(CLAUDE_HOOK_GATE_DEPLOY_PASS, _deploy_segment(text)):
        return {**passed, 'valve': 'command',
                'why': f'gate released by the command valve {CLAUDE_HOOK_GATE_DEPLOY_PASS}=1'}

    from clacoto.deploy_.deploy_verdict import deploy_verdict_get            # the layer: only for a deploy
    from clacoto.project.project import project_is_clacoto

    if not project_is_clacoto(where):
        return {**passed, 'why': f'{where} is not a Clacoto project'}

    why = f'deploy mark: {mark} (repository {where})'
    kept = deploy_verdict_get(where)
    folder = not CLAUDE_HOOK_GATE_DEPLOY_PUSH.match(_deploy_segment(text))
    if not kept or (folder and not kept['clean']):
        return {**passed, 'stopped': 1, 'why': why}

    return {**passed, 'stopped': kept['stopped'], 'why': why, 'report': kept.get('report') or '', 'checked': True}


def claude_hook_gate_deploy_widget(verdict) -> 'Widget':
    """The deploy note as the three-line message: `DEPLOY [STOPPED|N ERROR(S)] "<mark>"`.

    Search: deploy widget, three-line message, held note look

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
    if not verdict.get('stopped'):
        return Widget(state='silent', parts=())
    subject = _deploy_mark_subject(verdict.get('why') or '')
    if verdict.get('checked'):
        stopped = int(verdict.get('stopped') or 0)
        badge = f'{stopped} ERROR' if stopped == 1 else f'{stopped} ERRORS'
        return widget_message('DEPLOY', badge, 'bad', subject,
                              _deploy_first_finding(verdict.get('report') or ''),
                              'fix it, then check the commit again', state='report')
    check = CLAUDE_HOOK_GATE_DEPLOY_CHECK.format(root=verdict.get('root') or '.')
    return widget_message('DEPLOY', 'STOPPED', 'bad', subject,
                          'nobody checked this commit', check, state='unchecked')


def claude_hook_gate_deploy_marks(command) -> str:
    """Which deploy mark was found in the command. Empty — not a deploy.

    ⚠ Put outside for checking the marks themselves: the list is short, but a mistake in it
    either deafens the gate or gets in the way of every second command.
        Search: deploy command marks patterns, recognise a deploy command
    """
    return _mark_of(str(command or ''))


def claude_hook_gate_deploy_format(verdict) -> str:
    """The note for the agent: why the deploy did not go and what to do, drawn plain.

    Search: deploy held note what to fix, commit is not checked note, valve named
    """
    from clacoto.widget_.widget_plain import widget_plain    # the draw: at call time

    return widget_plain(_claude_hook_gate_deploy_agent_widget(verdict))


def _deploy_mark_subject(why: str) -> str:
    """The deploy mark from the verdict's decision line, or `deploy` when unparsed."""
    found = re.search(r'^deploy mark: (.+?) \(repository ', str(why or ''))
    return found.group(1) if found else 'deploy'


def _deploy_first_finding(report: str) -> str:
    """The first finding of the kept report as `check: what`, for the why line."""
    check = ''
    for line in str(report or '').splitlines():
        header = re.match(r'^[✗·] (\S+) —', line)
        if header:
            check = header.group(1)
            continue
        detail = re.match(r'^\s+\S+\s+(?:(\S+): )?(\S.*)$', line)
        if detail:
            return f'{check}: {detail.group(2)}' if check else (detail.group(2) or 'the commit has findings')
    return 'the commit has findings'


def _claude_hook_gate_deploy_agent_widget(verdict) -> 'Widget':
    """The deploy note as the agent's text: the held lines and the report as Text parts.

    The wording is the one the note always carried; the report rides as its own
    Text lines.
    """
    from clacoto.widget_.widget import Gap, Text, Widget

    verdict = verdict or {}
    if verdict.get('func'):
        from clacoto.clacoto.clacoto_hook_widgets import clacoto_hook_widgets_failure_format
        return Widget(state='failure', parts=[Text(text=clacoto_hook_widgets_failure_format(verdict))])
    if not verdict.get('stopped'):
        return Widget(state='silent', parts=())
    check = CLAUDE_HOOK_GATE_DEPLOY_CHECK.format(root=verdict.get('root') or '.')
    if verdict.get('checked'):
        body = [f"Deploy held by the gate: stop findings — {verdict['stopped']}.",
                f"({verdict['why']})", '']
        if verdict.get('report'):
            body.extend(str(verdict['report']).split('\n'))
        body += ['', 'Fix the findings, commit, and check the commit again:']
    else:
        body = ['Deploy held by the gate: nobody checked this commit.', f"({verdict['why']})", '',
                'Commit all changes and check the commit; the outcome is kept, and the deploy goes through:']
    parts = [Gap() if line == '' else Text(text=line) for line in body]
    parts += [
        Text(text=f'  {check}'),
        Gap(),
        Text(text='If the deploy is urgent and the check must wait — '
                  f'prefix the deploy command itself with {CLAUDE_HOOK_GATE_DEPLOY_PASS}=1 '
                  '(on the same segment as the deploy) and tell the human: the hook reads the valve '
                  'from the command text, a prefix never reaches its environment. '
                  'Set in the session environment, the variable works too.'),
    ]
    return Widget(state='report' if verdict.get('checked') else 'unchecked', parts=tuple(parts))


def _root_of(text: str, cwd) -> str:
    """The repository the deploy command will actually run in.

    The command is cut into segments by the shell separators and walked left to right:
    `cd <dir>` / `pushd <dir>` lead the working directory (a relative one — against
    the hook's directory), the push's own global options (`-C`, `--work-tree`, `--git-dir`)
    name the repository of the push itself, then we rise to the root of the git tree.
    Nothing found — the session directory stays.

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
            here = _repo_of(here, push.group(1))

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


def _deploy_segment(text: str) -> str:
    """The command segment that carries the deploy mark — the valve is read on it, not on the line.

    ⚠ `CLAUDE_GATE_DEPLOY_PASS=1 ls && git push` must not release the push: the assignment
    leads another command. The segment is the same cut `_root_of` walks.
    """
    for one in re.split(CLAUDE_HOOK_GATE_DEPLOY_SEGMENTS, text):
        if _mark_of(one):
            return one

    return ''


def _repo_of(here: Path, options: str) -> Path:
    """The repository the push's own global options name: `-C`, `--work-tree`, `--git-dir`.

    `-C` moves the directory (several compose left to right, as git chdirs through them);
    `--work-tree` names the tree the checks read; `--git-dir` without a work tree points at
    the repository itself — a `.git` directory means its parent is the tree, anything else
    is taken as it stands (a bare repository has no tree to rise from). A relative option
    value resolves against the directory the preceding `-C` established.
    """
    git_dir = None
    work_tree = False

    for got in CLAUDE_HOOK_GATE_DEPLOY_PLACE.finditer(options or ''):
        if got.group(1):
            here = _place_of(here, got.group(1))
        elif got.group(2):
            git_dir = _place_of(here, got.group(2))
        elif got.group(3):
            here = _place_of(here, got.group(3))
            work_tree = True

    if git_dir is not None and not work_tree:
        here = git_dir.parent if git_dir.name == '.git' else git_dir

    return here


def _mark_of(text: str) -> str:
    """The first deploy mark standing in the command position — it is also the explanation."""
    for one in CLAUDE_HOOK_GATE_DEPLOY_MARKS:
        if re.search(CLAUDE_HOOK_GATE_DEPLOY_HEAD + one, text, re.IGNORECASE):
            return one

    return ''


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

    raise SystemExit(claude_hook_cli(claude_hook_gate_deploy, HOOK))