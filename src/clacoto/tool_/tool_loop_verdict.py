"""The creation loop's background verdict store: per-project cached candidates and their worker.

Search: loop verdict cache, background creation report, matured candidates file, loop worker
store, stale verdict age, loop verdict atomic write.
Documentation: tool_loop

The Stop hook never runs the decisions report itself. A detached worker builds one per project
and stores the matured CREATE and IMPROVE candidates with a timestamp in
`~/.cache/clacoto/usage/loop-verdicts/`; the hook reads that small JSON file, checks its age and
drops candidates settled or created since the computation, then offers what remains. The start
stamp is written before the child is spawned, so an empty result or a crashed worker is still
attempted at most once per `loop.ask_every` minutes. A stale lock is recovered; a lock naming a
dead pid is stale immediately. The worker is self-contained (`python -m
clacoto.tool_.tool_loop_worker`); the explicit synchronous path remains for the loop drill.
"""
import hashlib
import json
import os
import time
from pathlib import Path

from clacoto.clacoto.clacoto_background import clacoto_background_lock_fresh
from clacoto.clacoto.clacoto_stats_cache import clacoto_stats_cache_released_t
from clacoto_tools.config_.config_retro import (config_retro_create_chain_days,
                                                config_retro_matured_create,
                                                config_retro_matured_universal)
from clacoto_tools.config_.config_setting import config_setting_get

# The per-project verdict folder; resolved at call time so a temporary HOME redirects it.
TOOL_LOOP_VERDICT_DIR = '~/.cache/clacoto/usage/loop-verdicts'
TOOL_LOOP_VERDICT_SCHEMA = 1
# A verdict is offered only while it is younger than this; an older one waits for a refresh.
TOOL_LOOP_VERDICT_MAX_AGE_S = 6 * 3600
# A worker lock older than this is dead even when its pid was reused; a dead pid is recovered
# immediately by the pid check, independent of this window.
TOOL_LOOP_VERDICT_LOCK_STALE_S = 30 * 60


def tool_loop_verdict_dir() -> Path:
    """The verdict cache folder, expanded from HOME at call time.

    Search: loop verdict cache directory, per project verdict folder, HOME expanded verdict store.
    """
    return Path(os.path.expanduser(TOOL_LOOP_VERDICT_DIR))


def tool_loop_verdict_key(root) -> str:
    """The stable key of one project root: a short hash of its resolved path.

    Search: loop verdict project key, stable root hash, per project cache key.
    """
    resolved = str(Path(root).expanduser().resolve())
    return hashlib.sha1(resolved.encode('utf-8')).hexdigest()[:24]


def tool_loop_verdict_path(root) -> Path:
    """The verdict JSON path of one project.

    Search: loop verdict file path, cached candidates JSON path.
    """
    return tool_loop_verdict_dir() / f'verdict-{tool_loop_verdict_key(root)}.json'


def tool_loop_verdict_state_path(root) -> Path:
    """The worker start-stamp JSON path of one project.

    Search: loop worker start stamp path, verdict start state file.
    """
    return tool_loop_verdict_dir() / f'start-{tool_loop_verdict_key(root)}.json'


def tool_loop_verdict_lock_path(root) -> Path:
    """The worker lock path of one project.

    Search: loop worker lock file, background verdict lock path.
    """
    return tool_loop_verdict_dir() / f'worker-{tool_loop_verdict_key(root)}.lock'


def tool_loop_verdict_log_path(root) -> Path:
    """The worker log path of one project.

    Search: loop worker log file, background verdict output log.
    """
    return tool_loop_verdict_dir() / f'worker-{tool_loop_verdict_key(root)}.log'


def tool_loop_verdict_load(root) -> dict:
    """The stored verdict record of one project; empty when absent or unreadable.

    Search: load loop verdict, read cached tool candidates, verdict cache record.
    """
    return _tool_loop_verdict_read_json(tool_loop_verdict_path(root))


def tool_loop_verdict_save(root, record: dict) -> bool:
    """Store the verdict record atomically with its timestamp; failure-soft.

    Search: save loop verdict, store cached tool candidates atomically.
    """
    return _tool_loop_verdict_write_json(tool_loop_verdict_path(root), record)


def tool_loop_verdict_started_t(root) -> float:
    """When the last worker start was stamped for this project; 0 — never.

    Search: loop worker start time, last verdict start stamp.
    """
    state = _tool_loop_verdict_read_json(tool_loop_verdict_state_path(root))
    try:
        return float(state.get('started_t') or 0)
    except (TypeError, ValueError):
        return 0.0


def tool_loop_verdict_mark_started(root, now: float | None = None) -> bool:
    """Stamp the worker start time for this project; failure-soft.

    Search: mark loop worker started, stamp verdict start time.
    """
    now = float(now or time.time())
    state = {'schema': TOOL_LOOP_VERDICT_SCHEMA, 'root': str(Path(root).resolve()),
             'started_t': now}
    return _tool_loop_verdict_write_json(tool_loop_verdict_state_path(root), state)


def tool_loop_verdict_lock_fresh(root, now: float | None = None) -> bool:
    """Whether a live worker holds this project's lock (a dead pid is stale at once).

    Search: loop worker lock fresh, live background verdict lock, dead pid lock.
    """
    return clacoto_background_lock_fresh(str(tool_loop_verdict_lock_path(root)),
                                         TOOL_LOOP_VERDICT_LOCK_STALE_S, float(now or time.time()),
                                         check_pid=True)


def tool_loop_verdict_fresh(record: dict, now: float | None = None) -> bool:
    """Whether a ready verdict is usable: younger than the age limit and not of the previous release.

    Search: loop verdict fresh, verdict age check, usable cached candidates.
    """
    if not isinstance(record, dict) or not record.get('ok'):
        return False
    try:
        computed = float(record.get('computed_t') or 0)
    except (TypeError, ValueError):
        return False
    now = float(now or time.time())
    return (bool(computed) and computed >= clacoto_stats_cache_released_t()
            and now - computed <= TOOL_LOOP_VERDICT_MAX_AGE_S)


def tool_loop_verdict_decisions_state() -> dict:
    """Read the decisions state cheaply from disk (no heavy report import in the hook).

    Through the store's own read (`tool_usage_decisions_store_state_load`): the one owner
    of the path, the same missing/broken file behaviour, no second copy of the path here.

    Search: read decisions state for hook, decisions JSON for verdict, settled candidates state.
    """
    from clacoto.tool_.tool_loop_answer import tool_loop_answer_keep_days
    from clacoto.tool_.tool_usage_decisions_store import tool_usage_decisions_store_state_load
    return tool_usage_decisions_store_state_load(keep_days=tool_loop_answer_keep_days())


def tool_loop_verdict_candidates(record: dict, state: dict | None = None,
                                 now: float | None = None) -> list:
    """Usable candidate rows: fresh verdict, not decided since its computation, not created.

    `record` is the stored verdict JSON; `state` is the decisions state map. A candidate whose
    decision id gained a state entry at or after `computed_t`, or whose suggested CREATE target
    now exists on disk, is dropped. The rest keep their stored order (highest weight first).

    Search: usable loop verdict candidates, filter decided candidates, filter created targets.
    """
    if not tool_loop_verdict_fresh(record, now):
        return []
    state = state if isinstance(state, dict) else tool_loop_verdict_decisions_state()
    try:
        computed = float(record.get('computed_t') or 0)
    except (TypeError, ValueError):
        computed = 0.0
    out = []
    for candidate in record.get('candidates') or []:
        if not isinstance(candidate, dict):
            continue
        decision_id = str(candidate.get('id') or '')
        entry = state.get(decision_id)
        if isinstance(entry, dict):
            try:
                settled_t = float(entry.get('ts') or 0)
            except (TypeError, ValueError):
                settled_t = 0.0
            if settled_t >= computed:
                continue
        target = str(candidate.get('loop_target') or '')
        if target:
            try:
                if Path(target).exists():
                    continue
            except OSError:
                pass
        out.append(candidate)
    return out


def tool_loop_verdict_build(root, project: str = '', now: float | None = None) -> dict:
    """Build one project's verdict record from the report — the worker's heavy step.

    Only the report's project-owned CREATE and IMPROVE rows that clear the configured maturity
    threshold and weight are stored. Each stored row carries the fields the hook needs to offer
    it without the inventory: `loop_scope`, `loop_improve`, `loop_task` and `loop_target`.

    Search: build loop verdict, compute matured tool candidates, worker heavy step.
    """
    now = float(now or time.time())
    root_path = Path(root).expanduser().resolve()
    from clacoto.tool_ import tool_loop_creation as L
    from clacoto.tool_.tool_loop_creation import (
        _tool_loop_creation_matured_improve, _tool_loop_creation_matured_project,
        _tool_loop_creation_matured_universal, _tool_loop_decision_mine, _tool_loop_event_mine,
        _tool_loop_improve_scope, _tool_loop_signal_mine, _tool_loop_thresholds,
        tool_loop_creation_threshold, tool_loop_universal_mode)
    from clacoto.project.project_files import project_files_journal_labels
    from clacoto.tool_.tool_usage_decisions import (TOOL_USAGE_DECISION_CREATE,
                                                    TOOL_USAGE_DECISION_IMPROVE)

    project = str(project or '')
    labels = {str(one).lower() for one in project_files_journal_labels(project, root_path) if one}
    labels.add(project.lower())
    events = [one for one in L.tool_usage_journal_load('', 0)
              if _tool_loop_event_mine(one, labels, root_path)]
    inventory = L.tool_usage_decisions_inventory(str(root_path))
    signals = [one for one in L.tool_usage_decisions_signals()
               if _tool_loop_signal_mine(one, labels)]
    decisions_state = L.tool_usage_decisions_state_load()
    report = L.tool_usage_decisions(events, inventory, signals, decisions_state, days=0,
                                    scope='project', light=False, projects=labels)
    min_weight = float(config_setting_get('loop.min_weight'))
    mode = tool_loop_universal_mode()
    threshold = tool_loop_creation_threshold()
    threshold_warning = str(threshold.get('warning') or '')
    effective = _tool_loop_thresholds(threshold['value'])
    universal_active = bool(mode.get('enabled') and mode.get('valid'))
    checkout = str(mode.get('checkout') or '')
    owned = [one for one in (report.get('decisions') or [])
             if _tool_loop_decision_mine(one, labels)]
    seen = sum(1 for one in owned
               if one.get('kind') in (TOOL_USAGE_DECISION_CREATE, TOOL_USAGE_DECISION_IMPROVE))
    candidates = []
    for decision in owned:
        kind = decision.get('kind')
        if decision.get('chain_id'):
            # A chain decision's threshold is its days alone: no weight, session or
            # occurrence floor, and one session repeating it is enough.
            if int(decision.get('days') or 0) < config_retro_create_chain_days():
                continue
            row = dict(decision)
            row.update({'loop_scope': 'project', 'loop_improve': False,
                        'loop_target': '', 'loop_task': L.tool_usage_decisions_task(decision)})
            candidates.append(row)
            continue
        if kind == TOOL_USAGE_DECISION_CREATE:
            suggest = decision.get('suggest') or {}
            scope = str(suggest.get('scope') or '')
            if scope == 'project':
                matured = (config_retro_matured_create(decision) if not threshold_warning
                           else _tool_loop_creation_matured_project(decision, threshold['value']))
            elif scope == 'universal' and universal_active:
                matured = (config_retro_matured_universal(decision) if not threshold_warning
                           else _tool_loop_creation_matured_universal(decision, threshold['value']))
            else:
                continue
            if not (suggest.get('name') and matured
                    and float(decision.get('weight') or 0) >= min_weight):
                continue
            place = str(suggest.get('place') or '')
            base = Path(checkout) if scope == 'universal' and checkout else root_path
            target = str((Path(place) if Path(place).is_absolute() else base / place)) if place else ''
            row = dict(decision)
            row.update({'loop_scope': scope, 'loop_improve': False,
                        'loop_target': target, 'loop_task': L.tool_usage_decisions_task(decision)})
            candidates.append(row)
        elif kind == TOOL_USAGE_DECISION_IMPROVE:
            scope = _tool_loop_improve_scope(decision, inventory)
            if scope == 'project':
                matured = _tool_loop_creation_matured_improve(decision, threshold, universal=False)
            elif scope == 'universal' and universal_active:
                matured = _tool_loop_creation_matured_improve(decision, threshold, universal=True)
            else:
                continue
            if not (matured and float(decision.get('weight') or 0) >= min_weight):
                continue
            row = dict(decision)
            row.update({'loop_scope': scope, 'loop_improve': True,
                        'loop_target': '', 'loop_task': L.tool_usage_decisions_task(decision)})
            candidates.append(row)
    return {'schema': TOOL_LOOP_VERDICT_SCHEMA, 'root': str(root_path), 'project': project,
            'computed_t': float(now), 'ok': True, 'error': '', 'seen': seen,
            'threshold': effective, 'threshold_warning': threshold_warning,
            'universal_active': universal_active, 'checkout': checkout,
            'candidates': candidates}


def tool_loop_verdict_compute(root, project: str = '', now: float | None = None) -> dict:
    """Build and atomically store one project's verdict record; raises on a build failure.

    Search: compute loop verdict, build and store project verdict.
    """
    record = tool_loop_verdict_build(root, project, now=now)
    if not tool_loop_verdict_save(root, record):
        raise OSError('the loop verdict could not be stored')
    return record


def _tool_loop_verdict_read_json(path: Path) -> dict:
    """Read one small JSON object; missing or broken content reads as an empty dict."""
    try:
        data = json.loads(Path(path).read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _tool_loop_verdict_write_json(path: Path, data: dict) -> bool:
    """Write one JSON object atomically, 0600; never raises, True — written."""
    try:
        from clacoto_tools.file_.file_write_atomic import file_write_atomic
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        os.chmod(path.parent, 0o700)
        text = json.dumps(data, ensure_ascii=False, sort_keys=True, default=_json_default)
        file_write_atomic(str(path), text + '\n', mode=0o600)
        os.chmod(path, 0o600)
        return True
    except (OSError, TypeError, ValueError):
        return False


def _json_default(value):
    """JSON fallback for a decision's private sets and paths."""
    if isinstance(value, (set, frozenset)):
        return sorted(value, key=str)
    if isinstance(value, Path):
        return str(value)
    return str(value)
