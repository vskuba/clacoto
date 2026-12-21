"""The creation hook: ask about matured tool candidates at a turn end.

Search: creation hook tool candidates, Stop hook ask hourly, matured create decisions,
tool-new nudge, loop settings, universal tool candidates.

A Stop hook runs this at a turn end, never mid-task. It is throttled per project session by
`loop.ask_every` minutes and `loop.daily_max` questions per local day, honours `loop.quiet_hours`,
and offers matured CREATE decisions. For a public user (no `loop.universal_checkout`) only PROJECT
candidates are offered. In maintainer mode a matured UNIVERSAL candidate is also offered — the ask
names the universal-tools checkout and the agent works there on a new branch. On a question the
reason hands the current agent the ready task text and the tool-new rule; the hook only asks, the
agent follows its own rules.
"""
import fcntl
import json
import os
import time
from pathlib import Path

from clacoto_tools.config_.config_retro import (config_retro_matured_create, config_retro_matured_universal,
                                          config_retro_quiet_now)
from clacoto_tools.config_.config_setting import config_setting_get
from clacoto.tool_.tool_usage import (tool_usage_synthetic_origin, _synthetic_origin_env)
from clacoto.tool_.tool_usage_bash import tool_usage_bash_owner
from clacoto.tool_.tool_usage_decisions import (TOOL_USAGE_DECISION_CREATE,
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


def tool_loop_creation_nudge(event: dict) -> dict:
    """The creation hook's Stop verdict: a block with the ask and task, or `{}` to release.

    Search: creation hook stop verdict, project tool candidates ask, matured create decision.
    """
    event = event or {}
    try:
        if event.get('stop_hook_active'):
            return {}
        if not bool(config_setting_get('loop.enabled', default=True)):
            return {}
        cwd = str(event.get('cwd') or '')
        if not cwd:
            return {}
        session = str(event.get('session_id') or '') or cwd
        if tool_usage_synthetic_origin(session, cwd) or _synthetic_origin_env():
            return {}
        if config_retro_quiet_now():
            return {}
        now = time.time()
        ask_every = int(config_setting_get('loop.ask_every', default=60))
        daily_max = int(config_setting_get('loop.daily_max', default=3))
        state = _tool_loop_ask_state_load()
        row = state.get(session) if isinstance(state.get(session), dict) else {}
        last_t = float(row.get('last_t') or 0)
        if last_t and now - last_t < ask_every * 60:
            return {}
        asks = row.get('asks') if isinstance(row.get('asks'), list) else []
        today = time.strftime('%Y-%m-%d', time.localtime(now))
        if sum(1 for stamp in asks if _tool_loop_day(stamp) == today) >= daily_max:
            return {}
        root = tool_find_roots_git_toplevel(Path(cwd)) or Path(cwd)
        project = tool_usage_bash_owner(root)
        events = tool_usage_journal_load('', 0, project)
        inventory = tool_usage_decisions_inventory(str(root))
        signals = tool_usage_decisions_signals()
        decisions_state = tool_usage_decisions_state_load()
        report = tool_usage_decisions(events, inventory, signals, decisions_state, days=0,
                                      scope='project', light=False, projects={project})
        min_weight = float(config_setting_get('loop.min_weight', default=1.0))
        mode = tool_loop_universal_mode()
        universal_active = bool(mode['enabled'] and mode['valid'])
        checkout = mode['checkout']
        candidates = []
        for decision in report.get('decisions') or []:
            if decision.get('kind') != TOOL_USAGE_DECISION_CREATE:
                continue
            suggest = decision.get('suggest') or {}
            scope = str(suggest.get('scope') or '')
            if scope == 'project':
                matured = config_retro_matured_create(decision)
            elif scope == 'universal' and universal_active:
                matured = config_retro_matured_universal(decision)
            else:
                continue
            if suggest.get('name') and matured and float(decision.get('weight') or 0) >= min_weight:
                candidates.append(decision)
        if not candidates:
            return {}
        top = candidates[0]
        top_scope = str((top.get('suggest') or {}).get('scope') or 'project')
        name = str((top.get('suggest') or {}).get('name') or top.get('key') or 'a new tool')
        count = len(candidates)
        plural = 's' if count != 1 else ''
        if top_scope == 'universal':
            question = (f'{count} universal tool candidate{plural} ready — create a universal '
                        f'tool {name} in {checkout}? yes / later / never')
            instruction = ('Ask the user first. On yes, follow the tool-new skill (tool + test + '
                           'lint + found-check) in the universal-tools checkout, on a new branch '
                           'there, and use this task:')
        else:
            question = (f'{count} project tool candidate{plural} ready — create a project tool '
                        f'for {name}? yes / later / never')
            instruction = ('Ask the user first. On yes, follow the tool-new skill (tool + test + '
                           'lint + found-check, commit only with the user\'s consent) and use '
                           'this task:')
        reason = question + '\n' + instruction + '\n\n' + tool_usage_decisions_task(top)
        if mode['enabled'] and not mode['valid']:
            reason = mode['warning'] + '\n\n' + reason
        asks.append(now)
        state[session] = {'last_t': now, 'asks': asks[-TOOL_LOOP_ASK_HISTORY:],
                          'decisions': [d.get('id') for d in candidates[:5]]}
        _tool_loop_ask_state_save(state)
        return {'decision': 'block', 'reason': reason}
    except Exception:  # noqa: BLE001 — a hook that cannot compute never holds the turn
        return {}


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
