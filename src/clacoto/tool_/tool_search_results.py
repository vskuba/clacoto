"""The search results display cases: every search line a person can meet in the terminal.

The About reference reads this model: one frame per display kind, built from a real journal
record where one exists, otherwise from the search hook's own formatter (and its documented
shape when the hook is absent). The model never writes to the journal, never calls the search
and never copies a raw user path — the live example's cleaner scrubs each row before it leaves.

Search: search results reference cases, every search display in the terminal, found weak not
found weights, outcome memory, chain, source tags, by meaning, search first gate, rerank choices.
Documentation: tool_find_journal
"""
from __future__ import annotations

import time
from datetime import datetime

from clacoto.clacoto.clacoto_journal import clacoto_journal_load
from clacoto.tool_.tool_live_example import (_tool_live_example_clean,
                                             _tool_live_example_real,
                                             _tool_live_example_t,
                                             _tool_live_example_verdict,
                                             tool_live_example_chain)

_RERANK_FALLBACK = [
    {'tool': 'clacoto.deploy_.deploy_precheck', 'label': 'deploy_precheck_main',
     'summary': 'The CLI over the checks: `python -m clacoto.deploy_.deploy_precheck [root]`.',
     'run': 'python3 -m clacoto.deploy_.deploy_precheck'},
    {'tool': 'clacoto.deploy_.deploy_integrate', 'label': 'deploy_integrate',
     'summary': 'Run the whole integration loop over `repo`; the first failure stops it with a '
                'report.',
     'run': 'python3 -m clacoto.deploy_.deploy_integrate'},
    {'tool': 'clacoto.hook_.claude_hook.gate.claude_hook_gate_deploy', 'label': 'claude_hook_gate_deploy',
     'summary': "The gate's answer on the command about to run.",
     'run': 'python3 -m clacoto.hook_.claude_hook.gate.claude_hook_gate_deploy'},
]


def tool_search_results_cases(journal: list | None = None, now: float | None = None,
                              days: int = 30) -> dict:
    """The reference frames of the search output, one kind per case.

    Search: search results frames for about, all search terminal formats, search reference cases.

    Args:
        journal: journal envelopes; omitted — `clacoto_journal_load(days=days)`.
        now: the captured-at epoch; omitted — current time.
        days: the window for the live loads.

    Returns:
        `{'ok', 'captured', 'cases'}` — each case `{id, title, tag, state, when, rows, note}`.
        `rows` follow the terminal frame contract (`{kind, text, tone, indent}`); `state`
        is `works`, `partly` or `planned` for the capture the frame describes.
    """
    now = float(now if now is not None else time.time())
    captured = datetime.fromtimestamp(now).strftime('%d.%m.%Y')
    journal = list(journal if journal is not None else clacoto_journal_load(days=days))
    journal = [e for e in journal if isinstance(e, dict) and _tool_live_example_real(e)]
    shows = [e for e in journal if e.get('kind') == 'find.show']
    live = tool_live_example_chain(journal=journal, now=now, days=days)
    live_steps = {step.get('id'): step for step in live.get('steps') or []}
    cases = [
        _case_found(shows),
        _case_weak(shows),
        _case_not_found(),
        _case_memory(live_steps.get('memory') or {}, live_steps.get('hit') or {}),
        _case_chain(shows),
        _case_source_tags(),
        _case_more(journal),
        _case_semantic(),
        _case_hook_points(live_steps.get('search') or {}),
        _case_gate(),
        _case_rerank(live_steps.get('rerank') or {}, live_steps.get('outcome') or {}, shows),
        _case_none_fits(live_steps.get('rerank') or {}, journal),
    ]
    return {'ok': True, 'captured': captured, 'cases': cases}


# ── case builders ───────────────────────────────────────────────────────────────

def _case_found(shows):
    candidates = []
    for event in shows:
        payload = event.get('payload') or {}
        if payload.get('kind') == 'chain':
            continue
        for item in payload.get('steps') or []:
            confidence = item.get('confidence')
            stored = str(item.get('verdict') or '')
            if stored not in ('confident', 'weak', 'none'):
                stored = 'weak' if item.get('weak') else 'confident'
            verdict = _tool_live_example_verdict(confidence, stored)
            if verdict == 'confident' and item.get('lexical'):
                query = str(payload.get('query') or '')
                candidates.append((query, item, confidence, _tool_live_example_t(event)))
    if candidates:
        query, step, _confidence, _t = max(
            candidates, key=lambda row: (row[2] is not None, row[3]))
    else:
        query = 'capture a page screenshot'
        step = {'text': query, 'lexical': 'browser_capture_shot', 'lexical_score': 30.0,
                'confidence': 100.0, 'verdict': 'confident',
                'shown': [{'name': 'browser_capture_shot', 'summary': '',
                           'weight': 30.0, 'confidence': 100.0}]}
    rows = _hook_rows(_flat_record(query, step))
    return _case('found', 'FOUND — the top finding clears the confidence floor',
                 'PostToolUse:Bash', 'works',
                 'A TOOL SEARCH block with the FOUND label, the tool name and its own percent '
                 'confidence bar.',
                 rows,
                 note='The found floor is Settings → Search & memory '
                      '(`search.found_min_percent`, default 80).')


def _case_weak(shows):
    step = None
    query = ''
    for event in shows:
        payload = event.get('payload') or {}
        if payload.get('kind') == 'chain':
            continue
        for item in payload.get('steps') or []:
            confidence = item.get('confidence')
            stored = str(item.get('verdict') or '')
            if stored not in ('confident', 'weak', 'none'):
                stored = 'weak' if item.get('weak') else 'confident'
            verdict = _tool_live_example_verdict(confidence, stored)
            text = str(payload.get('query') or '')
            if verdict == 'weak' and confidence is not None and item.get('lexical') and len(text) <= 60:
                step, query = item, text
    if step is None:
        step = {'text': 'resolve git merge conflict markers', 'lexical': 'confluence_apm',
                'lexical_score': 10.0, 'confidence': 67.0, 'weak': True, 'verdict': 'weak',
                'shown': [{'name': 'confluence_apm', 'summary': 'Search a knowledge base.',
                           'weight': 10.0, 'confidence': 67.0}]}
        query = 'resolve git merge conflict markers'
    rows = _hook_rows(_flat_record(query, step))
    return _case('weak', 'NOT SURE — a candidate, not an answer', 'PostToolUse:Bash', 'works',
                 'The NOT SURE label replaces FOUND below the found floor; the row keeps its own '
                 'percent confidence and yellow bar.',
                 rows, note='The weak floor is Settings → Search & memory '
                      '(`search.weak_min_percent`, default 50).')


def _case_not_found():
    step = {'text': 'headless chrome screenshot of a page with console errors',
            'lexical': 'browser_capture_shot', 'confidence': 35.0, 'verdict': 'none'}
    rows = _hook_rows(_flat_record(step['text'], step))
    return _case('not-found', 'NOT FOUND — below the weak floor', 'PostToolUse:Bash', 'works',
                 'Below the weak floor the block is NOT FOUND with no rows under it, so the '
                 'miss is measurable without offering a candidate.',
                 rows,
                 note='The floors are set at Settings → Search & memory '
                      '(`search.found_min_percent`, default 80; `search.weak_min_percent`, '
                      'default 50).')


def _case_memory(memory, hit):
    rows = []
    note = 'A trusted record answers first; a draft alone shows only a dim prior-attempt line.'
    kind = str(memory.get('outcome_kind') or '')
    outcome = str(memory.get('outcome') or '')
    if memory.get('draft') and outcome:
        rows.append({'kind': 'out', 'tone': 'muted',
                     'text': f'prior attempt (draft): {outcome} ({kind or "own-code"})'})
        rows.append({'kind': 'out', 'text': f'Outcome: {outcome}'})
        rows.append({'kind': 'out', 'text': f'Kind:    {kind or "own-code"}'})
        note = 'A draft never counts as answered; the landed memory loop keeps it as prior attempt.'
    elif outcome:
        if kind in ('own-code', 'shell'):
            do = (memory.get('do') or [outcome])[0]
            rows.append({'kind': 'out', 'tone': 'good',
                         'text': f'solved by hand before: {do}'})
        else:
            tool = (memory.get('tool') or memory.get('do') or [outcome])[0]
            rows.append({'kind': 'out', 'tone': 'good',
                         'text': f'from memory: {tool} ✓'})
        rows.append({'kind': 'out', 'text': f'Outcome: {outcome}'})
        rows.append({'kind': 'out', 'text': f'Kind:    {kind or "own-code"}'})
    if hit.get('memory') and str(hit.get('memory')) not in ('', 'none'):
        wording = 'The same wording' if hit.get('same_query') else 'A later wording'
        note = (f"{wording} reaches the same intent with memory `{hit.get('memory')}`; "
                f"the learned block prints above the normal ranking.")
    elif hit.get('verdict') == 'confident':
        note = ('The later search in this chain was found by tool ranking, not answered from '
                'memory; its memory flag is `none`.')
    return _case('memory', 'Memory — trusted answer or prior attempt', 'PostToolUse:Bash', 'works',
                 'A trusted outcome answers first; a draft stays a prior attempt and never counts.',
                 rows, note)


def _case_chain(shows):
    payload = None
    for event in shows:
        candidate = event.get('payload') or {}
        if candidate.get('kind') == 'chain' and len(candidate.get('steps') or []) > 1:
            payload = candidate
    if payload is None:
        payload = {'kind': 'chain', 'query': 'ship a feature branch to dev and staging via '
                                             'pull requests',
                   'steps': [
                       {'text': 'ship a feature branch to dev', 'lexical': 'release_land',
                        'lexical_score': 10.0, 'confidence': 91.0, 'verdict': 'confident',
                        'shown': [{'name': 'release_land', 'summary': '',
                                   'weight': 10.0, 'confidence': 91.0}]},
                       {'text': 'staging via pull requests', 'lexical': 'jira_api_issue_branches',
                        'lexical_score': 10.0, 'confidence': 61.0, 'verdict': 'weak',
                        'shown': [{'name': 'jira_api_issue_branches', 'summary': '',
                                   'weight': 10.0, 'confidence': 61.0}]}]}
    query = str(payload.get('query') or '')
    record = {'kind': 'chain', 'query': query,
              'steps': [dict(step) for step in payload.get('steps') or []]}
    rows = _hook_rows(record)
    return _case('chain', 'Multi-step chain — one block per step', 'PostToolUse:Bash',
                 'works', 'A task of several actions prints one TOOL SEARCH block per step, '
                          'each with its own label and row; run it with `cct tool_.tool_find_steps`.',
                 rows)


def _case_source_tags():
    from clacoto.tool_.tool_find import _head
    rows = [{'kind': 'meta',
             'text': 'Search roots: [<project>/.clacoto/tools], [<plugin>/scripts], [clacoto]'}]
    records = [
        {'kind': 'func', 'where': 'provider_/provider_job.py', 'name': 'provider_job_run',
         'root': '<project>/.clacoto/tools'},
        {'kind': 'func', 'where': 'scripts/clacoto/dsh_wait.py', 'name': 'dsh_wait_park',
         'root': '<plugin>/scripts'},
        {'kind': 'func', 'where': 'src/clacoto/deploy_/deploy_precheck.py',
         'name': 'deploy_precheck_main', 'root': 'clacoto'},
    ]
    for record in records:
        rows.append({'kind': 'out', 'text': _head(record)})
    return _case('source-tags', 'Source tags — project, plugin and layer roots', 'PostToolUse:Bash',
                 'works', 'Every finding carries the root it came from; the header names every '
                          'root the search really walked.', rows)


def _case_more(journal):
    found = 0
    for event in journal:
        if event.get('kind') != 'tool.find':
            continue
        payload = event.get('payload') or {}
        try:
            found = max(found, int(payload.get('n') or len(payload.get('hits') or [])))
        except (TypeError, ValueError):
            found = max(found, len(payload.get('hits') or []))
    rest = max(found - 3, 4)
    return _case('more', 'More results — `--all`', 'PostToolUse:Bash', 'works',
                 'The short card shows the top findings; the rest are one honest counter.',
                 [{'kind': 'out', 'text': f'  {rest} more — `--all`', 'tone': 'muted'}])


def _case_semantic():
    return _case('by-meaning', 'By meaning — `--sem`', 'PostToolUse:Bash', 'works',
                 'On a confident lexical card the top-up is not run and one line names the flag; '
                 '`--sem` replaces the hint with the `by meaning:` block.',
                 [{'kind': 'out', 'text': '  by meaning — `--sem`', 'tone': 'muted'},
                  {'kind': 'out', 'text': '  by meaning:', 'tone': 'muted'}],
                 note='The block lists up to three project and two shared-layer hits with '
                      'their cosine and a description line.')


def _case_hook_points(search):
    step = {
        'text': str(search.get('query') or 'precheck'),
        'lexical': str(search.get('tool') or 'deploy_precheck_main').rsplit('.', 1)[-1],
        'confidence': search.get('confidence'), 'verdict': search.get('verdict') or 'none'}
    rows = [{'kind': 'meta', 'text': 'UserPromptSubmit — the prompt is searched before the agent starts'}]
    rows.extend(_hook_rows(_flat_record(step['text'], step)))
    rows.append({'kind': 'meta', 'text': 'PostToolUse:Bash — after the agent runs cct find'})
    rows.extend(_hook_rows(_flat_record(step['text'], step)))
    return _case('hook-points', 'UserPromptSubmit vs PostToolUse:Bash', 'Hook events', 'partly',
                 'The same TOOL SEARCH block shows at the hook point that saw the search; the Bash '
                 'point is live today, the prompt-time point lands with the prompt search.',
                 rows)


def _case_gate():
    rows = [
        {'kind': 'out',
         'text': 'Cancelled by the "search first" gate: the move touches code, and in '
                 'the last hour'},
        {'kind': 'out',
         'text': 'the session did not ask the tool search (the CLAUDE.md rule, "0 searches").'},
        {'kind': 'out', 'text': ''},
        {'kind': 'out', 'text': 'Ask in words what you do, — and repeat the call:'},
        {'kind': 'out',
         'text': '    cct find "…"                     # the project and the common layer at once'},
        {'kind': 'out',
         'text': '    cct tool_.tool_find_steps "step, then step; otherwise step"   '
                 '# a task of several actions'},
    ]
    return _case('gate', 'Search-first gate — the call is held until the search', 'PreToolUse', 'works',
                 'A code write or a foreign-machine command is cancelled while the session has '
                 'not searched in the last hour; the block tells the agent how to pass.',
                 rows)


def _real_captured_choices(shows):
    """The newest real search frame carrying captured choices, if the hook journals them."""
    for event in reversed(shows):
        payload = event.get('payload') or {}
        steps = [step for step in (payload.get('steps') or []) if isinstance(step, dict)]
        choices = payload.get('choices') or (steps[0].get('choices') if steps else None) or []
        if choices:
            return str(payload.get('query') or ''), choices
    return '', []


def _case_rerank(rerank, outcome, shows):
    live_choices = rerank.get('choices') or []
    live_state = rerank.get('state')
    query, real_choices = _real_captured_choices(shows)
    captured = bool(real_choices)
    if live_state == 'works' and live_choices:
        choices = live_choices
        state = 'works'
        query = str(rerank.get('query') or '')
    elif captured:
        choices = real_choices
        state = 'works'
    else:
        choices = live_choices or _RERANK_FALLBACK
        state = 'planned'
    intro = ('The search is weak or ambiguous — the hook prints the top candidates as '
             'numbered choices.')
    rows = [{'kind': 'meta', 'text': intro}]
    if query:
        rows.append({'kind': 'meta', 'text': f'Search: "{_tool_live_example_clean(query)}"'})
    for index, choice in enumerate(choices, 1):
        label = choice.get('label') or choice.get('tool') or ''
        summary = choice.get('summary') or ''
        rows.append({'kind': 'out',
                     'text': f'{index}. {label}' + (f' — {summary}' if summary else '')})
        if choice.get('run'):
            rows.append({'kind': 'out', 'text': f'   run: {choice.get("run")}', 'indent': 1,
                         'tone': 'muted'})
    rows.append({'kind': 'out', 'text': 'Pick one, or say none fits.'})
    if state == 'works' and live_state == 'works':
        outcome_name = str(outcome.get('outcome') or '')
        if outcome_name == 'none_fit':
            rows.append({'kind': 'prompt', 'text': 'none fits'})
            rows.append({'kind': 'out',
                         'text': 'Outcome: none_fit — captured from the agent’s next tool call',
                         'tone': 'warn'})
        elif outcome_name == 'used_after_pick':
            chosen = outcome.get('tool') or ''
            if chosen:
                rows.append({'kind': 'prompt', 'text': str(chosen)})
            rank = int(outcome.get('rank') or 0)
            text = ('Outcome: used_after_pick — a later tool.run matched a listed choice'
                    + (f' at rank {rank}' if rank else ''))
            rows.append({'kind': 'out', 'text': text, 'tone': 'good'})
        else:
            chosen = outcome.get('tool') or (
                (choices[0].get('tool') or choices[0].get('label')) if not live_choices else '')
            if chosen:
                rows.append({'kind': 'prompt', 'text': str(chosen)})
                if outcome.get('state') == 'works':
                    rows.append({'kind': 'out',
                                 'text': 'Outcome: chosen — captured from the agent’s next '
                                         'tool call',
                                 'tone': 'good'})
                else:
                    rows.append({'kind': 'out',
                                 'text': 'Outcome: chosen — planned until the agent’s next '
                                         'tool call',
                                 'tone': 'muted'})
        if outcome.get('note'):
            rows.append({'kind': 'out', 'text': str(outcome.get('note')), 'tone': 'warn'})
    elif state == 'planned':
        chosen = outcome.get('tool') or (
            (choices[0].get('tool') or choices[0].get('label')) if choices else '')
        if chosen:
            rows.append({'kind': 'prompt', 'text': str(chosen)})
            rows.append({'kind': 'out',
                         'text': 'Outcome: chosen — planned until the agent’s next tool call',
                         'tone': 'muted'})
    note = ('The agent’s pick is its next tool call; the hook captures `chosen` or `none_fit`.')
    if state == 'works' and live_state != 'works':
        note = ('Real captured choices from the newest search frame; the agent’s pick comes from '
                'its next tool call.')
    return _case('rerank', 'Rerank — choices for the agent', 'Rerank', state,
                 'The hook prints the top candidates as numbered choices; the agent picks one '
                 'in its next step, with no extra model call.', rows, note)


def _case_none_fits(rerank, journal):
    try:
        from clacoto.tool_.tool_find_choices import tool_find_choices_journal_outcomes
        outcomes = tool_find_choices_journal_outcomes(journal)
    except Exception:                                       # noqa: BLE001 — a case must not break
        outcomes = {}
    real = next((row for row in outcomes.values()
                 if str(row.get('outcome') or '') == 'none_fit'), None)
    if real is not None:
        rows = [{'kind': 'meta', 'text': 'No candidate fits the task.'},
                {'kind': 'out', 'text': 'Pick one, or say none fits.'},
                {'kind': 'prompt', 'text': 'none fits'},
                {'kind': 'out',
                 'text': 'Outcome: none_fit — captured from the agent’s next tool call',
                 'tone': 'warn'}]
        return _case('none-fits', 'Rerank — none fits', 'Rerank', 'works',
                     'The agent says none fits instead of forcing a candidate; the outcome is '
                     'captured as `none_fit` and goes to outcome memory.', rows)
    rows = [{'kind': 'meta', 'text': 'No candidate fits the task.'},
            {'kind': 'out', 'text': 'Pick one, or say none fits.'},
            {'kind': 'prompt', 'text': 'none fits'},
            {'kind': 'out',
             'text': 'Outcome: none_fit — planned until the agent’s next tool call',
             'tone': 'muted'}]
    state = 'works' if rerank.get('state') == 'works' else 'planned'
    return _case('none-fits', 'Rerank — none fits', 'Rerank', state,
                 'The agent says none fits instead of forcing a candidate; the outcome is '
                 'captured as `none_fit` and goes to outcome memory.', rows)


# ── rendering helpers ───────────────────────────────────────────────────────────

def _case(cid, title, tag, state, when, rows, note=''):
    return {'id': cid, 'title': title, 'tag': tag, 'state': state, 'when': when,
            'rows': rows, 'note': note}


def _flat_record(query, step):
    step = dict(_clamped(step))
    step.setdefault('text', query)
    return {'kind': 'flat', 'query': query, 'steps': [step]}


def _hook_rows(record):
    """The human hint's lines from the hook's one shared renderer, with the block's tone."""
    try:
        from clacoto.hook_.claude_hook.claude_hook_recipe_show import claude_hook_recipe_show_message
        message = claude_hook_recipe_show_message([record], 0, width=100, color=False)
    except Exception:                                       # noqa: BLE001 — an old hook must not break the page
        return [{'kind': 'out',
                 'text': f'TOOL SEARCH  "{_tool_live_example_clean(record.get("query") or "")}"'}]
    rows, tone = [], ''
    for line in message.splitlines():
        if '[FOUND]' in line:
            tone = 'good'
        elif '[NOT SURE]' in line:
            tone = 'warn'
        elif '[NOT FOUND]' in line:
            tone = 'bad'
        rows.append({'kind': 'out', 'text': line, 'tone': tone})
    return rows


def _clamped(step):
    copy = dict(step)
    stored = str(copy.get('verdict') or '')
    if stored not in ('confident', 'weak', 'none'):
        stored = 'weak' if copy.get('weak') else 'confident'
    copy['verdict'] = _tool_live_example_verdict(copy.get('confidence'), stored)
    return copy
