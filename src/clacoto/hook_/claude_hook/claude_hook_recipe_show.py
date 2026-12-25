"""
The `PostToolUse` hook on Bash: new search recipes — shown to the human in the terminal.

Search: search show hook, human search hint, tool search labels, confidence bars.
Documentation: claude_hook_side_hooks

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

Message shape (up to `RECIPE_SHOW_MAX_RECIPES` recipes; a chain — one block per step,
blank line between blocks; a block up to `MESSAGE_MAX_LINES` lines):

    TOOL SEARCH  step 1/3  [NOT SURE]  "check the rollout on prod"
      ◼◼◼◼◼◼◻◻◻◻  55%  logs_rollout       Find the rollout in the logs
      ◼◼◼◼◻◻◻◻◻◻  40%  logs_count         Count the errors in the logs

    TOOL SEARCH  step 2/3  [FOUND]  "look at the errors in the logs"
      ◼◼◼◼◼◼◼◼◼◻  92%  logs_errors        Group the errors by level

    TOOL SEARCH  step 3/3  [NOT FOUND]  "write a comment in Jira"

    📒 saved recipe found: … (similarity 0.42)

Flat search — one query without steps, one block without the step marker:

    TOOL SEARCH  [FOUND]  "take a screenshot of a page"
      ◼◼◼◼◼◼◼◼◼◻  92%  web_shot  A web page screenshot with headless Chrome

The start — on a new line (after "PostToolUse:Bash says:"), without a badge: the terminal font
does not draw emojis. `TOOL SEARCH` is dim; the label is a filled badge — `[FOUND]` green,
`[NOT SURE]` yellow, `[NOT FOUND]` red/orange with no rows under it; the phrase is bold white
in quotes. Every candidate row carries its own confidence percent and a bar of ten bricks (green
for FOUND, yellow for NOT SURE), the tool name in green and the description dim gray, aligned
and shortened to the terminal width (`COLUMNS` or a tty size; otherwise about 100 columns) so
the row never wraps. A row without a weight has no bar and no percent — the percent is never
invented or copied from the top. A chain step has the dim `step n/N` marker after the title;
blocks are separated by an empty line. `CLAUDE_RECIPE_SHOW_COLOR=0` or a non-empty `NO_COLOR`
turns ANSI off and keeps the bracketed labels. Every styled segment resets first and after,
so bright roles never inherit the host's blue and never leak into the next segment. The agent's
numbered choices and instruction never appear in this human text: weak and ambiguous searches
still carry them in `hookSpecificOutput.additionalContext` byte-identically, while the human
block shows the candidate rows without paths, run commands, or the instruction.

    echo '{"session_id":"abc","tool_name":"Bash"}' \\
        | python3 src/clacoto/hook_/claude_hook/claude_hook_recipe_show.py
"""
import os
import re
import time

HOOK = {'event': 'PostToolUse', 'matcher': 'Bash', 'kind': 'show', 'budget_ms': 100}

MESSAGE_MAX_LINES = 15          # the human reads this with eyes, not as a ticker
RECIPE_SHOW_MAX_RECIPES = 8     # a recipe at a time — there is no such thing as too many message lines: then a counter

# The show color: the recipe is highlighted in blue among the gray hook lines. `CLAUDE_RECIPE_SHOW_COLOR=0` —
# without ANSI (a terminal that prints codes as letters); with the color off `_plain` keeps the signs plain.
RECIPE_SHOW_COLOR_ENV = 'CLAUDE_RECIPE_SHOW_COLOR'
RECIPE_SHOW_NO_COLOR_ENV = 'NO_COLOR'
RECIPE_SHOW_BLUE = '\x1b[38;5;75m'
RECIPE_SHOW_RESET = '\x1b[0m'
RECIPE_SHOW_DIM = '\x1b[2m' + RECIPE_SHOW_BLUE   # dim attribute over the base blue — not a new colour
RECIPE_SHOW_ORANGE = '\x1b[38;5;208m'                   # the arrow →
RECIPE_SHOW_YELLOW = '\x1b[38;5;220m'                   # the weak `?` and the warning "not found"
RECIPE_SHOW_GREEN = '\x1b[38;5;41m'                     # the check of the final tool of the step
RECIPE_SHOW_RED = '\x1b[38;5;196m'                      # "nothing found" — the search came back empty

# The `TOOL SEARCH` hint: every segment resets before its own colour, so a bright role never
# inherits the host's default blue and never leaks into the next segment or block.
RECIPE_SHOW_DIM_GRAY = '\x1b[2m\x1b[38;5;245m'          # TOOL SEARCH, the step marker, the description
RECIPE_SHOW_BOLD_WHITE = '\x1b[1m\x1b[38;5;231m'        # the quoted search phrase
SEARCH_HINT_TITLE = 'TOOL SEARCH'
SEARCH_HINT_LABELS = {'confident': 'FOUND', 'weak': 'NOT SURE', 'none': 'NOT FOUND'}
SEARCH_HINT_BADGES = {
    'confident': '\x1b[1m\x1b[38;5;16m\x1b[48;5;41m',      # green fill, dark lettering
    'weak': '\x1b[1m\x1b[38;5;16m\x1b[48;5;220m',           # yellow fill
    'none': '\x1b[1m\x1b[38;5;231m\x1b[48;5;196m',          # red fill, bright lettering
}
SEARCH_HINT_INDENT = '  '
SEARCH_HINT_BAR_CELLS = 10
# Bricks: the glyph is smaller than its cell, so a gap of about a pixel stays on every side.
# With color an empty brick is the same glyph in gray; without color — an outline.
SEARCH_HINT_BAR_FULL, SEARCH_HINT_BAR_EMPTY = '◼', '◻'
SEARCH_HINT_BAR_EMPTY_COLOR = '\x1b[38;5;240m'
SEARCH_HINT_DEFAULT_WIDTH = 100        # terminal width when the host does not tell one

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
RECIPE_SHOW_BACK_S = 3600       # an older search is not news; the journal behind it is never read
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
    color = _color_enabled()
    payload = {'shown': shown, 'total': total, 'color': color, 'width': _terminal_width()}
    from clacoto.clacoto.clacoto_hook_widgets import clacoto_hook_widgets_stage
    from clacoto.hook_.claude_hook.claude_hook_widget_states import claude_hook_widget_recipe_show_state
    clacoto_hook_widgets_stage(__name__, payload, claude_hook_widget_recipe_show_state(payload))
    answer = {'systemMessage': claude_hook_recipe_show_format(payload)}
    if contexts:
        answer['hookSpecificOutput'] = {'hookEventName': 'PostToolUse',
                                        'additionalContext': '\n\n'.join(contexts)}
    return answer


def claude_hook_recipe_show_step_parts(step: dict) -> list:
    """
    The step choice signs as a "view → text" structure: the arrow, the tool name, the checks,
    the weight, and "nothing found". One source of truth for the older one-line step surfaces:
    the HTML report and the statistics map paint these parts in CSS classes, while the hook's
    `TOOL SEARCH` hint uses the block renderer below.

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


def claude_hook_recipe_show_paint_parts(parts: list, color: bool | None = None) -> str:
    """Paint one human line from `(view, text)` parts with the search-show palette.

    Search: paint parts one human line, colour step parts, show palette for hook lines

    The base line is blue, the arrow orange, the tool name green and warnings yellow — the
    same palette as `Search: "query" → tool ✓ (NN%)`. The base blue is emitted once and
    restored after each non-blue role; `dim` is the base blue with the ANSI dim attribute.
    `CLAUDE_RECIPE_SHOW_COLOR=0` returns the plain joined text without ANSI. Parts are one
    line by contract; callers fold line breaks before passing text.
    """
    pairs = [(str(view), str(text)) for view, text in (parts or [])]
    if color is None:
        color = _color_enabled()
    if not color:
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


def claude_hook_recipe_show_message(shown: list, total: int = 0, width: int | None = None,
                                    color: bool | None = None) -> str:
    """The shared human hint renderer: one `TOOL SEARCH` block per search step.

    Search: human search hint renderer, tool search blocks, confidence labels and bars.

    Args:
        shown: the search records (journal shape) to draw; flat — one block, chain — one per step.
        total: all new records of the session; beyond `shown` a dim `… N more` counter is added.
        width: visible terminal width; none — `COLUMNS`, the tty size, or about 100 columns.
        color: whether ANSI is wanted; none — the environment (`NO_COLOR`, the color switch).

    Returns:
        str: the message body without the leading newline the hook puts before it.
    """
    return _message_text(shown, total, width=width, color=color)


# ── implementation details: below the public ones (rule/code_layout.md, §1) ──

def claude_hook_recipe_show_format(payload: dict) -> str:
    """The `systemMessage` of a fixed `{shown, total, color, width}` input — the approved look.

    Search: render recipe show message, approved search hint look
    """
    payload = payload or {}
    shown = list(payload.get('shown') or [])
    if not shown:
        return ''
    total = int(payload.get('total') or len(shown))
    width = payload.get('width')
    width = int(width) if width else None
    color = payload.get('color')
    color = True if color is None else bool(color)
    return '\n' + _paint(_message_text(shown, total, width=width, color=color), color)


def _session_of(data) -> str:
    """The session of the show: from the hook input, otherwise from the environment — the same law as for the records journal."""
    from clacoto.tool_.tool_usage import tool_usage_session_id    # the layer: at call time, not at import

    return str((data or {}).get('session_id') or tool_usage_session_id())


def _new_records(data) -> tuple:
    """The new records of this session: what we show (no more than `RECIPE_SHOW_MAX_RECIPES`) and how many there are in total."""
    from clacoto.tool_.tool_find_journal import tool_find_journal_load    # the layer: at call time

    session = _session_of(data)
    since = max(_cursor_read(session), time.time() - RECIPE_SHOW_BACK_S)
    records = tool_find_journal_load(session=session, since=since)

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


def _color_enabled() -> bool:
    """Whether ANSI color is wanted: the show switch off or `NO_COLOR` non-empty — plain text."""
    if os.environ.get(RECIPE_SHOW_COLOR_ENV, '1') == '0':
        return False
    return not os.environ.get(RECIPE_SHOW_NO_COLOR_ENV)


def _seg(color: str, text: str, color_on: bool = True) -> str:
    """One styled segment: reset first, then its own color, reset after — never the host's blue."""
    if not color_on or not text:
        return text
    return f'{RECIPE_SHOW_RESET}{color}{text}{RECIPE_SHOW_RESET}'


def _terminal_width() -> int:
    """The terminal width the host gives: `COLUMNS`, a real tty size, or the ~100 column default."""
    raw = os.environ.get('COLUMNS')
    if raw:
        try:
            value = int(raw)
            if value > 0:
                return value
        except ValueError:
            pass
    try:
        import shutil
        columns = shutil.get_terminal_size((SEARCH_HINT_DEFAULT_WIDTH, 24)).columns
        if columns > 0:
            return int(columns)
    except Exception:                                       # noqa: BLE001 — a width hint must not break the show
        pass
    return SEARCH_HINT_DEFAULT_WIDTH


def _message_text(shown: list, total: int, width: int | None = None,
                  color: bool | None = None) -> str:
    """The hint: one `TOOL SEARCH` block per search step, empty line between blocks.

    Search: human search hint, one block per step, found weak not found labels, confidence bars
    """
    color_on = _color_enabled() if color is None else bool(color)
    width = int(width or _terminal_width())
    blocks = []
    for record in shown:
        if isinstance(record, dict):
            blocks.extend(_record_blocks(record, width, color_on))
    if total > len(shown):
        blocks.append([_seg(RECIPE_SHOW_DIM_GRAY, f'… {total - len(shown)} more', color_on)])
    return '\n\n'.join('\n'.join(_cut(block)) for block in blocks if block)


def _record_blocks(record: dict, width: int, color_on: bool) -> list:
    """The blocks of one search record: a flat search is one block, a chain — one per step."""
    from clacoto.tool_.tool_find_journal import TOOL_FIND_JOURNAL_KIND_CHAIN, TOOL_FIND_JOURNAL_KIND_FLAT

    kind = str(record.get('kind') or TOOL_FIND_JOURNAL_KIND_CHAIN)
    steps = [step for step in (record.get('steps') or []) if isinstance(step, dict)]
    query = str(record.get('query') or '')

    if kind == TOOL_FIND_JOURNAL_KIND_FLAT:
        step = _flat_step(record, steps[0] if steps else {})
        phrase = query or str(step.get('text') or '')
        verdict = _block_verdict(step)
        rows = _candidate_rows(step) if verdict != 'none' else []
        lines = [_header_line(phrase, verdict, None, 0, width, color_on)]
        lines.extend(_choice_lines(rows, verdict, width, color_on))
        return [lines]

    if not steps:
        return [[_header_line(query, 'none', None, 0, width, color_on)]]

    blocks = []
    total = len(steps)
    for number, step in enumerate(steps, 1):
        phrase = str(step.get('text') or '') or query
        verdict = _block_verdict(step)
        rows = _candidate_rows(step) if verdict != 'none' else []
        lines = [_header_line(phrase, verdict, number, total, width, color_on)]
        lines.extend(_choice_lines(rows, verdict, width, color_on))
        blocks.append(lines)
    saved = _saved_line(record)
    if saved:
        blocks[-1].append(_seg(RECIPE_SHOW_DIM_GRAY, saved, color_on))
    return blocks


def _flat_step(record: dict, step: dict) -> dict:
    """The flat search's single step, with its older record-level fields filled in."""
    view = dict(step or {})
    for field in ('verdict', 'weak', 'lexical', 'lexical_score', 'confidence',
                  'perfect_weight', 'shown', 'choices', 'summary'):
        if view.get(field) in (None, '', []) and record.get(field) not in (None, '', []):
            view[field] = record.get(field)
    if not view.get('text'):
        view['text'] = record.get('query') or ''
    return view


def _candidate_rows(step: dict) -> list:
    """The human rows of a non-not-found step; an old record names only its top lexical hit."""
    if _verdict_of(step) == 'none':
        return []
    raw = step.get('shown')
    if not isinstance(raw, list) or not raw:
        raw = step.get('choices')
    rows = [row for row in (raw if isinstance(raw, list) else []) if isinstance(row, dict)]
    if not rows and str(step.get('lexical') or ''):
        rows = [{'name': step.get('lexical'), 'summary': step.get('summary') or '',
                 'weight': step.get('lexical_score'), 'confidence': step.get('confidence'),
                 'perfect_weight': step.get('perfect_weight')}]
    return rows


def _block_verdict(step: dict) -> str:
    """The label verdict: a step with no candidate at all is not found, never a bare FOUND."""
    verdict = _verdict_of(step)
    if verdict == 'none':
        return 'none'
    if str(step.get('lexical') or ''):
        return verdict
    for field in ('shown', 'choices'):
        if isinstance(step.get(field), list) and step.get(field):
            return verdict
    return 'none'


def _candidate_name(row: dict) -> str:
    """The tool name only: no path (`where`) and no ready run line — the human hint names the tool."""
    name = str(row.get('name') or '').strip()
    if not name:
        name = str(row.get('label') or row.get('tool') or '').strip()
    if ':' in name:
        name = name.rsplit(':', 1)[-1]
    if '/' in name:
        name = name.rsplit('/', 1)[-1]
    return name


def _candidate_summary(row: dict) -> str:
    """The one-line description of the candidate, whitespace folded."""
    return ' '.join(str(row.get('summary') or '').split())


def _candidate_percent(row: dict):
    """The row's own confidence percent: only with a weight; no weight — None (no bar, no percent)."""
    weight_raw = row.get('weight')
    if weight_raw is None:
        weight_raw = row.get('lexical_score')
    try:
        weight = float(weight_raw)
    except (TypeError, ValueError):
        return None
    try:
        confidence = float(row.get('confidence'))
    except (TypeError, ValueError):
        confidence = None
    if confidence is not None:
        return max(0.0, min(100.0, confidence))
    try:
        perfect = float(row.get('perfect_weight'))
    except (TypeError, ValueError):
        return None
    if perfect <= 0:
        return None
    try:
        from clacoto.tool_.tool_find_score import tool_find_score_percent    # the layer: at call time
        return max(0.0, min(100.0, float(tool_find_score_percent(weight, perfect))))
    except Exception:                                       # noqa: BLE001 — a broken layer must not break the show
        return None


def _bar(confidence: float, bar_color: str, color_on: bool) -> str:
    """Ten bricks of the confidence bar; only 100% fills all ten, anything above zero shows one."""
    shown = int(float(f'{max(0.0, min(100.0, confidence)):.0f}'))
    full = int(shown * SEARCH_HINT_BAR_CELLS / 100 + 0.5)
    if 0 < shown < 100:
        full = max(1, min(SEARCH_HINT_BAR_CELLS - 1, full))
    empty = SEARCH_HINT_BAR_CELLS - full
    bar = _seg(bar_color, SEARCH_HINT_BAR_FULL * full, color_on) if full else ''
    if empty:
        glyph = SEARCH_HINT_BAR_FULL if color_on else SEARCH_HINT_BAR_EMPTY
        bar += _seg(SEARCH_HINT_BAR_EMPTY_COLOR, glyph * empty, color_on)
    return bar


def _header_line(phrase: str, verdict: str, number: int | None, total: int,
                 width: int, color_on: bool) -> str:
    """`TOOL SEARCH  [LABEL]  "phrase"`, with a dim `step n/N` after the title for a chain step."""
    label = SEARCH_HINT_LABELS.get(verdict, SEARCH_HINT_LABELS['none'])
    badge = f'[{label}]'
    marker = f'step {number}/{total}' if number and total else ''
    prefix = [SEARCH_HINT_TITLE]
    if marker:
        prefix.append(marker)
    prefix.append(badge)
    phrase_limit = max(0, width - len(SEARCH_HINT_INDENT) - len('  '.join(prefix)) - 2 - 2)
    shown_phrase = _short(phrase or '', phrase_limit) if phrase_limit > 0 else ''

    out = [_seg(RECIPE_SHOW_DIM_GRAY, SEARCH_HINT_TITLE, color_on)]
    if marker:
        out.extend(['  ', _seg(RECIPE_SHOW_DIM_GRAY, marker, color_on)])
    out.extend(['  ', _seg(SEARCH_HINT_BADGES.get(verdict, SEARCH_HINT_BADGES['none']),
                           badge, color_on)])
    if phrase_limit > 0:
        out.extend(['  ', _seg(RECIPE_SHOW_BOLD_WHITE, f'"{shown_phrase}"', color_on)])
    return ''.join(out)


def _choice_lines(choices: list, verdict: str = 'confident', width: int | None = None,
                  color: bool | None = None) -> list:
    """Candidate rows: bar + own percent + green tool name, descriptions aligned and cut to width."""
    rows = [choice for choice in (choices or []) if isinstance(choice, dict)]
    if not rows:
        return []
    color_on = _color_enabled() if color is None else bool(color)
    width = int(width or _terminal_width())
    bar_color = RECIPE_SHOW_GREEN if verdict == 'confident' else RECIPE_SHOW_YELLOW

    names = [_candidate_name(row) for row in rows]
    summaries = [_candidate_summary(row) for row in rows]
    percents = [_candidate_percent(row) for row in rows]
    percent_texts = [f'{percent:.0f}%' if percent is not None else '' for percent in percents]
    has_any_percent = any(percent is not None for percent in percents)
    pct_width = max((len(text) for text in percent_texts), default=0) if has_any_percent else 0
    name_width = max((len(name) for name in names), default=0)
    base_width = len(SEARCH_HINT_INDENT)
    if has_any_percent:
        base_width += SEARCH_HINT_BAR_CELLS + 2 + pct_width + 2
    any_summary = any(summaries)
    if any_summary:
        base_width += 2
    name_width = max(0, min(name_width, width - base_width))
    desc_width = max(0, width - base_width - name_width) if any_summary else 0

    lines = []
    for name, summary, percent, pct_text in zip(names, summaries, percents, percent_texts):
        if name_width:
            name = _short(name, name_width)
        else:
            name = ''
        desc = _short(summary, desc_width) if summary and desc_width > 0 else ''
        pieces = [SEARCH_HINT_INDENT]
        if has_any_percent:
            if percent is not None:
                pieces.extend([_bar(percent, bar_color, color_on), '  ',
                               _seg(bar_color, pct_text.rjust(pct_width), color_on), '  '])
            else:
                pieces.extend([' ' * SEARCH_HINT_BAR_CELLS, '  ',
                               ' ' * pct_width, '  '])
        if name:
            pieces.append(_seg(RECIPE_SHOW_GREEN, name, color_on))
        pieces.append(' ' * max(0, name_width - len(name)))
        if desc:
            pieces.extend(['  ', _seg(RECIPE_SHOW_DIM_GRAY, desc, color_on)])
        lines.append(''.join(pieces))
    return lines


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


def _paint(message: str, color: bool | None = None) -> str:
    """Finish the message: painted segments stay; legacy marks still work; `color` explicit or host."""
    if color is None:
        color = _color_enabled()
    if not color:
        return _plain(message)
    if '\x1b[' in message:
        return message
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


def _short(text, limit) -> str:
    """Into one line and within the length: line breaks — space, tail — ellipsis; `text_short` is the home."""
    from clacoto_tools.text_.text_short import text_short          # the layer: at call time, not at import
    return text_short(text, limit)


if __name__ == '__main__':
    import sys                                                      # noqa: E402 — stdlib, and only for the shim
    from pathlib import Path                                        # noqa: E402

    import os                                                      # noqa: E402 — stdlib, and only for the shim
    if __package__ in (None, ''):         # started by its path: lay the floors of the checkout
        layer_root = str(Path(__file__).resolve().parents[4])
        sys.path.insert(0, layer_root)    # the layer root, when no launcher laid it
        sys.path.insert(0, layer_root + '/src')    # the core package floor
        sys.path.insert(0, layer_root + '/scripts')    # the plugin package floor
        os.environ.setdefault('CLACOTO_PATH_ROOT', layer_root)         # the base root around the installed tools
    import clacoto_tools.path                                             # noqa: F401,E402 — lays src/, scripts/, hooks/ out
    clacoto_tools.path.clacoto_path_demote(__file__)                      # this directory below the floors: the plumbing is a package

    from clacoto.hook_.claude_hook.claude_hook import claude_hook_cli             # noqa: E402 — the pipe in, the answer out, the code

    raise SystemExit(claude_hook_cli(claude_hook_recipe_show, HOOK))