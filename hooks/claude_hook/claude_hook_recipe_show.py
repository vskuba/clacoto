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

* does not block and does not change the result — the return code is always `0`, outward one `systemMessage`
  and, when the search showed numbered choices, one `additionalContext` for the agent;
* does not fall — any of its own errors ends in a silent zero line;
* fast — a few journal lines, without network, models, and importing the search itself.

Message shape (up to `RECIPE_SHOW_MAX_RECIPES` recipes, up to `MESSAGE_MAX_LINES` lines each):

    Recipe: "check the rollout on prod, then look at the errors in the logs"
    1. "check the rollout on prod" → logs_rollout ✓ (82%)
    2. "look at the errors in the logs" → logs_count ↺ ✓ → logs_errors ✓ (78%; 0.88)
    📒 saved recipe found: … (similarity 0.42)

Flat search — one query without steps, one line:

    Search: "capture a page screenshot" → browser_capture_shot ✓ (82%)
      1. browser_capture_shot — take a page screenshot — run: cct clacoto.tool_.browser_capture_shot
      2. browser_click — click an element — run: cct clacoto.tool_.browser_click
      pick one of these and run it, or reply that none fits

The start — on a new line (after "PostToolUse:Bash says:"), without a badge: the terminal font
does not draw emojis. Signs: `→` orange; the tool name of the lexical pick — green; `✓` green —
the final tool of a **confident** step: the journal said the top hit has enough confidence
(`verdict: confident`, the one `search.found_min_percent` floor); `?` yellow — the step is
**weak**: a candidate was shown but its confidence or lead does not answer the query, the mark
promises nothing and the numbered choices are listed for the agent to rerank; a numeric
confidence below the weak floor says `→ not found ⚠` (yellow), never a ✓ — the closest tool is
named only inside `(closest: …)`; when the search found nothing at all the line ends with
"nothing found" in red, without any check — a checkmark on an empty answer lies;
`↺` — the step was reshuffled by connection with neighbors; `(82%)` — the confidence of the top
finding, normalized to the perfect hit for the query; below the weak floor the tail names the
closest tool as `(closest: web_drive_eval 41%)`; for a saved recipe only the top is shown (title
and similarity), its steps — in the recipes journal itself. A weak or ambiguous search lists
the numbered choices and the same block rides in `hookSpecificOutput.additionalContext` for the
agent. The output is cut — what got parsed, that is shown. The color is dimmed by
`CLAUDE_RECIPE_SHOW_COLOR=0`.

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
RECIPE_SHOW_DIM = '\x1b[2m' + RECIPE_SHOW_BLUE   # dim attribute over the base blue — not a new colour
RECIPE_SHOW_ORANGE = '\x1b[38;5;208m'                   # the arrow →
RECIPE_SHOW_YELLOW = '\x1b[38;5;220m'                   # the weak `?` and the warning "not found"
RECIPE_SHOW_GREEN = '\x1b[38;5;41m'                     # the check of the final tool of the step
RECIPE_SHOW_RED = '\x1b[38;5;196m'                      # "nothing found" — the search came back empty

# Sign marks in the message text: `_paint` colors them, `_plain` — ordinary characters.
_ARROW, _CHECK_FINAL = '\ue001', '\ue003'
_TOOL_OPEN, _TOOL_CLOSE = '\ue004', '\ue005'           # the tool name — in orange
_TOOL_FINAL = '\ue007'                                  # the final tool of the step — in green
_CHECK_WEAK = '\ue008'                                  # the weak final — a candidate was shown, the query was not answered
_NOTHING = '\ue009'                                     # the empty answer — "nothing found", in red
_NOT_FOUND = '\ue00a'                                   # below the confidence floor — "not found ⚠", in yellow
_MARKS = {_ARROW: ('→', RECIPE_SHOW_ORANGE), _CHECK_FINAL: ('✓', RECIPE_SHOW_GREEN),
          _CHECK_WEAK: ('?', RECIPE_SHOW_YELLOW)}
HEADER_MAX_CHARS = 110          # the header — one terminal line
LABEL_MAX_CHARS = 70            # the step text in the message line
NOTHING_TEXT = 'nothing found'                         # the search found nothing at all — a red line, no check
NOT_FOUND_TEXT = 'not found ⚠'                         # the top is below the confidence floor — never a check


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
    contexts = _pending_and_context(session, shown)
    answer = {'systemMessage': '\n' + _paint(_message_text(shown, total))}
    if contexts:
        answer['hookSpecificOutput'] = {'hookEventName': 'PostToolUse',
                                        'additionalContext': '\n\n'.join(contexts)}
    return answer


def claude_hook_recipe_show_step_parts(step: dict) -> list:
    """
    The step choice signs as a "view → text" structure: the arrow, the tool name, the checks,
    the weight, and "nothing found". One source of truth about the chain: the hook paints it in
    ANSI (`_step_marks`), the HTML report — in CSS classes, so the coloring does not drift apart.

    Args:
        step: the show journal step (`lexical`, `lexical_score`, `confidence`, `affinity_moved`,
            `verdict`).

    Returns:
        list: `(view, text)` pairs; views: `arrow`, `tool_final`, `check_final`, `check_weak`,
        `nothing`, `not_found`, `plain` (spaces, confidence, "↺").

    ⚠ The order and spaces of the parts repeat the hook line byte for byte after painting:
    change the view — only here, otherwise the terminal and the report will show different things.
    The mark of the final tool reads the step's **verdict** (`tool_find_confidence`, written into
    the journal): `confident` — the green `✓`, `weak` — the yellow `?` (the agent reranks the
    numbered choices), `none` — below the weak floor the line says `not found ⚠` and names the
    closest tool only inside `(closest: …)`, while an empty answer stays the red "nothing found"
    without any check. A numeric confidence is always clamped by the current setting, so a
    stored verdict from an older floor cannot keep a ✓; a record without a confidence keeps its
    stored verdict, or falls back to the `weak` flag (`✓` or `?`).
        Search: recipe steps split into parts, chain of a recipe
    """
    lexical = str(step.get('lexical') or '')
    tail = _weight_tail(step)
    verdict = _verdict_of(step)
    if verdict == 'none':
        if not lexical:
            return [('plain', '— '), ('nothing', NOTHING_TEXT)]
        return [('arrow', '→'), ('plain', ' '), ('not_found', NOT_FOUND_TEXT), ('plain', tail)]
    if not lexical:
        return [('plain', '— '), ('nothing', NOTHING_TEXT)]
    final = ('check_final', '✓') if verdict == 'confident' else ('check_weak', '?')
    parts = [('arrow', '→'), ('plain', ' '), ('tool_final', lexical)]
    if step.get('affinity_moved'):
        parts.append(('plain', ' ↺'))
    return parts + [('plain', ' '), final, ('plain', tail)]


RECIPE_SHOW_PART_COLORS = {
    'arrow': RECIPE_SHOW_ORANGE,
    'tool_open': RECIPE_SHOW_ORANGE,
    'tool_final': RECIPE_SHOW_GREEN,
    'check_final': RECIPE_SHOW_GREEN,
    'check_weak': RECIPE_SHOW_YELLOW,
    'not_found': RECIPE_SHOW_YELLOW,
    'warning': RECIPE_SHOW_YELLOW,
    'nothing': RECIPE_SHOW_RED,
    'error': RECIPE_SHOW_RED,
    'plain': RECIPE_SHOW_BLUE,
    'label': RECIPE_SHOW_BLUE,
    'query': RECIPE_SHOW_BLUE,
    'answer': RECIPE_SHOW_BLUE,
    # Roles the Stop nudge borrows from the same search line: the action is the search
    # verdict/mark, numbers are the search percent, and the answer choices use the
    # search good/weak/miss marks. Dim is an attribute over the base blue, not a new colour.
    'action': RECIPE_SHOW_GREEN,
    'number': RECIPE_SHOW_BLUE,
    'dim': RECIPE_SHOW_DIM,
    'answer_good': RECIPE_SHOW_GREEN,
    'answer_weak': RECIPE_SHOW_YELLOW,
    'answer_miss': RECIPE_SHOW_RED,
    'command': RECIPE_SHOW_BLUE,
}


def claude_hook_recipe_show_paint_parts(parts: list) -> str:
    """Paint one human line from `(view, text)` parts with the search-show palette.

    Search: paint parts one human line, colour step parts, show palette for hook lines

    The base line is blue, the arrow orange, the tool name green and warnings yellow — the
    same palette as `Search: "query" → tool ✓ (NN%)`. The base blue is emitted once and
    restored after each non-blue role; `dim` is the base blue with the ANSI dim attribute.
    `CLAUDE_RECIPE_SHOW_COLOR=0` returns the plain joined text without ANSI. Parts are one
    line by contract; callers fold line breaks before passing text.
    """
    pairs = [(str(view), str(text)) for view, text in (parts or [])]
    if os.environ.get(RECIPE_SHOW_COLOR_ENV, '1') == '0':
        return ''.join(text for _view, text in pairs)
    out = []
    active = None
    for view, text in pairs:
        if not text:
            continue
        color = RECIPE_SHOW_PART_COLORS.get(view, RECIPE_SHOW_BLUE)
        if color == RECIPE_SHOW_BLUE:
            if active != RECIPE_SHOW_BLUE:
                out.append(RECIPE_SHOW_BLUE)
                active = RECIPE_SHOW_BLUE
            out.append(text)
        elif color == RECIPE_SHOW_DIM:
            out.append(f'{RECIPE_SHOW_DIM}{text}{RECIPE_SHOW_RESET}{RECIPE_SHOW_BLUE}')
            active = RECIPE_SHOW_BLUE
        else:
            out.append(f'{color}{text}{RECIPE_SHOW_BLUE}')
            active = RECIPE_SHOW_BLUE
    out.append(RECIPE_SHOW_RESET)
    return ''.join(out)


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
        step = steps[0] if steps else {}
        return ([f'Search: "{query}" {_step_marks(step)}']
                + _choice_lines(_shown_choices(step, record)))

    lines = [f'Recipe: "{query}"', *_step_lines(steps)]
    saved = _saved_line(record)

    return lines + ([saved] if saved else [])


def _step_lines(steps: list) -> list:
    """A line per step: the number, the step text, the choice signs and its numbered choices."""
    lines = []

    for n, step in enumerate(steps, 1):
        label = _short(step.get('text') or '', LABEL_MAX_CHARS)
        lines.append(f'{n}. "{label}" {_step_marks(step)}')
        lines.extend(_choice_lines(_shown_choices(step)))

    return lines


def _shown_choices(step: dict, record: dict | None = None) -> list:
    """The choices a step may show: the weak band and an ambiguous top, never a not-found miss."""
    if _verdict_of(step) == 'none':
        return []
    return step.get('choices') or ((record or {}).get('choices') or [])


def _record_choices(record: dict) -> list:
    """The record choices that are still shown under the current weak floor."""
    steps = record.get('steps') or []
    if steps:
        live = [step for step in steps if _verdict_of(step) != 'none']
        if not live:
            return []
        from clacoto.tool_.tool_find_choices import tool_find_choices_record_choices   # the layer: at call time
        found = tool_find_choices_record_choices(
            {'choices': [choice for step in live for choice in (step.get('choices') or [])]})
        return found or tool_find_choices_record_choices(record)
    if str(record.get('verdict') or '') == 'none':
        return []
    from clacoto.tool_.tool_find_choices import tool_find_choices_record_choices     # the layer: at call time
    return tool_find_choices_record_choices(record)


def _choice_lines(choices: list) -> list:
    """The numbered choices and the instruction for the agent, indented under the human line."""
    if not choices:
        return []
    try:
        from clacoto.tool_.tool_find_choices import tool_find_choices_lines    # the layer: at call time
        lines = tool_find_choices_lines(choices, advice=True)
    except Exception:                                       # noqa: BLE001 — a broken layer must not break the show
        lines = [f'{number}. {choice.get("name", "")}'
                 for number, choice in enumerate(choices, 1)]
    return [f'  {line}' for line in lines]


def _pending_and_context(session: str, shown: list) -> list:
    """Save the pending choice for the last shown search and return the agent contexts."""
    contexts = []
    for index, record in enumerate(shown):
        try:
            from clacoto.tool_.tool_find_choices import (tool_find_choices_context,
                                                         tool_find_choices_pending_save)
            choices = _record_choices(record)
            # The newest shown record is the session's next find even when it has no choices:
            # saving/closing it ends the previous search's pending choice and link window.
            if index == len(shown) - 1:
                if choices:
                    tool_find_choices_pending_save(session, record)
                else:
                    tool_find_choices_pending_save(
                        session, {**record, 'choices': [], 'steps': []})
            if not choices:
                continue
            contexts.append(tool_find_choices_context(choices))
        except Exception:                                   # noqa: BLE001 — a broken layer must not break the show
            continue
    return contexts


def _step_marks(step: dict) -> str:
    """The step choice signs: what the lexical search found, the verdict and the confidence.

    The lexical choice — the final tool in green for a confident step; the verdict of the top
    hit — the last mark: `confident` — green `✓`, `weak` — yellow `?`: the agent reranks the
    numbered choices; `none` with a candidate — yellow `not found ⚠` and only the closest tool,
    no check, and with no candidate — "nothing found" in red. `(82%)` — the confidence of the
    top finding. `↺` — the step was reshuffled by connection with neighbors. Neither choice nor
    score — "— nothing found".
    """
    out = []
    for kind, text in claude_hook_recipe_show_step_parts(step):
        if kind == 'arrow':
            out.append(_ARROW)
        elif kind == 'check_final':
            out.append(_CHECK_FINAL)
        elif kind == 'check_weak':
            out.append(_CHECK_WEAK)
        elif kind == 'nothing':
            out.append(_NOTHING + text)
        elif kind == 'not_found':
            out.append(_NOT_FOUND + text)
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
    """The score from the record field as a number (`similarity` of the recipe); none — None."""
    try:
        return float((record or {}).get(field))
    except (TypeError, ValueError):
        return None


def _verdict_of(step: dict) -> str:
    """The verdict of the step's top hit: `confident` / `weak` / `none`, clamped by the confidence floor.

    The stored `verdict` is the journal's word, but the confidence is the number the owner's
    `search.found_min_percent` setting names: a numeric `confidence` below the weak floor
    (`search.weak_min_percent`, default 50.0) is `none`, in the weak band below the found floor
    it is `weak`, and at or above the found floor
    the stored coverage/margin verdict stands — raising the setting immediately turns old
    records into not found, lowering it revives an old `none` with a real confidence. A record
    without a numeric confidence keeps its stored verdict, or falls back to the `weak` flag
    (`✓` or `?`): the empty answer always carries its verdict.
    """
    verdict = str(step.get('verdict') or '')
    if verdict not in ('confident', 'weak', 'none'):
        verdict = 'weak' if step.get('weak') else 'confident'
    confidence = _score_of(step, 'confidence')
    if confidence is None:
        return verdict
    try:
        from clacoto.tool_.tool_find_score import tool_find_score_floor_verdict    # the layer: at call time
        return tool_find_score_floor_verdict(confidence, verdict)
    except Exception:                                       # noqa: BLE001 — a broken layer must not break the show
        return verdict


def _weight_tail(step: dict) -> str:
    """The tail of the line: the confidence of the top finding, `(82%)` or `(closest: tool 41%)`.

    The normalized percent is the number the check mark promises with; below the found floor the
    line names the closest tool only inside this tail, so it does not read as the answer. A
    record without a confidence has no percent; an old record still names its closest tool when
    one was recorded.
    """
    lexical = str(step.get('lexical') or '')
    verdict = _verdict_of(step)
    confidence = _score_of(step, 'confidence')
    percent = f' {confidence:.0f}%' if confidence is not None else ''
    if verdict == 'none':
        return f' (closest: {lexical}{percent})' if lexical else ''
    return f' ({confidence:.0f}%)' if confidence is not None else ''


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
    message = (message.replace(_TOOL_FINAL, RECIPE_SHOW_GREEN)
               .replace(_TOOL_OPEN, RECIPE_SHOW_ORANGE).replace(_TOOL_CLOSE, RECIPE_SHOW_BLUE))
    return '\n'.join(f'{RECIPE_SHOW_BLUE}{line}{RECIPE_SHOW_RESET}' for line in message.split('\n'))


def _plain(message: str) -> str:
    """The sign marks — ordinary characters, without color."""
    for mark, (sign, _color) in _MARKS.items():
        message = message.replace(mark, sign)
    message = message.replace(_NOTHING, '')
    message = message.replace(_NOT_FOUND, '')
    for mark in (_TOOL_FINAL, _TOOL_OPEN, _TOOL_CLOSE):
        message = message.replace(mark, '')
    return message


def _tool(name: str, final: bool = False) -> str:
    """The tool name in color marks: the final one — in green, the rest — in orange; `_plain` — as is."""
    mark = _TOOL_FINAL if final else _TOOL_OPEN
    return f'{mark}{name}{_TOOL_CLOSE}'


def _short(text, limit) -> str:
    """Into one line and within the length: line breaks — space, tail — ellipsis; `text_short` is the home."""
    from clacoto_tools.text_.text_short import text_short          # the layer: at call time, not at import
    return text_short(text, limit)


if __name__ == '__main__':
    import sys                                                      # noqa: E402 — stdlib, and only for the shim
    from pathlib import Path                                        # noqa: E402

    layer_root = str(Path(__file__).resolve().parents[2])
    sys.path.insert(0, layer_root)    # the layer root, when no launcher laid it
    sys.path.insert(0, layer_root + '/src')    # the core package floor
    sys.path.insert(0, layer_root + '/hooks')    # the hook package floor
    sys.path.insert(0, layer_root + '/scripts')    # the plugin package floor
    import os                                                      # noqa: E402 — stdlib, and only for the shim
    os.environ.setdefault('CLACOTO_PATH_ROOT', layer_root)         # the base root around the installed tools
    import clacoto_tools.path                                             # noqa: F401,E402 — lays src/, scripts/, hooks/ out
    clacoto_tools.path.clacoto_path_demote(__file__)                      # this directory below the floors: the plumbing is a package

    from claude_hook.claude_hook import claude_hook_cli             # noqa: E402 — the pipe in, the answer out, the code

    raise SystemExit(claude_hook_cli(claude_hook_recipe_show, HOOK))