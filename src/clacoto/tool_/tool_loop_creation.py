"""The creation hook: offer matured tool candidates at a turn end.

Search: creation hook tool candidates, Stop hook ask hourly, matured create decisions,
tool-new nudge, loop settings, universal tool candidates, automatic project tools.

A Stop hook runs this at a turn end, never mid-task. It is throttled per project session by
`loop.ask_every` minutes and `loop.daily_max` prompts per local day, honours `loop.quiet_hours`,
and offers matured CREATE and IMPROVE decisions, keeping only evidence that belongs to the
project (its journal labels, cwd under the root, and its marked decisions). For a public user
(no `loop.universal_checkout`) only PROJECT candidates are offered. In maintainer mode a matured
UNIVERSAL candidate is also offered — that prompt names the universal-tools checkout and the
agent works there on a new branch. A converted CREATE names its existing target tool and says
not to create a separate tool.
`loop.create_mode` decides how a PROJECT candidate is put to the agent (auto by default), and
`loop.universal_create_mode` decides the same for a UNIVERSAL candidate (ask by default):
`ask` asks yes / later / never and prints the plugin-root `cct-loop-answer <id> yes|later|never`
runner (never the project's pinned `cct`), while `auto` tells the agent to create or improve
the tool directly with the tool-new skill (tool + test + lint + probe, commit in that checkout)
and report after. Universal auto commits in the
maintainer checkout only and never pushes or publishes; publishing the public repository stays a
manual step. The creation threshold is at least 3: a stored value below 3 is clamped to 3 with a
warning. The hook only offers, the agent follows its own rules.

Every evaluation journals one `loop.verdict` event — candidates seen, the effective thresholds,
the matured count, the mode (auto/ask) and the suppression reason (synthetic / quiet-hours /
rate-limit / daily-max / none-matured, plus fired / disabled / stop-hook-active / error) — so the
hook is diagnosable from the journal instead of from the absence of files. A check that ran the
report and found nothing offerable also stamps the session's row in `loop-asks.json` with
`empty_t` (the checked-and-empty stamp): the state file then proves the loop was awake even when
it stayed silent.
"""
import fcntl
import json
import os
import shlex
import time
from pathlib import Path

from clacoto_tools.config_.config_retro import (config_retro_matured_create,
                                          config_retro_matured_improve,
                                          config_retro_matured_universal,
                                          config_retro_quiet_now)
from clacoto_tools.config_.config_root import (config_root_layer_checkout,
                                               config_root_layer_up)
from clacoto_tools.config_.config_setting import config_setting_get
from clacoto.clacoto.clacoto_journal import clacoto_journal_append
from clacoto.tool_.tool_usage import (tool_usage_synthetic_origin, _synthetic_origin_env)
from clacoto.tool_.tool_usage_bash import tool_usage_bash_owner
from clacoto.tool_.tool_usage_decisions import (TOOL_USAGE_DECISION_CREATE,
                                                TOOL_USAGE_DECISION_IMPROVE,
                                                tool_usage_decisions, tool_usage_decisions_inventory,
                                                tool_usage_decisions_signals,
                                                tool_usage_decisions_state_load,
                                                tool_usage_decisions_task)
from clacoto.tool_.tool_usage_journal import tool_usage_journal_load
from clacoto.tool_.tool_find_roots import tool_find_roots_git_toplevel
from clacoto.tool_.tool_loop_universal import tool_loop_universal_mode

# The throttle state outside any repository; read at call time so a temporary HOME redirects it.
TOOL_LOOP_ASK_STATE = '~/.cache/clacoto/usage/loop-asks.json'
TOOL_LOOP_ASK_SCHEMA = 1
# How many past asks one session keeps (enough for the daily count and a short history).
TOOL_LOOP_ASK_HISTORY = 50
TOOL_LOOP_CREATE_MODE_SETTING = 'loop.create_mode'
TOOL_LOOP_CREATE_MODE_DEFAULT = 'auto'
TOOL_LOOP_CREATE_MODE_CHOICES = ('ask', 'auto')
TOOL_LOOP_UNIVERSAL_CREATE_MODE_SETTING = 'loop.universal_create_mode'
TOOL_LOOP_UNIVERSAL_CREATE_MODE_DEFAULT = 'ask'
TOOL_LOOP_UNIVERSAL_CREATE_MODE_CHOICES = ('ask', 'auto')
TOOL_LOOP_CREATE_MIN_OCCURRENCES_SETTING = 'loop.create_min_occurrences'
TOOL_LOOP_CREATE_MIN_OCCURRENCES_DEFAULT = 3
TOOL_LOOP_CREATE_MIN_OCCURRENCES_FLOOR = 3
# The journal event one is written per nudge evaluation: the verdict, never the prompt body.
TOOL_LOOP_VERDICT_KIND = 'loop.verdict'
# The human line: one header, one line per distinct search text (newest first, max 10), the answer.
TOOL_LOOP_HUMAN_LINE_MAX = 120
TOOL_LOOP_HUMAN_QUERIES_MAX = 10
# The installed plugin's answer runner: it always imports the plugin's own code, not a project's pin.
TOOL_LOOP_ANSWER_RUNNER_NAME = 'cct-loop-answer'


def tool_loop_creation_settings_registration() -> dict:
    """The core entry point's creation hook settings rows for the settings registry.

    Search: creation hook settings registration, loop create_mode row, automatic project tools
    setting, universal automatic tools setting, settings extension contract.
    """
    from clacoto.tool_.tool_loop_answer import (  # noqa: PLC0415 — lazy, avoids import cycles
        tool_loop_answer_settings_registration)
    return {
        'contract': 1,
        'settings': [{
            'key': TOOL_LOOP_CREATE_MODE_SETTING,
            'label': 'Create tools automatically, without asking',
            'kind': 'enum',
            'default': TOOL_LOOP_CREATE_MODE_DEFAULT,
            'choices': list(TOOL_LOOP_CREATE_MODE_CHOICES),
            'help': 'In auto (the default), the creation hook tells the agent to create matured '
                    'project tools directly (tool + test + lint + probe, commit in the project '
                    'checkout) and report after. Universal (layer) tools have their own switch '
                    'in maintainer mode.',
            'tab': 'retro',
            'group': 'creation',
            'order': 21,
            'owner': 'tool_/tool_loop_creation.py',
        }, {
            'key': TOOL_LOOP_UNIVERSAL_CREATE_MODE_SETTING,
            'label': 'Create universal tools automatically, without asking',
            'kind': 'enum',
            'default': TOOL_LOOP_UNIVERSAL_CREATE_MODE_DEFAULT,
            'choices': list(TOOL_LOOP_UNIVERSAL_CREATE_MODE_CHOICES),
            'help': 'Maintainer mode only (shown when loop.universal_checkout is set). Defaults '
                    'to ask. In auto, the creation hook tells the agent to create matured '
                    'universal (layer) tools directly in the universal-tools checkout (tool + '
                    'test + lint + probe, commit in that checkout) and report after. It never '
                    'pushes or publishes — publishing the public repository stays a manual step.',
            'tab': 'retro',
            'group': 'creation',
            'order': 125,
            'owner': 'tool_/tool_loop_creation.py',
        }] + tool_loop_answer_settings_registration()['settings'],
    }


def tool_loop_creation_threshold(value=None) -> dict:
    """Normalize the creation threshold to a whole number of at least 3, with a warning.

    Search: creation threshold minimum, read loop create_min_occurrences, clamp threshold.
    """
    if value is None:
        value = config_setting_get(TOOL_LOOP_CREATE_MIN_OCCURRENCES_SETTING,
                                   default=TOOL_LOOP_CREATE_MIN_OCCURRENCES_DEFAULT)
    try:
        number = int(value)
    except (TypeError, ValueError):
        return {
            'value': TOOL_LOOP_CREATE_MIN_OCCURRENCES_DEFAULT,
            'warning': (f'{TOOL_LOOP_CREATE_MIN_OCCURRENCES_SETTING}={value!r} is not a whole '
                        f'number; using {TOOL_LOOP_CREATE_MIN_OCCURRENCES_DEFAULT}'),
        }
    if number < TOOL_LOOP_CREATE_MIN_OCCURRENCES_FLOOR:
        return {
            'value': TOOL_LOOP_CREATE_MIN_OCCURRENCES_FLOOR,
            'warning': (f'{TOOL_LOOP_CREATE_MIN_OCCURRENCES_SETTING}={number} is below the '
                        f'minimum {TOOL_LOOP_CREATE_MIN_OCCURRENCES_FLOOR}; clamped to '
                        f'{TOOL_LOOP_CREATE_MIN_OCCURRENCES_FLOOR}'),
        }
    return {'value': number, 'warning': ''}


def tool_loop_creation_nudge(event: dict) -> dict:
    """The creation hook's Stop verdict: a block with the ask and task, or `{}` to release.

    Every path journals one `loop.verdict` event before returning — the suppression reason, the
    create candidates seen, the matured count, the effective thresholds and the mode — and a
    check that reached the report with nothing offerable stamps the session's `empty_t` in the
    throttle state (checked-and-empty). Journaling is failure-soft: it never changes the answer.

    Search: creation hook stop verdict, project tool candidates ask, matured create decision,
    automatic project tool creation, loop verdict journaling.
    """
    event = event or {}
    cwd = str(event.get('cwd') or '')
    session = str(event.get('session_id') or '') or cwd
    facts = {'seen': 0, 'matured': 0, 'mode': '', 'name': '', 'scope': '', 'threshold': {}}

    def silent(reason: str, project: str = '', detail: str = '') -> dict:
        """Journal this evaluation's verdict with a suppression reason; the hook releases."""
        _tool_loop_verdict_journal(reason, session, cwd, project, detail=detail, **facts)
        return {}

    try:
        if event.get('stop_hook_active'):
            return silent('stop-hook-active')
        if not bool(config_setting_get('loop.enabled', default=True)):
            return silent('disabled')
        if not cwd:
            return silent('no-cwd')
        if tool_usage_synthetic_origin(session, cwd) or _synthetic_origin_env():
            return silent('synthetic')
        if config_retro_quiet_now():
            return silent('quiet-hours')
        now = time.time()
        ask_every = int(config_setting_get('loop.ask_every', default=60))
        daily_max = int(config_setting_get('loop.daily_max', default=3))
        state = _tool_loop_ask_state_load()
        row = state.get(session) if isinstance(state.get(session), dict) else {}
        last_t = float(row.get('last_t') or 0)
        if last_t and now - last_t < ask_every * 60:
            return silent('rate-limit')
        asks = row.get('asks') if isinstance(row.get('asks'), list) else []
        today = time.strftime('%Y-%m-%d', time.localtime(now))
        if sum(1 for stamp in asks if _tool_loop_day(stamp) == today) >= daily_max:
            return silent('daily-max')
        root = tool_find_roots_git_toplevel(Path(cwd)) or Path(cwd)
        project = tool_usage_bash_owner(root)
        from clacoto.project.project_files import project_files_journal_labels
        labels = {str(one).lower() for one in project_files_journal_labels(project, root) if one}
        labels.add(str(project).lower())
        events = [event for event in tool_usage_journal_load('', 0)
                  if _tool_loop_event_mine(event, labels, root)]
        inventory = tool_usage_decisions_inventory(str(root))
        signals = [signal for signal in tool_usage_decisions_signals()
                   if _tool_loop_signal_mine(signal, labels)]
        decisions_state = tool_usage_decisions_state_load()
        report = tool_usage_decisions(events, inventory, signals, decisions_state, days=0,
                                      scope='project', light=False, projects=labels)
        min_weight = float(config_setting_get('loop.min_weight', default=1.0))
        mode = tool_loop_universal_mode()
        create_mode = _tool_loop_creation_mode()
        universal_mode = _tool_loop_universal_create_mode()
        threshold = tool_loop_creation_threshold()
        threshold_warning = threshold['warning']
        facts['mode'] = create_mode
        facts['threshold'] = _tool_loop_thresholds(threshold['value'])
        owned = [decision for decision in (report.get('decisions') or [])
                 if _tool_loop_decision_mine(decision, labels)]
        facts['seen'] = sum(1 for decision in owned
                            if decision.get('kind') in (TOOL_USAGE_DECISION_CREATE,
                                                        TOOL_USAGE_DECISION_IMPROVE))
        universal_active = bool(mode['enabled'] and mode['valid'])
        checkout = mode['checkout']
        candidates = []
        for decision in owned:
            kind = decision.get('kind')
            if kind == TOOL_USAGE_DECISION_CREATE:
                suggest = decision.get('suggest') or {}
                scope = str(suggest.get('scope') or '')
                if scope == 'project':
                    matured = (config_retro_matured_create(decision) if not threshold_warning
                               else _tool_loop_creation_matured_project(
                                   decision, threshold['value']))
                elif scope == 'universal' and universal_active:
                    matured = (config_retro_matured_universal(decision) if not threshold_warning
                               else _tool_loop_creation_matured_universal(
                                   decision, threshold['value']))
                else:
                    continue
                if (suggest.get('name') and matured
                        and float(decision.get('weight') or 0) >= min_weight):
                    candidates.append(decision)
            elif kind == TOOL_USAGE_DECISION_IMPROVE:
                scope = _tool_loop_improve_scope(decision, inventory)
                if scope == 'project':
                    matured = _tool_loop_creation_matured_improve(decision, threshold,
                                                                  universal=False)
                elif scope == 'universal' and universal_active:
                    matured = _tool_loop_creation_matured_improve(decision, threshold,
                                                                  universal=True)
                else:
                    continue
                if matured and float(decision.get('weight') or 0) >= min_weight:
                    candidates.append(decision)
        if not candidates:
            # checked-and-empty: the report ran and offered nothing. The session's row keeps its
            # ask history and gains the stamp — the state file proves the loop was awake even
            # when it stayed silent (earlier suppressions never reach this stamp).
            state[session] = {**row, 'last_t': last_t, 'asks': asks[-TOOL_LOOP_ASK_HISTORY:],
                              'empty_t': now, 'empty_seen': facts['seen']}
            _tool_loop_ask_state_save(state)
            facts['matured'] = 0
            return silent('none-matured', project=project)
        facts['matured'] = len(candidates)
        top = candidates[0]
        top_kind = top.get('kind')
        improve = top_kind == TOOL_USAGE_DECISION_IMPROVE
        top_scope = (_tool_loop_improve_scope(top, inventory) if improve
                     else str((top.get('suggest') or {}).get('scope') or 'project'))
        name = (str(top.get('improve_tool') or top.get('key') or 'the tool') if improve
                else str((top.get('suggest') or {}).get('name') or top.get('key') or 'a new tool'))
        facts['name'], facts['scope'] = name, top_scope
        if top_scope == 'universal':
            facts['mode'] = universal_mode
        count = len(candidates)
        plural = 's' if count != 1 else ''
        noun = f'tool improvement{plural}' if improve else f'tool candidate{plural}'
        answer_line = (f"Record the owner's answer: "
                       f"{_tool_loop_answer_command(top.get('id'))}")
        if top_scope == 'universal' and universal_mode == 'auto':
            if improve:
                question = (f'{count} universal {noun} ready — improve {name} in {checkout} '
                            'directly, without asking')
                instruction = ('Improve the existing universal (layer) tool directly — do not '
                               'ask the user first, and do not create a separate tool. Extend '
                               'its tests and Search line, run the probe, commit in the '
                               'universal-tools checkout on a new branch and report after. '
                               'Never push or publish — publishing the public repository stays a '
                               'manual step. Use this task:')
            else:
                question = (f'{count} universal {noun} ready — create a universal '
                            f'tool {name} in {checkout} directly, without asking')
                instruction = ('Create the universal (layer) tool directly — do not ask the user '
                               'first. Follow the tool-new skill (the same tool pattern: tool + '
                               'test + lint + probe, commit in the universal-tools checkout on a '
                               'new branch) and report after. Never push or publish — publishing '
                               'the public repository stays a manual step. Use this task:')
        elif top_scope == 'universal':
            if improve:
                question = (f'{count} universal {noun} ready — improve {name} in {checkout}? '
                            'yes / later / never')
                instruction = ('Ask the user first. On yes, improve the existing universal '
                               '(layer) tool (tool + test + lint + probe, commit in the '
                               'universal-tools checkout on a new branch); never push or publish '
                               '— publishing the public repository stays a manual step; report '
                               'after. Use this task:')
            else:
                question = (f'{count} universal {noun} ready — create a universal '
                            f'tool {name} in {checkout}? yes / later / never')
                instruction = ('Ask the user first. On yes, follow the tool-new skill (tool + '
                               'test + lint + probe, commit in the universal-tools checkout on '
                               'a new branch); never push or publish — publishing the public '
                               'repository stays a manual step; report after. Use this task:')
            instruction = instruction + '\n' + answer_line
        elif create_mode == 'auto':
            if improve:
                question = (f'{count} project {noun} ready — improve {name} directly, without '
                            'asking')
                instruction = ('Improve the existing project tool directly — do not ask the user '
                               'first, and do not create a separate tool for this intent. Extend '
                               'its tests and Search line, run the probe, commit in the project '
                               'checkout and report after. Project mode does not improve '
                               'universal (layer) tools; they follow their own setting. Use '
                               'this task:')
            else:
                question = (f'{count} project {noun} ready — create a project tool '
                            f'for {name} directly, without asking')
                instruction = ('Create the project tool directly — do not ask the user first. '
                               'Follow the tool-new skill (the same tool pattern: tool + test + '
                               'lint + probe, commit in the project checkout) and report after. '
                               'Project mode does not create universal (layer) tools; they '
                               'follow their own setting. Use this task:')
        else:
            if improve:
                question = (f'{count} project {noun} ready — improve {name}? '
                            'yes / later / never')
                instruction = ('Ask the user first. On yes, improve the existing project tool '
                               '(extend its tests and Search line, run the probe, commit only '
                               'with the user\'s consent) and use this task:')
            else:
                question = (f'{count} project {noun} ready — create a project tool '
                            f'for {name}? yes / later / never')
                instruction = ('Ask the user first. On yes, follow the tool-new skill (tool + '
                               'test + lint + found-check, commit only with the user\'s consent) '
                               'and use this task:')
            instruction = instruction + '\n' + answer_line
        warning_parts = []
        if mode['enabled'] and not mode['valid']:
            warning_parts.append(mode['warning'])
        if threshold_warning:
            warning_parts.append(threshold_warning)
        reason = '\n\n'.join(warning_parts + [question + '\n' + instruction + '\n\n'
                                                + tool_usage_decisions_task(top)])
        ask = not ((top_scope == 'universal' and universal_mode == 'auto')
                   or (top_scope != 'universal' and create_mode == 'auto'))
        system_message = _tool_loop_human_message(top, improve=improve, name=name, ask=ask,
                                                  warnings=warning_parts)
        asks.append(now)
        state[session] = {'last_t': now, 'asks': asks[-TOOL_LOOP_ASK_HISTORY:],
                          'decisions': [d.get('id') for d in candidates[:5]]}
        _tool_loop_ask_state_save(state)
        _tool_loop_verdict_journal('fired', session, cwd, project, fire=True, **facts)
        return {'decision': 'block', 'reason': reason, 'systemMessage': system_message}
    except Exception as bad:  # noqa: BLE001 — a hook that cannot compute never holds the turn
        return silent('error', detail=f'{type(bad).__name__}: {bad}')


def _tool_loop_short(text, limit: int) -> str:
    """One line within the limit, using the layer's shared `text_short`."""
    from clacoto_tools.text_.text_short import text_short
    return text_short(text, limit)


def _tool_loop_plugin_root() -> Path:
    """The installed plugin root that holds the answer runner and the core source.

    Search: plugin root for answer command, installed plugin source path, answer runner root
    """
    checkout = config_root_layer_checkout(__file__)
    if checkout is not None:
        return Path(checkout)
    return Path(__file__).resolve().parents[config_root_layer_up(__file__)]


def _tool_loop_answer_runner(root=None) -> Path:
    """The plugin-root executable that records an answer with the installed plugin code.

    Search: tool loop answer runner, plugin answer command path
    """
    return Path(root or _tool_loop_plugin_root()) / 'bin' / TOOL_LOOP_ANSWER_RUNNER_NAME


def _tool_loop_answer_command(decision_id, root=None) -> str:
    """The runnable answer command for the agent, independent of a project's pinned `cct`.

    Search: answer command plugin root, independent of project cct pin, tool loop answer runner
    """
    runner = _tool_loop_answer_runner(root)
    return (f'{shlex.quote(str(runner))} {shlex.quote(str(decision_id))} '
            'yes|later|never')


def _tool_loop_answer_short(decision_id) -> str:
    """The short answer command shown to a human; the agent reason carries the plugin-root path."""
    return f'{TOOL_LOOP_ANSWER_RUNNER_NAME} {decision_id} yes|later|never'


def _tool_loop_paint(parts: list) -> str:
    """Paint `(view, text)` parts with the search-show palette; plain when the hooks floor is absent."""
    try:
        from claude_hook.claude_hook_recipe_show import claude_hook_recipe_show_paint_parts
    except ImportError:
        return ''.join(str(text) for _view, text in parts)
    return claude_hook_recipe_show_paint_parts(parts)


def _tool_loop_human_query(decision: dict, improve: bool, tool: str) -> str:
    """The short intent quoted on the human header line."""
    if improve:
        missing = str(decision.get('missing') or '').strip()
        if missing:
            return missing
        title = str(decision.get('title') or '').strip()
        for prefix in (str(decision.get('improve_tool') or ''),
                       str(decision.get('key') or ''), tool):
            if prefix and title.lower().startswith(prefix.lower() + ':'):
                title = title[len(prefix) + 1:].strip()
                break
        return title or str(decision.get('key') or tool)
    return str(decision.get('title') or decision.get('key') or tool)


def _tool_loop_human_plain(parts: list) -> str:
    """The plain text of `(view, text)` parts, without ANSI."""
    return ''.join(str(text) for _view, text in parts)


def _tool_loop_human_percent(score) -> str:
    """A best-hit score as the search line's percent: `0.82` becomes `82%`."""
    try:
        value = float(score)
    except (TypeError, ValueError):
        return ''
    return f'{value * 100:.0f}%' if value <= 1 else f'{value:.0f}%'


def _tool_loop_human_stamp(value) -> float:
    """A row's sort stamp as a number; a missing or broken stamp sorts oldest."""
    try:
        return float(value or 0)
    except (TypeError, ValueError):
        return 0.0


def _tool_loop_human_query_rows(decision: dict) -> list:
    """Every distinct search text behind the signal, newest first, with its best hit."""
    evidence = decision.get('evidence') or {}
    rows = []
    for item in evidence.get('search_journal') or []:
        if not isinstance(item, dict):
            continue
        default_best = item.get('best') if isinstance(item.get('best'), dict) else {}
        candidates = (item.get('search_queries') or item.get('queries')
                      or item.get('examples') or [])
        if not isinstance(candidates, (list, tuple)):
            candidates = []
        for candidate in candidates:
            if isinstance(candidate, dict):
                query = ' '.join(str(candidate.get('query') or candidate.get('text') or '').split())
                best = candidate.get('best') if isinstance(candidate.get('best'), dict) else {}
                hit = candidate.get('hit') or best.get('hit') or default_best.get('hit') or ''
                score = candidate.get('score')
                if score is None:
                    score = candidate.get('confidence')
                if score is None:
                    score = best.get('score', default_best.get('score'))
                when = candidate.get('t') or candidate.get('ts') or 0
            else:
                query = ' '.join(str(candidate or '').split())
                hit = default_best.get('hit') or ''
                score = default_best.get('score')
                when = 0
            if not query:
                continue
            rows.append({'query': query, 'hit': str(hit or ''),
                         'score': score, 't': when})
    if not rows:
        for item in evidence.get('memory') or []:
            if not isinstance(item, dict):
                continue
            queries = item.get('queries') or []
            if not isinstance(queries, (list, tuple)):
                continue
            for query in queries:
                normalized = ' '.join(str(query or '').split())
                if normalized:
                    rows.append({'query': normalized, 'hit': '', 'score': None, 't': 0})
    if rows and any(_tool_loop_human_stamp(row.get('t')) for row in rows):
        rows.sort(key=lambda row: (-_tool_loop_human_stamp(row.get('t')), row['query']))
    seen = set()
    distinct = []
    for row in rows:
        if row['query'] in seen:
            continue
        seen.add(row['query'])
        distinct.append(row)
    return distinct


def _tool_loop_human_query_line(row: dict) -> list:
    """One query line: quoted query, then the best tool and its percent, in search-show roles."""
    query = str(row.get('query') or '')
    raw_hit = str(row.get('hit') or '')
    percent = _tool_loop_human_percent(row.get('score'))
    if not raw_hit and not percent:
        fixed = 2 + len('""')
        query = _tool_loop_short(query, max(8, TOOL_LOOP_HUMAN_LINE_MAX - fixed))
        return [('plain', '  '), ('query', f'"{query}"')]
    tool = raw_hit or '—'
    tool = tool.rsplit('.', 1)[-1].rsplit(':', 1)[-1]
    tool = _tool_loop_short(tool, 48)
    tail = [('plain', '  '), ('arrow', '→'), ('plain', ' '), ('tool_final', tool)]
    if percent:
        tail.extend([('plain', ' '), ('number', percent)])
    fixed = 2 + len('""') + len(_tool_loop_human_plain(tail))
    query = _tool_loop_short(query, max(8, TOOL_LOOP_HUMAN_LINE_MAX - fixed))
    return [('plain', '  '), ('query', f'"{query}"')] + tail


def _tool_loop_human_header(decision: dict, improve: bool, name: str) -> list:
    """The one-line header: `Tool loop: improve tool ← "need"`, with search-show roles."""
    action = 'improve' if improve else 'create'
    tool = str(name or 'the tool')
    if improve:
        tool = tool.rsplit('.', 1)[-1].rsplit(':', 1)[-1]
    tool = _tool_loop_short(tool, 48)
    query = _tool_loop_human_query(decision, improve, tool)
    head = [('label', 'Tool loop: '), ('action', action), ('plain', ' '),
            ('tool_final', tool), ('plain', ' '), ('arrow', '←'), ('plain', ' ')]
    fixed = len(_tool_loop_human_plain(head)) + len('""')
    query = _tool_loop_short(query, max(8, TOOL_LOOP_HUMAN_LINE_MAX - fixed))
    return head + [('query', f'"{query}"')]


def _tool_loop_human_lines(decision: dict, improve: bool, name: str, ask: bool,
                           warnings: list) -> list:
    """The short human lines as `(view, text)` parts, never the agent's wall."""
    lines = [_tool_loop_human_header(decision, improve, name)]
    queries = _tool_loop_human_query_rows(decision)
    for row in queries[:TOOL_LOOP_HUMAN_QUERIES_MAX]:
        lines.append(_tool_loop_human_query_line(row))
    more = len(queries) - TOOL_LOOP_HUMAN_QUERIES_MAX
    if more > 0:
        lines.append([('dim', f'  +{more} more')])
    if ask:
        short = _tool_loop_answer_short(decision.get('id'))
        lines.append([('dim', '↳ answer: '), ('answer_good', 'yes'), ('dim', ' / '),
                      ('answer_weak', 'later'), ('dim', ' / '), ('answer_miss', 'never'),
                      ('plain', '   ('), ('command', short), ('plain', ')')])
    else:
        action = 'improve' if improve else 'create'
        lines.append([('dim', '↳ auto: '), ('action', action), ('plain', ' the tool now')])
    if warnings:
        warning = _tool_loop_short('; '.join(str(one) for one in warnings),
                                   TOOL_LOOP_HUMAN_LINE_MAX - len('↳ warning: '))
        lines.append([('dim', '↳ warning: '), ('warning', warning)])
    return lines


def _tool_loop_human_message(decision: dict, improve: bool, name: str, ask: bool,
                             warnings: list) -> str:
    """The short coloured human message: header, query column, answer, never the agent's wall.

    Search: short coloured tool loop nudge, human system message, answer line
    """
    return '\n'.join(_tool_loop_paint(parts)
                     for parts in _tool_loop_human_lines(decision, improve, name, ask, warnings))


def _tool_loop_event_mine(event: dict, labels: set, root) -> bool:
    """Whether a journal event belongs to this project: label or cwd under the root."""
    label = str(event.get('project') or '').strip().lower()
    if label and label in labels:
        return True
    cwd = str(event.get('cwd') or '')
    if not cwd:
        return False
    try:
        Path(cwd).resolve().relative_to(Path(root).resolve())
    except (ValueError, OSError):
        return False
    return True


def _tool_loop_signal_mine(signal: dict, labels: set) -> bool:
    """Whether a contributed signal happened in this project."""
    project = str(signal.get('project') or '').strip().lower()
    return bool(project) and project in labels


def _tool_loop_decision_mine(decision: dict, labels: set) -> bool:
    """Whether a decision carries evidence from this project (memory rows have no project mark)."""
    projects = {str(mark[1]).lower() for mark in (decision.get('marks') or [])
                if isinstance(mark, (list, tuple)) and len(mark) > 1 and mark[1]}
    if not projects:
        return True
    return bool(projects & labels)


def _tool_loop_improve_scope(decision: dict, inventory: list | None) -> str:
    """Where an IMPROVE target lives: a project-owned tool or the shared universal layer."""
    key = str(decision.get('improve_tool') or decision.get('key') or '')
    for tool in inventory or []:
        if str(tool.get('module') or '') == key:
            return 'universal' if tool.get('project_owned') is False else 'project'
    return 'project'


def _tool_loop_creation_matured_improve(decision: dict, threshold: dict,
                                        universal: bool = False) -> bool:
    """Whether an IMPROVE candidate is mature enough for the nudge.

    A converted CREATE keeps the create thresholds (it earned the create gate); a
    shown-but-never-run improve keeps its own occurrence threshold.
    """
    if decision.get('improve_from_create'):
        if universal:
            return (config_retro_matured_universal(decision) if not threshold.get('warning')
                    else _tool_loop_creation_matured_universal(decision, threshold['value']))
        return (config_retro_matured_create(decision) if not threshold.get('warning')
                else _tool_loop_creation_matured_project(decision, threshold['value']))
    return config_retro_matured_improve(decision)


def _tool_loop_thresholds(min_occurrences: int) -> dict:
    """The effective create thresholds: the occurrence floor plus the configured spread floors.

    Search: creation thresholds snapshot, loop verdict thresholds, effective maturity numbers.
    """
    return {'occurrences': int(min_occurrences),
            'sessions': int(config_setting_get('loop.create_min_sessions', default=2)),
            'days': int(config_setting_get('loop.create_min_days', default=2))}


def _tool_loop_verdict_journal(reason: str, session: str, cwd: str, project: str, *,
                               fire: bool = False, seen: int = 0, matured: int = 0,
                               mode: str = '', name: str = '', scope: str = '',
                               threshold: dict | None = None, detail: str = '') -> None:
    """One `loop.verdict` journal event for this nudge evaluation — the verdict, never the text.

    Failure-soft on purpose: a journal that cannot be written must not change what the hook
    answers, and must not raise through the Stop row. The envelope (session, project, cwd, the
    synthetic marking) is filled by `clacoto_journal_append`; the payload carries the counts,
    the effective thresholds and the suppression reason — the numbers the live audit of 2026-12-21
    had to reconstruct from the absence of files.

    Search: loop verdict journal event, nudge suppression reason, creation hook diagnosis trail.
    """
    payload = {'reason': reason, 'fired': bool(fire), 'seen': int(seen), 'matured': int(matured),
               'mode': str(mode or ''), 'name': str(name or '')[:80], 'scope': str(scope or '')}
    if isinstance(threshold, dict):
        for one in ('occurrences', 'sessions', 'days'):
            if one in threshold:
                payload[f'threshold_{one}'] = int(threshold[one] or 0)
    if detail:
        payload['detail'] = str(detail)[:160]
    try:
        clacoto_journal_append(TOOL_LOOP_VERDICT_KIND, payload, session=session,
                               project=project, cwd=cwd)
    except Exception:  # noqa: BLE001 — the verdict stands without its journal line
        pass


def _tool_loop_creation_mode() -> str:
    """The creation hook's mode, `ask` or `auto`; missing uses the default auto.

    An unknown value falls back to `ask`; the project tool creation default is `auto`.

    Search: read creation mode setting, auto create project tools, loop create_mode.
    """
    mode = str(config_setting_get(TOOL_LOOP_CREATE_MODE_SETTING,
                                  default=TOOL_LOOP_CREATE_MODE_DEFAULT)
               or TOOL_LOOP_CREATE_MODE_DEFAULT).strip().lower()
    return 'auto' if mode == 'auto' else 'ask'


def _tool_loop_universal_create_mode() -> str:
    """The universal creation mode, `ask` or `auto`; an unknown value falls back to `ask`.

    Search: read universal creation mode setting, auto create universal tools.
    """
    mode = str(config_setting_get(TOOL_LOOP_UNIVERSAL_CREATE_MODE_SETTING,
                                  default=TOOL_LOOP_UNIVERSAL_CREATE_MODE_DEFAULT)
               or TOOL_LOOP_UNIVERSAL_CREATE_MODE_DEFAULT).strip().lower()
    return 'auto' if mode == 'auto' else 'ask'


def _tool_loop_creation_matured_project(decision: dict, min_occurrences: int) -> bool:
    """Project maturity with an already-normalized occurrence threshold."""
    occurrences = int(decision.get('occurrences') or 0)
    sessions = int(decision.get('sessions') or 0)
    days = int(decision.get('days') or 0)
    min_sessions = int(config_setting_get('loop.create_min_sessions', default=2))
    min_days = int(config_setting_get('loop.create_min_days', default=2))
    return occurrences >= min_occurrences and (sessions >= min_sessions or days >= min_days)


def _tool_loop_creation_matured_universal(decision: dict, min_occurrences: int) -> bool:
    """Universal maturity with the create fallback clamped to the minimum threshold."""
    occurrences = int(decision.get('occurrences') or 0)
    sessions = int(decision.get('sessions') or 0)
    days = int(decision.get('days') or 0)
    universal_min = int(config_setting_get('loop.universal_min_occurrences', default=0))
    if universal_min > 0:
        min_occurrences = universal_min
    min_sessions = int(config_setting_get('loop.universal_min_sessions', default=0))
    if min_sessions <= 0:
        min_sessions = int(config_setting_get('loop.create_min_sessions', default=2))
    min_days = int(config_setting_get('loop.universal_min_days', default=0))
    if min_days <= 0:
        min_days = int(config_setting_get('loop.create_min_days', default=2))
    return occurrences >= min_occurrences and (sessions >= min_sessions or days >= min_days)


def _tool_loop_ask_state_path() -> Path:
    """The throttle state path, resolved at call time."""
    return Path(os.path.expanduser(TOOL_LOOP_ASK_STATE))


def _tool_loop_ask_state_load() -> dict:
    """The throttle state `{session: {last_t, asks, decisions}}`; broken content reads as empty."""
    target = _tool_loop_ask_state_path()
    try:
        data = json.loads(target.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}
    sessions = data.get('sessions') if isinstance(data, dict) else None
    return sessions if isinstance(sessions, dict) else {}


def _tool_loop_ask_state_save(state: dict) -> None:
    """Store the throttle state under a lock, atomically, outside any repository."""
    target = _tool_loop_ask_state_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    lock = target.with_name(target.name + '.lock')
    with open(lock, 'a+', encoding='utf-8') as handle:
        fcntl.flock(handle, fcntl.LOCK_EX)
        try:
            data = {'schema': TOOL_LOOP_ASK_SCHEMA, 'sessions': state}
            tmp = target.with_name(target.name + f'.{os.getpid()}.tmp')
            tmp.write_text(json.dumps(data, ensure_ascii=False, sort_keys=True), encoding='utf-8')
            os.replace(tmp, target)
            os.chmod(target, 0o600)
        finally:
            fcntl.flock(handle, fcntl.LOCK_UN)


def _tool_loop_day(stamp) -> str:
    """The local day of a recorded ask stamp."""
    try:
        return time.strftime('%Y-%m-%d', time.localtime(float(stamp)))
    except (TypeError, ValueError, OSError):
        return ''
