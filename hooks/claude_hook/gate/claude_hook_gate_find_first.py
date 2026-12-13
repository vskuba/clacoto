"""
"Search first" checkpoint: code is not written and prod is not touched until the session has asked the search.

Works as a `PreToolUse` hook on `Write`/`Edit`/`NotebookEdit`/`Bash`, shared by all
projects. It sees the turn **writing code** (a `.py`/`.sh`/`.sql`/`.js`/… file) or **choosing
a command for a foreign machine** (`ssh`, `docker exec`, `gh run`), and, if the session has not
called `tool_find` (or its project's `cct find`, or the `clacoto-first` skill) in the last hour, —
it cancels the call until the search happens.

## ⚠⚠ Why, when `claude_hook_gate_tool_exists_check` exists

That checkpoint stands on `Write`/`Edit` and looks at **marks** in the text. The session of 02–03.12.2026
in DatingAi went right past it entirely: the code was edited through `Bash` (`python3 - <<EOF` with
`open(p, 'w')`, `sed -i`), prod was polled with a bare `ssh … docker exec mysql`, the deploy was awaited
with a loop over `gh run list` — while for the last two the layer has `mysql_remote` and
`deploy_wait`. The status counter showed "0 searches" on nine runs. The human said it
straight: memory is not the answer, a hook is needed.

Marks are too few: `tool_instead` on `ssh … mysql` suggests `mysql_query`, while what is needed is
`mysql_remote`. A question in words finds it as the first line. So this checkpoint requires
not "look at the candidates", but **the search itself**.

## ⚠⚠ The sign of a search is the transcript, not the `tool_usage` journal

The journal is written by `tool_find` itself, but only by that copy of the layer that has `tool_usage`. In
a project with a lagging submodule (`DatingAi/clacoto` on 03.12.2026) the search works,
while the record silently does not happen — a checkpoint by the journal would never let it pass. The session
transcript sees the call itself, whatever copy it is.

## ⚠ It holds until asked, not "once"

Unlike the neighbouring checkpoints, the second attempt does **not** pass: "cancel once"
would make it a reminder, and a reminder here has already failed. The price of passing — one
search per hour, one and a half seconds. The valve — `CLAUDE_HOOK_GATE_FIND_FIRST_PASS`.

## What the checkpoint does not do

⚠ It does not look at prose (`.md`, `.json`, `.html`) or at drafts (`scratchpad/`, `/tmp/`,
`.venv/`, `node_modules/`): there is nothing to search there.
⚠ No transcript or it cannot be read — it lets pass: a silent checkpoint is better than broken
work (`claude_hook_run`).
"""
import os
import re
import sys
import time
from datetime import datetime
from pathlib import Path

# ⚠ Loading via `spec_from_file_location` (what the suite does) does not put the layer's root
# onto the search path itself, while running the file by path does, via sys.path[0].
sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
import clacoto_path  # noqa: F401,E402  — it lays out hooks/, scripts/, and tools/* onto the path itself
from claude_hook.claude_hook import CLAUDE_HOOK_TAIL_BYTES, claude_hook_journal_path   # noqa: E402
from claude_hook.claude_hook import claude_hook_run, claude_hook_tool_calls             # noqa: E402
from claude_hook.claude_hook import claude_hook_transcript_rows                         # noqa: E402
from claude_hook.gate.claude_hook_gate import claude_hook_gate_off                         # noqa: E402
from project_.project_ import (CLACOTO_DIR, CLACOTO_LEGACY_DIR,  # noqa: E402
                               project_exec, project_find_cmd)

# The tools the checkpoint is placed on.
CLAUDE_HOOK_GATE_FIND_FIRST_TOOLS = ('Write', 'Edit', 'NotebookEdit', 'Bash')

# The valve: the environment variable releasing the checkpoint entirely.
CLAUDE_HOOK_GATE_FIND_FIRST_PASS = 'CLAUDE_GATE_FIND_FIRST_PASS'

# How fresh a search counts. An hour: a task changes within an hour, and a search is cheap.
CLAUDE_HOOK_GATE_FIND_FIRST_WINDOW = 60 * 60

# How many recent transcript records to look at. A tail, not the file: live
# transcripts sometimes reach a hundred megabytes (`claude_hook_transcript_rows`).
CLAUDE_HOOK_GATE_FIND_FIRST_ROWS = 1500

# The step and the ceiling of the tail growth. A fixed 2 MB does not cover an hour of window: a
# screen frame is a megabyte of base64 in one line, and in a dense turn 2 MB run out twenty
# minutes back. We read 2 MB, then ×4, until the window is covered; 64 MB is
# ~9 hours of such a turn and a fraction of a second to parse (`_calls`).
CLAUDE_HOOK_GATE_FIND_FIRST_TAIL_GROW = 4
CLAUDE_HOOK_GATE_FIND_FIRST_TAIL_MAX = 64 * 1024 * 1024

# What counts as code.
CLAUDE_HOOK_GATE_FIND_FIRST_SUFFIXES = ('py', 'sh', 'sql', 'js', 'ts', 'php')

# Draft paths: nothing to search there.
CLAUDE_HOOK_GATE_FIND_FIRST_BLIND = ('scratchpad/', '/tmp/', '/.venv/', 'node_modules/')

# What searches count: the common layer's CLI, the project search (`cct find` — the plugin puts it in PATH,
# the full path to `cct` works anywhere; for the not-yet-migrated — the old entry with the subcommand
# `find` — `bin/project_ai` or `.clacoto/bin/cct`, plus the old `bin/<name>` and
# `cai find` from earlier transcripts) and the skill. The layout prefix is optional:
# an old string is an ending of the new one, and the front view does not let one call be counted twice.
CLAUDE_HOOK_GATE_FIND_FIRST_SEARCH = re.compile(
    rf'tool_\.tool_find|\btool_find\b|\bcai\s+find\b|(?<![\w.-])cct\s+find\b|'
    rf'(?<![\w/-])(?:{re.escape(CLACOTO_DIR)}/|{re.escape(CLACOTO_LEGACY_DIR)}/)?bin/[\w.+-]+\s+find\b')
CLAUDE_HOOK_GATE_FIND_FIRST_SKILLS = ('clacoto-first', 'py-modules-first')   # the second is the skill's previous name

# "To a foreign machine" commands: choosing a command is a reason to ask, just like code.
CLAUDE_HOOK_GATE_FIND_FIRST_OPS = re.compile(r'(?:^|[\s;&|(`$"\'])(?:ssh|scp)\s|docker\s+exec\s|\bgh\s+run\b')

# What the layer replaces a "to a foreign machine" command with, when a ready tool exists for it:
# a concrete command is more convincing than a general "ask the search". The regex — by the command,
# the line — what to replace it with; `<env>` and the rest in it the agent fills in itself.
CLAUDE_HOOK_GATE_FIND_FIRST_INSTEAD = (
    (re.compile(r'\bmysql(?:db|-client)?\b'),
     'cct project_db "SELECT …" --env <env>'),
)

_CODE_PATH = re.compile(r'[\w./~-]+\.(?:' + '|'.join(CLAUDE_HOOK_GATE_FIND_FIRST_SUFFIXES) + r')\b')
_WRITE_MARK = re.compile(r"""['"][wa]b?['"]|write_text\(|write_bytes\(|\bsed\s+(?:-\w*\s+)*-i|\btee\b|>>?\s*[\w./~-]+\.(?:"""
                         + '|'.join(CLAUDE_HOOK_GATE_FIND_FIRST_SUFFIXES) + r')\b')


def claude_hook_gate_find_first_check(data: dict, now: float | None = None) -> dict:
    """Whether to let this call through.

    Args:
        data: the hook input — `tool_name`, `tool_input`, `transcript_path`, `session_id`.
        now: the epoch "now"; only for tests.

    Returns:
        dict: `{block, why, instead}` — whether to cancel the call, a line about the decision, and what
        to replace the command with when the layer has a ready one for it (empty — nothing).
    """
    if claude_hook_gate_off(CLAUDE_HOOK_GATE_FIND_FIRST_PASS):
        return {'block': False, 'why': f'released via {CLAUDE_HOOK_GATE_FIND_FIRST_PASS}'}

    what = claude_hook_gate_find_first_kind(data)
    if not what:
        return {'block': False, 'why': 'neither code nor a foreign machine'}

    path = claude_hook_journal_path(data)
    if not path:
        return {'block': False, 'why': 'no transcript'}

    calls, whole = _calls(path, _since(now))
    if not calls:
        return {'block': False, 'why': 'the transcript cannot be read'}

    if claude_hook_gate_find_first_searched(calls, now=now):
        return {'block': False, 'why': 'a search already happened'}

    if not whole:
        # ⚠ The window edge was not even reached at the tail ceiling. Holding what it has not seen,
        # the checkpoint has no right: this is exactly the false stop because of which a search made
        # half an hour ago counts as not made.
        return {'block': False, 'why': 'the window is not visible in full'}

    return {'block': True, 'why': what,
            'instead': _instead(data) if what == 'foreign machine' else ''}


def claude_hook_gate_find_first_kind(data: dict) -> str:
    """What kind of call it is: `'code'`, `'foreign machine'`, or empty — the checkpoint is not involved."""
    name = str(data.get('tool_name') or '')
    got = data.get('tool_input') or {}

    if name in ('Write', 'Edit', 'NotebookEdit'):
        where = str(got.get('file_path') or got.get('notebook_path') or '')

        return 'code' if _code_path(where) else ''

    if name == 'Bash':
        command = str(got.get('command') or '')
        if _writes_code(command):
            return 'code'
        if CLAUDE_HOOK_GATE_FIND_FIRST_OPS.search(command):
            return 'foreign machine'

    return ''


def claude_hook_gate_find_first_searched(calls: list, now: float | None = None) -> bool:
    """Whether the session has called the search within the last `CLAUDE_HOOK_GATE_FIND_FIRST_WINDOW`.

    ⚠ A call without a timestamp counts as fresh: better to let an extra one pass,
    than to hold to the death because of the shape of a string.
    """
    since = _since(now)

    for call in calls:
        if not _is_search(call):
            continue
        at = _epoch(call.get('at'))
        if at is None or at >= since:
            return True

    return False


def claude_hook_gate_find_first_format(verdict: dict) -> str:
    """The remark for the agent: what to do to get through."""
    if not verdict.get('block'):
        return ''

    lines = [
        f'Cancelled by the "search first" checkpoint: the turn touches {verdict["why"]}, and within the last hour',
        'the session has not asked the tool search (the CLAUDE.md rule, "0 searches").',
    ]

    if verdict.get('instead'):
        lines += ['', 'The layer has something ready for this — without going to a foreign machine:',
                  f'    {verdict["instead"]}']

    lines += [
        '',
        'Ask in words what you are doing, — and repeat the call:',
        f'    {project_find_cmd()} "…"                     # the project and the common layer at once',
        f'    {project_exec("tool_.tool_find_steps", "\"step, then step | otherwise\"")}'
        '   # a task of several actions',
        '',
        'Found something — take the ready one (the whole docstring); found nothing — write your own, the checkpoint will let it pass.',
        f'Last-resort valve: {CLAUDE_HOOK_GATE_FIND_FIRST_PASS}=1.',
    ]

    return '\n'.join(lines)


def main() -> int:
    """The `PreToolUse` hook: code 2 cancels the call, 0 lets it through."""
    return claude_hook_run(CLAUDE_HOOK_GATE_FIND_FIRST_TOOLS, _look)


def _look(data: dict) -> str:
    return claude_hook_gate_find_first_format(claude_hook_gate_find_first_check(data))


def _instead(data: dict) -> str:
    """What to replace the "to a foreign machine" command with, if there is a tool for it in the drawer; empty — nothing."""
    command = str((data.get('tool_input') or {}).get('command') or '')

    for rx, line in CLAUDE_HOOK_GATE_FIND_FIRST_INSTEAD:
        if rx.search(command):
            return line

    return ''


def _code_path(where: str) -> bool:
    """The path — code and not a draft."""
    return '.' in where and where.rsplit('.', 1)[-1].lower() in CLAUDE_HOOK_GATE_FIND_FIRST_SUFFIXES \
        and not any(one in where for one in CLAUDE_HOOK_GATE_FIND_FIRST_BLIND)


def _writes_code(command: str) -> bool:
    """The command writes into a code file: a code path next to a write sign.

    ⚠ The write sign is required: `pytest tests/x.py` and `cat x.py` do not write code.
    """
    paths = [p for p in _CODE_PATH.findall(command) if _code_path(p)]

    return bool(paths) and bool(_WRITE_MARK.search(command))


def _is_search(call: dict) -> bool:
    name = str(call.get('name') or '')
    got = call.get('input') or {}

    if name == 'Bash':
        return bool(CLAUDE_HOOK_GATE_FIND_FIRST_SEARCH.search(str(got.get('command') or '')))

    if name == 'Skill':
        return str(got.get('skill') or '').split(':')[-1] in CLAUDE_HOOK_GATE_FIND_FIRST_SKILLS

    return False


def _since(now: float | None = None) -> float:
    """The window edge: from this minute the search still counts as made."""
    return (time.time() if now is None else float(now)) - CLAUDE_HOOK_GATE_FIND_FIRST_WINDOW


def _calls(path: str, since: float) -> tuple:
    """The transcript's calls and the sign that the time window is visible in full.

    Args:
        path: the session journal.
        since: epoch — the left edge of the window the checkpoint must look behind.

    Returns:
        tuple: `(calls, window_visible)`; `calls` — the same that `claude_hook_tool_calls`
        returns, `window_visible` — `False` if reaching `since` failed (the tail hit
        the ceiling while the file is deeper).

    ⚠ A fixed 2 MB tail is no witness for a checkpoint that answers for an **hour**: a screenshot
    frame is a megabyte of base64 in one line, and in a dense turn 2 MB run out twenty
    minutes back. A search made half an hour ago is not visible behind such a
    tail, and the checkpoint counts it as not made — a false stop. So the tail is
    grown until the oldest visible line turns out to be older than the window.

    ⚠ Did not reach — we let go (`window_visible = False`): holding what it has not seen,
    the checkpoint has no right; this is exactly that false stop.
    """
    try:
        size = os.path.getsize(path)
    except OSError:
        size = 0                                        # no journal: the reader will hand back empty

    tail = CLAUDE_HOOK_TAIL_BYTES

    while True:
        # The line limit grows together with the tail: at 2 MB there falls to CLAUDE_HOOK_GATE_FIND_FIRST_ROWS,
        # otherwise the parsing will hit the lines before the bytes, and the window will "never come into view".
        calls = claude_hook_tool_calls(claude_hook_transcript_rows(
            path, CLAUDE_HOOK_GATE_FIND_FIRST_ROWS * max(1, tail // CLAUDE_HOOK_TAIL_BYTES), tail=tail))
        oldest = next((one['at'] for one in calls if one['at']), '')
        at = _epoch(oldest)

        if at is None or at <= since or tail >= size:
            return calls, True                          # no time / the window edge is visible / the whole file is read
        if tail >= CLAUDE_HOOK_GATE_FIND_FIRST_TAIL_MAX:
            return calls, False

        tail = min(tail * CLAUDE_HOOK_GATE_FIND_FIRST_TAIL_GROW, CLAUDE_HOOK_GATE_FIND_FIRST_TAIL_MAX)


def _epoch(stamp) -> float | None:
    text = str(stamp or '').strip()
    if not text:
        return None
    try:
        return datetime.fromisoformat(text.replace('Z', '+00:00')).timestamp()
    except ValueError:
        return None


if __name__ == '__main__':
    sys.exit(main())