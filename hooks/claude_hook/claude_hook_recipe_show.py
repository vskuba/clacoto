"""The `PostToolUse` hook on Bash: new search recipes — shown to the human in the terminal.

The human does not always see the agent's intent: `cct find` and `tool_find_steps` run in Bash,
and their output does not reach the terminal. The hook does not guess from the output — the search writes the journal
itself (`tool_/tool_find_journal.py`): every shown search is a JSON line in
`~/.cache/claude_recipe_show/recipes.jsonl`. The hook reads its session's journal and shows what
has not been shown yet, advancing after the show the cursor `~/.cache/claude_recipe_show/cursor-<session>`
(the time of the last shown recipe). Nothing new — not a single line: the hook stands on every
Bash call and is silent when there is nothing to show.

The hook is a show, not a checkpoint:

* it does not block and does not change the result — the exit code is always `0`, outward one `systemMessage`;
* it does not crash — any own error ends in a silent zero line;
* it is fast — a few journal lines, without network, models, or importing the search itself.

The message shape (up to `RECIPE_SHOW_MAX_RECIPES` recipes, each up to `MESSAGE_MAX_LINES` lines):

    Recipe: "check the rollout on prod, then look at the errors in the logs"
    1. "check the rollout on prod" → logs_rollout ✓ (0.95)
    2. "look at the errors in the logs" → logs_count ↺ ✓ → logs_errors ✓ (0.88)
    📒 saved recipe found: … (similarity 0.42)

A flat search is one query without steps, one line:

    Search: "capture a screenshot of the page" → browser_capture_shot ✓ (0.95)

The start is on a new line (after "PostToolUse:Bash says:"), without an icon: the emoji font of the terminal
does not draw it. Signs: `→` is orange; the step's final tool — in green, like its `✓`;
`✓` green — the step's final tool; the reranker changed the choice — the first tool and its
`✓` are yellow, then `→` and its choice in green; `(0.95)` — the reranker's score; the reranker did not trust
a single candidate — after the first yellow `✓`, `→` and "no fitting tool" with the best
score; `↺` — the step was reordered by its link to neighbours; a saved recipe shows only
the top (title and similarity), its steps — in the recipe journal itself. The output is cut — what
fit is shown. The colour is damped by `CLAUDE_RECIPE_SHOW_COLOR=0`.

    echo '{"session_id":"abc","tool_name":"Bash"}' \\
        | python3 hooks/claude_hook/claude_hook_recipe_show.py
"""
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
import clacoto_path  # noqa: F401,E402  — it lays out hooks/, scripts/ and tools/* on the path itself
clacoto_path.clacoto_path_demote(__file__)  # noqa: E402 — own directory below the floors: claude_hook.py does not shadow the package

from claude_hook.claude_hook import claude_hook_input, claude_hook_wanted  # noqa: E402
from tool_.tool_find_journal import (TOOL_FIND_JOURNAL_DIR, TOOL_FIND_JOURNAL_KIND_CHAIN,  # noqa: E402
                                     TOOL_FIND_JOURNAL_KIND_FLAT, tool_find_journal_load)
from tool_.tool_usage import tool_usage_session_id  # noqa: E402

MESSAGE_MAX_LINES = 15          # a human reads this with eyes, not as a tape
RECIPE_SHOW_MAX_RECIPES = 8     # one recipe at a time — a message has no such thing as too many lines: after that a counter

# Show colour: the recipe stands out in blue among the grey hook lines. `CLAUDE_RECIPE_SHOW_COLOR=0` —
# without ANSI (a terminal that prints the codes as letters); in `_text` the colour does not get in.
RECIPE_SHOW_COLOR_ENV = 'CLAUDE_RECIPE_SHOW_COLOR'
RECIPE_SHOW_BLUE = '\x1b[38;5;75m'
RECIPE_SHOW_RESET = '\x1b[0m'
RECIPE_SHOW_ORANGE = '\x1b[38;5;208m'                   # the arrow "→"
RECIPE_SHOW_YELLOW = '\x1b[38;5;220m'                   # the check of the first choice the reranker changed
RECIPE_SHOW_GREEN = '\x1b[38;5;41m'                     # the check of the step's final tool

# Sign marks in the message text: `_paint` colours them, `_plain` — ordinary characters.
_ARROW, _CHECK_FIRST, _CHECK_FINAL = '\ue001', '\ue002', '\ue003'
_TOOL_OPEN, _TOOL_CLOSE = '\ue004', '\ue005'           # the tool name — in orange
_TOOL_REJECTED = '\ue006'                               # the name the reranker rejected — in yellow
_TOOL_FINAL = '\ue007'                                  # the step's final tool — in green
_MARKS = {_ARROW: ('→', RECIPE_SHOW_ORANGE), _CHECK_FIRST: ('✓', RECIPE_SHOW_YELLOW),
          _CHECK_FINAL: ('✓', RECIPE_SHOW_GREEN)}
HEADER_MAX_CHARS = 110          # the header — one terminal line
LABEL_MAX_CHARS = 70            # the step text in the message line
RERANK_NONE_TEXT = 'no fitting tool'                    # the reranker did not trust a single candidate


def claude_hook_recipe_show_text(data: dict) -> str:
    """The message about the new journal records of this session; empty — nothing to show.

    Args:
        data: the parsed hook input — `session_id` (empty — the session from the environment, the same law
            as the records journal).

    Returns:
        str: the message with coloured signs, no leading empty line; `''` — there are no new
        records. The cursor does not move: `_text` is a pure parse, the show is the duty of
        `claude_hook_recipe_show_say`.
    """
    shown, total = _new_records(data)

    return _paint(_message_text(shown, total)) if shown else ''


def claude_hook_recipe_show_say(data: dict) -> int:
    """Print the `systemMessage` about the new records and advance the cursor; the return is always `0`.

    Failures are silent: both the journal read, the print, and the cursor — the show has no right to hold the turn.
    The cursor moves by the shown recipes: beyond the show the rest wait for the next call.
    """
    try:
        session = _session_of(data)
        shown, total = _new_records(data)

        if shown:
            try:
                print(json.dumps({'systemMessage': '\n' + _paint(_message_text(shown, total))}))
            except Exception:                               # noqa: BLE001 — the hook's locale is not ours
                pass
            _cursor_advance(session, shown)                 # silently stays silent about any failures inside
    except Exception:                                       # noqa: BLE001 — the show does not hold the turn
        pass

    return 0


# ── implementation details: below the public ones (code_rules.md, §3) ──

def _session_of(data) -> str:
    """The show's session: from the hook input, otherwise from the environment — the same law as the records journal."""
    return str((data or {}).get('session_id') or tool_usage_session_id())


def _new_records(data) -> tuple:
    """The new records of this session: what we show (no more than `RECIPE_SHOW_MAX_RECIPES`) and how many there are in total."""
    session = _session_of(data)
    records = tool_find_journal_load(session=session, since=_cursor_read(session))

    return records[:RECIPE_SHOW_MAX_RECIPES], len(records)


def _cursor_read(session: str) -> float:
    """The time of the last shown recipe of this session; 0.0 — nothing has been shown yet."""
    try:
        return float(_cursor_path(session).read_text(encoding='utf-8').strip() or 0)
    except (OSError, ValueError):
        return 0.0


def _cursor_advance(session: str, shown: list) -> None:
    """The cursor to the time of the last shown recipe: the next call shows only newer."""
    latest = max(float(record.get('t') or 0) for record in shown)

    try:
        path = _cursor_path(session)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f'{latest!r}\n', encoding='utf-8')
    except OSError:
        pass


def claude_hook_recipe_show_step_parts(step: dict) -> list:
    """
    The step's choice signs as a "kind → text" structure: arrow, tool name, checks,
    score, and "no fitting tool". One source of truth about the chain: the hook colours
    it in ANSI (`_step_marks`), the HTML report — in CSS classes, so the colouring does not drift apart.

    Args:
        step: a journal step (`lexical`, `reranker`, `reranker_none`, `reranker_score`,
            `affinity_moved`).

    Returns:
        list: `(kind, text)` pairs; kinds: `arrow`, `tool_rejected`, `tool_final`,
        `check_first`, `check_final`, `plain` (spaces, score, "↺", the miss).

    ⚠ The order and spaces of the parts repeat the hook's line byte for byte after the colouring:
    change the shape — only here, otherwise the terminal and the report show different things.
    """
    lexical = str(step.get('lexical') or '')
    chosen = str(step.get('reranker') or '')
    score = _score_of(step, 'reranker_score')
    tail = f' ({score:.2f})' if score is not None else ''
    if not lexical and not chosen:
        return [('plain', '— nothing found')]
    changed = bool(lexical) and bool(chosen) and chosen != lexical
    parts = [('arrow', '→'), ('plain', ' '),
             ('tool_rejected' if changed else 'tool_final', lexical)]
    if step.get('affinity_moved'):
        parts.append(('plain', ' ↺'))
    if step.get('reranker_none'):
        return parts + [('plain', ' '), ('check_first', '✓'), ('plain', ' '),
                        ('arrow', '→'), ('plain', ' ' + RERANK_NONE_TEXT + tail)]
    if changed:
        parts += [('plain', ' '), ('check_first', '✓'), ('plain', ' '),
                  ('arrow', '→'), ('plain', ' '), ('tool_final', chosen)]
    return parts + [('plain', ' '), ('check_final', '✓'), ('plain', tail)]


def _cursor_path(session: str):
    """This session's cursor file: the name cleaned for the file system, the directory — like the journal's."""
    name = re.sub(r'[^A-Za-z0-9_.-]', '_', session or '') or 'console'

    return TOOL_FIND_JOURNAL_DIR / f'cursor-{name}'


def _message_text(shown: list, total: int) -> str:
    """The message: recipe blocks separated by an empty line, beyond the show — a "… N more" counter."""
    blocks = [_recipe_lines(record) for record in shown]

    if total > len(shown):
        blocks.append([f'… {total - len(shown)} more'])

    return '\n\n'.join('\n'.join(_cut(block)) for block in blocks if block)


def _recipe_lines(record: dict) -> list:
    """The lines of one recipe: the header and a step for each; a flat search — one whole line."""
    steps = record.get('steps') or []
    query = _short(record.get('query') or '', HEADER_MAX_CHARS)

    if str(record.get('kind') or TOOL_FIND_JOURNAL_KIND_CHAIN) == TOOL_FIND_JOURNAL_KIND_FLAT:
        return [f'Search: "{query}" {_step_marks(steps[0] if steps else {})}']

    lines = [f'Recipe: "{query}"', *_step_lines(steps)]
    saved = _saved_line(record)

    return lines + ([saved] if saved else [])


def _step_lines(steps: list) -> list:
    """One line per step: the number, the step text, and the choice signs; no steps — no lines."""
    lines = []

    for n, step in enumerate(steps, 1):
        label = _short(step.get('text') or '', LABEL_MAX_CHARS)
        lines.append(f'{n}. "{label}" {_step_marks(step)}')

    return lines


def _step_marks(step: dict) -> str:
    """The step's choice signs: what the lexical search found, what the reranker chose and with what score.

    The lexical choice is the first; the final tool in green if the reranker did not change it;
    changed — the first and its `✓` are yellow, then `→` and the reranker's choice with a green `✓`. The reranker did not
    trust a single candidate — after the first yellow `✓`, `→` and "no fitting tool"
    with the best score. `↺` — the step was reordered by its link to neighbours. Neither a choice nor a score —
    "— nothing found".
    """
    out = []
    for kind, text in claude_hook_recipe_show_step_parts(step):
        if kind == 'arrow':
            out.append(_ARROW)
        elif kind == 'check_first':
            out.append(_CHECK_FIRST)
        elif kind == 'check_final':
            out.append(_CHECK_FINAL)
        elif kind == 'tool_rejected':
            out.append(_tool(text, rejected=True))
        elif kind == 'tool_final':
            out.append(_tool(text, final=True))
        else:
            out.append(text)
    return ''.join(out)


def _saved_line(record: dict) -> str:
    """The line of a found saved recipe: the title and similarity; no recipe — no line."""
    saved = record.get('saved_recipe') or {}
    title = _short(saved.get('title') or '', HEADER_MAX_CHARS)

    if not title:
        return ''

    score = _score_of(saved, 'similarity')

    return (f'📒 saved recipe found: {title}'
            + (f' (similarity {score:.2f})' if score is not None else ''))


def _score_of(record: dict, field: str):
    """The score from a record field as a number (the step's `reranker_score`, the recipe's `similarity`); none — None."""
    try:
        return float((record or {}).get(field))
    except (TypeError, ValueError):
        return None


def _cut(lines: list) -> list:
    """Cut to `MESSAGE_MAX_LINES` lines: the last place — "…", the tail nobody reads anymore."""
    if len(lines) <= MESSAGE_MAX_LINES:
        return lines

    return lines[:MESSAGE_MAX_LINES - 1] + ['…']


def _paint(message: str) -> str:
    """Every line in blue (ANSI resets at the end of the line so the colour does not run further)."""
    if os.environ.get(RECIPE_SHOW_COLOR_ENV, '1') == '0':
        return _plain(message)
    for mark, (sign, color) in _MARKS.items():
        message = message.replace(mark, f'{color}{sign}{RECIPE_SHOW_BLUE}')
    message = (message.replace(_TOOL_REJECTED, RECIPE_SHOW_YELLOW).replace(_TOOL_FINAL, RECIPE_SHOW_GREEN)
               .replace(_TOOL_OPEN, RECIPE_SHOW_ORANGE).replace(_TOOL_CLOSE, RECIPE_SHOW_BLUE))
    return '\n'.join(f'{RECIPE_SHOW_BLUE}{line}{RECIPE_SHOW_RESET}' for line in message.split('\n'))


def _plain(message: str) -> str:
    """The sign marks — as ordinary characters, without colour."""
    for mark, (sign, _color) in _MARKS.items():
        message = message.replace(mark, sign)
    for mark in (_TOOL_REJECTED, _TOOL_FINAL, _TOOL_OPEN, _TOOL_CLOSE):
        message = message.replace(mark, '')
    return message


def _tool(name: str, rejected: bool = False, final: bool = False) -> str:
    """The tool name in colour marks: the final one — green, the one the reranker rejected — yellow,
    the rest — orange; `_plain` — as is."""
    mark = _TOOL_REJECTED if rejected else _TOOL_FINAL if final else _TOOL_OPEN
    return f'{mark}{name}{_TOOL_CLOSE}'


def _short(text, limit) -> str:
    """Into one line and to a reasonable length: line breaks — a space, the tail — an ellipsis."""
    text = ' '.join(str(text).split())

    return text if len(text) <= limit else text[:limit - 1].rstrip() + '…'


if __name__ == '__main__':
    try:
        _data = claude_hook_input()
        if claude_hook_wanted(_data, ('Bash', 'bash')):
            sys.exit(claude_hook_recipe_show_say(_data))
    except Exception:                                       # noqa: BLE001 — the show hook does not drop the turn
        pass

    sys.exit(0)