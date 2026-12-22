"""The live example chain: one real tool loop read from the machine's own stores.

The model reads the public journal, outcome-memory and retro seams — never a second store — and
picks a real chain: a search whose choices and outcome the hook captured when the journal has
one, otherwise the most complete recent retro loop — a search the card saw, the Stop-hook retro
that followed, the outcome record it left, and a later search that answered from that memory or
found the same tool by another wording. The old prompt and the task's command body are not
journaled (the journal refuses prompts and run arguments), so those steps are marked
`reconstructed`; every other field is copied from a real record and scrubbed before it leaves
this module.

Search: live example chain, real tool loop, about live example, terminal cycle from journal.
Documentation: tool_usage
"""
import re
import time
from datetime import datetime
from pathlib import Path

from clacoto.clacoto.clacoto_journal import clacoto_journal_load
from clacoto.clacoto.clacoto_stats_sections import clacoto_retro_sources
from clacoto_tools.data_.data_mask import data_mask_text
from clacoto_tools.logging_.logging_secret import logging_secret_clean
from clacoto.tool_.outcome.outcome_base import (outcome_base_intent_id, outcome_base_query_norm,
                                                outcome_base_store_local_load,
                                                outcome_base_store_root,
                                                outcome_base_store_trusted_one)


def tool_live_example_chain(journal: list | None = None, retro: list | None = None,
                             now: float | None = None, days: int = 30) -> dict:
    """One real captured-choices chain or the most complete recent retro loop, scrubbed.

    Search: about live example chain, real tool loop terminal frames, example tool cycle.

    Args:
        journal: journal envelopes; omitted — `clacoto_journal_load(days=days)`.
        retro: normalized retro records; omitted — `clacoto_retro_sources(window)`.
        now: the captured-at epoch; omitted — current time.
        days: the window for the live loads.

    Returns:
        `{'ok', 'captured', 'query', 'project', 'steps', 'reconstructed'}`; no chain — `ok` false
        and an empty `steps`. Each step has `id` (`prompt`, `search`, `rerank`, `task`,
        `outcome`, `retro`, `memory`, `hit`), `t`, its real fields, and `reconstructed` — the
        prompt is never in the journal, the task is rebuilt unless a matching tool.run was
        journaled, and the Rerank choices/outcome are planned until the search hook journals
        them (`state` `planned`), read from the capture (`state` `works`), or marked `partly`
        when a later matching run was not linked to the captured choice.
    """
    now = float(now if now is not None else time.time())
    captured = datetime.fromtimestamp(now).strftime('%d.%m.%Y')
    journal = list(journal if journal is not None else clacoto_journal_load(days=days))
    if retro is None:
        retro = clacoto_retro_sources({'since': now - days * 86400, 'until': now,
                                       'days': days, 'now': now})
    journal = [e for e in journal if isinstance(e, dict) and _tool_live_example_real(e)]
    find_shows = [e for e in journal if e.get('kind') == 'find.show']
    find_tools = [e for e in journal if e.get('kind') == 'tool.find']
    candidates = []
    used_search_t = set()
    for record in retro or []:
        if not isinstance(record, dict):
            continue
        items = ((record.get('items') or {}).get('searched_not_found') or [])
        for item in items:
            if not isinstance(item, dict) or not item.get('query'):
                continue
            candidate = _tool_live_example_candidate(record, item, journal, find_shows, find_tools)
            if candidate is not None:
                candidates.append(candidate)
                used_search_t.add(candidate.get('search_t'))
    for show in find_shows:
        if _tool_live_example_t(show) in used_search_t:
            continue
        candidate = _tool_live_example_captured_candidate(show, journal, find_tools)
        if candidate is not None:
            candidates.append(candidate)
    if not candidates:
        return {'ok': False, 'captured': captured, 'query': '', 'project': '',
                'steps': [], 'reconstructed': []}
    best = max(candidates, key=lambda c: (1 if c.get('captured_choices') else 0,
                                         1 if c.get('captured_outcome') else 0,
                                         c['score'], c['ts']))
    steps = best['steps']
    return {'ok': True, 'captured': captured, 'query': _tool_live_example_clean(best['query']),
            'project': _tool_live_example_clean(best['project'], best['project']),
            'steps': steps,
            'reconstructed': [s['id'] for s in steps if s.get('reconstructed')]}


# Paths and URLs are private in a report; the core maskers cover secrets and tokens, this
# small display pass covers the two shapes the About page must not print at all.
_URL = re.compile(r'https?://[^\s<>"\']+')
_PATH = re.compile(r'(?<![\w.])(?:~|/[A-Za-z0-9_.-]+(?:/[A-Za-z0-9_.-]+)+/?)(?![\w])')
_LAYER_SKIP_PROJECT = frozenset(('clacoto',))


def _tool_live_example_clean(text, project: str = '') -> str:
    """Scrub one displayed string: core secrets/tokens, then URLs, paths and the project name."""
    if text is None:
        return ''
    value = logging_secret_clean(str(text))
    masked, _ = data_mask_text(value)
    value = masked or ''
    value = _URL.sub('<url>', value)
    value = _PATH.sub('<path>', value)
    name = str(project or '')
    if name and name.lower() not in _LAYER_SKIP_PROJECT:
        value = re.sub(r'(?<![A-Za-z0-9_-])' + re.escape(name) + r'(?![A-Za-z0-9_-])',
                       '<project>', value, flags=re.I)
    return value


def _tool_live_example_root(cwd):
    """The main project root for an event cwd, even when its card worktree is already gone."""
    if not cwd:
        return None
    path = Path(str(cwd))
    if path.exists():
        root = outcome_base_store_root(path)
        return root if (root / '.clacoto').is_dir() else None
    parts = path.parts
    for index in range(len(parts) - 2, 0, -1):
        if parts[index] == '.claude' and parts[index + 1] == 'worktrees':
            owner = Path(*parts[:index])
            if (owner / '.clacoto').is_dir():
                return owner
    return None


def _tool_live_example_norm(value) -> str:
    return outcome_base_query_norm(str(value or ''))


def _tool_live_example_t(event) -> float:
    try:
        return float(event.get('t') or 0)
    except (TypeError, ValueError):
        return 0.0


def _tool_live_example_real(event) -> bool:
    """A real event, not the repeated probe row the journal also carries."""
    return event.get('origin') != 'probe'


def _tool_live_example_query(event):
    payload = event.get('payload') or {}
    return str(payload.get('query') or '')


def _tool_live_example_same_session(record, event) -> bool:
    card = str(record.get('card') or '')
    session = str(event.get('session') or '')
    return not card or not session or card == session


def _tool_live_example_hits(event):
    payload = event.get('payload') or {}
    return payload.get('hits') if isinstance(payload.get('hits'), list) else []


def _tool_live_example_top_hit(event) -> str:
    hits = _tool_live_example_hits(event)
    if not hits:
        return ''
    first = hits[0]
    if isinstance(first, dict):
        return str(first.get('name') or first.get('tool') or '')
    return str(first or '')


def _tool_live_example_tool_row(search, find_tools, query):
    """The tool.find row that printed this find.show, nearest in the same session."""
    qnorm = _tool_live_example_norm(query)
    session = str(search.get('session') or '')
    t = _tool_live_example_t(search)
    near = []
    for event in find_tools:
        if session and str(event.get('session') or '') != session:
            continue
        if _tool_live_example_norm(_tool_live_example_query(event)) != qnorm:
            continue
        if abs(_tool_live_example_t(event) - t) <= 300:
            near.append(event)
    if not near:
        return None
    near.sort(key=lambda e: abs(_tool_live_example_t(e) - t))
    return near[0]


def _tool_live_example_tool_for(search, find_tools, query):
    """The full tool name of a find.show from the tool.find row that printed it."""
    row = _tool_live_example_tool_row(search, find_tools, query)
    if row is not None:
        name = _tool_live_example_top_hit(row)
        if name:
            return name
    steps = (search.get('payload') or {}).get('steps') or []
    top = next((s for s in steps if isinstance(s, dict) and s.get('verdict')), None)
    if top is None and steps and isinstance(steps[0], dict):
        top = steps[0]
    return str((top or {}).get('lexical') or (top or {}).get('text') or '')


def _tool_live_example_verdict(confidence, verdict: str = '') -> str:
    """The landed verdict law: a numeric confidence is clamped to the percent floors.

    The search's own function is the single source of truth. A record without a numeric
    confidence keeps its stored verdict; an invalid stored verdict falls back to the weak
    flag, exactly as the hook resolves it.
    """
    stored = verdict if verdict in ('confident', 'weak', 'none') else ''
    if not stored:
        stored = 'weak'
    try:
        from clacoto.tool_.tool_find_score import tool_find_score_floor_verdict
        return tool_find_score_floor_verdict(confidence, stored)
    except Exception:                                       # noqa: BLE001 — an older base keeps the word
        return stored


def _tool_live_example_step(search, tool_row=None):
    payload = search.get('payload') or {}
    steps = [s for s in (payload.get('steps') or []) if isinstance(s, dict)]
    top = next((s for s in steps if s.get('verdict')), None)
    if top is None and steps:
        top = steps[0]
    top = top or {}
    row_payload = (tool_row or {}).get('payload') or {}
    weight = top.get('lexical_score')
    try:
        weight = float(weight) if weight is not None else None
    except (TypeError, ValueError):
        weight = None
    confidence = top.get('confidence')
    try:
        confidence = float(confidence) if confidence is not None else None
    except (TypeError, ValueError):
        confidence = None
    stored = str(top.get('verdict') or '')
    if stored not in ('confident', 'weak', 'none'):
        stored = 'weak' if top.get('weak') else 'confident'
    verdict = _tool_live_example_verdict(confidence, stored)
    return {'weight': weight,
            'confidence': confidence,
            'verdict': verdict,
            'memory': str(payload.get('memory') or 'none'),
            'n': row_payload.get('n', payload.get('n')),
            'best': row_payload.get('best', payload.get('best')),
            'weak': row_payload.get('weak', payload.get('weak')),
            'ambiguous': bool(top.get('ambiguous') or payload.get('ambiguous')),
            'lexical': str(top.get('lexical') or ''),
            'steps': steps,
            'choices': top.get('choices') or payload.get('choices') or []}


def _tool_live_example_hit_names(tool_row):
    names = []
    for item in _tool_live_example_hits(tool_row or {}):
        name = str(item.get('name') or item.get('tool') or '') if isinstance(item, dict) else str(item or '')
        if name and name not in names:
            names.append(name)
    return names


def _tool_live_example_choice_records(root, names):
    """The real catalog rows of the top findings, once per live chain."""
    if not names or root is None or not any(n.startswith('clacoto.') for n in names):
        return {}
    try:
        from clacoto.project.project import clacoto_tool_dirs
        from clacoto.tool_.tool_catalog import tool_catalog_module_name
        from clacoto.tool_.tool_find_roots import tool_find_roots
    except Exception:                                       # noqa: BLE001 — the catalog is an enrichment, not a need
        return {}
    try:
        bases, _skipped = tool_find_roots(extra=clacoto_tool_dirs(root))
    except Exception:                                       # noqa: BLE001 — a broken catalog must not break the chain
        return {}
    wanted = set(names)
    found = {}
    for base in bases:
        for record in base.get('records') or []:
            if record.get('kind') != 'func':
                continue
            try:
                module = tool_catalog_module_name(record.get('where', ''))
            except Exception:                               # noqa: BLE001 — a record without a module name is skipped
                continue
            if module in wanted:
                found.setdefault(module, []).append((base, record))
    return found


def _tool_live_example_choices(tool_row, search_step, root, project):
    """The numbered choices of a weak search, built from the real findings and catalog."""
    names = _tool_live_example_hit_names(tool_row)[:3]
    if not names:
        lexical = str((search_step or {}).get('lexical') or '')
        names = [lexical] if lexical else []
    records = _tool_live_example_choice_records(root, names)
    choices = []
    for index, name in enumerate(names, 1):
        rows = records.get(name) or []
        lexical = str((search_step or {}).get('lexical') or '')
        pair = next((row for row in rows if row[1].get('name') == lexical), None)
        if pair is None and rows:
            pair = rows[0]
        base = pair[0] if pair else None
        record = pair[1] if pair else {}
        label = str(record.get('name') or name.rsplit('.', 1)[-1])
        run = ''
        if pair:
            try:
                from clacoto.tool_.tool_find import _bin_runner, _run
                run = _run(base['base'], record.get('where', ''),
                           runner=_bin_runner(base['base']))
            except Exception:                               # noqa: BLE001 — no run line is better than a broken one
                run = ''
        choices.append({'n': index,
                        'tool': _tool_live_example_clean(name, project),
                        'label': _tool_live_example_clean(label, project),
                        'summary': _tool_live_example_clean(
                            str(record.get('summary') or '').strip()[:160], project),
                        'run': _tool_live_example_clean(run, project)})
    return choices


def _tool_live_example_choice_payload(payload):
    """Normalize a captured choices frame: the hook's list and the agent's choice."""
    if not isinstance(payload, dict):
        return None
    choices = payload.get('choices') or payload.get('candidates')
    chosen = payload.get('chosen') or payload.get('pick') or payload.get('tool') or ''
    outcome = str(payload.get('outcome') or '')
    if outcome.startswith('chosen:'):
        chosen = chosen or outcome.split(':', 1)[1]
    used_after_pick = outcome == 'used_after_pick'
    none_fit = (not used_after_pick) and (
        bool(payload.get('none_fit')) or outcome == 'none_fit'
        or str(payload.get('choice') or '') in ('none', 'none_fit'))
    if not choices and not chosen and not none_fit:
        return None
    rows = []
    for index, item in enumerate(choices or [], 1):
        if isinstance(item, dict):
            label = item.get('label') or item.get('name') or item.get('tool') or ''
            rows.append({'n': index,
                         'tool': str(item.get('tool') or item.get('module') or label),
                         'label': str(label),
                         'summary': str(item.get('summary') or item.get('description') or ''),
                         'run': str(item.get('run') or item.get('command') or '')})
        else:
            rows.append({'n': index, 'tool': str(item), 'label': str(item),
                         'summary': '', 'run': ''})
    return {'choices': rows, 'chosen': str(chosen or ''), 'none_fit': none_fit,
            'has_choices': bool(rows), 'has_outcome': bool(chosen or none_fit
                                                           or used_after_pick),
            'outcome_raw': outcome, 'used_after_pick': used_after_pick,
            'rank': payload.get('rank') or 0,
            'picked_from_list': payload.get('picked_from_list'),
            'rank_1': payload.get('rank_1'),
            'note': str(payload.get('note') or ''),
            'run_name': str(payload.get('run_name') or ''),
            'run_t': payload.get('run_t'),
            'via': str(payload.get('via') or ''),
            'overrides': str(payload.get('overrides') or '')}

def _tool_live_example_choice_capture(journal, record, search, tool_row, query, project):
    """The captured choices/outcome when the search hook journals it; None before that seam."""
    payloads = [((search or {}).get('payload') or {}), ((tool_row or {}).get('payload') or {})]
    base = None
    outcome = None
    for payload in payloads:
        captured = _tool_live_example_choice_payload(payload)
        if captured is None:
            continue
        if captured.get('has_choices') and base is None:
            base = captured
        if captured.get('has_outcome') and outcome is None:
            outcome = captured
    search_id = str((((search or {}).get('payload') or {}).get('search_id')) or '')
    qnorm = _tool_live_example_norm(query)
    session = str(record.get('session') or '')
    start = _tool_live_example_t(search)
    end = float(record.get('ts') or 0)
    for event in sorted(journal, key=_tool_live_example_t):
        if event.get('kind') not in ('find.choice', 'search.choice'):
            continue
        payload = event.get('payload') or {}
        event_id = str(payload.get('search_id') or '')
        if search_id and event_id and event_id != search_id:
            continue
        if not (search_id and event_id == search_id):
            if qnorm and _tool_live_example_norm(payload.get('query')) != qnorm:
                continue
            t = _tool_live_example_t(event)
            if t and (t < start or t > end + 60):
                continue
            if session and str(event.get('session') or '') not in ('', session):
                continue
        captured = _tool_live_example_choice_payload(payload)
        if captured is None:
            continue
        if captured.get('has_choices') and base is None:
            base = captured
        if captured.get('has_outcome'):
            outcome = captured
            outcome['t'] = _tool_live_example_t(event) or None
    if search_id:
        try:
            from clacoto.tool_.tool_find_choices import tool_find_choices_journal_outcomes
            effective = tool_find_choices_journal_outcomes(journal).get(search_id)
        except Exception:                                   # noqa: BLE001 — a reader must not break
            effective = None
        if effective and effective.get('outcome'):
            overlay = _tool_live_example_choice_payload({
                'choices': effective.get('choices') or [],
                'outcome': effective.get('outcome'),
                'tool': effective.get('tool') or '',
                'name': effective.get('name') or '',
                'run': effective.get('run') or '',
                'run_name': effective.get('run_name') or '',
                'rank': effective.get('rank'),
                'picked_from_list': effective.get('picked_from_list'),
                'rank_1': effective.get('rank_1'),
                'note': effective.get('note') or '',
                'run_t': effective.get('run_t'),
                'via': effective.get('via') or '',
                'overrides': effective.get('overrides') or ''})
            if overlay is not None:
                overlay['t'] = effective.get('t') or overlay.get('t')
                if not overlay.get('choices') and base:
                    overlay['choices'] = base.get('choices') or []
                outcome = overlay
    if base is None and outcome is None:
        return None
    choices = (base or {}).get('choices') or (outcome or {}).get('choices') or []
    if base is None and choices:
        base = {'choices': choices}
    chosen = (outcome or {}).get('chosen') or ''
    none_fit = bool((outcome or {}).get('none_fit'))
    used_after_pick = bool((outcome or {}).get('used_after_pick'))
    out = {
        'choices': [
            {**row, 'tool': _tool_live_example_clean(row.get('tool'), project),
             'label': _tool_live_example_clean(row.get('label'), project),
             'summary': _tool_live_example_clean(row.get('summary'), project),
             'run': _tool_live_example_clean(row.get('run'), project)}
            for row in choices
        ],
        'chosen': _tool_live_example_clean(chosen, project),
        'chosen_tool': _tool_live_example_clean(chosen, project),
        'none_fit': none_fit,
        't': (outcome or {}).get('t'),
        'captured': bool(outcome),
        'choices_captured': bool(choices),
        'outcome_captured': bool(outcome),
        'used_after_pick': used_after_pick,
        'rank': int((outcome or {}).get('rank') or 0),
        'picked_from_list': bool((outcome or {}).get('picked_from_list')),
        'rank_1': bool((outcome or {}).get('rank_1')),
        'note': str((outcome or {}).get('note') or ''),
        'run_name': str((outcome or {}).get('run_name') or ''),
        'run_t': (outcome or {}).get('run_t'),
        'via': str((outcome or {}).get('via') or ''),
        'overrides': str((outcome or {}).get('overrides') or ''),
    }
    if used_after_pick:
        rank = int((outcome or {}).get('rank') or 0)
        row = out['choices'][rank - 1] if 0 < rank <= len(out['choices']) else {}
        out['later_run'] = {
            't': float((outcome or {}).get('run_t') or (outcome or {}).get('t') or 0),
            'name': out['run_name'] or '',
            'tool': str(row.get('tool') or out['chosen_tool'] or ''),
            'label': str(row.get('label') or ''),
            'via': out['via'],
            'choice': rank,
        }
    return out

def _tool_live_example_choice_later_run(journal, search, captured, root):
    """The first later real tool.run matching a listed choice, before the next real search."""
    if not captured or not captured.get('choices'):
        return None
    start = captured.get('t') or _tool_live_example_t(search)
    search_t = _tool_live_example_t(search)
    session = str(search.get('session') or '')
    end = None
    for event in journal:
        if (event.get('kind') != 'find.show'
                or (session and str(event.get('session') or '') != session)):
            continue
        t = _tool_live_example_t(event)
        if t > search_t and (end is None or t < end):
            end = t
    for event in sorted(journal, key=_tool_live_example_t):
        if event.get('kind') != 'tool.run':
            continue
        t = _tool_live_example_t(event)
        if t <= start or (end is not None and t >= end):
            continue
        if session and str(event.get('session') or '') != session:
            continue
        if _tool_live_example_root(event.get('cwd')) != root:
            continue
        payload = event.get('payload') or {}
        name = str(payload.get('name') or '')
        if not name:
            continue
        for choice in captured.get('choices') or []:
            if (_tool_live_example_same_tool(name, choice.get('tool') or '')
                    or _tool_live_example_same_tool(name, choice.get('label') or '')):
                return {'t': t, 'name': name,
                        'tool': str(choice.get('tool') or choice.get('label') or ''),
                        'label': str(choice.get('label') or choice.get('tool') or ''),
                        'via': str(payload.get('via') or payload.get('src') or ''),
                        'choice': choice.get('n') or 0}
    return None


def _tool_live_example_rerank(search_step, task, captured, root, project, query, journal,
                              record, search, tool_row, later_run=None):
    """The Rerank step and the agent's outcome; real capture, linked or partly, else planned."""
    if captured is None and str((search_step or {}).get('verdict') or '') == 'confident':
        return None, None
    if captured is None:
        choices = _tool_live_example_choices(tool_row, search_step, root, project)
        if not choices:
            return None, None
        chosen = str(task.get('tool') or '')
        picked = next((c for c in choices
                       if chosen and (c.get('tool') == chosen or c.get('label') == chosen
                                      or chosen.rsplit('.', 1)[-1] == c.get('label'))), None)
        label = picked.get('label') if picked else (chosen.rsplit('.', 1)[-1] if chosen else '')
        captured = {'choices': choices, 'chosen': _tool_live_example_clean(label, project),
                    'chosen_tool': _tool_live_example_clean(
                        (picked.get('tool') if picked else chosen) or '', project),
                    'none_fit': not bool(chosen), 't': None, 'captured': False,
                    'choices_captured': False, 'outcome_captured': False}
    if later_run is None:
        later_run = captured.get('later_run')
    choices_captured = bool(captured.get('choices_captured'))
    outcome_captured = bool(captured.get('outcome_captured'))
    outcome_none_fit = bool(captured.get('none_fit'))
    used_after_pick = bool(captured.get('used_after_pick'))
    if outcome_captured:
        outcome_state = 'partly' if (outcome_none_fit and later_run is not None) else 'works'
    else:
        outcome_state = 'partly' if later_run is not None else 'planned'
    rerank_state = 'works' if choices_captured else 'planned'
    t = captured.get('t')
    rerank = {'id': 'rerank', 'kind': 'rerank', 't': t or _tool_live_example_t(search),
              'query': _tool_live_example_clean(query, project),
              'choices': captured.get('choices') or [],
              'confidence': (search_step or {}).get('confidence'),
              'verdict': (search_step or {}).get('verdict'),
              'ambiguous': bool((search_step or {}).get('ambiguous')),
              'state': rerank_state, 'reconstructed': not choices_captured}
    note = str(captured.get('note') or '')
    if outcome_state == 'partly' and later_run is not None:
        later = _tool_live_example_clean(
            str(later_run.get('label') or later_run.get('tool') or ''), project)
        if outcome_none_fit:
            note = ('The hook recorded none_fit; a later tool.run '
                    f'({later}) matches a listed choice but was not linked because the '
                    'bounded link window had closed (next find, time or tool-call limit).')
        else:
            note = ('The hook has no captured outcome; a later tool.run '
                    f'({later}) matches a listed choice, so the outcome is only partly captured.')
    elif not note and used_after_pick:
        note = ('A later tool.run matches a listed choice and links as used after pick, '
                'overriding the earlier none_fit.')
    outcome = {'id': 'outcome', 'kind': 'outcome', 't': t or task.get('t'),
               'query': _tool_live_example_clean(query, project),
               'tool': _tool_live_example_clean(
                   captured.get('chosen_tool') or captured.get('chosen')
                   or ('' if outcome_none_fit else (task.get('tool') or '')), project),
               'outcome': ('used_after_pick' if used_after_pick
                           else 'none_fit' if outcome_none_fit else 'chosen'),
               'source': 'later_tool_run' if used_after_pick else 'next_tool_call',
               'state': outcome_state,
               'reconstructed': not outcome_captured,
               'note': note,
               'rank': int(captured.get('rank') or 0),
               'picked_from_list': bool(captured.get('picked_from_list')),
               'rank_1': bool(captured.get('rank_1')),
               'run_name': str(captured.get('run_name') or ''),
               'run_t': captured.get('run_t'),
               'overrides': str(captured.get('overrides') or ''),
               'later_run': later_run}
    return rerank, outcome


def _tool_live_example_stop(record, journal):
    """The Stop hook timing of the round, when the journal carries one."""
    session = str(record.get('session') or '')
    since = float(record.get('ts') or 0)
    candidates = []
    for event in journal:
        if event.get('kind') != 'hook.timing':
            continue
        payload = event.get('payload') or {}
        if payload.get('event') != 'Stop':
            continue
        if session and str(event.get('session') or '') != session:
            continue
        t = _tool_live_example_t(event)
        if since <= t <= since + 1800:
            candidates.append(event)
    if not candidates:
        return None
    outcome = [e for e in candidates
               if {'outcome_draft', 'outcome'} & set(((e.get('payload') or {}).get('timings') or {}))]
    event = min(outcome or candidates, key=_tool_live_example_t)
    payload = event.get('payload') or {}
    return {'event': 'Stop', 't': _tool_live_example_t(event),
            'total_ms': payload.get('total_ms'),
            'timings': payload.get('timings') if isinstance(payload.get('timings'), dict) else {}}


def _tool_live_example_tool_key(name) -> str:
    """A tool name without the layer prefix: the same module reads differently by project root."""
    value = str(name or '').strip()
    return value[len('clacoto.'):] if value.startswith('clacoto.') else value


def _tool_live_example_same_tool(left, right) -> bool:
    """Whether two search rows name the same tool, despite the layer prefix or a local alias."""
    a = _tool_live_example_tool_key(left)
    b = _tool_live_example_tool_key(right)
    if not a or not b:
        return False
    if a == b:
        return True
    return a.rsplit('.', 1)[-1] == b.rsplit('.', 1)[-1]


def _tool_live_example_query_words(value) -> set[str]:
    """The meaningful words of a query, for telling a rewording from an unrelated same-tool hit."""
    return {word for word in re.findall(r'[^\W_]+', str(value or '').lower())
            if len(word) >= 4}


def _tool_live_example_named_tool(tool_row, text):
    """A tool from the search row's findings that the retro text names explicitly."""
    value = str(text or '')
    if not value:
        return ''
    best = None
    for index, name in enumerate(_tool_live_example_hit_names(tool_row)):
        mentions = [name]
        short = _tool_live_example_tool_key(name)
        if short and short not in mentions:
            mentions.append(short)
        leaf = name.rsplit('.', 1)[-1]
        if leaf and leaf not in mentions:
            mentions.append(leaf)
        for mention in mentions:
            if len(mention) < 4:
                continue
            match = re.search(r'(?<![\w.])' + re.escape(mention) + r'(?![\w])', value)
            if match is None:
                continue
            rank = (len(mention), -match.start(), -index)
            if best is None or rank > best[0]:
                best = (rank, name)
    return best[1] if best else ''


def _tool_live_example_task(record, item, search, tool, journal):
    """The task step: a matching tool.run is real; otherwise it is rebuilt from the retro text."""
    qnorm = _tool_live_example_norm(item.get('query'))
    session = str(record.get('session') or '')
    start, end = _tool_live_example_t(search), float(record.get('ts') or 0)
    matches = []
    for event in journal:
        if event.get('kind') != 'tool.run':
            continue
        if session and str(event.get('session') or '') != session:
            continue
        t = _tool_live_example_t(event)
        if not (start <= t <= end):
            continue
        payload = event.get('payload') or {}
        name = str(payload.get('name') or '')
        if not name:
            continue
        if tool and (name == tool or name.rsplit('.', 1)[-1] == tool.rsplit('.', 1)[-1]):
            matches.append(event)
    if not matches:
        # No matching run in this window: the command body was never journaled. The retro text
        # is the only real description of the work, so the step says so.
        return {'id': 'task', 'kind': 'task', 't': None, 'tool': _tool_live_example_clean(tool),
                'via': '', 'text': _tool_live_example_clean(item.get('what_i_did_instead') or ''),
                'reconstructed': True}
    event = min(matches, key=_tool_live_example_t)
    payload = event.get('payload') or {}
    return {'id': 'task', 'kind': 'task', 't': _tool_live_example_t(event),
            'tool': _tool_live_example_clean(payload.get('name') or tool),
            'via': str(payload.get('via') or payload.get('src') or ''),
            'text': _tool_live_example_clean(item.get('what_i_did_instead') or ''),
            'reconstructed': False}


def _tool_live_example_memory(root, record, item, query):
    """The outcome record the retro left, from the trusted store or the local draft state."""
    intent = outcome_base_intent_id(query)
    local = outcome_base_store_local_load(root, intent)
    trusted = outcome_base_store_trusted_one(root, intent)
    if local is None and trusted is None:
        return None, None, None
    data = trusted if isinstance(trusted, dict) else ((local or {}).get('record') or {})
    if not isinstance(data, dict) or not data:
        return None, None, None
    local = local if isinstance(local, dict) else {}
    source = str(local.get('source') or '')
    find_t = local.get('find_t')
    try:
        find_t = float(find_t) if find_t is not None else None
    except (TypeError, ValueError):
        find_t = None
    # A retro-made draft carries `source: retro`; a trusted record saved beside it may not. A
    # local state written near this retro is the other honest link.
    near = find_t is not None and abs(find_t - float(record.get('ts') or 0)) <= 600
    if local and source != 'retro' and not near:
        return None, None, None
    produced = local if local else {'record': data, 'find_t': float(record.get('ts') or 0)}
    return produced, data, trusted


def _tool_live_example_later_hit(record, item, local, data, root, find_shows, find_tools,
                                 task_tool):
    queries = []
    for source in (item.get('query'), data.get('outcome'), local.get('query')):
        if source:
            queries.append(_tool_live_example_norm(source))
    for source in (data.get('queries') or []) + (local.get('queries') or []):
        if source:
            queries.append(_tool_live_example_norm(source))
    queries = {q for q in queries if q}
    if not queries:
        return None
    try:
        after = float(local.get('find_t') or record.get('ts') or 0)
    except (TypeError, ValueError):
        after = float(record.get('ts') or 0)
    candidates = []
    for event in find_shows:
        if _tool_live_example_t(event) <= after:
            continue
        payload = event.get('payload') or {}
        query = _tool_live_example_query(event)
        qnorm = _tool_live_example_norm(query)
        memory_hit = (str(payload.get('memory') or 'none') != 'none'
                      and qnorm in queries)
        rerun = (not memory_hit
                 and qnorm != _tool_live_example_norm(item.get('query'))
                 and bool(_tool_live_example_query_words(item.get('query'))
                          & _tool_live_example_query_words(query)))
        same_tool = (rerun
                     and _tool_live_example_same_tool(
                         task_tool, _tool_live_example_tool_for(event, find_tools, query)))
        if not (memory_hit or same_tool):
            continue
        hit_root = _tool_live_example_root(event.get('cwd'))
        if hit_root != root:
            continue
        if _tool_live_example_step(event)['verdict'] != 'confident':
            continue
        candidates.append(event)
    if not candidates:
        return None
    event = min(candidates, key=_tool_live_example_t)
    query = _tool_live_example_query(event)
    tool_row = _tool_live_example_tool_row(event, find_tools, query)
    tool = _tool_live_example_tool_for(event, find_tools, query)
    step = _tool_live_example_step(event, tool_row)
    return {'id': 'hit', 'kind': 'hit', 't': _tool_live_example_t(event),
            'query': _tool_live_example_clean(query),
            'tool': _tool_live_example_clean(tool),
            'lexical': _tool_live_example_clean(step['lexical']),
            'weight': step['weight'], 'confidence': step['confidence'],
            'verdict': step['verdict'], 'memory': step['memory'],
            'same_query': _tool_live_example_norm(query) == _tool_live_example_norm(item.get('query')),
            'reconstructed': False}


def _tool_live_example_candidate(record, item, journal, find_shows, find_tools):
    query = str(item.get('query') or '')
    qnorm = _tool_live_example_norm(query)
    if not qnorm:
        return None
    search = [e for e in find_shows
              if _tool_live_example_t(e) < float(record.get('ts') or 0)
              and _tool_live_example_norm(_tool_live_example_query(e)) == qnorm
              and _tool_live_example_same_session(record, e)]
    if not search:
        return None
    search = max(search, key=_tool_live_example_t)
    root = _tool_live_example_root(search.get('cwd'))
    if root is None:
        return None
    local, data, trusted = _tool_live_example_memory(root, record, item, query)
    if data is None:
        return None
    project = root.name
    tool_row = _tool_live_example_tool_row(search, find_tools, query)
    tool = _tool_live_example_tool_for(search, find_tools, query)
    selected = _tool_live_example_named_tool(tool_row, item.get('what_i_did_instead')) or tool
    search_step = _tool_live_example_step(search, tool_row)
    what = _tool_live_example_clean(item.get('what_i_did_instead') or '', project)
    task = _tool_live_example_task(record, item, search, selected, journal)
    task['text'] = _tool_live_example_clean(task.get('text') or what, project)
    captured = _tool_live_example_choice_capture(journal, record, search, tool_row, query,
                                                 project)
    rerank, outcome = _tool_live_example_rerank(search_step, task, captured, root, project,
                                                query, journal, record, search, tool_row)
    hit = _tool_live_example_later_hit(record, item, local, data, root, find_shows, find_tools,
                                       task.get('tool'))
    steps = [
        {'id': 'prompt', 'kind': 'prompt', 't': None,
         'text': _tool_live_example_clean(query, project), 'reconstructed': True},
        {'id': 'search', 'kind': 'search', 't': _tool_live_example_t(search),
         'query': _tool_live_example_clean(query, project),
         'tool': _tool_live_example_clean(tool, project),
         'lexical': _tool_live_example_clean(search_step['lexical'], project),
         'weight': search_step['weight'], 'confidence': search_step['confidence'],
         'verdict': search_step['verdict'],
         'memory': search_step['memory'], 'n': search_step['n'], 'best': search_step['best'],
         'weak': search_step['weak'], 'reconstructed': False},
    ]
    if rerank is not None:
        steps.append(rerank)
    steps.append(task)
    if outcome is not None:
        steps.append(outcome)
    steps += [
        {'id': 'retro', 'kind': 'retro', 't': float(record.get('ts') or 0),
         'hook': 'Stop', 'stop': _tool_live_example_stop(record, journal),
         'query': _tool_live_example_clean(query, project), 'what': what,
         'reconstructed': False},
        {'id': 'memory', 'kind': 'memory',
         't': float(local.get('find_t') or record.get('ts') or 0),
         'outcome': _tool_live_example_clean(data.get('outcome') or '', project),
         'outcome_kind': str(data.get('kind') or ''),
         'do': [_tool_live_example_clean(x, project) for x in (data.get('do') or [])],
         'look': [_tool_live_example_clean(x, project) for x in (data.get('look') or [])],
         'avoid': _tool_live_example_clean(data.get('avoid') or '', project),
         'guard': _tool_live_example_clean(data.get('guard') or '', project),
         'draft': not bool(trusted), 'trusted': bool(trusted),
         'source': str(local.get('source') or ''), 'reads': int(local.get('reads') or 0),
         'reconstructed': False},
    ]
    if hit is not None:
        steps.append(hit)
    score = 3 + 3 + (1 if task.get('reconstructed') is False else 0) + (1 if what else 0)
    if hit is not None:
        score += 4 + (1 if not hit.get('same_query') else 0)
    if trusted:
        score += 1
    captured_choices = any(s.get('id') == 'rerank' and s.get('state') == 'works' for s in steps)
    captured_outcome = any(s.get('id') == 'outcome' and s.get('state') in ('works', 'partly')
                           for s in steps)
    return {'score': score, 'ts': float(record.get('ts') or 0), 'query': query,
            'project': project, 'steps': steps, 'search_t': _tool_live_example_t(search),
            'captured_choices': captured_choices, 'captured_outcome': captured_outcome}


def _tool_live_example_captured_candidate(show, journal, find_tools):
    """A chain read directly from a real captured-choices search, with its later matching run."""
    payload = show.get('payload') or {}
    query = _tool_live_example_query(show)
    steps_payload = payload.get('steps') or []
    if not query or not (payload.get('choices') or any(
            isinstance(step, dict) and step.get('choices') for step in steps_payload)):
        return None
    root = _tool_live_example_root(show.get('cwd'))
    if root is None:
        return None
    project = root.name
    tool_row = _tool_live_example_tool_row(show, find_tools, query)
    tool = _tool_live_example_tool_for(show, find_tools, query)
    record = {'session': str(show.get('session') or ''), 'ts': _tool_live_example_t(show)}
    captured = _tool_live_example_choice_capture(journal, record, show, tool_row, query, project)
    if not captured or not captured.get('choices_captured'):
        return None
    search_step = _tool_live_example_step(show, tool_row)
    later_run = captured.get('later_run') or _tool_live_example_choice_later_run(
        journal, show, captured, root)
    rerank, outcome = _tool_live_example_rerank(
        search_step, {'tool': tool, 't': None}, captured, root, project, query, journal,
        record, show, tool_row, later_run=later_run)
    if rerank is None or outcome is None:
        return None
    steps = [
        {'id': 'prompt', 'kind': 'prompt', 't': None,
         'text': _tool_live_example_clean(query, project), 'reconstructed': True},
        {'id': 'search', 'kind': 'search', 't': _tool_live_example_t(show),
         'query': _tool_live_example_clean(query, project),
         'tool': _tool_live_example_clean(tool, project),
         'lexical': _tool_live_example_clean(search_step['lexical'], project),
         'weight': search_step['weight'], 'confidence': search_step['confidence'],
         'verdict': search_step['verdict'], 'memory': search_step['memory'],
         'n': search_step['n'], 'best': search_step['best'], 'weak': search_step['weak'],
         'reconstructed': False},
        rerank, outcome,
    ]
    task = None
    if later_run is not None:
        choice_label = _tool_live_example_clean(
            later_run.get('label') or later_run.get('tool') or '', project)
        linked = outcome.get('outcome') == 'used_after_pick'
        task = {'id': 'task', 'kind': 'task', 't': float(later_run.get('t') or 0),
                'tool': _tool_live_example_clean(
                    later_run.get('tool') or later_run.get('name') or '', project),
                'ran': _tool_live_example_clean(later_run.get('name') or '', project),
                'via': str(later_run.get('via') or ''),
                'text': f'matched choice {later_run.get("choice") or ""}: {choice_label}'.strip(),
                'reconstructed': False, 'after_outcome': True, 'linked': linked,
                'note': outcome.get('note') or ''}
        steps.append(task)
    score = 3 + 3 + (1 if task is not None else 0) + (1 if outcome.get('state') in
                                                       ('works', 'partly') else 0)
    return {'score': score, 'ts': _tool_live_example_t(show), 'query': query,
            'project': project, 'steps': steps, 'search_t': _tool_live_example_t(show),
            'captured_choices': True,
            'captured_outcome': outcome.get('state') in ('works', 'partly')}

