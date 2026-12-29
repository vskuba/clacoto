"""The search choices: the agent is the reranker, the hook lists the candidates and learns the pick.

Search: search choices, agent chooses a tool, ambiguous search candidates, numbered choices,
chosen outcome, none fit miss, search choice memory.
Documentation: tool_find_journal

The search no longer calls an external reranker. When the lexical result is weak (the one confidence
floor from `tool_find_score`) or ambiguous (the top and the runner-up are within
`search.ambiguous_margin` of each other), the hook lists the top `search.choices_k` candidates as
numbered choices, each with a one-line description and its ready run line, and tells the agent to
pick one or reply that none fits. The choice is captured mechanically on the next tool call (a
`cct <module>` or an import of the listed tool) into the journal as `find.choice` with
`outcome: chosen:<tool>` and the search id; a turn that ends without a listed tool gives
`outcome: none_fit` (a miss signal); for a chain that signal is recorded per searched step with
its chain id and index, never as the glued query. The search also stays open for linking after that
`none_fit` for a bounded window (the same session, until the next find, N minutes or M tool
calls): a later run of an offered candidate (or of a tool whose module matches it) writes
`outcome: used_after_pick` with the candidate rank, which overrides the earlier `none_fit` in
the readers. The window knobs are `search.choice_link_minutes` (default 15) and
`search.choice_link_calls` (default 5).

The same module owns the pending state between the hook that showed the choices and the later
hook that sees the agent's action, and the outcome-memory write for a chosen tool. The state and
the writes are failure-soft: the search and the hooks never stall because of them.
"""
import json
import os
import re
import time
from pathlib import Path

# The settings: the lead ratio below which the top is ambiguous, and how many choices are listed.
TOOL_FIND_AMBIGUOUS_SETTING = 'search.ambiguous_margin'
TOOL_FIND_CHOICES_SETTING = 'search.choices_k'
TOOL_FIND_AMBIGUOUS_MARGIN_DEFAULT = 1.5
TOOL_FIND_CHOICES_K_DEFAULT = 3
# The link window after a shown search: minutes and observed tool calls, both defaulted.
TOOL_FIND_CHOICES_LINK_MINUTES_SETTING = 'search.choice_link_minutes'
TOOL_FIND_CHOICES_LINK_CALLS_SETTING = 'search.choice_link_calls'
TOOL_FIND_CHOICES_LINK_MINUTES_DEFAULT = 15
TOOL_FIND_CHOICES_LINK_CALLS_DEFAULT = 5
# The instruction the agent sees in `additionalContext` after the numbered choices.
TOOL_FIND_CHOICES_INSTRUCTION = 'pick one of these and run it, or reply that none fits'
# The journal kind of a choice outcome (chosen:<tool> | none_fit | used_after_pick), linked by
# `search_id`. `rank` (1-based), `picked_from_list` and `rank_1` are optional new fields.
TOOL_FIND_CHOICE_JOURNAL_KIND = 'find.choice'
TOOL_FIND_CHOICE_USED_AFTER_PICK = 'used_after_pick'
# The pending and link-window state file prefixes in the show-journal directory.
TOOL_FIND_CHOICES_PENDING_PREFIX = 'pending-'
TOOL_FIND_CHOICES_LINK_PREFIX = 'link-'
TOOL_FIND_CHOICES_PENDING_ENV = 'TOOL_FIND_JOURNAL_FILE'


def tool_find_choices_limits():
    """The effective `(ambiguous_margin, choices_k)`: env over setting over default.

    Search: choice settings, ambiguous margin value, how many choices to show

    A malformed value falls back to the default; the reader never raises for a bad knob.
    """
    from clacoto_tools.config_.config_setting import config_setting_get

    try:
        margin = float(config_setting_get(TOOL_FIND_AMBIGUOUS_SETTING))
    except (TypeError, ValueError):
        margin = TOOL_FIND_AMBIGUOUS_MARGIN_DEFAULT
    try:
        count = int(config_setting_get(TOOL_FIND_CHOICES_SETTING))
    except (TypeError, ValueError):
        count = TOOL_FIND_CHOICES_K_DEFAULT
    return max(0.0, margin), max(1, count)


def tool_find_choices_link_limits():
    """The effective `(link_minutes, link_calls)`: env over setting over default.

    Search: choice link window settings, link minutes and tool calls, search stays open window

    The window opens at the shown search and ends at the next find of the session, after this
    many minutes, or after this many observed tool calls (a call that links counts too).
    """
    from clacoto_tools.config_.config_setting import config_setting_get

    try:
        minutes = float(config_setting_get(TOOL_FIND_CHOICES_LINK_MINUTES_SETTING))
    except (TypeError, ValueError):
        minutes = TOOL_FIND_CHOICES_LINK_MINUTES_DEFAULT
    try:
        calls = int(config_setting_get(TOOL_FIND_CHOICES_LINK_CALLS_SETTING))
    except (TypeError, ValueError):
        calls = TOOL_FIND_CHOICES_LINK_CALLS_DEFAULT
    return max(0.0, minutes), max(0, calls)


def tool_find_choices_plan(query: str, found: list, verdict: str | None = None,
                           k: int | None = None, margin: float | None = None) -> dict:
    """The numbered choices for a weak or ambiguous search; empty when the search is confident.

    Search: choose top candidates, weak search choices, ambiguous top margin, numbered run lines

    The verdict comes from the one confidence floor (`tool_find_score_confidence`) when the caller
    did not pass it. A result is ambiguous when a runner-up exists and the top's weight is below
    `margin` times the runner-up's; the default margin is a lead ratio of 1.5. Below the weak
    floor (verdict `none`) the hook says "not found" and names only the closest tool, so no
    choices are offered there; the weak band and an ambiguous confident top get the choices.

    Returns:
        dict: `{'choices': [...], 'shown': [...], 'ambiguous': bool, 'verdict': str}`.
        `choices` is the agent's numbered rerank list (unchanged: only weak or ambiguous);
        `shown` is the human hint's candidate rows — the same choices when the agent reranks,
        the top hit alone when the search is confident, and none when it is not found.
    """
    rows = [row for row in (found or [])
            if isinstance(row, dict) and str(row.get('kind') or '') != 'memory']
    limit_default, count_default = tool_find_choices_limits()
    count = count_default if k is None else max(1, int(k))
    limit = limit_default if margin is None else max(0.0, float(margin))
    if verdict is None:
        from clacoto.tool_.tool_find_score import (tool_find_score_confidence,
                                                   tool_find_score_query_groups)
        verdict, _weight = tool_find_score_confidence(
            rows, words=len(tool_find_score_query_groups(str(query or ''))))
    verdict = str(verdict or ('confident' if rows else 'none'))
    if not rows:
        return {'choices': [], 'shown': [], 'ambiguous': False, 'verdict': verdict}
    top = _weight_of(rows[0])
    second = _weight_of(rows[1]) if len(rows) > 1 else 0.0
    ambiguous = bool(len(rows) > 1 and top > 0 and second > 0 and top < limit * second)
    if verdict == 'none':
        return {'choices': [], 'shown': [], 'ambiguous': ambiguous, 'verdict': verdict}
    if verdict == 'confident' and not ambiguous:
        return {'choices': [], 'shown': [_choice_of(rows[0])],
                'ambiguous': False, 'verdict': verdict}
    choices = [_choice_of(row) for row in rows[:count]]
    return {'choices': choices, 'shown': list(choices),
            'ambiguous': ambiguous, 'verdict': verdict}


def tool_find_choices_lines(choices: list, advice: bool = True) -> list:
    """The numbered choice lines and the instruction: the compact block the agent reads.

    Search: numbered choices text, choice line with description and run line, choice instruction

    Args:
        choices: choice dicts (`name`, `label`, `summary`, `run`).
        advice: append the short instruction after the numbered lines.
    """
    lines = []
    for number, choice in enumerate(choices or [], 1):
        choice = choice if isinstance(choice, dict) else {}
        label = str(choice.get('label') or choice.get('name') or choice.get('tool') or '')
        summary = ' '.join(str(choice.get('summary') or '').split())
        run = str(choice.get('run') or '')
        parts = [f'{number}. {label}'.rstrip()]
        if summary:
            parts.append(f'— {summary}')
        if run:
            parts.append(f'— run: {run}')
        lines.append(' '.join(parts))
    if lines and advice:
        lines.append(TOOL_FIND_CHOICES_INSTRUCTION)
    return lines


def tool_find_choices_context(choices: list) -> str:
    """The `additionalContext` block for the agent: numbered choices plus the instruction.

    Search: additional context choice block, numbered choices for the agent, choice instruction.
    """
    return '\n'.join(tool_find_choices_lines(choices, advice=True))


def tool_find_choices_pending_load(session: str):
    """The pending choice state of a session; None — there is none.

    Search: load pending search choice, pending choice state of a session, link next tool call.
    """
    try:
        return json.loads(_pending_path(session).read_text(encoding='utf-8'))
    except (OSError, ValueError, TypeError):
        return None


def tool_find_choices_pending_clear(session: str) -> None:
    """Drop the pending state of a session; failure-soft.

    Search: clear pending search choice, drop pending choice state, finish search decision.
    """
    try:
        _pending_path(session).unlink()
    except OSError:
        pass


def tool_find_choices_record_choices(record: dict) -> list:
    """The choices of one search journal record: flat-level and per-step, deduplicated by tool.

    Search: choices of a search record, deduplicate numbered choices, record choice list.
    """
    record = record if isinstance(record, dict) else {}
    out, seen = [], set()
    candidates = list(record.get('choices') or [])
    for step in record.get('steps') or []:
        if isinstance(step, dict):
            candidates.extend(step.get('choices') or [])
    for choice in candidates:
        if not isinstance(choice, dict):
            continue
        key = str(choice.get('tool') or choice.get('name') or choice.get('label') or '')
        if not key or key in seen:
            continue
        seen.add(key)
        out.append(choice)
    return out


def tool_find_choices_pending_save(session: str, record: dict) -> bool:
    """Remember which search showed choices, so the next tool call can be linked to its id.

    Search: save pending search choices, remember shown choices, link next tool call to search

    An older pending search of the same session is closed as `none_fit` before the new state is
    written: a new search is a new decision, and the old candidates were not used. A new find
    also ends the previous search's link window, even when the new search shows no choices.
    A check of the search itself (`--probe`) waits for no tool, so it is never remembered.
    """
    choices = [] if record.get('synthetic') else tool_find_choices_record_choices(record)
    old = tool_find_choices_pending_load(session)
    tool_find_choices_link_clear(session)
    if not choices:
        if old:
            tool_find_choices_close(session, old, keep_link=False)
        return False
    if old and str(old.get('search_id') or '') != str(record.get('search_id') or ''):
        tool_find_choices_close(session, old, keep_link=False)
    state = {'search_id': str(record.get('search_id') or ''),
             'query': str(record.get('query') or ''),
             'cwd': str(record.get('cwd') or ''),
             'choices': choices,
             't': record.get('t') if record.get('t') is not None else time.time(),
             'calls': 0}
    chain_id = str(record.get('chain_id') or '')
    if chain_id:
        state['chain_id'] = chain_id
        state['steps'] = _pending_chain_steps(record, chain_id)
    try:
        return _choice_state_write(_pending_path(session), state)
    except OSError:
        return False


def tool_find_choices_capture(session: str, names: list) -> str:
    """Resolve the pending or still-open search choice from the names a Bash call ran or imported.

    Search: capture chosen tool, chosen outcome linked to search, mechanical choice capture,
    used after pick, later tool run links offered candidate

    A pending choice closes on its first matching call as `chosen:<tool>`. A search already
    closed as `none_fit` stays open for a bounded window (same session, next find, N minutes or
    M tool calls): a later matching call writes `used_after_pick`, with the 1-based candidate
    rank, and overrides the earlier `none_fit` in the readers.

    Returns:
        str: the recorded outcome (`chosen:<tool>` or `used_after_pick`) or '' when nothing
        matched / no pending or link state.
    """
    pending = tool_find_choices_pending_load(session)
    if pending:
        if not _choice_window_open(pending):
            tool_find_choices_close(session, pending, keep_link=False)
            return ''
        for name in names or []:
            for choice in pending.get('choices') or []:
                if not isinstance(choice, dict) or not _choice_matches(choice, str(name or '')):
                    continue
                rank = _choice_rank(pending.get('choices') or [], str(name or ''))
                label = str(choice.get('tool') or choice.get('name') or '')
                outcome = f'chosen:{label}'
                _journal_outcome(pending, outcome, choice, session, rank=rank,
                                 run_name=str(name or ''), run_t=time.time(),
                                 via='next_tool_call', picked_from_list=True,
                                 rank_1=rank == 1)
                tool_find_choices_pending_clear(session)
                tool_find_choices_link_clear(session)
                _learn_chosen(pending, choice, session)
                return outcome
        used = _choice_calls(pending) + 1
        _, max_calls = tool_find_choices_link_limits()
        if used >= max_calls:
            tool_find_choices_close(session, pending, keep_link=False)
            return ''
        pending['calls'] = used
        _choice_state_write(_pending_path(session), pending)
        return ''
    link = tool_find_choices_link_load(session)
    if not link:
        return ''
    if not _choice_window_open(link):
        tool_find_choices_link_clear(session)
        return ''
    for name in names or []:
        for choice in link.get('choices') or []:
            if not isinstance(choice, dict) or not _choice_matches(choice, str(name or '')):
                continue
            rank = _choice_rank(link.get('choices') or [], str(name or ''))
            outcome = TOOL_FIND_CHOICE_USED_AFTER_PICK
            note = (f'earlier none_fit overridden: later tool.run {name} matched '
                    f'listed choice {rank}')
            _journal_outcome(link, outcome, choice, session, rank=rank,
                             run_name=str(name or ''), run_t=time.time(),
                             via='later_tool_run', picked_from_list=True,
                             rank_1=rank == 1, note=note, overrides='none_fit')
            tool_find_choices_link_clear(session)
            _learn_chosen(link, choice, session)
            return outcome
    used = _choice_calls(link) + 1
    _, max_calls = tool_find_choices_link_limits()
    if used >= max_calls:
        tool_find_choices_link_clear(session)
        return ''
    link['calls'] = used
    _choice_state_write(_link_path(session), link)
    return ''


def tool_find_choices_close(session: str, pending: dict | None = None,
                            keep_link: bool = True) -> str:
    """Close a pending choice as `none_fit` when no listed tool was used before Stop.

    Search: none fit outcome, chosen tool not used, search choice miss signal

    The search keeps a bounded link window after the miss unless `keep_link` is false (a new
    find, an expired pending or a consumed call limit); a later run of an offered candidate
    links as `used_after_pick` while that window is open.

    Returns:
        str: `'none_fit'` when a pending search was closed, '' when there was none.
    """
    pending = pending or tool_find_choices_pending_load(session)
    if not pending:
        return ''
    _journal_outcome(pending, 'none_fit', None, session)
    tool_find_choices_pending_clear(session)
    if keep_link:
        link = dict(pending)
        link['closed_t'] = time.time()
        _choice_state_write(_link_path(session), link)
    else:
        tool_find_choices_link_clear(session)
    try:
        from clacoto.tool_.tool_missing import tool_missing_add
        _close_miss_add(tool_missing_add, session, pending)
    except Exception:                                      # noqa: BLE001 — miss is a hint, never a check
        pass
    return 'none_fit'


def tool_find_choices_link_load(session: str) -> dict | None:
    """Load the post-miss link window state of one session; failure-soft.

    Search: load choice link window state, pending post-miss choices, link session window
    """
    try:
        path = _link_path(session)
        if not path.is_file():
            return None
        data = json.loads(path.read_text(encoding='utf-8'))
        return data if isinstance(data, dict) else None
    except Exception:                                      # noqa: BLE001
        return None


def tool_find_choices_link_clear(session: str) -> None:
    """Drop a session's post-miss link window; a missing file is fine.

    Search: clear choice link window state, drop post-miss choices, end link session window
    """
    try:
        _link_path(session).unlink(missing_ok=True)
    except OSError:
        pass



def tool_find_choices_journal_outcomes(journal: list) -> dict:
    """The public effective choice outcomes of a unified journal, keyed by `search_id`.

    Search: read effective choice outcomes, find choice outcome model, used after pick window

    `find.choice` events are read as written (old events without rank fields still parse). A
    latest `none_fit` is overlaid with `used_after_pick` when a later same-session `tool.run`
    names one of the shown candidates (or a tool whose module matches) inside the bounded link
    window: until the next find of the session, `search.choice_link_minutes` minutes, or
    `search.choice_link_calls` tool calls. Readers use these public fields instead of the
    pending/link state files.
    """
    events = []
    for index, event in enumerate(journal or []):
        if not isinstance(event, dict):
            continue
        try:
            t = float(event.get('t') or 0)
        except (TypeError, ValueError):
            t = 0.0
        events.append((t, index, event))
    events.sort(key=lambda row: (row[0], row[1]))
    shows, shows_by_query, choices_by_id, find_times, runs = {}, {}, {}, {}, {}
    for t, index, event in events:
        kind = str(event.get('kind') or '')
        payload = event.get('payload') if isinstance(event.get('payload'), dict) else {}
        session = str(event.get('session') or payload.get('session') or '')
        if kind == 'find.show':
            query = str(payload.get('query') or '')
            search_id = str(payload.get('search_id') or event.get('search_id') or '')
            if not search_id:
                search_id = f'{session}:{query}'
            choices = tool_find_choices_record_choices(payload)
            show = {
                'search_id': search_id,
                'query': query,
                'session': session,
                'cwd': str(event.get('cwd') or payload.get('cwd') or ''),
                'project': str(event.get('project') or ''),
                't': t,
                'choices': choices,
            }
            shows[search_id] = show
            shows_by_query[(session, query)] = show
            find_times.setdefault(session, []).append(t)
        elif kind == 'tool.find':
            find_times.setdefault(session, []).append(t)
        elif kind == 'find.choice':
            query = str(payload.get('query') or '')
            search_id = str(payload.get('search_id') or event.get('search_id') or '')
            if not search_id:
                search_id = f'{session}:{query}'
            choices_by_id.setdefault(search_id, []).append((t, index, event, payload))
        elif kind == 'tool.run':
            run_name = str(payload.get('name') or payload.get('module') or '')
            runs.setdefault(session, []).append((t, index, run_name, event, payload))
    outcomes = {}
    for search_id, rows in choices_by_id.items():
        t, index, event, payload = rows[-1]
        session = str(event.get('session') or payload.get('session') or '')
        query = str(payload.get('query') or '')
        show = shows.get(search_id) or shows_by_query.get((session, query))
        outcome = str(payload.get('outcome') or '')
        if outcome == 'none_fit':
            linked = _choice_late_link(show, search_id, t, runs, find_times)
            if linked:
                outcomes[search_id] = linked
                continue
        record = _choice_outcome_record(event, payload, show, search_id)
        if not record.get('note') and outcome == 'used_after_pick' and any(
                str(row[3].get('outcome') or '') == 'none_fit' for row in rows[:-1]):
            record['note'] = ('earlier none_fit overridden: later tool.run matched '
                              'a listed choice')
        outcomes[search_id] = record
    return outcomes


def _choice_module(record: dict) -> str:
    """The module key of a finding: the canonical module address, else its where/name."""
    try:
        from clacoto.tool_.tool_usage import tool_usage_key
        module = tool_usage_key(record)
    except Exception:                                      # noqa: BLE001 — a choice must not stall the journal
        module = ''
    if module:
        return str(module)
    where = str(record.get('where') or '')
    if where.endswith('.py'):
        try:
            from clacoto.tool_.tool_catalog import tool_catalog_module_name
            return tool_catalog_module_name(where)
        except Exception:                                  # noqa: BLE001
            pass
    return str(record.get('module') or record.get('name') or '')


def _choice_run_line(record: dict, module: str) -> str:
    """The ready run line of a finding: the search's own line, else `cct <module>`."""
    run = str(record.get('run') or '').strip()
    if run:
        return run
    name = str(record.get('name') or '').strip()
    if module and (module != name or not name):
        return f'cct {module}'
    return f'cct {name}' if name else ''


def _choice_of(record: dict) -> dict:
    """One numbered choice from a finding: name, description, run line and numeric evidence.

    Search: choice with weight and confidence, candidate evidence fields, choice percent input.

    `weight`, `confidence` and `perfect_weight` ride along when the ranker counted them: the
    human hint prints each shown candidate's own confidence percent (`tool_find_score_percent`)
    instead of copying the top's number. A plain handcrafted finding without them keeps the
    old choice shape — the row then shows no bar and no percent.
    """
    record = record if isinstance(record, dict) else {}
    module = _choice_module(record)
    name = str(record.get('name') or module or '')
    summary = ' '.join(str(record.get('summary') or '').split())[:160]
    where = str(record.get('where') or '')
    label = f'{where}:{name}' if where and name and record.get('kind') == 'func' else name
    choice = {'name': name, 'label': label, 'tool': module or name,
              'where': where, 'summary': summary,
              'run': _choice_run_line(record, module)}
    origin = _choice_origin(record, module)
    if origin:
        choice['origin'] = origin
    choice.update(_choice_evidence(record))
    return choice


def _choice_origin(record: dict, module: str) -> str:
    """Whose the found tool is: `layer`, `extension`, `package` or `project`; '' when the finding has no root.

    The words are the ones of the statistics (`_tool_stats_origin_resolver`). The search labels a
    root by its last two folders, so an extension is known by the same label.
    """
    root = str(record.get('root') or '')
    if not root:
        return ''
    if record.get('layer') or module.startswith(('clacoto.', 'clacoto_tools.')):
        return 'layer'
    if re.match(r'lekalo14(_\w+)?(\.|$)', module):
        return 'package'
    try:
        from clacoto.tool_.tool_find_roots import tool_find_roots_extension_rows_cached
        extensions = {'/'.join(Path(one).parts[-2:]) for one, _name in tool_find_roots_extension_rows_cached()}
    except Exception:                                      # noqa: BLE001 — a label must not stall the search
        extensions = set()
    return 'extension' if root in extensions else 'project'


def _choice_evidence(record: dict) -> dict:
    """The numeric evidence of one finding: `weight`, `confidence` percent, `perfect_weight`."""
    out = {}
    for field in ('weight', 'confidence', 'perfect_weight'):
        try:
            value = float(record.get(field))
        except (AttributeError, TypeError, ValueError):
            continue
        out[field] = round(value, 3)
    return out


def _weight_of(record: dict) -> float:
    """The weight of a finding; no number — zero."""
    try:
        return float(record.get('weight') or 0.0)
    except (TypeError, ValueError):
        return 0.0


def _pending_dir() -> Path:
    """The directory of the pending choice files: the show journal's own folder.

    The pending override env IS the journal file env (`TOOL_FIND_CHOICES_PENDING_ENV` =
    `TOOL_FIND_JOURNAL_FILE`), so the journal's one folder rule answers for both.
    """
    from clacoto.tool_.tool_find_journal import tool_find_journal_dir
    return tool_find_journal_dir()


def _pending_path(session: str) -> Path:
    name = re.sub(r'[^A-Za-z0-9_.-]', '_', str(session or '')) or 'console'
    return _pending_dir() / f'{TOOL_FIND_CHOICES_PENDING_PREFIX}{name}.json'


def _link_path(session: str) -> Path:
    name = re.sub(r'[^A-Za-z0-9_.-]', '_', str(session or '')) or 'console'
    return _pending_dir() / f'{TOOL_FIND_CHOICES_LINK_PREFIX}{name}.json'


def _choice_state_write(path: Path, state: dict) -> bool:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(state, ensure_ascii=False), encoding='utf-8')
    return True


def _choice_calls(state: dict) -> int:
    try:
        return max(0, int(state.get('calls') or 0))
    except (TypeError, ValueError):
        return 0


def _choice_window_open(state: dict, now: float | None = None) -> bool:
    """Whether the bounded link window is still open for the next observed tool call."""
    minutes, max_calls = tool_find_choices_link_limits()
    now = time.time() if now is None else now
    try:
        started = float(state.get('t') or 0)
    except (TypeError, ValueError):
        started = 0.0
    if started and minutes >= 0 and now - started > minutes * 60:
        return False
    return _choice_calls(state) < max_calls


def _choice_key(name: str) -> str:
    """One comparison form of a module/function name: layer prefix folded, alias path folded."""
    text = str(name or '').strip()[:200]
    if not text:
        return ''
    text = text.split(':', 1)[0]
    try:
        from clacoto.tool_.tool_usage import tool_usage_name_key
        text = tool_usage_name_key(text)
    except Exception:                                      # noqa: BLE001
        pass
    try:
        from clacoto.clacoto.clacoto_alias_path import clacoto_alias_path_module_alias
        text = clacoto_alias_path_module_alias(text)
    except Exception:                                      # noqa: BLE001
        pass
    return text


def _choice_rank(choices, name: str) -> int:
    """The 1-based rank of the offered candidate a run name names; 0 when none matches."""
    for rank, choice in enumerate(choices or [], 1):
        if isinstance(choice, dict) and _choice_matches(choice, name):
            return rank
    return 0


def _choice_matches(choice: dict, name: str) -> bool:
    """Whether a run/import name names the listed choice (module, function or where)."""
    wanted = {_choice_key(str(choice.get(key) or ''))
              for key in ('tool', 'name', 'where', 'label')}
    wanted.discard('')
    got = _choice_key(name)
    if not got:
        return False
    if got in wanted:
        return True
    # A function run from its module (`cct module` while the choice names a function): the
    # module part of the choice address is enough.
    return any(key and (got == key.rsplit('.', 1)[-1] or got.endswith('.' + key.rsplit('.', 1)[-1]))
               for key in wanted)


def _journal_outcome(pending: dict, outcome: str, choice: dict | None, session: str,
                     *, rank: int = 0, run_name: str = '', run_t: float | None = None,
                     via: str = '', picked_from_list: bool | None = None,
                     rank_1: bool | None = None, note: str = '',
                     overrides: str = '') -> bool:
    """Append the linked outcome event to the unified journal; never throws."""
    try:
        from clacoto.clacoto.clacoto_journal import clacoto_journal_append
        choice = choice if isinstance(choice, dict) else {}
        payload = {'search_id': str(pending.get('search_id') or ''),
                   'query': str(pending.get('query') or ''),
                   'outcome': outcome,
                   'tool': str(choice.get('tool') or choice.get('name') or ''),
                   'name': str(choice.get('name') or ''),
                   'run': str(choice.get('run') or ''),
                   'cwd': str(pending.get('cwd') or '')}
        if rank:
            payload['rank'] = int(rank)
        if picked_from_list is not None:
            payload['picked_from_list'] = bool(picked_from_list)
        if rank_1 is not None:
            payload['rank_1'] = bool(rank_1)
        if run_name:
            payload['run_name'] = str(run_name)
        if run_t is not None:
            payload['run_t'] = float(run_t)
        if via:
            payload['via'] = str(via)
        if note:
            payload['note'] = str(note)
        if overrides:
            payload['overrides'] = str(overrides)
        return bool(clacoto_journal_append(TOOL_FIND_CHOICE_JOURNAL_KIND, payload,
                                           session=session, ts=time.time()))
    except Exception:                                      # noqa: BLE001 — a bookkeeping failure is silent
        return False


def _choice_outcome_record(event: dict, payload: dict, show: dict | None,
                           search_id: str) -> dict:
    """One normalized public outcome row from a `find.choice` event and its shown choices."""
    show = show or {}
    payload = payload if isinstance(payload, dict) else {}
    choices = show.get('choices') or []
    outcome = str(payload.get('outcome') or '')
    tool = str(payload.get('tool') or '')
    name = str(payload.get('name') or '')
    run = str(payload.get('run') or '')
    run_name = str(payload.get('run_name') or '')
    try:
        rank = int(payload.get('rank') or 0)
    except (TypeError, ValueError):
        rank = 0
    matched = {}
    if not rank:
        rank = _choice_rank(choices, run_name or tool or name)
    if rank:
        for index, choice in enumerate(choices, 1):
            if index == rank and isinstance(choice, dict):
                matched = choice
                break
    picked = payload.get('picked_from_list')
    if picked is None:
        picked = bool(outcome == TOOL_FIND_CHOICE_USED_AFTER_PICK
                      or outcome.startswith('chosen:') or rank)
    rank_1 = payload.get('rank_1')
    if rank_1 is None:
        rank_1 = rank == 1
    try:
        t = float(event.get('t') or 0)
    except (TypeError, ValueError):
        t = 0.0
    try:
        run_t = float(payload.get('run_t') or t)
    except (TypeError, ValueError):
        run_t = t
    return {
        'search_id': search_id,
        'query': str(payload.get('query') or show.get('query') or ''),
        'session': str(event.get('session') or show.get('session') or ''),
        'cwd': str(payload.get('cwd') or event.get('cwd') or show.get('cwd') or ''),
        'project': str(event.get('project') or show.get('project') or ''),
        'outcome': outcome,
        'tool': tool or str(matched.get('tool') or matched.get('name') or ''),
        'name': name or str(matched.get('name') or ''),
        'run': run or str(matched.get('run') or ''),
        'label': str(matched.get('label') or matched.get('name') or tool or name),
        'run_name': run_name,
        'run_t': run_t,
        'via': str(payload.get('via') or ''),
        'rank': rank,
        'picked_from_list': bool(picked),
        'rank_1': bool(rank_1),
        'note': str(payload.get('note') or ''),
        'overrides': str(payload.get('overrides') or ''),
        't': t,
        'choices': list(choices),
    }


def _choice_late_link(show: dict | None, search_id: str, latest_t: float,
                      runs, find_times) -> dict | None:
    """A later same-session tool.run linked to a shown choice inside the bounded window."""
    if not show or not show.get('choices'):
        return None
    session = str(show.get('session') or '')
    show_t = float(show.get('t') or 0)
    minutes, max_calls = tool_find_choices_link_limits()
    next_find = min((t for t in find_times.get(session, ()) if t > show_t), default=None)
    if next_find is not None and next_find <= latest_t:
        return None
    calls = 0
    for run_t, _index, run_name, run_event, run_payload in runs.get(session, ()):
        if run_t <= show_t:
            continue
        if next_find is not None and next_find <= run_t:
            break
        if minutes >= 0 and run_t - show_t > minutes * 60:
            break
        calls += 1
        if calls > max_calls:
            break
        if run_t <= latest_t:
            continue
        rank = _choice_rank(show.get('choices') or [], run_name)
        if not rank:
            continue
        choice = {}
        for index, item in enumerate(show.get('choices') or [], 1):
            if index == rank and isinstance(item, dict):
                choice = item
                break
        note = (f'earlier none_fit overridden: later tool.run {run_name} matched '
                f'listed choice {rank}')
        payload = {'search_id': search_id,
                   'query': show.get('query') or '',
                   'cwd': show.get('cwd') or run_event.get('cwd') or '',
                   'outcome': TOOL_FIND_CHOICE_USED_AFTER_PICK,
                   'tool': str(choice.get('tool') or choice.get('name') or ''),
                   'name': str(choice.get('name') or ''),
                   'run': str(choice.get('run') or ''),
                   'rank': rank,
                   'picked_from_list': True,
                   'rank_1': rank == 1,
                   'run_name': run_name,
                   'run_t': run_t,
                   'via': 'later_tool_run',
                   'note': note,
                   'overrides': 'none_fit'}
        return _choice_outcome_record(run_event, payload, show, search_id)
    return None



def _learn_chosen(pending: dict, choice: dict, session: str) -> str:
    """Write the trusted outcome memory for the chosen tool; failure-soft (returns intent id)."""
    query = str(pending.get('query') or '').strip()
    choice = choice if isinstance(choice, dict) else {}
    if not query:
        return ''
    module = str(choice.get('tool') or choice.get('name') or '').strip()
    if not module:
        return ''
    root = str(pending.get('cwd') or '').strip()
    try:
        from clacoto.tool_.outcome.outcome import outcome_confirm
        return outcome_confirm(query, module, root=root or None, query=query,
                               session=session, source='chosen')
    except Exception:                                      # noqa: BLE001 — memory is an improvement, not a check
        return ''


def _pending_chain_steps(record: dict, chain_id: str) -> list:
    """The compact steps of a chain record, kept for the per-step misses at `none_fit` close.

    Search: pending chain steps, remember searched steps for none fit misses, chain step state
    """
    out = []
    for position, step in enumerate(record.get('steps') or [], 1):
        if not isinstance(step, dict):
            continue
        text = str(step.get('text') or '')
        if not text:
            continue
        out.append({'text': text,
                    'verdict': str(step.get('verdict') or ''),
                    'lexical': step.get('lexical'),
                    'lexical_score': step.get('lexical_score'),
                    'confidence': step.get('confidence'),
                    'chain_id': str(step.get('chain_id') or chain_id),
                    'step_index': _step_index_of(step.get('step_index'), position),
                    'agent': bool(step.get('agent'))})
    return out


def _step_index_of(value, default: int) -> int:
    """A step index as an int; a missing or broken value keeps the caller's default."""
    try:
        return int(value or default)
    except (TypeError, ValueError):
        return default


def _close_miss_add(tool_missing_add, session: str, pending: dict) -> None:
    """Record the misses of a closed choice: the chain's searched steps, never the glued query.

    A flat search keeps its one query miss. A chain's `none` steps were already written when the
    show journal recorded them; the `weak` (or unclassified) searched steps are the misses this
    close adds, each with the chain id and its own index. Agent-work steps are never searched.
    """
    now = time.time()
    cwd = str(pending.get('cwd') or '')
    query = str(pending.get('query') or '')
    chain_id = str(pending.get('chain_id') or '')
    if not chain_id:
        tool_missing_add({'t': now, 'session': session, 'cwd': cwd, 'query': query,
                          'steps': [{'text': query, 'verdict': 'none', 'lexical': None}]})
        return
    steps = []
    for step in pending.get('steps') or []:
        if not isinstance(step, dict) or step.get('agent'):
            continue
        verdict = str(step.get('verdict') or '')
        if verdict in ('confident', 'none'):
            continue
        text = str(step.get('text') or '')
        if not text:
            continue
        steps.append({'text': text, 'verdict': 'none',
                      'lexical': step.get('lexical'),
                      'lexical_score': step.get('lexical_score'),
                      'confidence': step.get('confidence'),
                      'chain_id': str(step.get('chain_id') or chain_id),
                      'step_index': _step_index_of(step.get('step_index'), 0)})
    if steps:
        tool_missing_add({'t': now, 'session': session, 'cwd': cwd, 'query': query,
                          'steps': steps})
