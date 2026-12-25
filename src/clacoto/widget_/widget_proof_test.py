"""The proof of the two-step base: every sample of four hooks, byte for byte.

Search: widget proof, sample byte for byte, two step view proof, recipe loop find_first code_review widget.
Documentation: widget

Step 2 of the card: for every sample of `recipe_show`, `loop`, `find_first` and
`code_review` a small function below turns the sample input into a `Widget` and the
drawn text is compared with the `.ans` file byte for byte. The functions reuse the
decisions of the hooks — verdicts, percents, shortening, the `(view, text)` pairs of
the loop — and copy no wording into tables. The empty samples are checked as "no
parts": a silent hook says nothing, and a widget without parts prints nothing.
"""

import json
from pathlib import Path

import pytest

from clacoto.clacoto.clacoto_hook_widgets import clacoto_hook_widgets_failure_format
from clacoto.hook_.claude_hook.claude_hook_recipe_show import (
    MESSAGE_MAX_LINES,
    SEARCH_HINT_BAR_CELLS,
    SEARCH_HINT_INDENT,
    SEARCH_HINT_LABELS,
    SEARCH_HINT_TITLE,
    _block_verdict,
    _candidate_name,
    _candidate_percent,
    _candidate_rows,
    _candidate_summary,
    _flat_step,
    _saved_line,
    _short,
)
from clacoto.hook_.claude_hook.gate.claude_hook_gate_code_review import (
    claude_hook_gate_code_review_format,
)
from clacoto.hook_.claude_hook.gate.claude_hook_gate_find_first import (
    claude_hook_gate_find_first_format,
)
from clacoto.tool_.tool_find_journal import (
    TOOL_FIND_JOURNAL_KIND_CHAIN,
    TOOL_FIND_JOURNAL_KIND_FLAT,
)
from clacoto.tool_.tool_loop_creation import _tool_loop_human_lines
from clacoto.widget_.widget import Bar, Break, Command, Gap, Note, Span, Text, Title, Topic, Widget
from clacoto.widget_.widget_plain import widget_plain
from clacoto.widget_.widget_terminal import widget_terminal


ROOT = Path(__file__).resolve().parents[1] / 'hook_' / 'claude_hook'
CONTRACT = json.loads((ROOT / 'hook_widgets.json').read_text(encoding='utf-8'))
HOOKS = ('recipe_show', 'loop', 'find_first', 'code_review')
SAMPLES = [
    (hook['id'], sample)
    for hook in CONTRACT['hooks']
    if hook['id'] in HOOKS
    for sample in hook['samples']
]

_VERDICT_TONES = {'confident': 'good', 'weak': 'warn', 'none': 'bad'}
_LOOP_TONES = {
    'label': '', 'plain': '', 'number': '', 'command': '',
    'action': 'good', 'tool_final': 'good', 'answer_good': 'good',
    'answer_weak': 'warn', 'warning': 'warn', 'answer_miss': 'bad',
    'dim': 'quiet', 'arrow': 'accent',
}


def _sample_ids():
    return [f'{hook_id}-{sample["id"]}' for hook_id, sample in SAMPLES]


def test_proof_covers_every_sample_of_the_four_hooks():
    """The proof lists all 39 samples: 14 recipe, 9 loop, 9 find_first, 7 code_review."""
    assert len(SAMPLES) == 39


@pytest.mark.parametrize(('hook_id', 'sample'), SAMPLES, ids=_sample_ids())
def test_sample_draws_byte_for_byte(hook_id, sample):
    """The widget of one sample draws exactly the bytes of its .ans file."""
    payload = json.loads((ROOT / sample['input']).read_text(encoding='utf-8'))
    expected = (ROOT / sample['golden']).read_bytes().decode('utf-8')
    widget = _widget_for(hook_id, payload)
    if not expected:
        assert widget.parts == (), f'{hook_id}-{sample["id"]}: a silent hook has no parts'
        return
    color = payload['color'] if 'color' in payload else False
    assert widget_terminal(widget, color=color) == expected
    assert '\x1b' not in widget_plain(widget)


def _widget_for(hook_id: str, payload: dict) -> Widget:
    """Turn one sample input into a Widget, by hook."""
    if hook_id == 'recipe_show':
        return _recipe_widget(payload)
    if hook_id == 'loop':
        return _loop_widget(payload)
    if hook_id == 'find_first':
        return _find_first_widget(payload)
    return _code_review_widget(payload)


def _failure_widget(payload: dict) -> Widget:
    """A broken hook says one line: the failure format, as a Text part."""
    return Widget(state='failure', parts=[Text(text=clacoto_hook_widgets_failure_format(payload))])


def _recipe_widget(payload: dict) -> Widget:
    """The recipe widget: a Gap for the leading newline, then one block per search step."""
    if payload.get('func'):
        return _failure_widget(payload)
    shown = [record for record in (payload.get('shown') or []) if isinstance(record, dict)]
    if not shown:
        return Widget(state='silent', parts=())
    if payload.get('historical'):
        return _recipe_old_look_widget(payload)
    width = int(payload['width']) if payload.get('width') else 100
    parts = [Gap()]
    block_states = []
    started = False
    for record in shown:
        blocks = _recipe_record_blocks(record, width)
        for block in blocks:
            if started:
                parts.append(Gap())
            started = True
            parts.extend(block)
        block_states.append(blocks[0][0].tone if blocks and blocks[0] and isinstance(blocks[0][0], Title) else '')
    total = int(payload.get('total') or len(shown))
    if total > len(shown):
        parts.append(Gap())
        parts.append(Note(text=f'… {total - len(shown)} more'))
    state = 'mixed-chain' if len(block_states) > 1 else _verdict_state(block_states[0] if block_states else '')
    return Widget(state=state, parts=tuple(parts))


def _verdict_state(tone: str) -> str:
    """The state name of a recipe block by its tone."""
    return {'good': 'found', 'warn': 'weak', 'bad': 'none'}.get(tone, 'silent')


def _recipe_record_blocks(record: dict, width: int) -> list[list]:
    """The blocks of one record as lists of part units, cut to the message limit."""
    kind = str(record.get('kind') or TOOL_FIND_JOURNAL_KIND_CHAIN)
    steps = [step for step in (record.get('steps') or []) if isinstance(step, dict)]
    query = str(record.get('query') or '')
    if kind == TOOL_FIND_JOURNAL_KIND_FLAT:
        step = _flat_step(record, steps[0] if steps else {})
        phrase = query or str(step.get('text') or '')
        verdict = _block_verdict(step)
        rows = _candidate_rows(step) if verdict != 'none' else []
        return [_cut_block(_recipe_block_units(phrase, verdict, None, 0, rows, width))]
    if not steps:
        return [_cut_block(_recipe_block_units(query, 'none', None, 0, [], width))]
    blocks = []
    for number, step in enumerate(steps, 1):
        phrase = str(step.get('text') or '') or query
        verdict = _block_verdict(step)
        rows = _candidate_rows(step) if verdict != 'none' else []
        blocks.append(_recipe_block_units(phrase, verdict, number, len(steps), rows, width))
    saved = _saved_line(record)
    if saved:
        blocks[-1].append([Note(text=saved)])
    return [_cut_block(block) for block in blocks]


def _cut_block(units: list[list]) -> list:
    """Cut a block to MESSAGE_MAX_LINES units, the last one the ellipsis line."""
    if len(units) <= MESSAGE_MAX_LINES:
        return [part for unit in units for part in unit]
    return [part for unit in units[:MESSAGE_MAX_LINES - 1] for part in unit] + [Text(text='…')]


def _recipe_block_units(phrase: str, verdict: str, number, total: int,
                        rows: list, width: int) -> list[list]:
    """The units of one search block: header, then one unit per candidate row."""
    label = SEARCH_HINT_LABELS.get(verdict, SEARCH_HINT_LABELS['none'])
    marker = f'step {number}/{total}' if number and total else ''
    prefix = [SEARCH_HINT_TITLE]
    if marker:
        prefix.append(marker)
    prefix.append(f'[{label}]')
    phrase_limit = max(0, width - len(SEARCH_HINT_INDENT) - len('  '.join(prefix)) - 2 - 2)
    header = [Title(text=SEARCH_HINT_TITLE, step=marker, label=label,
                    tone=_VERDICT_TONES.get(verdict, 'bad'))]
    if phrase_limit > 0:
        header.append(Topic(text=_short(phrase or '', phrase_limit)))
    return [header] + _recipe_bar_units(rows, verdict, width)


def _recipe_bar_units(rows: list, verdict: str, width: int) -> list[list]:
    """Candidate rows as Bar units, names and notes cut the way the choice lines cut them.

    The width math is the one of `_choice_lines`: the percent column, the name column
    and the note column share the line, so the adapter cuts each name and note to its
    column and the terminal draw only aligns what is left.
    """
    names = [_candidate_name(row) for row in rows]
    summaries = [_candidate_summary(row) for row in rows]
    percents = [_candidate_percent(row) for row in rows]
    percent_texts = [f'{percent:.0f}%' if percent is not None else '' for percent in percents]
    has_any_percent = any(percent is not None for percent in percents)
    percent_width = max((len(text) for text in percent_texts), default=0) if has_any_percent else 0
    name_width = max((len(name) for name in names), default=0)
    base_width = len(SEARCH_HINT_INDENT)
    if has_any_percent:
        base_width += SEARCH_HINT_BAR_CELLS + 2 + percent_width + 2
    any_summary = any(summaries)
    if any_summary:
        base_width += 2
    name_width = max(0, min(name_width, width - base_width))
    desc_width = max(0, width - base_width - name_width) if any_summary else 0
    tone = 'good' if verdict == 'confident' else 'warn'
    units = []
    for name, summary, percent in zip(names, summaries, percents):
        if name_width:
            name = _short(name, name_width)
        else:
            name = ''
        desc = _short(summary, desc_width) if summary and desc_width > 0 else ''
        units.append([Bar(percent=percent, name=name, note=desc, tone=tone)])
    return units


def _recipe_old_look_widget(payload: dict) -> Widget:
    """The old plugin look: a Recipe header, numbered steps, and the pick-one line.

    The historical sample predates the search-hint look; its lines are fragment lines
    (the base-blue paint), with the last mark of an empty step left without the restore.
    """
    parts = []
    for record in payload.get('shown') or []:
        if not isinstance(record, dict):
            continue
        parts.extend([Span(text='Recipe: ', tone=''),
                      Topic(text=str(record.get('query') or '')), Break()])
        for number, step in enumerate(record.get('steps') or [], 1):
            if not isinstance(step, dict):
                continue
            verdict = _block_verdict(step)
            rows = _candidate_rows(step) if verdict != 'none' else []
            for line in _recipe_old_step_lines(number, step, rows, verdict):
                parts.extend(line)
                parts.append(Break())
    return Widget(state='old-look', parts=tuple(parts))


def _recipe_old_step_lines(number: int, step: dict, rows: list, verdict: str) -> list[list]:
    """One old-look step as lines: the numbered query line and its choice lines, or nothing found."""
    query_line = [Span(text=f'{number}. ', tone=''), Topic(text=str(step.get('text') or ''))]
    if verdict == 'none' or not rows:
        query_line.extend([Span(text=' — ', tone=''),
                           Span(text='nothing found', tone='bad', base_after=False)])
        return [query_line]
    query_line.extend([Span(text=' ', tone=''), Span(text='→', tone='accent'),
                       Span(text=' ', tone=''), Span(text=_candidate_name(rows[0]), tone='good'),
                       Span(text=' ', tone=''), Span(text='✓', tone='good')])
    lines = [query_line]
    for index, row in enumerate(rows, 1):
        lines.append([Span(text=f'  {index}. {_candidate_name(row)} — {_candidate_summary(row)}', tone='')])
    lines.append([Span(text='  pick one of these and run it, or reply that none fits', tone='')])
    return lines


def _loop_widget(payload: dict) -> Widget:
    """The loop widget: the hook's (view, text) lines, mapped view by view to tones."""
    if payload.get('func'):
        return _failure_widget(payload)
    if payload.get('silent') or not payload.get('decision'):
        return Widget(state='silent', parts=())
    decision = payload.get('decision') or {}
    improve = bool(payload.get('improve'))
    ask = bool(payload.get('ask'))
    warnings = list(payload.get('warnings') or [])
    parts = []
    for line in _tool_loop_human_lines(decision, improve, str(payload.get('name') or ''),
                                       ask, warnings):
        for view, text in line:
            if view == 'query':
                quoted = str(text)
                parts.append(Topic(text=quoted[1:-1] if len(quoted) >= 2 and quoted.startswith('"') else quoted))
            else:
                parts.append(Span(text=str(text), tone=_LOOP_TONES.get(view, '')))
        parts.append(Break())
    state = 'with-warning' if warnings else f"{'ask' if ask else 'auto'}-{'improve' if improve else 'create'}"
    return Widget(state=state, parts=tuple(parts))


def _plain_text_widget(payload: dict, render, state: str) -> Widget:
    """A plain-text hook widget: the format lines as Text, Command, and Gap parts."""
    if payload.get('func'):
        return _failure_widget(payload)
    if not payload.get('block'):
        return Widget(state='silent', parts=())
    parts = []
    for line in render(payload).split('\n'):
        if line == '':
            parts.append(Gap())
        elif line.startswith('    '):
            parts.append(Command(text=line[4:]))
        else:
            parts.append(Text(text=line))
    return Widget(state=state, parts=tuple(parts))


def _find_first_widget(payload: dict) -> Widget:
    """The find_first widget: the gate note lines as Text, Command, and Gap parts."""
    why = str(payload.get('why') or '').lower()
    state = 'code' if why == 'code' else ('foreign-ready' if payload.get('instead') else 'foreign-no-ready')
    return _plain_text_widget(payload, claude_hook_gate_find_first_format, state)


def _code_review_widget(payload: dict) -> Widget:
    """The code_review widget: the checkpoint note lines as Text, Command, and Gap parts."""
    return _plain_text_widget(payload, claude_hook_gate_code_review_format, 'batch')
