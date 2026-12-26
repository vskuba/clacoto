"""Claude Code hook plumbing: parse the input, answer with an exit code — one place for every gate.

The hook receives JSON on stdin with the tool name and its arguments, and answers with an
**exit code**: `0` lets the call through, `2` cancels it and hands `stderr` to the agent
as a remark. The contract is short, but it has three places where it is easy to do harm,
and all three are the same for any gate:

    broken input             → pass, do not crash
    an error of its own      → pass, do not forbid everything
    a different tool         → exit immediately

The subject of this module is the **Claude Code hook protocol**, not a "tool": hence the
`claude_/` folder (see `rule/code_folders.md` §1 — the folder is named after its subject).
Before this module the plumbing existed twice — in `claude_hook_deploy` and `claude_hook_tool_exists_check` — and
it drifted already on the second edit: one gate checked the tool name as
`not in (None, 'Bash')`, the other as `not in ('Write', 'Edit')`, that is they answered an
empty name differently.

## ⚠⚠ A gate must pass when it breaks itself

A broken hook that forbids everything stops the whole work and unexplainably for the
human: the command does not go, the cause is not visible. An unverified entry is a lesser
misfortune, and it is visible. So an exception inside the check turns into a line in `stderr` and code
`0`, not into a refusal.

⚠ For the same reason input that did not parse also passes: it is not a "suspicious
call" but a broken pipe.

## How it is used

    def main() -> int:
        return claude_hook_run('Bash', _look)      # _look(data) → a remark or ''

The check function receives the parsed input and returns **the remark text**; an empty
string means "pass". It touches neither exit codes, nor `stderr`, nor JSON parsing — that
is what this one module is for.

## The `Stop` point: no tool, the same contract

A gate at turn end (`Stop`) arrives **without** `tool_name` and `tool_input`: it has
no call to cancel — the end of the turn itself is what gets cancelled. There is no tool
name to check, but input parsing, codes, and "pass on own breakage" are the same.
For it — `claude_hook_stop_run(look)`.

    def main() -> int:
        return claude_hook_stop_run(_look)

⚠ `Stop` is called on **every** turn end, and the remark given to it comes back the same
turn again — that is the gate calls itself. Claude Code marks such turns
`stop_hook_active: true`, and the gate must read this flag: without it the gate holds the turn
until exhaustion, and the look of it is like a hung session.

## The `PostToolUse` point: the edit happened, nothing to cancel

The tool has already run, so a two here **does not cancel** the call — it hands `stderr`
to the agent as a remark on what has happened. The plumbing is the same, `claude_hook_run(tools, look)`;
one wording of the remark changes: not "I won't let it", but "do not cancel, look at it". That is how
`claude_hook_code_review` stands.

## When the harness is not Claude Code

The gates are written for Claude Code hooks, but the agent also writes code under other harnesses, where
the same contract is fulfilled by a bridge to Claude Code hooks — an adapter of that harness. It gives two
differences, and both are covered here, so no gate has a branch "and in another
harness we also need…":

    tool_name           that harness calls the tool in lower case: `edit` instead of `Edit`
                        → name comparison — case-insensitive (`claude_hook_is_tool`)
    transcript_path     the bridge does not fill it at all, the journal is compressed
                        → the journal is supplied by the harness extension point (`journal`,
                          `docs/tool/claude_plugin_ext.md`), and `claude_hook_transcript_rows`
                          can read `.jsonl.zstd`

## What else the module is for

    claude_hook_journal_path(data)             # session journal: `.jsonl` or `.jsonl.zstd`
    claude_hook_transcript_rows(path, limit)   # the tail of the journal, not the whole file
    claude_hook_tool_calls(rows)               # tool calls + their line stamps

A `Stop` gate has edits enough with their times: telling "these were cut after I already
grumbled" from "these were before" — the same ordering distinction the gate itself makes. Parsing rows
into calls lives here, at the transcript parsing, and not in each gate: a second copy of this
parsing already drifted (see the module header).

A `Stop` gate has nothing to look at but the transcript: neither tool name nor arguments are
sent to it. Transcripts on live machines have grown to **154 MB**, so the
helper reads only the tail — see ⚠⚠ in its docstring.

Search: claude hook stdin exit code, hook answer object, hook gate block, hook shim print answer
Documentation: claude_hook_protocol
"""
import json
import os
import subprocess
import sys
from pathlib import Path

if __package__ in (None, ''):             # started by its path: lay the floors of the checkout
    _layer_root = str(Path(__file__).resolve().parents[4])
    sys.path.insert(0, _layer_root)
    sys.path.insert(0, os.path.join(_layer_root, 'src'))
    sys.path.insert(0, os.path.join(_layer_root, 'scripts'))
    os.environ.setdefault('CLACOTO_PATH_ROOT', _layer_root)  # the base root around the installed tools
import clacoto_tools.path  # noqa: E402,F401  — it lays out hooks/, scripts/ and src/ on the path itself
clacoto_tools.path.clacoto_path_demote(__file__)  # noqa: E402 — own directory below the floors: claude_hook.py does not shadow the package

from clacoto.claude_ import claude_plugin_ext  # noqa: E402

# Exit codes per the Claude Code contract. ⚠ Not `1`: one means "the hook itself broke",
# and the call passes with it — that is the remark never reaches the agent.
CLAUDE_HOOK_PASS = 0
CLAUDE_HOOK_BLOCK = 2

# How many bytes to read from the end of the transcript. ⚠ A ceiling, not "about N rows":
# a row with tool output weighs megabytes, so the window is measured in bytes.
CLAUDE_HOOK_TAIL_BYTES = 2 * 1024 * 1024

# Journal record of the bridge to Claude Code hooks: a tool call, in `data.name`/`data.arguments`.
# Where such a journal lies is the harness's business, its extension point (`journal`); here only the row shape.
CLAUDE_HOOK_BRIDGE_CALL = 'tool/call'

# Seconds for decompressing the journal. A gate is not obliged to wait forever: no luck — we stay silent.
CLAUDE_HOOK_ZSTD_TIMEOUT = 20


def claude_hook_cli(run, hook=None, event=None) -> int:
    """The whole CLI of one hook during the migration: the pipe in, the answer out, the code.

    Args:
        run: the hook function itself — `<stem>(event) -> dict`, the same the dispatcher calls.
        hook: the module's `HOOK` card; empty — the answer is taken as it comes.
        event: the already parsed event; empty — read stdin.

    Returns:
        int: `CLAUDE_HOOK_PASS`, or `CLAUDE_HOOK_BLOCK` when a gate said "no".

    Written here, and not in each of the hooks, for the reason `claude_hook_run` is here: what
    to read, what to print, which code means "stop" and which one means "the hook itself
    broke" is one fact about the whole layer (`docs/rule/pattern_hook.md`). A hook file keeps its
    `__main__` shim — the floors, the plumbing, the call — and no other part of the contract.

    ⚠ The answers are Claude Code's own: a stop goes to `stderr` with code `2`, everything
    else is printed to `stdout` as JSON with code `0`. What a hook wants said without stopping
    the call goes into `systemMessage`, not into `print`.

    ⚠⚠ Own breakage passes: `run` raising, the event of an unusable shape, an answer Claude
    Code does not know — the call goes through, the reason is shown on `stderr`. A hook that
    stands in the way of the work because its own file broke is worse than no hook at all.

    Search: hook command line stdin, hook print answer json, hook exit code block, hook valve mute gate
    """
    raw = claude_hook_input() if event is None else event
    data = raw if isinstance(raw, dict) else {}    # a scalar on the pipe is an empty event, not a crash
    card = hook or {}

    if card.get('kind') == 'gate' and _claude_hook_cli_valve_open(card, data):
        return CLAUDE_HOOK_PASS            # muted by its own valve, see `docs/tool/claude_hook_policy.md`

    try:
        answer = run(data) or {}
    except Exception as bad:      # noqa: BLE001 — see ⚠⚠ above
        print(f'hook failed, call allowed: {bad}', file=sys.stderr)

        return CLAUDE_HOOK_PASS

    said = claude_hook_said(answer)

    if said:
        print(said, file=sys.stderr)
        print(json.dumps(answer, ensure_ascii=False))

        return CLAUDE_HOOK_BLOCK

    if answer:
        print(json.dumps(answer, ensure_ascii=False))

    return CLAUDE_HOOK_PASS




def claude_hook_input() -> dict:
    """Parsed hook input from stdin.

    Returns:
        dict: what Claude Code sent — `tool_name`, `tool_input`, `cwd` and the rest.
        An empty dict — the input did not parse.

    ⚠⚠ Broken input is returned as an empty dict, not an exception: the gate stands on
    **every** tool call, and if it crashed — the whole work would stall.
        Search: hook input stdin json, read the hook pipe
    """
    try:
        return json.loads(sys.stdin.read() or '{}')
    except (json.JSONDecodeError, UnicodeDecodeError, OSError):
        return {}


def claude_hook_is_tool(name, tools) -> bool:
    """Whether this is the tool name — regardless of case and harness spelling.

    Args:
        name: the name from the hook input or from the session journal.
        tools: names of the tools the gate stands on.

    ⚠ Case is deliberately not significant: Claude Code calls the tool `Edit`, DeepSeek
    Harness — `edit`, and the gate is one for both. Comparing in the gate would mean keeping
    a second name list per harness.

    ⚠ An empty name is never our case: that is what unparseable input looks like.
        Search: tool name compare case insensitive, harness spelling of a tool
    """
    got = str(name or '').lower()

    return bool(got) and got in {str(one).lower() for one in tools}


def claude_hook_wanted(data, tools) -> bool:
    """Whether this call is the gate's one.

    Args:
        data: the parsed hook input.
        tools: names of the tools the gate stands on.

    ⚠ An empty tool name is not our case: that is what unparseable input looks
    like, and it is the plumbing, not the check, that must pass it.
        Search: is this event our tool, gate stands on the tool
    """
    return claude_hook_is_tool((data or {}).get('tool_name'), tools)


def claude_hook_journal_path(data) -> str:
    """The journal file of this session — from Claude Code or from DeepSeek Harness.

    Args:
        data: the parsed hook input — `transcript_path`, `session_id`.

    Returns:
        str: the path to the journal that `claude_hook_transcript_rows` can read;
        empty — there is no journal, and a gate that needs more than one call must stay silent.

    Claude Code puts the path in `transcript_path`. Another harness's bridge to Claude Code hooks
    **does not fill it at all**, and the journal is compressed too: the file is supplied by
    `session_id` through the harness extension point (`journal`, `docs/tool/claude_plugin_ext.md`). Without it
    the gates that read the session journal (`claude_hook_code_review`,
    `claude_hook_find_first`) would go blind in such a harness.

    ⚠ Empty is returned **silently**: the harness may write the journal elsewhere, and the session
    id may turn out foreign — that is not a breakage, but "no history today".
        Search: journal transcript path, session journal jsonl location
    """
    stated = str((data or {}).get('transcript_path') or '')

    if stated:
        return stated

    return claude_plugin_ext.claude_plugin_ext_first(claude_plugin_ext.CLAUDE_PLUGIN_EXT_HOOK, 'journal',
                                       str((data or {}).get('session_id') or ''), default='')


def claude_hook_run(tools, look, data=None) -> int:
    """Run the gate and return the exit code for Claude Code.

    Args:
        tools: the tool name or a list of names the gate stands on.
        look: the check — receives the parsed input, returns the remark text;
            an empty string means "pass".
        data: the already parsed input; empty — read stdin. For a hook that stands on
            several events and must read the pipe once to learn which event arrived.

    Returns:
        int: `CLAUDE_HOOK_PASS` or `CLAUDE_HOOK_BLOCK`.

    ⚠⚠ An error of the check itself lets the call through — see ⚠⚠ in the module docstring. The error
    text is printed anyway: a silently broken gate is worse than a visible one.
        Search: gate command line exit code, run the look print stderr
    """
    names = (tools,) if isinstance(tools, str) else tuple(tools)
    data = claude_hook_input() if data is None else data

    if not claude_hook_wanted(data, names):
        return CLAUDE_HOOK_PASS

    try:
        said = look(data)
    except Exception as bad:      # noqa: BLE001 — see ⚠⚠ above
        print(f'gate failed, call allowed: {bad}', file=sys.stderr)

        return CLAUDE_HOOK_PASS

    if not said:
        return CLAUDE_HOOK_PASS

    print(said, file=sys.stderr)

    return CLAUDE_HOOK_BLOCK


def claude_hook_said(answer: dict) -> str:
    """What the answer of a hook says as a stop; empty — the call goes through.

    Args:
        answer: what the hook function returned — the hook output object of Claude Code.

    Returns:
        str: the text for `stderr`; empty — the answer stops nothing, an empty dict among others.

    The keys are Claude Code's own, and both spellings are read because the events name the
    decision differently: `PreToolUse` answers with `permissionDecision` and its reason,
    `PostToolUse` and the events without a tool name — with `decision` and `reason`. An answer
    that only carries `systemMessage` stops nothing: the message goes to `stdout` with code
    `0`, and the call goes through.

    ⚠ `continue` is not read here: while every hook is its own process, nobody may end the
    session from a hook — that field belongs to the dispatcher, the one process per event.

    Search: hook answer decision deny, hook permission decision reason, hook stop text stderr
    """
    for key, word in (('permissionDecision', 'permissionDecisionReason'), ('decision', 'reason')):

        if str((answer or {}).get(key) or '').lower() in {'deny', 'block'}:

            return str((answer or {}).get(word) or f'the hook stopped this call ({key})')

    return ''


def claude_hook_stop_run(look, data=None) -> int:
    """Run the gate at an event without a tool name and return the exit code for Claude Code.

    Args:
        look: the check — receives the parsed input, returns the remark text;
            an empty string means "the turn is released".
        data: the already parsed input; empty — read stdin. For a hook that stands on
            several events and must read the pipe once to learn which event arrived.

    Returns:
        int: `CLAUDE_HOOK_PASS` or `CLAUDE_HOOK_BLOCK` — with the second Claude Code does not
            end the turn, but hands `stderr` to the agent as an instruction of what to finish.

    It differs from `claude_hook_run` in exactly one thing: `Stop` has no tool name, and there is
    nothing to cancel — the end of the turn itself is under question. There is no name to check, so
    all the rest of the plumbing (parsing, codes, "pass on own breakage") is shared. The same
    shape fits any event without a tool name (`UserPromptSubmit` — a baseline taken silently).
        Search: stop hook hold the turn, stop decision block exit
    """
    data = claude_hook_input() if data is None else data

    if not data:
        return CLAUDE_HOOK_PASS

    try:
        said = look(data)
    except Exception as bad:      # noqa: BLE001 — see ⚠⚠ above
        print(f'gate failed, turn released: {bad}', file=sys.stderr)

        return CLAUDE_HOOK_PASS

    if not said:
        return CLAUDE_HOOK_PASS

    print(said, file=sys.stderr)

    return CLAUDE_HOOK_BLOCK


def claude_hook_transcript_rows(path, limit, tail=None) -> list:
    """The latest transcript rows of Claude, from old to new.

    Args:
        path: `transcript_path` from the hook input — an absolute path to `.jsonl`.
        limit: how many latest rows to return; we read wider, then cut to this number.
            Zero and less — an empty list, not "all": a negative slice in Python
            would return the whole tail, and the gate would parse megabytes instead of nothing.
        tail: the tail size in bytes; empty — `CLAUDE_HOOK_TAIL_BYTES`.

    Returns:
        list: parsed row dicts. A broken row is skipped; a wholly unreadable file returns
            an empty list — the gate stays silent in that case.

    ⚠⚠ We read the **tail**, not the file: live transcripts have grown to 154 MB, and read whole,
    one such would cost tens of seconds at every turn end. What the gate needs is how the turn
    ended, and that is the last dozens of rows.

    ⚠ The bridge journal is compressed (`.jsonl.zstd`) — decompression goes outside, `zstd -dc | tail -c`;
    the whole compressed thing is not taken into memory. If the `zstd` package is missing — an empty list,
    that is the gate stays silent, it does not crash.

    ⚠ The row the reading started with is cut on the left and does not parse — it is
    discarded silently, this is not a file breakage. A short file is read whole,
    and its first row stays in place.

    ⚠⚠ The tail size is **bytes**, not time and not rows. In a transcript where
    rows are screen-shot bases (a megabyte of base64 per frame), 2 MB runs out at
    twenty minutes back and at the hundredth row. A gate that needs "how the turn
    ended" has enough; a gate responsible for a **time window** does not trust a fixed
    tail — it calls the reader several times, growing `tail`, until the window is
    covered whole (see `claude_hook_find_first._rows`).
        Search: transcript rows jsonl parse, session history lines
    """
    chunk, cut = _tail_bytes(str(path), CLAUDE_HOOK_TAIL_BYTES if tail is None else int(tail))
    rows = []

    # The left-cut row is discarded, but only if we landed in the middle of the file.
    for line in chunk.splitlines()[1:] if cut else chunk.splitlines():
        try:
            rows.append(json.loads(line))
        except (json.JSONDecodeError, ValueError):
            continue

    tail = int(limit)

    return rows[-tail:] if tail > 0 else []


def claude_hook_tool_calls(rows) -> list:
    """Tool calls from transcript rows — name, arguments, row time.

    Args:
        rows: rows from `claude_hook_transcript_rows` (or ready-made from a test).

    Returns:
        list: `[{'name', 'input', 'at'}]` in transcript order; `at` — the row's `timestamp`
        as the same string (ISO, `2026-09-25T11:49:26.264Z`), an empty string — the row has
        no time.

    The stamp is here because a `Stop` gate has more than "the file was edited": it must cut
    the edits it already grumbled about from the ones cut after. The row order —
    the turn order, so comparing two stamps as strings is enough.

    ⚠ A row without `message`/`content` and a non-dict record are skipped silently:
    the transcript is full of service rows (`file-history-*`, `system`), with no tool call
    in them.

    ⚠ The record shape depends on the harness: in Claude Code the call lives in
    `message.content[]` with `type: tool_use`; in the bridge — a separate `tool/call` row
    with `data.name` and `data.arguments` (a JSON **string**, not a dict). Parsing
    both shapes lives here, not in each gate: one list comes out.
        Search: tool calls in the transcript, files edited per session
    """
    out = []

    for row in rows or []:
        if not isinstance(row, dict):
            continue

        if row.get('type') == CLAUDE_HOOK_BRIDGE_CALL:
            body = row.get('data') or {}

            out.append({'name': str(body.get('name') or ''),
                        'input': _row_args(body.get('arguments')),
                        'at': str(row.get('time') or '')})

            continue

        stamp = str(row.get('timestamp') or '')
        content = (row.get('message') or {}).get('content') or []

        for part in content if isinstance(content, list) else []:
            if isinstance(part, dict) and part.get('type') == 'tool_use':
                out.append({'name': str(part.get('name') or ''),
                            'input': part.get('input') or {}, 'at': stamp})

    return out


# --- Private: below all public ones (rule/code_layout.md, §1) -----------------------

def claude_hook_claude_pid() -> int:
    """The `claude` process that started the hook: the nearest ancestor with such a name; none — 0.

    The key of "our" session next to `session_id`: after `/resume` inside a session Claude Code
    gives the hooks the id of a new conversation, while the sessions table knows the process and the former id.
        Search: claude process pid lookup, harness pid of the session
    """
    from clacoto_tools.proc_.proc_ps import proc_ps_ancestors
    for ancestor in proc_ps_ancestors(os.getpid()):
        try:
            with open(f'/proc/{ancestor}/comm', encoding='utf-8') as handle:
                if handle.read().strip().startswith('claude'):
                    return ancestor
        except OSError:
            continue
    return 0


def _tail_bytes(path, nbytes=CLAUDE_HOOK_TAIL_BYTES):
    """The journal tail in bytes and a flag that the first row is cut on the left."""
    if path.endswith('.zstd'):
        return _tail_zstd(path, nbytes)

    try:
        with open(path, 'rb') as handle:
            handle.seek(0, 2)
            cut = max(0, handle.tell() - max(0, int(nbytes)))
            handle.seek(cut)

            return handle.read().decode('utf-8', 'replace'), bool(cut)
    except (OSError, UnicodeError, ValueError):
        return '', False


def _tail_zstd(path, nbytes=CLAUDE_HOOK_TAIL_BYTES):
    """The compressed journal tail — decompression through a pipe, the whole thing never in memory."""
    try:
        got = subprocess.run(
            ['sh', '-c', 'zstd -dc "$1" 2>/dev/null | tail -c "$2"', 'claude_hook',
             path, str(max(0, int(nbytes)))],
            capture_output=True, timeout=CLAUDE_HOOK_ZSTD_TIMEOUT, check=False)
    except (OSError, subprocess.SubprocessError):     # no zstd, file unreachable, timeout
        return '', False

    chunk = (got.stdout or b'').decode('utf-8', 'replace')

    return chunk, len(got.stdout or b'') >= max(0, int(nbytes))


def _row_args(arguments) -> dict:
    """Arguments of a call from the bridge journal: there JSON is a string, not a parsed dict."""
    if isinstance(arguments, dict):
        return arguments

    try:
        return json.loads(str(arguments or '{}'))
    except (json.JSONDecodeError, TypeError, ValueError):
        return {}


def _claude_hook_cli_valve_open(card, data) -> bool:
    """Whether the card's valve mutes the gate — either spelling, env or command prefix.

    The policy owns the two spellings; the local fallback keeps a standalone shim quiet
    when the policy module is not on the path, swapping only the `CLAUDE_HOOK_` /
    `CLAUDE_GATE_` prefix and reading the environment form.
    """
    valve = str(card.get('valve') or '')
    if not valve:
        return False
    tool_input = data.get('tool_input') if isinstance(data, dict) else None
    command = str(tool_input.get('command') or '') if isinstance(tool_input, dict) else ''
    try:
        from clacoto.hook_.claude_hook.claude_hook_policy import claude_hook_policy_off
        return claude_hook_policy_off(valve, command=command)
    except Exception:                              # noqa: BLE001 — standalone shim: env, both spellings
        names = {valve}
        if valve.startswith('CLAUDE_HOOK_'):
            names.add('CLAUDE_GATE_' + valve[len('CLAUDE_HOOK_'):])
        elif valve.startswith('CLAUDE_GATE_'):
            names.add('CLAUDE_HOOK_' + valve[len('CLAUDE_GATE_'):])
        return any(os.environ.get(one) for one in names)
