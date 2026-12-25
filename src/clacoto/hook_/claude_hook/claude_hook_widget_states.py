"""The explicit state names of the core hook widgets and the resolver of one fixed input.

Every state the renderer or decision can produce is named here, so the contract test can fail
when a state has no sample and can check that each sample reaches its declared state. The
resolvers read the decision fields (`block`, `why`, the payload keys), never the rendered text.

Search: core hook widget states, renderer state resolvers, completeness of hook samples
Documentation: claude_hook_plumbing
"""

CORE_WIDGET_STATES = {
    'find_first': ('code', 'foreign-ready', 'foreign-no-ready', 'silent-search',
                   'silent-not-code', 'silent-window', 'silent-valve', 'silent-no-transcript',
                   'failure'),
    'tool_exists': ('candidates', 'silent-not-code', 'silent-no-marks', 'silent-second',
                    'silent-valve', 'failure'),
    'tool_shadow': ('twins', 'silent-not-code', 'silent-no-shadow', 'silent-second',
                    'silent-valve', 'failure'),
    'code_review': ('batch', 'silent-fewer', 'silent-second', 'silent-memory',
                    'silent-no-edits', 'silent-valve', 'failure'),
    'shared_tmp': ('default', 'scratch', 'silent-no-delete', 'silent-valve', 'failure'),
    'test_sandbox': ('plain', 'silent-not-pytest', 'silent-wrapper', 'silent-opted-out',
                     'silent-valve', 'failure'),
    'deploy': ('unchecked', 'report', 'silent-clean', 'silent-valve', 'failure'),
    'stray_file': ('target', 'import', 'stop', 'silent-no-target', 'silent-second',
                   'silent-stop', 'silent-valve', 'failure'),
    'recipe_show': ('mixed-chain', 'found', 'weak', 'none', 'saved-recipe', 'agent-step',
                    'old-data', 'old-look', 'plain', 'more', 'cut', 'silent-no-new',
                    'silent-other-tool', 'failure'),
    'loop': ('ask-create', 'ask-improve', 'auto-create', 'auto-improve', 'with-warning',
             'more-queries', 'plain', 'silent', 'failure'),
    'outcome': ('draft', 'silent-no-drafts', 'silent-loop', 'silent-subagent',
                'silent-valve', 'failure'),
    'tool_stats': ('text', 'file', 'renderer-hint', 'silent-not-command', 'failure'),
}


def claude_hook_widget_states_core(hook: str) -> tuple:
    """The declared states of one core hook, in contract order.

    Search: list core hook renderer states, contract state order
    """
    return CORE_WIDGET_STATES.get(str(hook), ())


def _failure(value) -> bool:
    value = value if isinstance(value, dict) else {}
    return ('failure' if value.get('func') and ('error' in value or value.get('kind')) else '')


def _states(hook: str):
    return lambda: claude_hook_widget_states_core(hook)


def _simple(hook: str, resolver):
    return lambda value: resolver(value if isinstance(value, dict) else {})


def _why(value: dict) -> str:
    return str(value.get('why') or '').lower()


def _find_first_state(value):
    if _failure(value):
        return 'failure'
    if value.get('block'):
        if _why(value) == 'code':
            return 'code'
        return 'foreign-ready' if value.get('instead') else 'foreign-no-ready'
    why = _why(value)
    if 'removed via' in why or 'released' in why:
        return 'silent-valve'
    if 'neither' in why:
        return 'silent-not-code'
    if 'transcript' in why:
        return 'silent-no-transcript'
    if 'search happened' in why:
        return 'silent-search'
    return 'silent-window'


def _tool_exists_state(value):
    if _failure(value):
        return 'failure'
    if value.get('block'):
        return 'candidates'
    why = _why(value)
    if 'released' in why:
        return 'silent-valve'
    if 'already shown' in why:
        return 'silent-second'
    if 'mark' in why:
        return 'silent-no-marks'
    return 'silent-not-code'


def _tool_shadow_state(value):
    if _failure(value):
        return 'failure'
    if value.get('block'):
        return 'twins'
    why = _why(value)
    if 'released' in why:
        return 'silent-valve'
    if 'already shown' in why:
        return 'silent-second'
    if 'shadow' in why:
        return 'silent-no-shadow'
    return 'silent-not-code'


def _code_review_state(value):
    if _failure(value):
        return 'failure'
    if value.get('block'):
        return 'batch'
    why = _why(value)
    if 'released' in why:
        return 'silent-valve'
    if 'no code edits' in why:
        return 'silent-no-edits'
    if 'memory did not write' in why:
        return 'silent-memory'
    if 'questions' in why:
        return 'silent-second'
    return 'silent-fewer'


def _shared_tmp_state(value):
    if _failure(value):
        return 'failure'
    if not value.get('block'):
        return 'silent-valve' if 'release' in _why(value) else 'silent-no-delete'
    return 'scratch' if value.get('scratch') else 'default'


def _test_sandbox_state(value):
    if _failure(value):
        return 'failure'
    if value.get('block'):
        return 'plain'
    why = _why(value)
    if 'released' in why:
        return 'silent-valve'
    if 'wrapper' in why:
        return 'silent-wrapper'
    if 'opted' in why:
        return 'silent-opted-out'
    return 'silent-not-pytest'


def _deploy_state(value):
    if _failure(value):
        return 'failure'
    if not value.get('stopped'):
        return 'silent-valve' if value.get('valve') else 'silent-clean'
    return 'report' if value.get('checked') else 'unchecked'


def _stray_file_state(value):
    if _failure(value):
        return 'failure'
    if value.get('block'):
        found = value.get('found') or []
        return 'import' if any(isinstance(one, dict) and one.get('kind') == 'import' for one in found) else 'target'
    if 'root' in value and 'fresh' in value:
        return 'stop'
    why = _why(value)
    if 'release' in why or 'valve' in why:
        return 'silent-valve'
    if value.get('stop') or 'stop' in why:
        if 'second' in why or 'already' in why:
            return 'silent-second'
        return 'silent-stop'
    if 'second' in why or 'already' in why:
        return 'silent-second'
    return 'silent-no-target'


def _old_data(value: dict) -> bool:
    for record in value.get('shown') or []:
        if not isinstance(record, dict):
            continue
        for step in record.get('steps') or []:
            if not isinstance(step, dict):
                continue
            choices = step.get('choices')
            if isinstance(choices, list) and choices:
                for choice in choices:
                    if isinstance(choice, dict) and ('weight' not in choice or 'confidence' not in choice):
                        return True
            elif step.get('lexical') and step.get('confidence') is None and step.get('lexical_score') is None:
                return True
    return False


def _recipe_rows(value: dict) -> list:
    rows = []
    for record in value.get('shown') or []:
        if isinstance(record, dict):
            rows.extend(one for one in record.get('steps') or [] if isinstance(one, dict))
    return rows


def _recipe_state(value):
    if _failure(value):
        return 'failure'
    if value.get('historical') == 'old-plugin':
        return 'old-look'
    shown = [one for one in value.get('shown') or [] if isinstance(one, dict)]
    if not shown:
        why = _why(value)
        return 'silent-other-tool' if 'tool' in why else 'silent-no-new'
    if _old_data(value):
        return 'old-data'
    rows = _recipe_rows(value)
    if any(row.get('agent') or row.get('verdict') == 'agent' for row in rows):
        return 'agent-step'
    if any(record.get('saved_recipe') for record in shown):
        return 'saved-recipe'
    if value.get('color') is False:
        return 'plain'
    try:
        from clacoto.hook_.claude_hook.claude_hook_recipe_show import claude_hook_recipe_show_format
        from clacoto.clacoto.clacoto_hook_widgets import clacoto_hook_widgets_plain
        text = clacoto_hook_widgets_plain(claude_hook_recipe_show_format(value))
        if any(line.strip() == '…' for line in text.splitlines()):
            return 'cut'
    except Exception:                                             # noqa: BLE001 — state stays a fallback
        pass
    if int(value.get('total') or 0) > len(shown):
        return 'more'
    if len(rows) > 1:
        return 'mixed-chain'
    verdict = str(rows[0].get('verdict') or '') if rows else ''
    if verdict == 'confident':
        return 'found'
    if verdict == 'weak':
        return 'weak'
    return 'none'


def _loop_queries(decision: dict) -> int:
    rows = []
    for item in (decision.get('evidence') or {}).get('search_journal') or []:
        if not isinstance(item, dict):
            continue
        candidates = item.get('search_queries') or item.get('queries') or item.get('examples') or []
        if isinstance(candidates, (list, tuple)):
            rows.extend(one for one in candidates if one)
    return len(rows)


def _loop_state(value):
    if _failure(value):
        return 'failure'
    if value.get('silent') or not value.get('decision'):
        return 'silent'
    decision = value.get('decision') or {}
    if value.get('warnings'):
        return 'with-warning'
    if _loop_queries(decision) > 10:
        return 'more-queries'
    if value.get('color') is False:
        return 'plain'
    action = 'improve' if value.get('improve') else 'create'
    return ('ask-' if value.get('ask') else 'auto-') + action


def _outcome_state(value):
    if _failure(value):
        return 'failure'
    if value.get('lines'):
        return 'draft'
    why = _why(value)
    if 'stop_hook_active' in why or 'loop' in why:
        return 'silent-loop'
    if 'dsh' in why or 'subagent' in why:
        return 'silent-subagent'
    if 'valve' in why or 'released' in why:
        return 'silent-valve'
    return 'silent-no-drafts'


def _tool_stats_state(value):
    if _failure(value):
        return 'failure'
    suffix = str(value.get('suffix') or '')
    if not value.get('stats') and not suffix:
        return 'silent-not-command'
    if 'Report saved:' in suffix:
        return 'file'
    if suffix:
        return 'renderer-hint'
    return 'text'


for _hook, _resolver in {
    'find_first': _find_first_state, 'tool_exists': _tool_exists_state,
    'tool_shadow': _tool_shadow_state, 'code_review': _code_review_state,
    'shared_tmp': _shared_tmp_state, 'test_sandbox': _test_sandbox_state,
    'deploy': _deploy_state, 'stray_file': _stray_file_state,
    'recipe_show': _recipe_state, 'loop': _loop_state, 'outcome': _outcome_state,
    'tool_stats': _tool_stats_state,
}.items():
    globals()[f'claude_hook_widget_{_hook}_states'] = _states(_hook)
    globals()[f'claude_hook_widget_{_hook}_state'] = _simple(_hook, _resolver)
