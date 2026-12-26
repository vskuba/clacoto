"""
The stray-file gate: temp output belongs in /tmp, not in the project root.

Works as a Claude Code hook, common to all projects, on three events of one session:

    PreToolUse Bash   the command is parsed for output targets; a target that would
                      appear in a git work tree untracked and not ignored — cancel once
    UserPromptSubmit  the first prompt takes a snapshot of the untracked files (the baseline)
    Stop              new untracked files against the snapshot — a one-time reminder,
                      not a hard block

## ⚠⚠ Why a gate, when the rule is written down

The owner's rule "temp files always go to /tmp" stood in the instructions, and still a
session root collected `it.txt` (`python -X importtime … 2> it.txt`), `err`, `err2`,
`err.txt`, a PNG probe screenshot — and `tool_`: an agent ran `import tool_` in **bash**,
and ImageMagick's `import` grabbed the screen into a file of that name. A reminder that
depends on the memory of the one it is addressed to does not work by design — the same
reason as in `claude_hook_gate_tool_exists_check`. Hence the gate: it stands in the path.

## ⚠⚠ It cancels once, it does not hold

The second identical attempt passes (the memory key is the resolved target path). A gate
that cancels always is a gate that gets removed: sometimes the file really belongs in the
project. Its task is to make the agent **look** at where the output lands, not to forbid it.

## What counts as an output target

Shell redirects (`>`, `>>`, `2>`, `&>`, `>|` forced, `>& file`), `tee [-a] FILE`,
and the output flags of a small evidence-based tool list: `curl -o/--output`,
`wget -O/--output-document`, `pandoc -o/--output`, `gs -o/-sOutputFile=`,
`script FILE`; for `convert`/`magick`/`ffmpeg` the output is the **last argument**.
The command is cut into simple commands by the shell separators, and `cd X` / `pushd X`
segments move the effective directory — `cd sub && cmd > f` writes `sub/f`, not `f`.
The tokenizer is `shlex` with punctuation characters: quotes are honoured, a redirect
inside a quoted string is text, not an operator. Heredoc bodies are skipped whole:
`cat <<EOF` with `> x` inside the body writes nothing.

Exempt (never cancelled): `/dev/*`, `/tmp/**`, `$TMPDIR/**`, process substitution,
fd duplicates (`2>&1`), dynamic targets (`$VAR` that does not resolve, backticks),
doc placeholders (`<file>`, `{file}` — templates, not paths), anything outside a git
work tree, tracked files (`git ls-files`), ignored files (`git check-ignore`), and the
layer's own artifact dirs (`CLACOTO_ARTIFACT_DIRS` — `.clacoto/report/` and the legacy
twin). A `cd` the gate cannot resolve (`cd $(…)`, an unset `$VAR`) makes the effective
directory unknowable: relative targets after it are exempt too — the gate must not
cancel on a directory it cannot know. `~` and environment variables are expanded both
in redirect targets and in `cd` arguments, with the hook's own environment.

## The `import` rule

A bash command whose first word (after env assignments and `cd … &&`) is `import`,
while ImageMagick's `import` is on PATH — cancelled once with the explanation: in bash
`import` is the screen grabber, for Python use `python -c 'import …'`. The check is
evidence-based: `import -version` must name ImageMagick, a foreign `import` is not ours.

## The Stop backstop

Only inside git repos, silent when nothing new. The baseline is the untracked set
(`git status --porcelain -z --untracked-files=normal`) at the first prompt, kept in the
gate spot dir under the session id. New untracked + not ignored files — a reminder naming
them: delete, move to /tmp, or add to .gitignore if they are legit. One reminder per
episode (`stop_hook_active` and the nit budget both release the turn), so the turn is
never held to the death. No baseline (the hook was registered mid-session) — take one
and stay silent: holding what was not seen is a false stop.

The valve for the whole gate: `CLAUDE_GATE_STRAY_FILE_PASS=1` — in the environment, or prefixed
on the Bash command itself (`claude_hook_gate_off`).

Search: stray files temp output bash redirects gate, untracked files stop reminder
Documentation: claude_hook_gate_stray_file
"""
import os
import re
import shlex
import shutil
import subprocess
from pathlib import Path

HOOK = {'event': 'PreToolUse', 'matcher': 'Bash', 'kind': 'gate',
        'budget_ms': 100, 'valve': 'CLAUDE_GATE_STRAY_FILE_PASS'}

# The tools the PreToolUse check stands on.
CLAUDE_HOOK_GATE_STRAY_FILE_TOOLS = ('Bash',)

# The valve: the environment variable that removes the gate entirely. ⚠ The name is its own
# and long — the same contract as in the neighbouring gates (`claude_hook_gate_off`).
CLAUDE_HOOK_GATE_STRAY_FILE_PASS = 'CLAUDE_GATE_STRAY_FILE_PASS'

# Where the shown is remembered. ⚠ Not in the project: the gate is common, and there are many projects.
CLAUDE_HOOK_GATE_STRAY_FILE_SEEN = Path.home() / '.cache' / 'claude_hook_gate_stray_file_seen.json'

# How many cancellations per target. One: see ⚠⚠ "cancels once" in the module docstring.
CLAUDE_HOOK_GATE_STRAY_FILE_ASKS = 1

# The session scratch dir, when the harness exports one: the suggestion names it instead of /tmp.
CLAUDE_HOOK_GATE_STRAY_FILE_SCRATCH_ENV = 'CLAUDE_SESSION_SCRATCH_DIR'

# How many new files the Stop reminder names; the rest is one count line.
CLAUDE_HOOK_GATE_STRAY_FILE_LIST = 20

# Seconds for one git question. The gate stands on every Bash: a hung git must not hang the session.
CLAUDE_HOOK_GATE_STRAY_FILE_GIT_TIMEOUT = 10

# Shell separators and subshell bounds: between them a new simple command starts.
_CLACOTO_STRAY_SEPARATORS = frozenset({';', '&&', '||', '|', '&', '\n', '(', ')', '<(', '>('})

# Redirect operators whose next token is a file target. `<<`/`<<<` are deliberately absent:
# a heredoc delimiter and a here-string word are data, not files.
_CLACOTO_STRAY_REDIRECTS = frozenset({'>', '>>', '&>', '&>>', '>|', '>&'})

# An environment assignment leading a command: `FOO=bar cmd` — the command is the next word.
_CLACOTO_STRAY_ASSIGN = re.compile(r'^[A-Za-z_][A-Za-z0-9_]*=')

# A doc placeholder in angle brackets: `<ref>`, `<uuid|external_id>`, `<file>.json`. Tokenized
# as written, its `<`/`>` become input/output redirect operators which eat the neighbouring
# words — the next flag (`--title`) or residue (`.json`, `<`) then looks like an output file.
# Neutralized before tokenization. ⚠ A real adjacent `<word>rest` redirect pair looks the same
# and is missed: doc templates are the common case, that bash idiom is not. The lookbehinds
# keep a heredoc line (`cat <<EOF > f`) and a `${VAR}` expansion alone; the closing `>` must
# glue to the name.
_CLACOTO_STRAY_PLACEHOLDER = re.compile(r"(?<!<)<[A-Za-z_](?:[^<>]*[^\s<>])?>(?![<>])|(?<!\$)\{[A-Za-z_][^{}]*\}")

# What a placeholder is replaced with: one plain word, recognizable again in `_resolved`.
_CLACOTO_STRAY_PLACEHOLDER_TOKEN = '{placeholder}'

# The effective directory after a `cd` the gate could not resolve (`cd $(…)`, an unset `$VAR`):
# relative targets are then unjudgeable — the gate must not guess a directory it cannot know.
_CLACOTO_STRAY_UNKNOWN_CWD = object()

# The output flags of the small evidence-based tool list: short, long, and the `=` form.
_CLACOTO_STRAY_OUTPUT_FLAGS = {
    'curl': ('-o', '--output'),
    'wget': ('-O', '--output-document'),
    'pandoc': ('-o', '--output'),
    'gs': ('-o',),
}

# `script` flags that take a value: the value is not the typescript file.
_CLACOTO_STRAY_SCRIPT_VALUE_FLAGS = frozenset({'-c', '--command', '--log-out', '--log-in', '--log-io'})


def claude_hook_gate_stray_file(event: dict) -> dict:
    """The gate's answer on the event — one of three shapes by the event name.

    Args:
        event: the hook input: a `PreToolUse` Bash call, a `UserPromptSubmit` prompt,
            or a `Stop` at the turn end.

    Returns:
        dict: a `deny` answer on a stray target (first time only), a `block` answer with
        the one-time reminder on `Stop`, `{}` everywhere else.

    Search: stray gate hook answer stop reminder prompt baseline
    """
    data = event or {}
    name = str(data.get('hook_event_name') or '')

    if name == 'Stop':
        staged = claude_hook_gate_stray_file_stop(data)
        if not staged:
            return {}
        from clacoto.hook_.claude_hook.gate.claude_hook_gate_answer import claude_hook_gate_answer
        return claude_hook_gate_answer('Stop', claude_hook_gate_stray_file_widget(staged),
                                       claude_hook_gate_stray_file_stop_format(staged),
                                       details='\n'.join(str(one) for one in staged.get('fresh') or []))

    if name == 'UserPromptSubmit':
        claude_hook_gate_stray_file_snapshot(data)

        return {}

    got = data.get('tool_input') or {}
    verdict = claude_hook_gate_stray_file_verdict(got.get('command') or '', data.get('cwd') or '.')
    if not verdict['block']:
        return {}

    scratch = os.environ.get(CLAUDE_HOOK_GATE_STRAY_FILE_SCRATCH_ENV) or '/tmp'
    found = verdict.get('found') or []
    variant = 'import' if any(item.get('kind') == 'import' for item in found) else 'target'
    staged = {**verdict, 'scratch': scratch, 'variant': variant}
    from clacoto.clacoto.clacoto_hook_widgets import clacoto_hook_widgets_stage
    from clacoto.hook_.claude_hook.gate.claude_hook_gate_answer import claude_hook_gate_answer
    clacoto_hook_widgets_stage(__name__, staged, claude_hook_gate_stray_file_widget(staged).state)
    return claude_hook_gate_answer('PreToolUse', claude_hook_gate_stray_file_widget(staged),
                                   claude_hook_gate_stray_file_format(staged))


def claude_hook_gate_stray_file_verdict(command, cwd='.', seen_path=None, now=None) -> dict:
    """Whether to let this bash command through.

    Args:
        command: the command text about to run.
        cwd: the session directory the command starts in.
        seen_path: where the memory lies; empty — `CLAUDE_HOOK_GATE_STRAY_FILE_SEEN`.
        now: the epoch "now"; only for tests.

    Returns:
        dict: `{block, found, why}` — whether to cancel, the stray targets themselves
        (`{'kind', 'key', 'target'/'cwd'}`), and a line about the decision.

    ⚠⚠ The second identical attempt passes — the memory is written **right here**, not by
    the caller. A target that turned exempt (tracked, ignored, moved to /tmp) closes its
    episode: `forget`, so a later stray write of the same name is cancelled again.

    Search: stray output target bash command verdict cancels once
    """
    from clacoto.hook_.claude_hook.gate.claude_hook_gate import (claude_hook_gate_asked,          # the plumbing: at call time
                                      claude_hook_gate_forget, claude_hook_gate_off,
                                      claude_hook_gate_remember, claude_hook_gate_spot)

    seen = claude_hook_gate_spot(seen_path or CLAUDE_HOOK_GATE_STRAY_FILE_SEEN)

    if claude_hook_gate_off(CLAUDE_HOOK_GATE_STRAY_FILE_PASS, command=command):
        return {'block': False, 'found': [], 'why': f'released via {CLAUDE_HOOK_GATE_STRAY_FILE_PASS}'}

    items = claude_hook_gate_stray_file_targets(command, cwd)

    if not items:
        return {'block': False, 'found': [], 'why': 'no output targets'}

    found = []

    for item in items:
        if not _stray(item):
            claude_hook_gate_forget(item['key'], seen)

            continue

        if claude_hook_gate_asked(item['key'], seen, now=now) >= CLAUDE_HOOK_GATE_STRAY_FILE_ASKS:
            continue                                   # already shown — the retry passes

        claude_hook_gate_remember(item['key'], seen, now=now)
        found.append(item)

    if found:
        _journal('cancel_once', found[0]['key'],
                 [str(one.get('target') or one.get('cwd') or one['key']) for one in found])

        return {'block': True, 'found': found, 'why': 'stray output in a git work tree'}

    return {'block': False, 'found': [], 'why': 'targets are exempt or already shown'}


def claude_hook_gate_stray_file_targets(command, cwd='.') -> list:
    """The output targets of a command, resolved against the effective directory.

    Args:
        command: the command text.
        cwd: the directory the command starts in.

    Returns:
        list: `[{'kind': 'output'|'import', 'key', 'target'|'cwd'}]` — one item per distinct
        target; `key` is what the one-shot memory counts as one episode. Empty — nothing
        to judge (the common answer: `ls` has no targets and costs no git call).

    ⚠ A command that does not tokenize (an unclosed quote) gives an empty list: a silent
    gate is better than broken work.
        Search: stray output targets, files the command writes elsewhere
    """
    here = Path(os.path.abspath(os.path.expanduser(str(cwd or '.'))))
    items = {}

    for segment in _segments(_neutralize_placeholders(str(command or ''))):
        targets, step, is_import = _segment_targets(segment, here)

        if step is not None:
            here = step

        if is_import:
            place = '' if here is _CLACOTO_STRAY_UNKNOWN_CWD else str(here)
            items.setdefault(f'import:{place}', {'kind': 'import', 'key': f'import:{place}',
                                                 'cwd': place})

        for word in targets:
            path = _resolved(word, here)

            if path is not None:
                items.setdefault(str(path), {'kind': 'output', 'key': str(path), 'target': str(path)})

    return list(items.values())


def claude_hook_gate_stray_file_widget(verdict) -> 'Widget':
    """The stray-file remark as the three-line message: `STRAY FILE [STOPPED ONCE] "<target>"`.

    Search: stray file widget, three-line message, stray note look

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
    if 'root' in verdict and 'fresh' in verdict:
        return claude_hook_gate_stray_file_stop_widget(verdict)
    if not verdict.get('block'):
        return Widget(state='silent', parts=())
    found = verdict.get('found') or []
    if any(isinstance(one, dict) and one.get('kind') == 'import' for one in found):
        return widget_message('STRAY FILE', 'STOPPED ONCE', 'bad', 'import',
                              'in bash this takes a screenshot, it is not Python',
                              "python -c 'import …'", state='import')
    target = str((found[0] or {}).get('target') or '') if found and isinstance(found[0], dict) else ''
    scratch = str(verdict.get('scratch') or os.environ.get(
        CLAUDE_HOOK_GATE_STRAY_FILE_SCRATCH_ENV) or '/tmp')
    name = target.rsplit('/', 1)[-1] if target else 'shot.png'
    return widget_message('STRAY FILE', 'STOPPED ONCE', 'bad', name,
                          'a temporary file lands in the project',
                          f'{scratch.rstrip("/")}/{name}', state='target')


def claude_hook_gate_stray_file_format(verdict) -> str:
    """The remark for the agent: what was blocked and where the output belongs instead, drawn plain.

        Search: stray note text, format the stray file reminder
        """
    from clacoto.widget_.widget_plain import widget_plain    # the draw: at call time

    return widget_plain(_claude_hook_gate_stray_file_agent_widget(verdict))


def claude_hook_gate_stray_file_stop_format(payload) -> str:
    """The Stop reminder text for a fixed `{root, fresh}` input (the approved look), drawn plain.

    Search: render stray file stop reminder, approved stray file look
    """
    from clacoto.widget_.widget_plain import widget_plain    # the draw: at call time

    return widget_plain(_claude_hook_gate_stray_file_stop_agent_widget(payload))


def claude_hook_gate_stray_file_snapshot(data: dict, seen_path=None, now=None) -> None:
    """Take the session baseline at the first prompt: the untracked set of the work tree.

    Args:
        data: the hook input — `session_id`, `cwd`.
        seen_path: where the memory lies; empty — the default.
        now: the epoch "now"; only for tests.

    ⚠ Only the first prompt of a session: a later prompt must not move the baseline —
    files littered in the first turn would become "already there" and never be named.
    Not a git repo, no git answer — nothing is written, the Stop backstop stays silent.

    Search: session baseline untracked snapshot first prompt
    """
    from clacoto.hook_.claude_hook.gate.claude_hook_gate import (claude_hook_gate_note,          # the plumbing: at call time
                                      claude_hook_gate_noted, claude_hook_gate_off,
                                      claude_hook_gate_spot)

    if claude_hook_gate_off(CLAUDE_HOOK_GATE_STRAY_FILE_PASS):
        return

    seen = claude_hook_gate_spot(seen_path or CLAUDE_HOOK_GATE_STRAY_FILE_SEEN)
    root = _work_tree(data.get('cwd') or '.')
    sid = str(data.get('session_id') or '')

    if not root or not sid or claude_hook_gate_noted(f'snap:{sid}', seen, now=now):
        return

    files = _untracked(root)

    if files is not None:
        claude_hook_gate_note(f'snap:{sid}', seen, {'root': root, 'files': sorted(files)}, now=now)
        _journal('baseline', f'snap:{sid}', files, root=root)


def claude_hook_gate_stray_file_stop(data: dict, seen_path=None, now=None) -> dict:
    """The one-time reminder at turn end: new untracked files against the session baseline.

    Args:
        data: the hook input — `session_id`, `cwd`, `stop_hook_active`.
        seen_path: where the memory lies; empty — the default.
        now: the epoch "now"; only for tests.

    Returns:
        dict: `{'root': root, 'fresh': fresh}` naming the new files, or `{}` — the turn
        is released. Empty on any of: the valve, `stop_hook_active` (the reminder itself
        caused this stop), not a git repo, no baseline (take one and stay silent), nothing
        new, already reminded.

    Search: stop backstop one-time reminder new untracked files
    ⚠ The artifact dirs are exempt here too: the layer's own reports are not litter.
    ⚠ Nothing new closes the episode (`forget`): litter that appears again later is named
    again, instead of staying silent by a yesterday's reminder.
    """
    from clacoto.hook_.claude_hook.gate.claude_hook_gate import (claude_hook_gate_forget,         # the plumbing: at call time
                                      claude_hook_gate_asked, claude_hook_gate_note,
                                      claude_hook_gate_noted, claude_hook_gate_off,
                                      claude_hook_gate_remember, claude_hook_gate_spot)

    if claude_hook_gate_off(CLAUDE_HOOK_GATE_STRAY_FILE_PASS) or data.get('stop_hook_active'):
        return {}

    seen = claude_hook_gate_spot(seen_path or CLAUDE_HOOK_GATE_STRAY_FILE_SEEN)
    root = _work_tree(data.get('cwd') or '.')
    sid = str(data.get('session_id') or '')

    if not root or not sid:
        return {}

    current = _untracked(root)

    if current is None:
        return {}

    snap = claude_hook_gate_noted(f'snap:{sid}', seen, now=now)

    if not snap or snap.get('root') != root:
        # No baseline (the hook arrived mid-session) or the session moved to another repo:
        # take one now and stay silent — holding what was not seen is a false stop.
        claude_hook_gate_note(f'snap:{sid}', seen, {'root': root, 'files': sorted(current)}, now=now)
        _journal('baseline', f'snap:{sid}', current, root=root)

        return {}

    fresh = sorted(_fresh_files(root, current - set(snap.get('files') or [])))
    key = f'stop:{sid}'

    if not fresh:
        claude_hook_gate_forget(key, seen)

        return {}

    if claude_hook_gate_asked(key, seen, now=now) >= CLAUDE_HOOK_GATE_STRAY_FILE_ASKS:
        return {}

    claude_hook_gate_remember(key, seen, now=now)
    _journal('reminder', key, fresh, root=root)
    from clacoto.clacoto.clacoto_hook_widgets import clacoto_hook_widgets_stage
    staged = {'root': root, 'fresh': fresh}
    clacoto_hook_widgets_stage(__name__, staged, claude_hook_gate_stray_file_stop_widget(staged).state)

    return staged


def claude_hook_gate_stray_file_stop_widget(payload) -> 'Widget':
    """The Stop reminder as the three-line message: `STRAY FILE [N FILES] "<fresh>"`.

    Search: stray file stop widget, three-line message, stop reminder look

    The person sees the three lines; the full reminder for the agent is the
    `_agent_widget` below. The widget modules are imported here, not at the
    top, so a silent Stop imports no more than before.
    """
    from clacoto.hook_.claude_hook.gate.claude_hook_gate_answer import claude_hook_gate_answer_failure_widget
    from clacoto.widget_.widget import Widget
    from clacoto.widget_.widget_message import widget_message

    payload = payload or {}
    if payload.get('func'):
        return claude_hook_gate_answer_failure_widget(payload)
    fresh = list(payload.get('fresh') or [])
    if not fresh and not payload.get('root'):
        return Widget(state='silent', parts=())
    return widget_message('STRAY FILE', f'{len(fresh)} FILES', 'warn',
                          ', '.join(str(one) for one in fresh),
                          'new files are left in the project',
                          'commit them, or move them to /tmp', state='stop')


def _fresh_files(root: str, entries) -> set:
    """The new untracked entries as file paths, the artifact dirs taken out.

    ⚠ `--untracked-files=normal` collapses an untracked directory into one entry (`dir/`):
    a new directory is expanded into its files (`git ls-files --others --exclude-standard`),
    so the artifact filter sees the real paths — `.clacoto/` as a whole is not an artifact
    dir, but `.clacoto/report/run.md` inside it is.
    """
    fresh = set()

    for one in entries:
        if one.endswith('/'):
            if _artifact(one.rstrip('/')):
                continue

            listed = _git(root, 'ls-files', '--others', '--exclude-standard', '--', one)

            if listed is not None and listed.returncode == 0:
                fresh.update(line for line in listed.stdout.splitlines() if not _artifact(line))

            continue

        if not _artifact(one):
            fresh.add(one)

    return fresh


def _segments(command: str) -> list:
    """The command cut into simple commands: token lists between the shell separators.

    ⚠ Heredoc bodies are skipped whole (from the newline after `<< DELIM` to a line equal
    to the delimiter): a `> x` inside the body is text, not a redirect. A here-string
    (`<<<`) word is data too. An unclosed quote — an empty list, the gate stays silent.
    """
    lexer = shlex.shlex(command, posix=True, punctuation_chars='();<>|&\n')
    lexer.whitespace = ' \t\r'                         # newline is a token: heredoc bodies are cut by lines
    lexer.whitespace_split = True

    try:
        tokens = list(lexer)
    except ValueError:
        return []

    segments, cur = [], []
    pending = heredoc = None
    i = 0

    while i < len(tokens):
        token = tokens[i]

        if heredoc is not None:                        # inside the body: only the terminator matters
            if token == '\n' and i + 1 < len(tokens) and tokens[i + 1] == heredoc:
                heredoc = None
                i += 2

                continue

            i += 1

            continue

        if token == '\n':
            if cur:
                segments.append(cur)
                cur = []

            if pending is not None:                    # the body starts after this newline
                heredoc, pending = pending, None

            i += 1

            continue

        if token in _CLACOTO_STRAY_SEPARATORS:
            if cur:
                segments.append(cur)
                cur = []

            i += 1

            continue

        if token in ('<<', '<<-'):
            if i + 1 < len(tokens):
                pending = tokens[i + 1].lstrip('-')
                i += 2

                continue

            i += 1

            continue

        if token == '<<<':
            i += 2                                     # the here-string word is data

            continue

        cur.append(token)
        i += 1

    if cur:
        segments.append(cur)

    return segments


def _segment_targets(tokens: list, here) -> tuple:
    """One simple command: `(target words, new cwd or None, is an import call)`.

    ⚠ The first word is taken after env assignments; a path to the tool (`/usr/bin/curl`)
    is the tool by its basename. `cd`/`pushd` move the effective directory for what follows;
    `here` may be `_CLACOTO_STRAY_UNKNOWN_CWD` when an earlier `cd` could not be resolved.
    """
    i = 0

    while i < len(tokens) and _CLACOTO_STRAY_ASSIGN.match(tokens[i]):
        i += 1

    if i >= len(tokens):
        return [], None, False

    cmd = tokens[i].rsplit('/', 1)[-1]
    args = tokens[i + 1:]

    if cmd in ('cd', 'pushd'):
        words = [word for word in args if not word.startswith('-')]

        if words:
            place = _place(here, words[0])

            return [], (_CLACOTO_STRAY_UNKNOWN_CWD if place is None else place), False

        if cmd == 'cd' and not args:
            return [], Path(os.path.expanduser('~')), False   # `cd` alone: bash goes home

        return [], _CLACOTO_STRAY_UNKNOWN_CWD, False           # `cd -`, `pushd`: OLDPWD is unknowable

    if cmd == 'import':
        return [], None, True

    targets, positional = _redirects(args)

    if cmd == 'tee':
        targets += [word for word in positional if not word.startswith('-')]
    elif cmd == 'script':
        targets += _script_file(positional)
    elif cmd in _CLACOTO_STRAY_OUTPUT_FLAGS:
        targets += _flag_files(cmd, positional)
    elif cmd in ('convert', 'magick', 'ffmpeg') and positional and not positional[-1].startswith('-'):
        targets.append(positional[-1])                 # the output is the last argument

    return targets, None, False


def _redirects(args: list) -> tuple:
    """Split the argument tokens into `(redirect targets, positional words)`.

    ⚠ An input redirect (`< f`) takes its word out of the positional ones: `tee < in.txt`
    gives tee no file argument at all. A bare number right before an operator is the fd
    prefix (`2>`), not an argument either.
    """
    targets, positional = [], []
    i = 0

    while i < len(args):
        word = args[i]

        if word in _CLACOTO_STRAY_REDIRECTS:
            if positional and positional[-1].isdigit():
                positional.pop()

            if i + 1 < len(args):
                targets.append(args[i + 1])
                i += 2

                continue
        elif word == '<':
            i += 2                                     # the input word is not an argument

            continue

        positional.append(word)
        i += 1

    return targets, positional


def _flag_files(cmd: str, args: list) -> list:
    """The output-file arguments of a tool with output flags: `-o f`, `-of`, `--output=f`."""
    flags = _CLACOTO_STRAY_OUTPUT_FLAGS[cmd]
    short = flags[0]
    long = flags[1] if len(flags) > 1 else ''
    targets = []
    i = 0

    while i < len(args):
        word = args[i]

        if word == short or (long and word == long):
            if i + 1 < len(args):
                targets.append(args[i + 1])
                i += 2

                continue
        elif word.startswith(short) and len(word) > len(short) and not word.startswith('--'):
            targets.append(word[len(short):])          # the attached form: -oFILE
        elif long and word.startswith(long + '='):
            targets.append(word[len(long) + 1:])
        elif cmd == 'gs' and word.startswith('-sOutputFile='):
            targets.append(word[len('-sOutputFile='):])

        i += 1

    return targets


def _script_file(args: list) -> list:
    """The typescript file of `script`: the first positional argument, flag values skipped."""
    i = 0

    while i < len(args):
        word = args[i]

        if word in _CLACOTO_STRAY_SCRIPT_VALUE_FLAGS:
            i += 2

            continue

        if not word.startswith('-'):
            return [word]

        i += 1

    return []


def _place(here, word: str):
    """The directory from a `cd` argument, or None when it cannot be known.

    `~` and environment variables are expanded (with the hook's own environment), a relative
    directory is taken against `here`. None when the word stays dynamic — `$(…)`, backticks,
    an unset `$VAR` — or `here` itself is already unknown: the gate must not resolve targets
    against a directory a shell variable was about to name.
    """
    expanded = os.path.expanduser(os.path.expandvars(word))

    if not expanded:
        return Path(os.path.expanduser('~'))           # `cd ""`: bash takes it as no argument

    if '$' in expanded or '`' in expanded:
        return None

    place = Path(expanded)

    if place.is_absolute():
        return place

    return here / place if isinstance(here, Path) else None    # relative: needs a known `here`


def _resolved(word: str, here):
    """The absolute target path, or None when it is not a file the gate can judge.

    None for: fd duplicates (`2>&1` — a bare number), `&`-prefixed and process-substitution
    words, placeholders (`<file>`, `{file}`), dynamic targets (`$VAR`/backticks that do not
    resolve), and relative words after a `cd` that could not be resolved. `~` and environment
    variables are expanded; a relative path is against the effective directory.
    """
    word = word.strip()

    if not word or word.isdigit() or word.startswith(('&', '(', '$(', '`', '<', '{')):
        return None

    expanded = os.path.expanduser(os.path.expandvars(word))

    if '$' in expanded or '`' in expanded:
        return None

    path = Path(expanded)

    if not path.is_absolute():
        if not isinstance(here, Path):                 # dynamic cd: the directory cannot be known
            return None

        path = here / path

    return Path(os.path.normpath(str(path)))


def _neutralize_placeholders(command: str) -> str:
    """Doc placeholders in the text, before tokenization: `<file>` is a slot, not a redirect.

    ⚠ The trade-off is stated at the pattern: an adjacent `<in>out` redirect pair — the same
    bytes as a placeholder — is neutralized too, so such a write is missed. Doc templates are
    everywhere (a wrong cancel on each of them is a real nuisance); that bash idiom is not.
    """
    return _CLACOTO_STRAY_PLACEHOLDER.sub(_CLACOTO_STRAY_PLACEHOLDER_TOKEN, command)


def _stray(item: dict) -> bool:
    """Whether this target would litter a work tree: the git questions, only for a candidate."""
    if item['kind'] == 'import':
        return _import_is_imagemagick()

    target = Path(item['target'])

    if _temp_or_device(target):
        return False

    root = _work_tree(target.parent)

    if not root:
        return False                                   # outside a git work tree — not our business

    try:
        rel = target.relative_to(root)
    except ValueError:
        return False

    if _artifact(str(rel)):
        return False

    listed = _git(root, 'ls-files', '--', str(rel))

    if listed is not None and listed.returncode == 0 and listed.stdout.strip():
        return False                                   # tracked — a project file, not litter

    ignored = _git(root, 'check-ignore', '-q', '--', str(rel))

    return not (ignored is not None and ignored.returncode == 0)


def _artifact(rel: str) -> bool:
    """The path is under the layer's own artifact dirs (`.clacoto/report/`, the legacy twin)."""
    from clacoto.project.project import (CLACOTO_ARTIFACT_DIRS,     # the layer: at call time
                                         CLACOTO_DIR, CLACOTO_LEGACY_DIR)

    parts = Path(rel).parts

    return (len(parts) > 1 and parts[0] in (CLACOTO_DIR, CLACOTO_LEGACY_DIR)
            and parts[1] in CLACOTO_ARTIFACT_DIRS)


def _temp_or_device(target: Path) -> bool:
    """The target is in the temp dir (or $TMPDIR) or under /dev — never litter."""
    roots = ['/tmp', os.environ.get('TMPDIR') or '/tmp', '/dev']
    text = str(target)
    real = os.path.realpath(text)

    for root in roots:
        root = os.path.realpath(root)

        if text == root or text.startswith(root + '/') or real == root or real.startswith(root + '/'):
            return True

    return False


def _work_tree(directory) -> str:
    """The git work tree root of a directory; empty — not a repo (or git did not answer).

    ⚠ The directory may not exist yet (a target under `mkdir -p`): the question is asked
    from the nearest existing ancestor. `rev-parse`, not a `.git` search up the tree: a
    worktree's `.git` is a file with a link, and a naive search would give the parent.
    """
    place = Path(os.path.abspath(os.path.expanduser(str(directory or '.'))))

    while not place.is_dir() and place != place.parent:
        place = place.parent

    got = _git(place, 'rev-parse', '--show-toplevel')

    return got.stdout.strip() if got is not None and got.returncode == 0 else ''


def _untracked(root: str):
    """The untracked-not-ignored set of a work tree (`git status --porcelain -z`); None — no answer.

    ⚠ `-z`: no quoting of exotic names, the entries are NUL-separated. `--untracked-files=normal`:
    an untracked directory comes as one entry — cheap, and enough for a reminder.
    """
    got = _git(root, 'status', '--porcelain', '-z', '--untracked-files=normal')

    if got is None or got.returncode != 0:
        return None

    return {entry[3:] for entry in got.stdout.split('\0') if entry.startswith('?? ')}


def _import_is_imagemagick() -> bool:
    """Whether the `import` on PATH is ImageMagick's screen grabber — by its own version line.

    ⚠ Evidence, not the name alone: a foreign `import` on PATH is not ours to explain.
    Called only when the first word is `import` — rare, so the version probe is affordable.
    """
    path = shutil.which('import')

    if not path:
        return False

    try:
        got = subprocess.run([path, '-version'], capture_output=True, text=True,
                             timeout=CLAUDE_HOOK_GATE_STRAY_FILE_GIT_TIMEOUT, check=False)
    except (OSError, subprocess.SubprocessError):
        return False

    return 'imagemagick' in ((got.stdout or '') + (got.stderr or '')).lower()


def _journal(fact: str, key: str, files=None, root: str = '') -> None:
    """The gate's own facts to the unified journal, beside its memory writes: kind `gate.stray_file`.

    The dispatcher's `gate.decision` says *that* this gate cancelled the call; this note says
    what only the gate knows — the episode's targets (the output paths themselves), the size
    of a baseline it had to take mid-session, the files a Stop reminder named. Paths and
    counts only: the command whose redirect produced them never rides along (the dispatcher
    journaled its first token already). Failure-soft, import-lazy — the journal must not
    break the gate, and the common silent pass must not pay for the import.
    """
    try:
        from clacoto.clacoto.clacoto_journal import clacoto_journal_append
        paths = sorted(str(one) for one in (files or ()))
        clacoto_journal_append('gate.stray_file',
                               {'fact': fact, 'key': str(key), 'root': root,
                                'n': len(paths), 'files': paths[:CLAUDE_HOOK_GATE_STRAY_FILE_LIST]})
    except Exception:                                       # noqa: BLE001 — the journal must not break the gate
        pass


def _git(directory, *args):
    """One git question; None — git could not be asked at all (missing, timeout)."""
    try:
        return subprocess.run(['git', '-C', str(directory), *args], capture_output=True,
                              text=True, timeout=CLAUDE_HOOK_GATE_STRAY_FILE_GIT_TIMEOUT, check=False)
    except (OSError, subprocess.SubprocessError):
        return None


def _claude_hook_gate_stray_file_agent_widget(verdict) -> 'Widget':
    """The stray-file remark as the agent's text: the blocked targets and the what-to-do.

    The wording is the one the remark always carried, drawn plain by `*_format`.
    """
    from clacoto.widget_.widget import Gap, Text, Widget

    verdict = verdict or {}
    if verdict.get('func'):
        from clacoto.clacoto.clacoto_hook_widgets import clacoto_hook_widgets_failure_format
        return Widget(state='failure', parts=[Text(text=clacoto_hook_widgets_failure_format(verdict))])
    if 'root' in verdict and 'fresh' in verdict:
        return _claude_hook_gate_stray_file_stop_agent_widget(verdict)
    if not verdict.get('block'):
        return Widget(state='silent', parts=())
    scratch = str(verdict.get('scratch') or os.environ.get(
        CLAUDE_HOOK_GATE_STRAY_FILE_SCRATCH_ENV) or '/tmp')
    parts = [
        Text(text='Cancelled by the stray-file gate — one time only: the command writes temp output'),
        Text(text='into a git work tree, where it litters the project root. Temp files belong in /tmp.'),
        Gap(),
    ]
    for item in verdict.get('found') or []:
        if item.get('kind') == 'import':
            parts += [Text(text=f"  `import` in bash ({item['cwd']}) is ImageMagick's screen grabber: it writes a"),
                      Text(text="  file named like its argument into the cwd. For Python use: python -c 'import …'")]
            continue
        name = Path(item['target']).name
        parts.append(Text(text=f"  {item['target']}  →  use {scratch.rstrip('/')}/{name} instead"))
    parts += [
        Gap(),
        Text(text='Move the target to the temp dir (or the session scratch dir), or make it a legit'),
        Text(text='project file (git add / .gitignore). Retrying the same command passes — the gate'),
        Text(text='cancels once, it does not hold.'),
        Text(text=f'The valve for an extreme case: {CLAUDE_HOOK_GATE_STRAY_FILE_PASS}=1 — in the session '
                  'environment, or prefixed on the command itself.'),
    ]
    state = 'import' if any(isinstance(one, dict) and one.get('kind') == 'import'
                            for one in verdict.get('found') or []) else 'target'
    return Widget(state=state, parts=tuple(parts))



def _claude_hook_gate_stray_file_stop_agent_widget(payload) -> 'Widget':
    """The Stop reminder as the agent's text: the new files named, and the three ways out.

    The wording is the one `_reminder` always carried, drawn plain by `*_format`.
    """
    from clacoto.widget_.widget import Gap, Text, Widget

    payload = payload or {}
    if payload.get('func'):
        from clacoto.clacoto.clacoto_hook_widgets import clacoto_hook_widgets_failure_format
        return Widget(state='failure', parts=[Text(text=clacoto_hook_widgets_failure_format(payload))])
    fresh = list(payload.get('fresh') or [])
    if not fresh and not payload.get('root'):
        return Widget(state='silent', parts=())
    shown = fresh[:CLAUDE_HOOK_GATE_STRAY_FILE_LIST]
    parts = [
        Text(text=f'Stray-file reminder (one time): new untracked files appeared in '
                  f'{payload.get("root") or ""} this session:'),
        Gap(),
    ]
    parts += [Text(text=f'  {one}') for one in shown]
    if len(fresh) > len(shown):
        parts.append(Text(text=f'  … and {len(fresh) - len(shown)} more'))
    parts += [
        Gap(),
        Text(text='Temp files belong in /tmp: delete them or move them there. If they are legit'),
        Text(text='project files — commit them or add them to .gitignore. This reminder is given'),
        Text(text='once; the turn is released.'),
    ]
    return Widget(state='stop', parts=tuple(parts))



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

    raise SystemExit(claude_hook_cli(claude_hook_gate_stray_file, HOOK))


