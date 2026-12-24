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
| a deploy, the command valve released it | 0 | an `allow` answer naming the valve — the transcript shows the bypass |
| a deploy, there is a `stop` | 2 | a report in stderr — and **the command does not run** |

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

⚠ What the gate does not do: it does not run the suite, does not look at prod, does not go to the database.
It is obliged to answer in seconds — otherwise it will be taken down together with its use.

## ⚠⚠ Who judges: the repo's own code first, the plugin cache last

The precheck used to be imported from the INSTALLED clacoto (the plugin cache
`~/.claude/plugins/cache/clacoto/clacoto/<ver>`). When a push changes the checks themselves,
the old cached code judged the new code — a stale-gate loop: a valid push was held by findings
the new code no longer reports, and the plugin only updates after the push, so the only way
out was a bypass. The order now:

1. the checked repo's machine-local profile `<root>/.clacoto/dsh.json`, key `precheck`
   (the same profile `deploy_integrate` reads — its reader is reused, not rewritten):
   the command runs with cwd = the repo root, under a timeout, output captured; the exit
   code and the stop count in the output decide. ⚠ The profile is gitignored and
   machine-local, trusted like the user's own shell — a precheck command is NEVER read
   from a tracked file.
2. no profile, but the checked repo IS the clacoto layer itself (the structural markers of
   `deploy_smoke`): run the repo's OWN precheck, `python -m clacoto.deploy_.deploy_precheck`
   with `PYTHONPATH=<root>/src:<root>` — the new code judges itself.
3. neither — the former in-process path: the precheck of the installed clacoto.

The held note names which code judged (profile command / repo's own code / plugin cache
`<ver>`) and the seconds the check took: the gate already spends seconds on a deploy, and
the price must be visible, not guessed.

⚠⚠ **Which checks run at all is decided by the repository, not by the gate.** On a tree that is
not a Clacoto project (`clacoto.project.project.project_is_clacoto` — the layer's checkout, a project
with tools on the layer, the layer among its dependencies; `.clacoto/dsh.json` may overrule),
`deploy_precheck` returns the universal half only: secrets and private names, the author's
identity, merge markers, parseable modules, migrations, locks, the repo's own wiring. A
repository that never asked for the layer is not held for not adopting its isolation plugin —
that hold cost a valid push once, and a gate that enrols foreign repositories is a gate that
gets bypassed. The note in the report is one line: `not a Clacoto project — conventions skipped`.

⚠ Memory of nitpicks this gate has deliberately none: a deploy is repeated until success, and
"the second time we let it through" would mean "deploy unchecked from the second attempt".

## The verdict cache: the same HEAD tree answers the same answer

Re-running a full precheck for a push that moved nothing cost 792 s of hook time over 36 h
(journal recon 2026-12-18, worst single call 43 s). A verdict is therefore remembered under
`~/.cache/clacoto/deploy-gate` per **(repository, HEAD tree, code of the checks)**: the check
runs again when a commit moves the HEAD tree, when the checks themselves change, or when the
working tree carries uncommitted changes — a deploy of a dirty tree is checked every time,
cache or no cache. A HELD verdict is remembered only for
`CLAUDE_HOOK_GATE_DEPLOY_CACHE_HELD_S`: a check that failed for a moment (a timeout, a
service that was down) must not hold the next push for as long as the tree stands. A verdict
whose stops include a hook-timing finding is never cached at all: timing is the one number
taken from the machine of the moment, and after a false hold the retry must re-measure, not
re-read the same line (`_timing_held`; 2026-12-18, two test suites beside a push). Where git
cannot name the tree — not a repo, a stubbed `git` — there is no cache, and the gate works
exactly as before: recheck on every push.

Search: deploy gate before push precheck stop findings, bash command deploy marks, deploy verdict cache
Documentation: claude_hook_gate_deploy
"""
import hashlib
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

HOOK = {'event': 'PreToolUse', 'matcher': 'Bash', 'kind': 'gate',
        'budget_ms': 100, 'valve': 'CLAUDE_GATE_DEPLOY_PASS'}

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

# Checks the gate does not run. ⚠ `pages` demands parsing all the routers, and
# on untouched templates answers with noise; on a deploy it is called by hand.
CLAUDE_HOOK_GATE_DEPLOY_SKIP = ()

# The ceiling of one own-code precheck run, seconds. ⚠ Not the budget but the hang guard:
# the gate already spends seconds on a deploy precheck, and a command that never comes
# back must not hold the hook forever — a timeout holds the deploy with its partial output.
CLAUDE_HOOK_GATE_DEPLOY_TIMEOUT = 120.0

# The stop count in a precheck report: `✗ Deploy is held: 8 stop findings.` — the last
# match wins (a profile command may print its own progress lines before the report).
CLAUDE_HOOK_GATE_DEPLOY_STOPS = re.compile(r'(\d+)\s+stop findings')

# How many tail lines of the captured output the held note carries: a profile command is
# the user's own and may print anything, and the note goes to the agent whole.
CLAUDE_HOOK_GATE_DEPLOY_REPORT_LINES = 60

# ── the verdict cache ──
#
# The same repo, the same committed tree, the same code of the checks — the same answer. The
# gate spent 792 s of hook time over 36 h re-running full prechecks for pushes that moved
# nothing (journal recon 2026-12-18, worst call 43 s); a verdict is stored per
# (repo, HEAD tree, check code) under `~/.cache/clacoto/deploy-gate`.
CLAUDE_HOOK_GATE_DEPLOY_CACHE_DIR_ENV = 'CLACOTO_DEPLOY_GATE_CACHE_DIR'
CLAUDE_HOOK_GATE_DEPLOY_CACHE_DIR = '~/.cache/clacoto/deploy-gate'

# How long a HELD verdict may answer from the cache: a check that failed for a moment — a
# timeout, a service that was down — must not hold the next push for as long as the tree
# stands; after the TTL the check runs again. A clean verdict has no expiry: it moves with
# the HEAD tree and the code of the checks, not with the clock.
CLAUDE_HOOK_GATE_DEPLOY_CACHE_HELD_S = 600.0

# ⚠ The cache is consulted only on a CLEAN tracked working tree. The HEAD tree alone is not
# the whole picture of what a deploy carries: `./deploy.sh` carries what stands in the
# directory, and the precheck reads the directory too — an uncommitted fix would be answered
# by a stale verdict. A dirty tree — recheck every time, exactly as before the cache;
# untracked files (`??`) do not dirty it — logs and notes change nothing the checks read.
#
# ⚠⚠ No cache is the normal state, not an error: not a git repo, git cannot answer, a test
# run without an explicit cache directory — the gate rechecks every push, as it did before.


def claude_hook_gate_deploy(event: dict) -> dict:
    """The gate's answer on the command about to run.

    Args:
        event: the hook input — `tool_input.command` and the session `cwd`.

    Returns:
        dict: a `deny` answer with the findings report on a held deploy; an `allow` answer
        naming the command valve when the command itself released the gate; `{}` — silent pass.

    Search: deploy gate hook answer, deny the deploy command with findings
    """
    data = event or {}
    verdict = claude_hook_gate_deploy_verdict(
        (data.get('tool_input') or {}).get('command', ''), data.get('cwd') or '.')

    if verdict['stopped']:
        from clacoto.clacoto.clacoto_hook_widgets import clacoto_hook_widgets_stage
        from claude_hook.claude_hook_widget_states import claude_hook_widget_deploy_state
        clacoto_hook_widgets_stage(__name__, verdict, claude_hook_widget_deploy_state(verdict))
        return {'permissionDecision': 'deny',
                'permissionDecisionReason': claude_hook_gate_deploy_format(verdict)}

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
        dict: `{deploy, stopped, found, why, root, valve, judged, report, sec}` — whether it
        is a deploy, how many findings hold it, the findings themselves, the decision line,
        the repository actually checked, which valve form released the gate (`'env'`,
        `'command'`, `''` — not released), which code judged (`judged`), the captured output
        of an own-code run (`report`, empty on the in-process path), and the seconds the
        check took (`sec`). `deploy` false — the other fields are empty, and this is the
        most common answer. `cached` — True when the verdict came from the cache and no
        check ran (the note says so); absent or False on a fresh run.

    ⚠ The checks run **only** on deploy marks: the gate stands on every `Bash`, and two
    extra seconds on `ls` would be noticed at once by both the human and the agent.

    ⚠⚠ The repository checked is the one the command **actually runs in**, not the session
    directory. The hook gets the session `cwd`, and a step into a submodule before a push
    would be checked against the project: the first push of the shared layer would stand
    blocked by another repository's debt, unrelated to the deploy.

    ⚠⚠ The command valve is read on the **deploy segment only**: `CLAUDE_GATE_DEPLOY_PASS=1 ls
    && git push` does not release the push — the assignment leads another command, not this one.

    ⚠⚠ The checks are run by the repo's OWN code when it has any (the profile's `precheck`
    command, else the layer checkout's own `src/`); the installed plugin cache judges only
    when the repo offers nothing of its own — otherwise a push that changes the checks
    themselves is held by the stale cached code (see the module docstring).

    Search: deploy command verdict precheck stop findings
    """
    from claude_hook.gate.claude_hook_gate import (claude_hook_gate_command_valve,  # the plumbing: at call time
                                                   claude_hook_gate_off)

    text = str(command or '')
    mark = _mark_of(text)

    if not mark:
        return {'deploy': False, 'stopped': 0, 'found': [], 'why': '', 'root': '', 'valve': '',
                'judged': '', 'report': '', 'sec': 0.0}

    where = _root_of(text, root)

    if claude_hook_gate_off(CLAUDE_HOOK_GATE_DEPLOY_PASS):
        return {'deploy': True, 'stopped': 0, 'found': [], 'root': where, 'valve': 'env',
                'why': f'gate released via {CLAUDE_HOOK_GATE_DEPLOY_PASS}',
                'judged': '', 'report': '', 'sec': 0.0}

    if claude_hook_gate_command_valve(CLAUDE_HOOK_GATE_DEPLOY_PASS, _deploy_segment(text)):
        return {'deploy': True, 'stopped': 0, 'found': [], 'root': where, 'valve': 'command',
                'why': f'gate released by the command valve {CLAUDE_HOOK_GATE_DEPLOY_PASS}=1',
                'judged': '', 'report': '', 'sec': 0.0}

    started = time.monotonic()
    own = _own_check(where)

    if own is not None:
        # The repo's own code judges: the profile command, else the layer's own src/.
        argv, env, cwd, judged = own
        version = _run_version(argv, cwd)
    else:
        # The fallback: the installed clacoto's precheck, in process — as before.
        _precheck()  # only a deploy reaches here: the names are not needed on the other exits
        judged, version = _judged_installed(), _installed_version()

    key = _verdict_key(where, judged, version)
    cached = _verdict_cache_get(key)
    if cached:
        return cached

    if own is not None:
        rc, out = _run_check(argv, cwd, env)
        stopped = _stops_of(rc, out)
        found, report = [], _report_tail(out)
        # A timeout or a stillborn command names no verdict; a verdict held by a hook-timing
        # stop is not frozen either — see `_timing_held`.
        cacheable = rc in (0, 1) and not _timing_held([], out)
    else:
        found = deploy_precheck(where, skip=CLAUDE_HOOK_GATE_DEPLOY_SKIP)
        stopped = deploy_precheck_stopped(found)
        report = ''
        cacheable = not _timing_held(found, '')

    verdict = {'deploy': True, 'stopped': stopped, 'found': found, 'root': where, 'valve': '',
               'why': f'deploy mark: {mark} (checked {where})',
               'judged': judged, 'report': report, 'sec': round(time.monotonic() - started, 2)}

    if cacheable:
        _verdict_cache_put(key, verdict)

    return verdict


def claude_hook_gate_deploy_format(verdict) -> str:
    """The note for the agent: why the deploy did not go, which code judged, and what to do.

    ⚠ The note names the judge (profile command / repo's own code / plugin cache `<ver>`)
    and the seconds the check took: a held deploy whose judge is the stale plugin cache
    is a different problem than a real finding, and the agent must be able to tell them apart.

    Search: deploy held note what to fix valve named
    """
    if not verdict.get('stopped'):
        return ''

    if verdict.get('report'):
        body = verdict['report']            # an own-code run: its captured output is the report
    else:
        _precheck()  # stop findings present — a deploy; load the formatter
        body = deploy_precheck_format(verdict['found'])

    judged = verdict.get('judged') or 'the installed clacoto precheck'
    sec = verdict.get('sec') or 0.0
    took = (f'The check took {sec:.1f} s.' if not verdict.get('cached') else
            'The check took no time: the verdict of this committed tree is cached, '
            'the findings are from its last run.')
    return '\n'.join((
        f"Deploy held by the gate: stop findings — {verdict['stopped']}.",
        f"({verdict['why']})",
        f'Judged by: {judged}. {took}',
        '',
        body,
        '',
        'Fix the findings and retry. If the deploy is urgent and the fix must wait — '
        f'prefix the deploy command itself with {CLAUDE_HOOK_GATE_DEPLOY_PASS}=1 '
        '(on the same segment as the deploy) and tell the human: the hook reads the valve '
        'from the command text, a prefix never reaches its environment. '
        'Set in the session environment, the variable works too.',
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


def _own_check(where):
    """The repo's own judge as `(argv, env, cwd, judged)`, or None — the in-process fallback.

    Two sources, in order: the machine-local profile's `precheck` command (the reader of
    `deploy_integrate` is reused — the profile format lives in one place), then the checked
    repo being the clacoto layer itself, whose own `src/` judges via
    `python -m clacoto.deploy_.deploy_precheck`.

    ⚠ The profile is gitignored and machine-local — trusted like the user's shell; a
    precheck command is never read from a tracked file. The command is prepared and the
    environment sanitized by `deploy_profile` — the same helper the integration loop uses:
    an inherited `PYTHONPATH` pointing at another checkout must not redirect the checks; a
    command that needs one sets it itself.
    """
    from clacoto.deploy_.deploy_integrate import (DEPLOY_INTEGRATE_PROFILE,  # the layer: at call time
                                                  deploy_integrate_profile)
    from clacoto.deploy_.deploy_profile import deploy_profile_command, deploy_profile_env
    from clacoto.deploy_.deploy_smoke import DEPLOY_SMOKE_MARKERS

    base = Path(where or '.').resolve()
    cmd = deploy_integrate_profile(base).get('precheck')

    if cmd:
        fill = {'python': sys.executable, 'repo': str(base), 'worktree': str(base)}
        return (deploy_profile_command(cmd, fill), deploy_profile_env(), str(base),
                f'the profile precheck command ({DEPLOY_INTEGRATE_PROFILE})')

    if all((base / one).exists() for one in DEPLOY_SMOKE_MARKERS):
        env = {**deploy_profile_env(), 'PYTHONPATH': f'{base / "src"}:{base}'}
        return ([sys.executable, '-m', 'clacoto.deploy_.deploy_precheck', str(base)],
                env, str(base), "the repo's own code (src/)")

    return None


def _run_check(argv, cwd, env) -> tuple:
    """One own-code precheck run: `(return code, whole output)`; a hang or a stillborn command
    is a failure with its partial output, never an exception into the hook."""
    try:
        done = subprocess.run(argv, cwd=str(cwd), env=env, capture_output=True, text=True,
                              timeout=CLAUDE_HOOK_GATE_DEPLOY_TIMEOUT)
    except subprocess.TimeoutExpired as bad:
        part = ''.join(one for one in (bad.stdout, bad.stderr) if isinstance(one, str))
        return None, part + f'\ntimed out after {CLAUDE_HOOK_GATE_DEPLOY_TIMEOUT:g} s'
    except OSError as bad:
        return 127, f'could not run: {bad}'
    return done.returncode, (done.stdout or '') + (done.stderr or '')


def _stops_of(rc, out) -> int:
    """The stop count of an own-code run: the report's count, and a failed exit holds anyway.

    The precheck CLI ends its report with `N stop findings` and exits 1 when N > 0; a
    profile command is the user's own, so both signals are read: a non-zero exit holds
    even when the output names no count, and a named count holds even beside a zero exit.
    """
    counts = CLAUDE_HOOK_GATE_DEPLOY_STOPS.findall(out or '')
    count = int(counts[-1]) if counts else 0
    return max(count, 0 if rc == 0 else 1)


def _report_tail(out: str) -> str:
    """The captured output's tail for the held note — a profile command may print anything."""
    lines = (out or '').splitlines()
    if len(lines) <= CLAUDE_HOOK_GATE_DEPLOY_REPORT_LINES:
        return '\n'.join(lines)
    return '\n'.join([f'… {len(lines) - CLAUDE_HOOK_GATE_DEPLOY_REPORT_LINES} line(s) above cut',
                      *lines[-CLAUDE_HOOK_GATE_DEPLOY_REPORT_LINES:]])


def _timing_held(found, text) -> bool:
    """Whether this verdict is held by a hook-timing `stop` — and then it is not for the cache.

    Timing is the one number taken from the machine of the moment, not from the code on the
    tree: the cache keys on the tree, and a tree that did not move did not re-measure — after
    a false hold the retry would hit the very line that held it (2026-12-18: two test suites
    beside the deploy held the push at `2.0 of its budget`, the retry read the cached verdict,
    and the human reached for the valve). Re-measuring is also the cheaper half of the fix:
    a timing stop was never worth seconds of cache.

    The in-process judge hands structure — `deploy_hooks` marks its timing findings; the
    subprocess judge hands only its report, scanned with `DEPLOY_HOOKS_TIMING_STOP_RE`, the
    line contract of that same check.
    """
    if found:
        return any(one.get('timing') and one.get('level') == 'stop' for one in found)
    if not text:
        return False                             # the in-process judge, nothing found at all

    from clacoto.deploy_.deploy_hooks import DEPLOY_HOOKS_TIMING_STOP_RE  # noqa: PLC0415 — the line contract, at use
    return bool(DEPLOY_HOOKS_TIMING_STOP_RE.search(text))


def _judged_installed() -> str:
    """Which installed clacoto judges on the in-process path: the plugin cache version when
    the module lives there, else the module's own place — the note must name the judge."""
    import clacoto.deploy_.deploy_precheck as dp                         # the layer: at call time

    ver = _cache_ver(dp.__file__)
    return f'plugin cache {ver}' if ver else f'the installed clacoto ({dp.__file__})'


def _cache_ver(path) -> str:
    """The version directory of a plugin-cache module path, empty when it lives elsewhere.

    The cache layout is `…/plugins/cache/<marketplace>/<plugin>/<ver>/…` — the version is
    the third component after `cache`.
    """
    parts = Path(str(path)).parts
    for i, one in enumerate(parts):
        if one == 'cache' and i > 0 and parts[i - 1] == 'plugins' and len(parts) > i + 3:
            return parts[i + 3]
    return ''


def _git_state(where) -> tuple:
    """(the HEAD tree hash, whether the tracked working tree is clean); ('', …) — git can't say.

    The tree, not the commit hash: an empty commit and a content-free rebase must not run
    checks that did not change — and two commits of the same content are one verdict. The
    clean flag is the tracked tree only (`--untracked-files=no`): logs and notes lying next
    to the code change nothing the checks read.

    Search: git head tree hash rev-parse, working tree clean flag status porcelain
    """
    try:
        head = subprocess.run(['git', '-C', str(where), 'rev-parse', 'HEAD^{tree}'],
                              capture_output=True, text=True, check=False)
        if head.returncode != 0:
            return '', False

        work = subprocess.run(['git', '-C', str(where), 'status', '--porcelain',
                               '--untracked-files=no'],
                              capture_output=True, text=True, check=False)
    except OSError:
        return '', False

    if work.returncode != 0:
        return '', False

    return head.stdout.strip(), not work.stdout.strip()


def _verdict_key(where, judged, version) -> str:
    """The identity of the verdict: repo + committed tree + the code of the checks; '' — none.

    No tree, or a dirty tracked tree — no key, and with it no cache: the check runs every
    time, exactly as before the cache existed.

    Search: deploy verdict cache key head tree check version dirty tree
    """
    tree, clean = _git_state(where)
    if not tree or not clean:
        return ''

    blob = json.dumps({'root': str(Path(str(where)).resolve()), 'tree': tree,
                       'judge': str(judged), 'version': str(version)}, sort_keys=True)

    return hashlib.sha256(blob.encode('utf-8')).hexdigest()


def _run_version(argv, cwd) -> str:
    """The identity of an own-code run: its command line and directory — the profile's text
    and the paths it carries are inside argv; an edited profile changes the key by itself.

    Search: check version identity, precheck command line and cwd
    """
    blob = json.dumps([str(o) for o in argv] + [str(cwd)])

    return hashlib.sha256(blob.encode('utf-8')).hexdigest()[:16]


def _installed_version() -> str:
    """The identity of the in-process judge: its place (the plugin cache version) and its
    stamp on disk — an updated install changes the key, a cached verdict of the old code dies.

    Search: installed clacoto version stamp mtime, plugin cache identity
    """
    import clacoto.deploy_.deploy_precheck as dp                         # the layer: at call time

    try:
        stamp = str(Path(dp.__file__).stat().st_mtime_ns)
    except OSError:
        stamp = ''

    return f'{_cache_ver(dp.__file__)}:{stamp}'


def _verdict_cache_dir() -> Path:
    """Where the verdict files live; None — no cache for this call.

    The env name wins; under pytest without it there is no cache — tests do not write into
    the home `~/.cache` (the journal rule, the same reasoning). The home is read at call
    time, so a temporary home redirects the cache.

    Search: deploy verdict cache directory, pytest guard temporary home redirect
    """
    override = os.environ.get(CLAUDE_HOOK_GATE_DEPLOY_CACHE_DIR_ENV)
    if override:
        return Path(override)

    if 'PYTEST_CURRENT_TEST' in os.environ:
        return None

    return Path(os.path.expanduser(CLAUDE_HOOK_GATE_DEPLOY_CACHE_DIR))


def _verdict_cache_get(key: str, now: float | None = None) -> dict:
    """The stored verdict of this key; {} — nothing cached, or it aged out.

    A held verdict answers from the cache only within the TTL — a transient check failure
    must not hold the next push forever; a clean verdict stands until the key moves. The
    file carries its own key: a stale or foreign file answers nothing.

    Search: cached deploy verdict read held verdict ttl expiry
    """
    folder = _verdict_cache_dir()
    if not key or folder is None:
        return {}

    try:
        raw = json.loads((folder / (key[:24] + '.json')).read_text(encoding='utf-8'))
        verdict = raw['verdict']
        if raw['key'] != key or not isinstance(verdict, dict) or not verdict.get('deploy'):
            return {}
        if (verdict.get('stopped')
                and (time.time() if now is None else now) - float(raw.get('at') or 0.0)
                > CLAUDE_HOOK_GATE_DEPLOY_CACHE_HELD_S):
            return {}
    except (OSError, ValueError, KeyError, TypeError):
        return {}

    return {**verdict, 'cached': True, 'sec': 0.0,
            'why': str(verdict.get('why') or '') + ' (verdict cached — the committed tree'
                                                   ' and the checks have not moved)'}


def _verdict_cache_put(key: str, verdict: dict) -> None:
    """Store the verdict; whatever the cache runs into, the gate goes on — a cache is never
    a reason to hold or to skip a deploy check.

    Search: deploy verdict cache write atomic replace tmp
    """
    folder = _verdict_cache_dir()
    if not key or folder is None:
        return

    try:
        folder.mkdir(parents=True, exist_ok=True)
        body = {one: verdict.get(one) for one in ('deploy', 'stopped', 'found', 'why', 'root',
                                                  'valve', 'judged', 'report', 'sec')}
        tmp = folder / (key[:24] + f'.{os.getpid()}.tmp')
        tmp.write_text(json.dumps({'at': time.time(), 'key': key, 'verdict': body}),
                       encoding='utf-8')
        os.replace(tmp, folder / (key[:24] + '.json'))
    except (OSError, TypeError, ValueError):
        pass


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

    layer_root = str(Path(__file__).resolve().parents[3])
    sys.path.insert(0, layer_root)    # the layer root, when no launcher laid it
    sys.path.insert(0, layer_root + '/src')    # the core package floor
    sys.path.insert(0, layer_root + '/hooks')    # the hook package floor
    sys.path.insert(0, layer_root + '/scripts')    # the plugin package floor
    import os                                                      # noqa: E402 — stdlib, and only for the shim
    os.environ.setdefault('CLACOTO_PATH_ROOT', layer_root)         # the base root around the installed tools
    import clacoto_tools.path                                             # noqa: F401,E402 — lays src/, scripts/, hooks/ out
    clacoto_tools.path.clacoto_path_demote(__file__)                      # this directory below the floors: the plumbing is a package

    from claude_hook.claude_hook import claude_hook_cli             # noqa: E402 — the pipe in, the answer out, the code

    raise SystemExit(claude_hook_cli(claude_hook_gate_deploy, HOOK))