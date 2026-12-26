"""
The "search first" gate: code is not written and prod is not visited until the session asked the search.

Works as a `PreToolUse` hook on `Write`/`Edit`/`NotebookEdit`/`Bash`, common for all
projects. Sees that the move **writes code** (a `.py`/`.sh`/`.sql`/`.js`/… file) or **picks
a command to a foreign machine** (`ssh`, `docker exec`, `gh run`), and, if in the last hour the session
did not call `tool_find` (or `cct find` of its own project, or the `clacoto-first` skill), — cancels
the call, until the search happens.

## ⚠⚠ Why, when there is `claude_hook_gate_tool_exists_check`

That gate stands on `Write`/`Edit` and looks at **marks** in the text. The 02–03.12.2026 session
in ExampleAi passed right past it: the code was edited through `Bash` (`python3 - <<EOF` with
`open(p, 'w')`, `sed -i`), the prod was queried with a bare `ssh … docker exec mysql`, the rollout
was awaited in a loop over `gh run list` — while for the latter two the layer has `mysql_remote` and
`deploy_wait`. The status counter showed "0 searches" on nine launches. The human said
straight: memory is not the solution, a hook is needed.

Marks are too little: `tool_instead` on `ssh … mysql` suggests `mysql_query`, but `mysql_remote` is needed.
A question in words finds it as the first line. So this gate requires
not "look at the candidates", but **the search itself**.

## ⚠⚠ The search mark — the transcript, not the `tool_usage` journal

The journal is written by `tool_find` itself, but only by the copy of the layer where there is `tool_usage`. In
a project with a lagging submodule (`ExampleAi/clacoto` on 03.12.2026) the search works,
but the record silently does not happen — a gate by the journal would never have passed it. The transcript
of the session sees the call itself, whatever the copy is.

## ⚠ Holds until asked, not "once"

Unlike the neighboring gates, the second attempt does **not** pass: "cancel once"
would make it a reminder, and a reminder here would no longer have worked. The price of a pass — one
search per hour, one and a half seconds. The valve — `CLAUDE_HOOK_GATE_FIND_FIRST_PASS`, in the
environment or prefixed on the Bash command itself (`claude_hook_gate_off`).

## What the gate does not do

⚠ Does not look at prose (`.md`, `.json`, `.html`) or drafts (`scratchpad/`, `/tmp/`,
`.venv/`, `node_modules/`): there is nothing to search there.
⚠ No transcript or it does not read — passes: a silent gate is better than broken
work (`claude_hook_run`).

Search: search first gate hook, transcript search window, foreign machine command gate
Documentation: claude_hook_gate_find_first
"""
import os
import re
import time
from datetime import datetime
from functools import lru_cache

HOOK = {'event': 'PreToolUse', 'matcher': 'Write|Edit|MultiEdit|NotebookEdit|Bash', 'kind': 'gate',
        'budget_ms': 100, 'valve': 'CLAUDE_GATE_FIND_FIRST_PASS'}

# The tools the gate is set on.
CLAUDE_HOOK_GATE_FIND_FIRST_TOOLS = ('Write', 'Edit', 'MultiEdit', 'NotebookEdit', 'Bash')

# The valve: the environment variable that removes the gate entirely.
CLAUDE_HOOK_GATE_FIND_FIRST_PASS = 'CLAUDE_GATE_FIND_FIRST_PASS'

# How fresh a search counts. An hour: the task changes within an hour, and the search is cheap.
CLAUDE_HOOK_GATE_FIND_FIRST_WINDOW = 60 * 60

# How many last transcript records to look at. A tail, not the file: live
# transcripts can be a hundred megabytes (`claude_hook_transcript_rows`).
CLAUDE_HOOK_GATE_FIND_FIRST_ROWS = 1500

# The step and the ceiling of the tail growth. A fixed 2 MB is not enough for the time window: a screen
# frame is a megabyte of base64 in one line, and in a dense move 2 MB run out twenty
# minutes ago. We read 2 MB, then ×4, until we cover the window; 64 MB —
# that is ~9 hours of such a move and a fraction of a second to parse (`_calls`).
CLAUDE_HOOK_GATE_FIND_FIRST_TAIL_GROW = 4
CLAUDE_HOOK_GATE_FIND_FIRST_TAIL_MAX = 64 * 1024 * 1024

# What counts as code.
CLAUDE_HOOK_GATE_FIND_FIRST_SUFFIXES = ('py', 'sh', 'sql', 'js', 'ts', 'php')

# Draft paths: there is nothing to search there.
CLAUDE_HOOK_GATE_FIND_FIRST_BLIND = ('scratchpad/', '/tmp/', '/.venv/', 'node_modules/')

# What they search with: the CLI of the common layer, the project search (`cct find` — the plugin puts it on PATH,
# a full path to `cct` works anywhere; for the not migrated — the old entry with the subcommand
# `find` — `bin/project_ai` or `.clacoto/bin/cct`, along with any old `bin/<name>`) and the skill.
# The layout prefix — optional:
# the old string is the end of the new one, and the view from the front does not let one call be counted twice.
CLAUDE_HOOK_GATE_FIND_FIRST_SKILLS = ('clacoto-first', 'py-modules-first')   # the second — the former skill name

# Commands "to a foreign machine": picking a command is the same reason to ask, as code.
CLAUDE_HOOK_GATE_FIND_FIRST_OPS = re.compile(r'(?:^|[\s;&|(`$"\'])(?:ssh|scp)\s|docker\s+exec\s|\bgh\s+run\b')

# What the layer replaces the "to a foreign machine" command with, when there is a ready tool for it:
# a concrete command is more convincing than a general "ask the search". The regex — by the command,
# the string — what to replace with; `<env>` and the rest in it the agent substitutes itself.
CLAUDE_HOOK_GATE_FIND_FIRST_INSTEAD = (
    (re.compile(r'\bmysql(?:db|-client)?\b'),
     'cct project_db "SELECT …" --env <env>'),
)

_CODE_PATH = re.compile(r'[\w./~-]+\.(?:' + '|'.join(CLAUDE_HOOK_GATE_FIND_FIRST_SUFFIXES) + r')\b')
_WRITE_MARK = re.compile(r"""['"][wa]b?['"]|write_text\(|write_bytes\(|\bsed\s+(?:-\w*\s+)*-i|\btee\b|>>?\s*[\w./~-]+\.(?:"""
                         + '|'.join(CLAUDE_HOOK_GATE_FIND_FIRST_SUFFIXES) + r')\b')

# The read-only command heads: a command whose every segment starts with one of these words
# looks at the state — it writes no code and visits no machine. Without the skip the
# whole-string scan below denies the **strings**, not the acts: both real denies of 36 h of
# journal (recon 2026-12-18) were a `cd …` and a `pgrep …` whose arguments merely mentioned
# `ssh` or a `.py` name, and every deny was paid off with a search nobody needed. The tail
# words (`head`, `wc`) only reshape what the pipe handed them — the pipe's heads are what
# acts, and they are what the whitelist judges.
CLAUDE_HOOK_GATE_FIND_FIRST_RO_HEADS = ('cd', 'pgrep', 'ps', 'ls', 'cat', 'grep',
                                        'head', 'tail', 'wc', 'sort', 'uniq')
# Heads that are read-only only with a read-only word after them: `git status` — a look,
# `git push` — an act. An add-on declares the looks of its own commands (`console_reads`).
CLAUDE_HOOK_GATE_FIND_FIRST_RO_SUBS = {'git': ('status', 'log', 'diff')}
# Shell command separators and the leading `NAME=value` assignment: neither is the command.
CLAUDE_HOOK_GATE_FIND_FIRST_ASSIGNS = re.compile(r'(?:[A-Za-z_][A-Za-z0-9_]*=\S*\s+)+')


def claude_hook_gate_find_first(event: dict) -> dict:
    """The "search first" verdict on the tool call, as the hook answer.

    Args:
        event: the hook input — `tool_name`, `tool_input`, `transcript_path`, `session_id`.

    Returns:
        dict: a `deny` answer with the note for the agent when the session has not asked the
        search within the hour; `{}` — pass.

    Search: find first hook answer, deny until the search happened, valve lets the gate off
    """
    verdict = claude_hook_gate_find_first_check(event)
    if not verdict['block']:
        return {}

    from clacoto.project.project import project_find_cmd    # the layer: at call time

    verdict = {**verdict, 'find_cmd': str(verdict.get('find_cmd') or project_find_cmd()),
               'variant': 'foreign' if verdict.get('instead') else 'code'}
    from clacoto.clacoto.clacoto_hook_widgets import clacoto_hook_widgets_stage
    from clacoto.hook_.claude_hook.gate.claude_hook_gate_answer import claude_hook_gate_answer
    clacoto_hook_widgets_stage(__name__, verdict, claude_hook_gate_find_first_widget(verdict).state)
    return claude_hook_gate_answer('PreToolUse', claude_hook_gate_find_first_widget(verdict),
                                   claude_hook_gate_find_first_format(verdict))


def claude_hook_gate_find_first_check(data: dict, now: float | None = None) -> dict:
    """Whether to pass this call.

    Args:
        data: the hook input — `tool_name`, `tool_input`, `transcript_path`, `session_id`.
        now: epoch "now"; only for tests.

    Returns:
        dict: `{block, why, instead}` — whether to cancel the call, a line about the decision, and what
        to replace the command with, when the layer has a ready one for it (empty — nothing).

    Search: whether to let the write or ssh call through, search gate verdict keys
    """
    from clacoto.hook_.claude_hook.gate.claude_hook_gate import claude_hook_gate_off    # the plumbing: at call time

    command = str((data.get('tool_input') or {}).get('command') or '')   # a Bash call carries its own valve

    if claude_hook_gate_off(CLAUDE_HOOK_GATE_FIND_FIRST_PASS, command=command):
        return {'block': False, 'why': f'removed via {CLAUDE_HOOK_GATE_FIND_FIRST_PASS}'}

    what = claude_hook_gate_find_first_kind(data)
    if not what:
        return {'block': False, 'why': 'neither code nor a foreign machine'}

    from clacoto.hook_.claude_hook.claude_hook import claude_hook_journal_path          # the plumbing: at call time

    path = claude_hook_journal_path(data)
    if not path:
        return {'block': False, 'why': 'no transcript'}

    calls, whole = _calls(path, _since(now))
    if not calls:
        return {'block': False, 'why': 'transcript does not read'}

    if claude_hook_gate_find_first_searched(calls, now=now):
        return {'block': False, 'why': 'search happened'}

    if not whole:
        # ⚠ Did not reach the edge of the window even at the tail ceiling. To hold what was not seen,
        # the gate has no right: this is the very false stop, because of which a search made
        # half an hour ago is considered not made.
        return {'block': False, 'why': 'window is not fully visible'}

    return {'block': True, 'why': what,
            'instead': _instead(data) if what == 'a foreign machine' else '',
            'subject': _find_first_subject(data, what)}


def claude_hook_gate_find_first_kind(data: dict) -> str:
    """What kind of call: `'code'`, `'a foreign machine'` or empty — the gate is not involved.

    Search: which kind the event is, searched or edited verdict
    """
    name = str(data.get('tool_name') or '')
    got = data.get('tool_input') or {}

    if name in ('Write', 'Edit', 'NotebookEdit'):
        where = str(got.get('file_path') or got.get('notebook_path') or '')

        return 'code' if _code_path(where) else ''

    if name == 'Bash':
        command = str(got.get('command') or '')
        found = 'code' if _writes_code(command) else \
            'a foreign machine' if CLAUDE_HOOK_GATE_FIND_FIRST_OPS.search(command) else ''
        # Every head a look — the scan judged strings. Asked last: the answer may load the add-ons.
        return '' if found and _reads_only(command) else found

    return ''


def claude_hook_gate_find_first_searched(calls: list, now: float | None = None) -> bool:
    """Whether the session called the search within the last `CLAUDE_HOOK_GATE_FIND_FIRST_WINDOW`.

    ⚠ A call without a time mark is considered fresh: better to pass an extra time,
    than to hold to the death because of the shape of the line.
        Search: search happened in the window, find first searched rows
    """
    since = _since(now)

    for call in calls:
        if not _is_search(call):
            continue
        at = _epoch(call.get('at'))
        if at is None or at >= since:
            return True

    return False


def claude_hook_gate_find_first_widget(verdict: dict) -> 'Widget':
    """The search-first note as the three-line message: `SEARCH FIRST [STOPPED] "<subject>"`.

    Search: find first widget, three-line message, search gate look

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
    why = str(verdict.get('why') or '').lower()
    state = 'code' if why == 'code' else ('foreign-ready' if verdict.get('instead') else 'foreign-no-ready')
    if verdict.get('instead'):
        return widget_message('SEARCH FIRST', 'STOPPED', 'bad',
                              str(verdict.get('subject') or 'another machine'),
                              'a ready tool does this without going there',
                              str(verdict['instead']), state=state)
    find_cmd = str(verdict.get('find_cmd') or 'cct find')
    return widget_message('SEARCH FIRST', 'STOPPED', 'bad',
                          str(verdict.get('subject') or 'the write'),
                          'no tool search in the last hour',
                          f'{find_cmd} "…"', state=state)


def claude_hook_gate_find_first_format(verdict: dict) -> str:
    """A note for the agent: what to do to pass, drawn plain from its widget.

    Search: search first gate note text, how to pass the search gate
    """
    from clacoto.widget_.widget_plain import widget_plain    # the draw: at call time

    return widget_plain(_claude_hook_gate_find_first_agent_widget(verdict))


def _claude_hook_gate_find_first_agent_widget(verdict: dict) -> 'Widget':
    """The search-first note as the agent's text: the gate's wording as parts.

    The wording is the one the note always carried, drawn plain by `*_format`.
    """
    from clacoto.widget_.widget import Command, Gap, Text, Widget

    verdict = verdict or {}
    if verdict.get('func'):
        from clacoto.clacoto.clacoto_hook_widgets import clacoto_hook_widgets_failure_format
        return Widget(state='failure', parts=[Text(text=clacoto_hook_widgets_failure_format(verdict))])
    if not verdict.get('block'):
        return Widget(state='silent', parts=())
    from clacoto.project.project import project_find_cmd    # the layer: at call time
    from clacoto.tool_.tool_find_steps import TOOL_FIND_STEPS_INSTRUCTION    # the layer: at call time

    find_cmd = str(verdict.get('find_cmd') or project_find_cmd())
    parts = [
        Text(text=f'Cancelled by the "search first" gate: the move touches {verdict["why"]}, and in the last hour'),
        Text(text='the session did not ask the tool search (the CLAUDE.md rule, "0 searches").'),
    ]
    if verdict.get('instead'):
        parts += [Gap(),
                  Text(text='The layer has a ready one for this — without going to a foreign machine:'),
                  Command(text=str(verdict['instead']))]
    parts += [
        Gap(),
        Text(text='Ask in words what you do, — and repeat the call:'),
        Command(text=f'{find_cmd} "…"                     # the project and the common layer at once'),
        Command(text=f'{find_cmd} "first action" "agent: edit the report generator" "second action"'),
        Gap(),
        Text(text=TOOL_FIND_STEPS_INSTRUCTION),
        Gap(),
        Text(text='Found — take the ready one (the docstring whole); not found — write your own, the gate will pass.'),
        Text(text=f'The valve for an extreme case: {CLAUDE_HOOK_GATE_FIND_FIRST_PASS}=1 — in the session '
                  'environment, or prefixed on the Bash command itself (a Write/Edit call has no command '
                  'to prefix).'),
    ]
    why = str(verdict.get('why') or '').lower()
    state = 'code' if why == 'code' else ('foreign-ready' if verdict.get('instead') else 'foreign-no-ready')
    return Widget(state=state, parts=tuple(parts))


def _find_first_subject(data: dict, what: str) -> str:
    """The subject of the three-line message: the file, or `another machine`.

    Search: find first subject, hook message subject of the stopped call
    """
    if what != 'code':
        return 'another machine'
    got = data.get('tool_input') or {}
    where = str(got.get('file_path') or got.get('notebook_path') or '')
    if where:
        return where.rsplit('/', 1)[-1]
    command = str(got.get('command') or '')
    for path in _CODE_PATH.findall(command):
        if _code_path(path):
            return path.rsplit('/', 1)[-1]
    return 'the write'


def _cut_segments(command: str) -> list:
    """The command cut by the shell separators that stand OUTSIDE the quotes.

    ⚠ A naive split by `|` would cut `pgrep -af "python|ssh"` in the middle of an argument —
    and the second half, `ssh"`, would look like a command, costing this skip its one case.
    Quotes are not parsed as a shell does, only their boundaries are counted; a backslash
    inside a double quote hides the quote mark behind it, as in the shell.

    Search: shell segments split respecting quotes, head token command cut
    """
    parts, buf, quote = [], '', ''
    i = 0

    while i < len(command):
        ch = command[i]
        if quote:
            if ch == '\\' and quote == '"' and i + 1 < len(command):
                buf += command[i:i + 2]
                i += 2
                continue
            buf += ch
            if ch == quote:
                quote = ''
            i += 1
            continue
        if ch in ('"', "'"):
            quote = ch
            buf += ch
            i += 1
            continue
        if command[i:i + 2] in ('&&', '||'):
            parts.append(buf)
            buf, i = '', i + 2
            continue
        if ch in '\n;&|':
            parts.append(buf)
            buf, i = '', i + 1
            continue
        buf += ch
        i += 1

    return parts + [buf]


def _reads_only(command: str) -> bool:
    """Whether every segment of the command starts with a read-only word — a look, not an act.

    ⚠ A write mark anywhere in the command cancels the verdict: a read-only head with a
    redirect into a code file after it is a write in disguise (`cat a.py > b.py`), and the
    detection of real code writing must survive the head-token skip.

    Args:
        command: the Bash command text.

    Returns:
        bool: True — the whole-string scan has nothing to say about this command.

    Search: read only head token skip, false positive whole string scan
    """
    seen = False

    for one in _cut_segments(command):
        one = CLAUDE_HOOK_GATE_FIND_FIRST_ASSIGNS.sub('', one.strip(), count=1)
        if not one:
            continue
        seen = True
        head, _, rest = (one + ' ').partition(' ')
        head = head.rpartition('/')[2].strip('"\'')
        if head in CLAUDE_HOOK_GATE_FIND_FIRST_RO_HEADS:
            continue
        subs = CLAUDE_HOOK_GATE_FIND_FIRST_RO_SUBS.get(head) or _declared_reads(head)
        if subs and rest.strip().partition(' ')[0].strip('"\'') in subs:
            continue

        return False

    return seen and not _WRITE_MARK.search(command)


def _declared_reads(head: str) -> tuple:
    """The read-only words an installed add-on declares for its own command; empty — none does."""
    try:
        from clacoto.clacoto.clacoto_extensions import clacoto_extensions_cli_reads   # at call time
        return clacoto_extensions_cli_reads().get(head, ())
    except Exception:  # noqa: BLE001 — a broken add-on must not break the gate
        return ()


def _instead(data: dict) -> str:
    """What to replace the "to a foreign machine" command with, if the table has its tool; empty — nothing."""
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
    """The command writes to a code file: a code path next to a write mark.

    ⚠ The write mark is required: `pytest tests/x.py` and `cat x.py` do not write code.
    """
    paths = [p for p in _CODE_PATH.findall(command) if _code_path(p)]

    return bool(paths) and bool(_WRITE_MARK.search(command))


@lru_cache(maxsize=1)
def _search_rx() -> re.Pattern:
    # The regex needs the layer's directory names — so it is built at call time, not at import.
    from clacoto.project.project import CLACOTO_DIR, CLACOTO_LEGACY_DIR      # the layer: at call time

    return re.compile(
        rf'tool_\.tool_find|\btool_find\b|(?<![\w.-])cct\s+find\b|'
        rf'(?<![\w/-])(?:{re.escape(CLACOTO_DIR)}/|{re.escape(CLACOTO_LEGACY_DIR)}/)?bin/[\w.+-]+\s+find\b')


def __getattr__(name: str):
    """A trace of the old contract: the compiled search regex under its former public name.

    The regex is built at call time — the module top must stay free of layer imports —
    and `lru_cache` keeps the one copy. The compatibility test reads it directly.

    Search: lazy compiled search regex, old public name of the hook pattern
    """
    if name == 'CLAUDE_HOOK_GATE_FIND_FIRST_SEARCH':
        return _search_rx()

    raise AttributeError(f'module {__name__} has no attribute {name!r}')


def _is_search(call: dict) -> bool:
    name = str(call.get('name') or '')
    got = call.get('input') or {}

    if name == 'Bash':
        return bool(_search_rx().search(str(got.get('command') or '')))

    if name == 'Skill':
        return str(got.get('skill') or '').split(':')[-1] in CLAUDE_HOOK_GATE_FIND_FIRST_SKILLS

    return False


def _since(now: float | None = None) -> float:
    """The window edge: from this minute the search still counts as made."""
    return (time.time() if now is None else float(now)) - CLAUDE_HOOK_GATE_FIND_FIRST_WINDOW


def _calls(path: str, since: float) -> tuple:
    from clacoto.hook_.claude_hook.claude_hook import (CLAUDE_HOOK_TAIL_BYTES, claude_hook_tool_calls,
                                         claude_hook_transcript_rows)               # the plumbing: at call time

    """The transcript calls and the mark that the time window is visible whole.

    Args:
        path: the session journal.
        since: epoch — the left edge of the window, which the gate needs to look past.

    Returns:
        tuple: `(calls, whole)`; `calls` — the same as
        `claude_hook_tool_calls` gives, `whole` — `False`, if reaching `since`
        did not succeed (the tail hit the ceiling, and the file is deeper).

    ⚠ A fixed tail of 2 MB is not a witness for a gate that is responsible for an **hour**:
    the basis of a screen shot is a megabyte of base64 in one line, and in a dense move 2 MB
    run out twenty minutes ago. A search made half an hour ago is not visible behind such
    a tail, and the gate counts it as not made — a false stop. So the tail is
    grown, until the oldest visible line turns out older than the window.

    ⚠ Did not reach — we release (`whole = False`): to hold what was not seen,
    the gate has no right, this is the very false stop.
    """
    try:
        size = os.path.getsize(path)
    except OSError:
        size = 0                                        # no journal: the reader will give empty

    tail = CLAUDE_HOOK_TAIL_BYTES

    while True:
        # The row limit grows together with the tail: for 2 MB there falls CLAUDE_HOOK_GATE_FIND_FIRST_ROWS,
        # otherwise the parsing will hit the rows earlier than the bytes, and the window will "never be seen".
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

    raise SystemExit(claude_hook_cli(claude_hook_gate_find_first, HOOK))
