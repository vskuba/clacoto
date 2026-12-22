"""
The CLI's view of the search verdict: one law, the same line the hook shows.

Search: find verdict text, search confidence percent in the CLI, search result head line, find JSON output
Documentation: tool_find_ranking

The search verdict is already one law (`tool_find_score_confidence`): the top hit's normalized
confidence percent decides `confident`, `weak` or `none`. This leaf renders that one verdict for
the command line exactly as the hook renders the journal line — the check mark, the numbered
weak choices with the choice instruction, and the `not found ⚠ (closest: …)` miss. Candidate rows
print their confidence percent; the raw weight is a diagnostic and appears only under `--verbose`.
"""
import json

from clacoto.tool_.tool_find_choices import (tool_find_choices_lines,
                                             tool_find_choices_plan)
from clacoto.tool_.tool_find_score import (tool_find_score_confidence,
                                           tool_find_score_query_groups)

NOTHING_TEXT = 'nothing found'
NOT_FOUND_TEXT = 'not found ⚠'


def tool_find_verdict_confidence(item: dict):
    """The confidence percent of one finding, or None when the record carries no number.

    Search: confidence percent of a finding, verdict confidence from a record, candidate confidence number
    """
    try:
        return float(item.get('confidence'))
    except (AttributeError, TypeError, ValueError):
        return None


def tool_find_verdict_tail(item: dict, verbose: bool = False) -> str:
    """The candidate-tail: `(82%)`, plus the raw weight only when `verbose` asks for diagnostics.

    Search: candidate confidence tail, print confidence percent for a finding, verbose raw weight beside confidence
    """
    confidence = tool_find_verdict_confidence(item)
    percent = f'{confidence:.0f}%' if confidence is not None else '?%'
    try:
        weight = float(item.get('weight') or 0.0)
    except (AttributeError, TypeError, ValueError):
        weight = 0.0
    if verbose:
        return f'  ({percent})  (weight {weight:.1f})'
    return f'  ({percent})'


def tool_find_verdict_head(query: str, found: list, verdict: str | None = None) -> str:
    """The head line of a flat search, byte for byte the hook's law: `Search: "q" → …`.

    Search: search verdict head line, confident weak not found head, the hook search line in the CLI
    """
    rows = [row for row in (found or []) if isinstance(row, dict) and row.get('kind') != 'memory']
    if verdict not in ('confident', 'weak', 'none'):
        verdict, _confidence = tool_find_score_confidence(
            rows, words=len(tool_find_score_query_groups(str(query or ''))))
    top = rows[0] if rows else {}
    name = str(top.get('name') or '')
    confidence = tool_find_verdict_confidence(top)
    if verdict == 'none':
        if not name:
            return f'Search: "{query}" — {NOTHING_TEXT}'
        tail = f' {confidence:.0f}%' if confidence is not None else ''
        return f'Search: "{query}" → {NOT_FOUND_TEXT} (closest: {name}{tail})'
    if not name:
        return f'Search: "{query}" — {NOTHING_TEXT}'
    mark = '✓' if verdict == 'confident' else '?'
    tail = f' ({confidence:.0f}%)' if confidence is not None else ''
    return f'Search: "{query}" → {name} {mark}{tail}'


def tool_find_verdict_choices(query: str, found: list, verdict: str | None = None) -> list[str]:
    """The numbered weak choices and the instruction, indented as the hook prints them.

    Search: weak search numbered choices, choice instruction in the CLI, show candidate choices for a weak verdict
    """
    rows = [row for row in (found or []) if isinstance(row, dict) and row.get('kind') != 'memory']
    if verdict not in ('confident', 'weak', 'none'):
        verdict, _confidence = tool_find_score_confidence(
            rows, words=len(tool_find_score_query_groups(str(query or ''))))
    if verdict == 'none' or not rows:
        return []
    plan = tool_find_choices_plan(str(query or ''), rows, verdict=verdict)
    return [f'  {line}' for line in tool_find_choices_lines(plan.get('choices') or [])]


def tool_find_verdict_json(query: str, found: list, verdict: str | None = None) -> str:
    """The machine answer: top-level verdict and confidence, plus the candidate records.

    Search: search result as JSON, machine verdict and confidence, JSON answer for tool find
    """
    rows = [row for row in (found or []) if isinstance(row, dict) and row.get('kind') != 'memory']
    if verdict not in ('confident', 'weak', 'none'):
        verdict, _confidence = tool_find_score_confidence(
            rows, words=len(tool_find_score_query_groups(str(query or ''))))
    confidence = tool_find_verdict_confidence(rows[0]) if rows else None
    plan = tool_find_choices_plan(str(query or ''), rows, verdict=verdict)
    payload = {'query': str(query or ''),
               'verdict': verdict,
               'confidence': confidence,
               'head': tool_find_verdict_head(str(query or ''), rows, verdict),
               'choices': plan.get('choices') or [],
               'results': rows}
    return json.dumps(payload, ensure_ascii=False)
