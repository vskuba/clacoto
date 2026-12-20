"""The search choices: the agent is the reranker, the hook lists the candidates and learns the pick.

Search: search choices, agent chooses a tool, ambiguous search candidates, numbered choices,
chosen outcome, none fit miss, search choice memory.

The search no longer calls an external reranker. When the lexical result is weak (the one confidence
floor from `tool_find_score`) or ambiguous (the top and the runner-up are within
`search.ambiguous_margin` of each other), the hook lists the top `search.choices_k` candidates as
numbered choices, each with a one-line description and its ready run line, and tells the agent to
pick one or reply that none fits. The choice is captured mechanically on the next tool call (a
`cct <module>` or an import of the listed tool) into the journal as `find.choice` with
`outcome: chosen:<tool>` and the search id; a turn that ends without a listed tool gives
`outcome: none_fit` (a miss signal).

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
# The instruction the agent sees in `additionalContext` after the numbered choices.
TOOL_FIND_CHOICES_INSTRUCTION = 'pick one of these and run it, or reply that none fits'
# The journal kind of a choice outcome (chosen:<tool> | none_fit), linked by `search_id`.
TOOL_FIND_CHOICE_JOURNAL_KIND = 'find.choice'
# The pending state file prefix in the show-journal directory.
TOOL_FIND_CHOICES_PENDING_PREFIX = 'pending-'
TOOL_FIND_CHOICES_PENDING_ENV = 'TOOL_FIND_JOURNAL_FILE'


def tool_find_choices_limits():
    """The effective `(ambiguous_margin, choices_k)`: env over setting over default.

    Search: choice settings, ambiguous margin value, how many choices to show

    A malformed value falls back to the default; the reader never raises for a bad knob.
    """
    from clacoto.config_.config_setting import config_setting_get

    try:
        margin = float(config_setting_get(TOOL_FIND_AMBIGUOUS_SETTING,
                                          default=TOOL_FIND_AMBIGUOUS_MARGIN_DEFAULT))
    except (TypeError, ValueError):
        margin = TOOL_FIND_AMBIGUOUS_MARGIN_DEFAULT
    try:
        count = int(config_setting_get(TOOL_FIND_CHOICES_SETTING,
                                       default=TOOL_FIND_CHOICES_K_DEFAULT))
    except (TypeError, ValueError):
        count = TOOL_FIND_CHOICES_K_DEFAULT
    return max(0.0, margin), max(1, count)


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
        dict: `{'choices': [...], 'ambiguous': bool, 'verdict': str}`.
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
        return {'choices': [], 'ambiguous': False, 'verdict': verdict}
    top = _weight_of(rows[0])
    second = _weight_of(rows[1]) if len(rows) > 1 else 0.0
    ambiguous = bool(len(rows) > 1 and top > 0 and second > 0 and top < limit * second)
    if verdict == 'none':
        return {'choices': [], 'ambiguous': ambiguous, 'verdict': verdict}
    if verdict == 'confident' and not ambiguous:
        return {'choices': [], 'ambiguous': False, 'verdict': verdict}
    return {'choices': [_choice_of(row) for row in rows[:count]],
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
    written: a new search is a new decision, and the old candidates were not used.
    """
    choices = tool_find_choices_record_choices(record)
    if not choices:
        return False
    old = tool_find_choices_pending_load(session)
    if old and str(old.get('search_id') or '') != str(record.get('search_id') or ''):
        tool_find_choices_close(session, old)
    state = {'search_id': str(record.get('search_id') or ''),
             'query': str(record.get('query') or ''),
             'cwd': str(record.get('cwd') or ''),
             'choices': choices,
             't': record.get('t')}
    try:
        path = _pending_path(session)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(state, ensure_ascii=False), encoding='utf-8')
        return True
    except OSError:
        return False


def tool_find_choices_capture(session: str, names: list) -> str:
    """Resolve the pending search choice from the names a Bash call ran or imported.

    Search: capture chosen tool, chosen outcome linked to search, mechanical choice capture

    Returns:
        str: the recorded outcome (`chosen:<tool>`) or '' when nothing matched / no pending.
    """
    pending = tool_find_choices_pending_load(session)
    if not pending:
        return ''
    for name in names or []:
        for choice in pending.get('choices') or []:
            if not isinstance(choice, dict) or not _choice_matches(choice, str(name or '')):
                continue
            label = str(choice.get('tool') or choice.get('name') or '')
            outcome = f'chosen:{label}'
            _journal_outcome(pending, outcome, choice, session)
            tool_find_choices_pending_clear(session)
            _learn_chosen(pending, choice, session)
            return outcome
    return ''


def tool_find_choices_close(session: str, pending: dict | None = None) -> str:
    """Close a pending choice as `none_fit` when no listed tool was used before Stop.

    Search: none fit outcome, chosen tool not used, search choice miss signal

    Returns:
        str: `'none_fit'` when a pending search was closed, '' when there was none.
    """
    pending = pending or tool_find_choices_pending_load(session)
    if not pending:
        return ''
    _journal_outcome(pending, 'none_fit', None, session)
    tool_find_choices_pending_clear(session)
    try:
        from clacoto.tool_.tool_missing import tool_missing_add
        query = str(pending.get('query') or '')
        tool_missing_add({'t': time.time(), 'session': session,
                          'cwd': str(pending.get('cwd') or ''),
                          'query': query,
                          'steps': [{'text': query, 'verdict': 'none',
                                     'lexical': None}]})
    except Exception:                                      # noqa: BLE001 — miss is a hint, never a gate
        pass
    return 'none_fit'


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
    """One numbered choice from a finding: name, one-line description, ready run line."""
    record = record if isinstance(record, dict) else {}
    module = _choice_module(record)
    name = str(record.get('name') or module or '')
    summary = ' '.join(str(record.get('summary') or '').split())[:160]
    where = str(record.get('where') or '')
    label = f'{where}:{name}' if where and name and record.get('kind') == 'func' else name
    return {'name': name, 'label': label, 'tool': module or name,
            'where': where, 'summary': summary,
            'run': _choice_run_line(record, module)}


def _weight_of(record: dict) -> float:
    """The weight of a finding; no number — zero."""
    try:
        return float(record.get('weight') or 0.0)
    except (TypeError, ValueError):
        return 0.0


def _pending_dir() -> Path:
    """The directory of the pending choice files: beside the show journal in the environment."""
    override = os.environ.get(TOOL_FIND_CHOICES_PENDING_ENV)
    if override:
        return Path(override).parent
    from clacoto.tool_.tool_find_journal import TOOL_FIND_JOURNAL_DIR
    return Path(TOOL_FIND_JOURNAL_DIR)


def _pending_path(session: str) -> Path:
    name = re.sub(r'[^A-Za-z0-9_.-]', '_', str(session or '')) or 'console'
    return _pending_dir() / f'{TOOL_FIND_CHOICES_PENDING_PREFIX}{name}.json'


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


def _journal_outcome(pending: dict, outcome: str, choice: dict | None, session: str) -> bool:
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
        return bool(clacoto_journal_append(TOOL_FIND_CHOICE_JOURNAL_KIND, payload,
                                           session=session, ts=time.time()))
    except Exception:                                      # noqa: BLE001 — a bookkeeping failure is silent
        return False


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
        from clacoto.tool_.outcome.outcome import OutcomeRecord, outcome_phrase
        from clacoto.tool_.outcome.outcome_draft import outcome_draft_explicit
        from clacoto.tool_.outcome.outcome_store import outcome_store_dirs
        dirs = outcome_store_dirs(root or None)
        if dirs is None:
            return ''
        real_root = str(dirs[0])
        record = OutcomeRecord(outcome=outcome_phrase(query), kind='tool',
                               do=[f'cct {module}'], queries=[query])
        previous = os.getcwd()
        try:
            if root and Path(root).is_dir():
                os.chdir(root)
            return outcome_draft_explicit(real_root, query, record.to_dict(),
                                          source='chosen', session=session)
        finally:
            try:
                os.chdir(previous)
            except OSError:
                pass
    except Exception:                                      # noqa: BLE001 — memory is an improvement, not a gate
        return ''
