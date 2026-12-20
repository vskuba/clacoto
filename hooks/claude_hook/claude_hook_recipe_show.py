"""
The `PostToolUse` hook on Bash: new search recipes — shown to the human in the terminal.

The human does not always see the agent's intent: `cct find` and `tool_find_steps` run in Bash,
and their output does not reach the terminal. The hook does not guess by the output — the search itself writes the journal
(`tool_/tool_find_journal.py`): every shown search is a JSON line in
`~/.cache/claude_recipe_show/recipes.jsonl`. The hook reads the journal of its session and shows what
it has not shown yet, moving after the show the cursor `~/.cache/claude_recipe_show/cursor-<session>`
(the time of the last shown recipe). Nothing new — not a single line: the hook stands on every
Bash call and is silent when there is nothing to show.

The hook is a show, not a gate:

* does not block and does not change the result — the return code is always `0`, outward one `systemMessage`;
* does not fall — any of its own errors ends in a silent zero line;
* fast — a few journal lines, without network, models, and importing the search itself.

Message shape (up to `RECIPE_SHOW_MAX_RECIPES` recipes, up to `MESSAGE_MAX_LINES` lines each):

    Recipe: "check the rollout on prod, then look at the errors in the logs"
    1. "check the rollout on prod" → logs_rollout ✓ (w 13.3)
    2. "look at the errors in the logs" → logs_count ↺ ✓ → logs_errors ✓ (w 11.9; 0.88)
    📒 saved recipe found: … (similarity 0.42)

Flat search — one query without steps, one line:

    Search: "capture a page screenshot" → browser_capture_shot ✓ (w 13.3; 0.95)

The start — on a new line (after "PostToolUse:Bash says:"), without a badge: the terminal font
does not draw emojis. Signs: `→` orange; the tool name of the lexical pick — green, the one the
reranker rejected — yellow; `✓` green — the final tool of a **confident** step: the journal said
the top hit weighs enough to be trusted (`verdict: confident`, the one `search.found_min_weight`
floor); `?` yellow — the step is **weak**: a candidate was shown but its weight or lead does not
answer the query, the mark promises nothing; a numeric top weight below the found floor says
`→ not found ⚠` (yellow), never a ✓ — the tool name is not named as an answer; when the search
found nothing at all the line ends with "nothing found" in red, without any check — a checkmark
on an empty answer lies; the reranker changed the choice — the first tool and its `✓` yellow,
then `→` and its choice; `↺` — the step was reshuffled by connection with neighbors; `(w 13.3)`
— the weight of the top finding, the same number the ranked list shows, `(w …; 0.95)` — with the
reranker score beside it; for a saved recipe only the top is shown (title and similarity), its
steps — in the recipes journal itself. The output is cut — what got parsed, that is shown. The
color is dimmed by `CLAUDE_RECIPE_SHOW_COLOR=0`.

    echo '{"session_id":"abc","tool_name":"Bash"}' \\
        | python3 hooks/claude_hook/claude_hook_recipe_show.py
"""
import os
import re

HOOK = {'event': 'PostToolUse', 'matcher': 'Bash', 'kind': 'show', 'budget_ms': 100}

MESSAGE_MAX_LINES = 15          # the human reads this with eyes, not as a ticker
RECIPE_SHOW_MAX_RECIPES = 8     # a recipe at a time — there is no such thing as too many message lines: then a counter

# The show color: the recipe is highlighted in blue among the gray hook lines. `CLAUDE_RECIPE_SHOW_COLOR=0` —
# without ANSI (a terminal that prints codes as letters); with the color off `_plain` keeps the signs plain.
RECIPE_SHOW_COLOR_ENV = 'CLAUDE_RECIPE_SHOW_COLOR'
RECIPE_SHOW_BLUE = '\x1b[38;5;75m'
RECIPE_SHOW_RESET = '\x1b[0m'
RECIPE_SHOW_ORANGE = '\x1b[38;5;208m'                   # the arrow →
RECIPE_SHOW_YELLOW = '\x1b[38;5;220m'                   # the check of the first choice changed by the reranker, and the weak `?`
RECIPE_SHOW_GREEN = '\x1b[38;5;41m'                     # the check of the final tool of the step
RECIPE_SHOW_RED = '\x1b[38;5;196m'                      # "nothing found" — the search came back empty

# Sign marks in the message text: `_paint` colors them, `_plain` — ordinary characters.
_ARROW, _CHECK_FIRST, _CHECK_FINAL = '\ue001', '\ue002', '\ue003'
_TOOL_OPEN, _TOOL_CLOSE = '\ue004', '\ue005'           # the tool name — in orange
_TOOL_REJECTED = '\ue006'                               # the name rejected by the reranker — in yellow
_TOOL_FINAL = '\ue007'                                  # the final tool of the step — in green
_CHECK_WEAK = '\ue008'                                  # the weak final — a candidate was shown, the query was not answered
_NOTHING = '\ue009'                                     # the empty answer — "nothing found", in red
_NOT_FOUND = '\ue00a'                                   # below the weight floor — "not found ⚠", in yellow
_MARKS = {_ARROW: ('→', RECIPE_SHOW_ORANGE), _CHECK_FIRST: ('✓', RECIPE_SHOW_YELLOW),
          _CHECK_FINAL: ('✓', RECIPE_SHOW_GREEN), _CHECK_WEAK: ('?', RECIPE_SHOW_YELLOW)}
HEADER_MAX_CHARS = 110          # the header — one terminal line
LABEL_MAX_CHARS = 70            # the step text in the message line
RERANK_NONE_TEXT = 'no suitable tool'                  # the reranker believed none of the candidates
NOTHING_TEXT = 'nothing found'                         # the search found nothing at all — a red line, no check
NOT_FOUND_TEXT = 'not found ⚠'                         # the top is below the weight floor — never a check


def claude_hook_recipe_show(event: dict) -> dict:
    """The new journal records of this session as a `systemMessage`; the cursor moves with them.

    Args:
        event: the hook input — `tool_name`, `session_id`. Another tool — an empty answer,
            the same filter `claude_hook_wanted` applied to the old `main()`.

    Returns:
        dict: `{'systemMessage': ...}` when the journal has something new, `{}` otherwise —
        the show has no right to hold the move, so it never answers with a stop.
        Search: show the next recipe step, recipe hint as system message
    """
    if (event or {}).get('tool_name') not in ('Bash', 'bash'):
        return {}

    session = _session_of(event)
    shown, total = _new_records(event)

    if not shown:
        return {}

    _cursor_advance(session, shown)

    return {'systemMessage': '\n' + _paint(_message_text(shown, total))}


def claude_hook_recipe_show_step_parts(step: dict) -> list:
    """
    The step choice signs as a "view → text" structure: the arrow, the tool name, the checks,
    the weight and the score, and "no suitable tool". One source of truth about the chain: the
    hook paints it in ANSI (`_step_marks`), the HTML report — in CSS classes, so the coloring
    does not drift apart.

    Args:
        step: the show journal step (`lexical`, `reranker`, `reranker_none`, `reranker_score`,
            `lexical_score`, `affinity_moved`, `verdict`).

    Returns:
        list: `(view, text)` pairs; views: `arrow`, `tool_rejected`, `tool_final`,
        `check_first`, `check_final`, `check_weak`, `nothing`, `not_found`, `plain` (spaces,
        weight, score, "↺", rejection).

    ⚠ The order and spaces of the parts repeat the hook line byte for byte after painting:
    change the view — only here, otherwise the terminal and the report will show different things.
    The mark of the final tool reads the step's **verdict** (`tool_find_confidence`, written into
    the journal): `confident` — the green `✓`, `weak` — the yellow `?` (a candidate, not an
    answer), `none` — below the weight floor the line says `not found ⚠` without naming an
    answer, and an empty answer stays the red "nothing found" without any check. A numeric weight
    is always clamped by the current setting, so a stored verdict from an older floor cannot keep
    a ✓; a record without a weight falls back to the `weak` flag (`✓` or `?`).
        Search: recipe steps split into parts, chain of a recipe
    """
    lexical = str(step.get('lexical') or '')
    chosen = str(step.get('reranker') or '')
    score = _score_of(step, 'reranker_score')
    tail = _weight_tail(step, score)
    verdict = _verdict_of(step)
    if verdict == 'none':
        if not lexical and not chosen:
            return [('plain', '— '), ('nothing', NOTHING_TEXT)]
        return [('arrow', '→'), ('plain', ' '), ('not_found', NOT_FOUND_TEXT), ('plain', tail)]
    if not lexical and not chosen:
        return [('plain', '— '), ('nothing', NOTHING_TEXT)]
    changed = bool(lexical) and bool(chosen) and chosen != lexical
    final = ('check_final', '✓') if verdict == 'confident' else ('check_weak', '?')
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
    return parts + [('plain', ' '), final, ('plain', tail)]


# ── implementation details: below the public ones (code_rules.md, §3) ──

def _session_of(data) -> str:
    """The session of the show: from the hook input, otherwise from the environment — the same law as for the records journal."""
    from clacoto.tool_.tool_usage import tool_usage_session_id    # the layer: at call time, not at import

    return str((data or {}).get('session_id') or tool_usage_session_id())


def _new_records(data) -> tuple:
    """The new records of this session: what we show (no more than `RECIPE_SHOW_MAX_RECIPES`) and how many there are in total."""
    from clacoto.tool_.tool_find_journal import tool_find_journal_load    # the layer: at call time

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
    """The cursor at the time of the last shown recipe: the next call shows only newer."""
    latest = max(float(record.get('t') or 0) for record in shown)

    try:
        path = _cursor_path(session)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f'{latest!r}\n', encoding='utf-8')
    except OSError:
        pass


def _cursor_path(session: str):
    """The cursor file of this session: the name is cleaned for the file system, the directory — as for the journal."""
    from clacoto.tool_.tool_find_journal import TOOL_FIND_JOURNAL_DIR    # the layer: at call time

    name = re.sub(r'[^A-Za-z0-9_.-]', '_', session or '') or 'console'

    return TOOL_FIND_JOURNAL_DIR / f'cursor-{name}'


def _message_text(shown: list, total: int) -> str:
    """The message: recipe blocks separated by an empty line, beyond the show — a counter "… N more"."""
    blocks = [_recipe_lines(record) for record in shown]

    if total > len(shown):
        blocks.append([f'… {total - len(shown)} more'])

    return '\n\n'.join('\n'.join(_cut(block)) for block in blocks if block)


def _recipe_lines(record: dict) -> list:
    """The lines of one recipe: the header and a step for each; flat search — one line whole."""
    from clacoto.tool_.tool_find_journal import TOOL_FIND_JOURNAL_KIND_CHAIN, TOOL_FIND_JOURNAL_KIND_FLAT

    steps = record.get('steps') or []
    query = _short(record.get('query') or '', HEADER_MAX_CHARS)

    if str(record.get('kind') or TOOL_FIND_JOURNAL_KIND_CHAIN) == TOOL_FIND_JOURNAL_KIND_FLAT:
        return [f'Search: "{query}" {_step_marks(steps[0] if steps else {})}']

    lines = [f'Recipe: "{query}"', *_step_lines(steps)]
    saved = _saved_line(record)

    return lines + ([saved] if saved else [])


def _step_lines(steps: list) -> list:
    """A line per step: the number, the step text, and the choice signs; no steps — no lines."""
    lines = []

    for n, step in enumerate(steps, 1):
        label = _short(step.get('text') or '', LABEL_MAX_CHARS)
        lines.append(f'{n}. "{label}" {_step_marks(step)}')

    return lines


def _step_marks(step: dict) -> str:
    """The step choice signs: what the lexical search found, what the reranker chose, and with what score.

    The lexical choice — the first, the final tool in green, if the reranker did not change it;
    changed — the first and its `✓` in yellow, then `→` and the reranker choice with green `✓`. The
    verdict of the top hit — the last mark: `confident` — green `✓`, `weak` — yellow `?`: a candidate
    was shown but the query was not answered; `none` with a candidate — yellow `not found ⚠`, no
    check, and with no candidate — "nothing found" in red. The reranker
    believed none of the candidates — after the first `✓` in yellow, `→` and "no suitable tool" with
    the best score. `(w 13.3)` — the weight of the top finding. `↺` — the step was reshuffled by
    connection with neighbors. Neither choice nor score — "— nothing found".
    """
    out = []
    for kind, text in claude_hook_recipe_show_step_parts(step):
        if kind == 'arrow':
            out.append(_ARROW)
        elif kind == 'check_first':
            out.append(_CHECK_FIRST)
        elif kind == 'check_final':
            out.append(_CHECK_FINAL)
        elif kind == 'check_weak':
            out.append(_CHECK_WEAK)
        elif kind == 'nothing':
            out.append(_NOTHING + text)
        elif kind == 'not_found':
            out.append(_NOT_FOUND + text)
        elif kind == 'tool_rejected':
            out.append(_tool(text, rejected=True))
        elif kind == 'tool_final':
            out.append(_tool(text, final=True))
        else:
            out.append(text)
    return ''.join(out)


def _saved_line(record: dict) -> str:
    """The line of the found saved recipe: the title and similarity; no recipe — no line."""
    saved = record.get('saved_recipe') or {}
    title = _short(saved.get('title') or '', HEADER_MAX_CHARS)

    if not title:
        return ''

    score = _score_of(saved, 'similarity')

    return (f'📒 saved recipe found: {title}'
            + (f' (similarity {score:.2f})' if score is not None else ''))


def _score_of(record: dict, field: str):
    """The score from the record field as a number (`reranker_score` of the step, `similarity` of the recipe); none — None."""
    try:
        return float((record or {}).get(field))
    except (TypeError, ValueError):
        return None


def _verdict_of(step: dict) -> str:
    """The verdict of the step's top hit: `confident` / `weak` / `none`, clamped by the weight floor.

    The stored `verdict` is the journal's word, but the weight is the number the owner's
    `search.found_min_weight` setting names: a numeric `lexical_score` below the weak floor is
    `none`, in the weak band below the found floor it is `weak`, and at or above the found floor
    the stored coverage/margin verdict stands — raising the setting immediately turns old
    records into not found, lowering it revives an old `none` with a real weight. A record
    without a numeric weight keeps its stored verdict, or falls back to the `weak` flag
    (`✓` or `?`): the empty answer always carries its verdict.
    """
    verdict = str(step.get('verdict') or '')
    if verdict not in ('confident', 'weak', 'none'):
        verdict = 'weak' if step.get('weak') else 'confident'
    weight = _score_of(step, 'lexical_score')
    if weight is None:
        return verdict
    try:
        from clacoto.tool_.tool_find_score import tool_find_score_floor_verdict    # the layer: at call time
        return tool_find_score_floor_verdict(weight, verdict)
    except Exception:                                       # noqa: BLE001 — a broken layer must not break the show
        return verdict


def _weight_tail(step: dict, score) -> str:
    """The tail of the line: the weight of the top finding, the reranker's score beside it.

    `(w 13.3)` — the number the ranked list shows for the same row: the check mark promises
    with a figure, not by look alone; with the reranker having scored too — `(w 13.3; 0.88)`.
    A record predating the weight field keeps the old shape, `(0.95)`: the number then is the
    reranker's score alone — there is no weight to name.
    """
    weight = _score_of(step, 'lexical_score')
    if weight is not None and score is not None:
        return f' (w {weight:g}; {score:.2f})'
    if weight is not None:
        return f' (w {weight:g})'
    if score is not None:
        return f' ({score:.2f})'
    return ''


def _cut(lines: list) -> list:
    """The cut to `MESSAGE_MAX_LINES` lines: the last place is "…", nobody reads the tail anymore."""
    if len(lines) <= MESSAGE_MAX_LINES:
        return lines

    return lines[:MESSAGE_MAX_LINES - 1] + ['…']


def _paint(message: str) -> str:
    """Every line — in blue (ANSI is reset at the end of the line, so the color does not flow further)."""
    if os.environ.get(RECIPE_SHOW_COLOR_ENV, '1') == '0':
        return _plain(message)
    for mark, (sign, color) in _MARKS.items():
        message = message.replace(mark, f'{color}{sign}{RECIPE_SHOW_BLUE}')
    message = message.replace(_NOTHING, RECIPE_SHOW_RED)   # "nothing found" — the text after the mark runs in red
    message = message.replace(_NOT_FOUND, RECIPE_SHOW_YELLOW)  # "not found ⚠" — a warning, not a check
    message = (message.replace(_TOOL_REJECTED, RECIPE_SHOW_YELLOW).replace(_TOOL_FINAL, RECIPE_SHOW_GREEN)
               .replace(_TOOL_OPEN, RECIPE_SHOW_ORANGE).replace(_TOOL_CLOSE, RECIPE_SHOW_BLUE))
    return '\n'.join(f'{RECIPE_SHOW_BLUE}{line}{RECIPE_SHOW_RESET}' for line in message.split('\n'))


def _plain(message: str) -> str:
    """The sign marks — ordinary characters, without color."""
    for mark, (sign, _color) in _MARKS.items():
        message = message.replace(mark, sign)
    message = message.replace(_NOTHING, '')
    message = message.replace(_NOT_FOUND, '')
    for mark in (_TOOL_REJECTED, _TOOL_FINAL, _TOOL_OPEN, _TOOL_CLOSE):
        message = message.replace(mark, '')
    return message


def _tool(name: str, rejected: bool = False, final: bool = False) -> str:
    """The tool name in color marks: the final one — in green, the one rejected by the reranker — in yellow,
    the rest — in orange; `_plain` — as is."""
    mark = _TOOL_REJECTED if rejected else _TOOL_FINAL if final else _TOOL_OPEN
    return f'{mark}{name}{_TOOL_CLOSE}'


def _short(text, limit) -> str:
    """Into one line and within the length: line breaks — space, tail — ellipsis; `text_short` is the home."""
    from clacoto.text_.text_short import text_short          # the layer: at call time, not at import
    return text_short(text, limit)


if __name__ == '__main__':
    import sys                                                      # noqa: E402 — stdlib, and only for the shim
    from pathlib import Path                                        # noqa: E402

    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))    # the layer root, when no launcher laid it
    import clacoto_path                                             # noqa: F401,E402 — lays src/, scripts/, hooks/ out
    clacoto_path.clacoto_path_demote(__file__)                      # this directory below the floors: the plumbing is a package

    from claude_hook.claude_hook import claude_hook_cli             # noqa: E402 — the pipe in, the answer out, the code

    raise SystemExit(claude_hook_cli(claude_hook_recipe_show, HOOK))