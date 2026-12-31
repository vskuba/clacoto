"""The settled-decisions state file: the one owner of its path, format, schema and writes.

Search: decisions state file store, settled decisions json, decisions state lock atomic write
Documentation: tool_usage

`~/.cache/clacoto/usage/decisions.json` (`TOOL_USAGE_DECISIONS_STATE` overrides) holds one
entry per settled decision id (`{action, note, ts, weight, name, done}`) plus the reserved
`_schema` key. This module is the only place that knows the path, the format, the schema
migration, the backup and the read/write moves; the report (`tool_usage_decisions`) imports
and re-exports the public functions, so no caller and no add-on changes.

A read never rewrites: a missing file reads as `{}`, a broken one too (the pending and
hook readers stay cheap and failure-soft). A write migrates a legacy file first (backed up
to `<name>.bak`), then lands atomically through `file_write_atomic` at mode 0600, so a
reader never meets a half-written file. `tool_usage_decisions_store_state_change` is the write
every answer takes: one `fcntl` side-file lock, read, `build(prior)` makes the new entry,
atomic write — two processes settling answers concurrently lose nothing.
"""
import fcntl
import json
import os
import time
from pathlib import Path

from clacoto_tools.file_.file_write_atomic import file_write_atomic

# The machine-wide state file (outside any repo).
TOOL_USAGE_DECISIONS_STATE = Path.home() / '.cache' / 'clacoto' / 'usage' / 'decisions.json'
# The state-file schema: 2 — the settle-time lifecycle (accept/done leave the active list,
# re-open only on post-settle evidence). The reserved `_schema` key carries it; a legacy file
# (schema 1: a bare id map) is migrated on the next write, backed up to `<name>.bak` first.
TOOL_USAGE_DECISIONS_STATE_SCHEMA = 2
TOOL_USAGE_DECISIONS_STATE_SCHEMA_KEY = '_schema'
# The answer actions whose entries expire after `loop.answer_keep_days` days.
TOOL_USAGE_DECISIONS_STATE_ANSWER_ACTIONS = ('accept', 'done', 'reject', 'later', 'snooze')


def tool_usage_decisions_store_state_path() -> Path:
    """The machine-wide state file; `TOOL_USAGE_DECISIONS_STATE` overrides the default.

    Search: machine wide state file path, decisions state location with override, where usage decisions state lives
    """
    return Path(os.environ.get('TOOL_USAGE_DECISIONS_STATE') or TOOL_USAGE_DECISIONS_STATE)


def tool_usage_decisions_store_state_keep(state: dict, keep_days: int | None = None,
                                          now: float | None = None) -> dict:
    """The state with answers older than `keep_days` days left out; malformed entries stay.

    Search: forget old tool answers, filter expired decisions state, keep answers for days.

    The one expiry rule: an entry whose action is an answer and whose timestamp is usable is
    absent when `now - ts > keep_days * 86400`. Entries without a usable timestamp and the
    reserved `_schema` key are never dropped. `keep_days` None keeps every entry.
    """
    if keep_days is None:
        return dict(state or {})
    try:
        limit = float(keep_days) * 86400.0
    except (TypeError, ValueError):
        return dict(state or {})
    stamp = time.time() if now is None else now
    out = {}
    for key, entry in (state or {}).items():
        if key == TOOL_USAGE_DECISIONS_STATE_SCHEMA_KEY or not isinstance(entry, dict):
            out[key] = entry
            continue
        action = str(entry.get('action') or '')
        try:
            ts = int(entry.get('ts') or 0)
        except (TypeError, ValueError):
            ts = 0
        if action in TOOL_USAGE_DECISIONS_STATE_ANSWER_ACTIONS and ts > 0 and stamp - ts > limit:
            continue
        out[key] = entry
    return out


def tool_usage_decisions_store_state_load(path: str = '', now: float | None = None,
                                          keep_days: int | None = None) -> dict:
    """The settled-decisions state `{id: {action, note, ts, weight, name, done}}`; empty when absent.

    A legacy file (schema 1, no `_schema` key) is returned as it is — the fields the lifecycle
    needs (`action`, `ts`) are already there; the migration to schema 2 happens on the next
    write (`tool_usage_decisions_store_state_save`), never on a read. A broken file reads as `{}`:
    a reader never guesses, the next write decides. When `keep_days` is given, answers older
    than that many days are left out of the returned copy (the file is unchanged).

    Search: load the decisions state, read settled tool decisions, the decisions state file.
    """
    target = Path(path) if path else tool_usage_decisions_store_state_path()
    if not target.is_file():
        return {}
    try:
        data = json.loads(target.read_text(encoding='utf-8'))
        state = data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}
    return tool_usage_decisions_store_state_keep(state, keep_days=keep_days, now=now)


def tool_usage_decisions_store_migrate_state(state: dict) -> dict:
    """A settled-decisions state normalized to the current schema; ids and actions kept.

    Every entry gains the full field set (`action, note, ts, weight, name, done`); an `accept`
    stays `accept`, a `done` carries `done: True`, nothing is dropped. The reserved `_schema`
    key marks the version — it is never a decision id (ids are 12-hex hashes). A malformed
    entry is kept as it is: a migration must not lose a settlement it cannot parse.

    Search: migrate the decisions state, normalize the legacy decision schema, keep decision ids.
    """
    out = {key: value for key, value in (state or {}).items()
           if key != TOOL_USAGE_DECISIONS_STATE_SCHEMA_KEY}
    for key, entry in out.items():
        if not isinstance(entry, dict):
            continue
        action = str(entry.get('action') or '')
        try:
            ts = int(entry.get('ts') or 0)
        except (TypeError, ValueError):
            ts = 0
        try:
            weight = float(entry.get('weight') or 0)
        except (TypeError, ValueError):
            weight = 0.0
        out[key] = {'action': action, 'note': str(entry.get('note') or ''), 'ts': ts,
                    'weight': weight, 'name': str(entry.get('name') or ''),
                    'done': bool(entry.get('done')) or action == 'done',
                    **({'row': entry['row']} if isinstance(entry.get('row'), dict) else {})}
    out[TOOL_USAGE_DECISIONS_STATE_SCHEMA_KEY] = TOOL_USAGE_DECISIONS_STATE_SCHEMA
    return out


def tool_usage_decisions_store_state_save(state: dict, path: str = '', now: float | None = None,
                                          keep_days: int | None = None) -> bool:
    """Write the state file (0600, outside any repo); never throws. True — written.

    The state is migrated to the current schema first. A legacy file on disk is backed up to
    `<name>.bak` before the rewrite (once — the backup keeps the pre-migration original);
    ids, actions and notes survive the migration unchanged. An answer older than `keep_days`
    days is physically dropped from the next write when `keep_days` is given.

    Search: save the decisions state, write settled decisions, back up the legacy state file.
    """
    target = Path(path) if path else tool_usage_decisions_store_state_path()
    state = tool_usage_decisions_store_state_keep(state, keep_days=keep_days, now=now)
    return _write_state(tool_usage_decisions_store_migrate_state(state), target)


def tool_usage_decisions_store_state_change(entry_id: str, build, path: str = '',
                                               now: float | None = None,
                                               keep_days: int | None = None):
    """Change one entry under the file lock: read, `build(prior)` makes the entry, write atomically.

    Args:
        entry_id: the decision id to change.
        build: `build(prior) -> entry dict | None`; `prior` is the entry stored for
            `entry_id`, or None when the id has none. Returning None leaves the file
            untouched and answers None; a dict is stored (migrated) and returned as saved.
        path: a custom state file; empty — the machine-wide one.
        now: epoch seconds for the answer age check; empty — the current time.
        keep_days: answer lifetime in days; empty — keep every entry.

    Returns:
        the entry as saved (migrated, full field set), None when `build` made no change,
        or `{'error': ...}` naming the file when the read or the write stumbled. A broken
        file on disk is never overwritten: the answer is refused, the bytes stay.

    Search: change one decisions state entry, locked read modify write decisions, update a settled decision entry.
    """
    target = Path(path) if path else tool_usage_decisions_store_state_path()
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
    except OSError as error:
        return {'error': f'cannot create {target.parent} for {target}: {error}'}
    lock = target.with_name(target.name + '.lock')
    try:
        handle = open(lock, 'a+', encoding='utf-8')
    except OSError as error:
        return {'error': f'cannot lock {target}: {error}'}
    with handle:
        fcntl.flock(handle, fcntl.LOCK_EX)
        try:
            if target.is_file():
                try:
                    raw = target.read_text(encoding='utf-8')
                except OSError as error:
                    return {'error': f'cannot read {target}: {error}'}
                try:
                    state = json.loads(raw)
                except ValueError:
                    return {'error': f'{target} is not valid JSON'}
                if not isinstance(state, dict):
                    return {'error': f'{target} does not hold a decisions state'}
            else:
                state = {}
            state = tool_usage_decisions_store_state_keep(state, keep_days=keep_days, now=now)
            prior = state.get(entry_id)
            entry = build(prior if isinstance(prior, dict) else None)
            if entry is None:
                return None
            if not isinstance(entry, dict):
                return {'error': f'build returned {type(entry).__name__} for {entry_id}'}
            state[entry_id] = entry
            migrated = tool_usage_decisions_store_migrate_state(state)
            if not _write_state(migrated, target):
                return {'error': f'cannot write {target}'}
            return migrated[entry_id]
        finally:
            fcntl.flock(handle, fcntl.LOCK_UN)



def tool_usage_decisions_store_state_change_many(entry_ids, build, path: str = '',
                                                    now: float | None = None,
                                                    keep_days: int | None = None):
    """Change several entries under ONE lock: read, `build(entry_id, prior)`, write once atomically.

    Search: settle joined decision atomically, change many decision entries, one state write

    `tool_usage_decisions_store_state_change` answers one id; a joined decision is settled as
    its member ids plus its tool-level id at once, so the page action must never leave half of
    one answer on disk. The callback receives the id and the stored entry for it (or None); a
    None answer leaves that id untouched, a dict is stored. Every changed entry is migrated and
    written in one atomic move, so a reader sees all or nothing.

    Args:
        entry_ids: the decision ids to change, in order; duplicates collapse.
        build: `build(entry_id, prior) -> entry dict | None`.
        path: a custom state file; empty — the machine-wide one.
        now: epoch seconds for the answer age check; empty — the current time.
        keep_days: answer lifetime in days; empty — keep every entry.

    Returns:
        dict `{id: saved_entry}` for the changed ids, or `{'error': ...}` naming the file when
        the read or the write stumbled (a broken file is never overwritten).
    """
    ids = []
    for one in entry_ids or ():
        key = str(one or '')
        if key and key not in ids:
            ids.append(key)
    target = Path(path) if path else tool_usage_decisions_store_state_path()
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
    except OSError as error:
        return {'error': f'cannot create {target.parent} for {target}: {error}'}
    lock = target.with_name(target.name + '.lock')
    try:
        handle = open(lock, 'a+', encoding='utf-8')
    except OSError as error:
        return {'error': f'cannot lock {target}: {error}'}
    with handle:
        fcntl.flock(handle, fcntl.LOCK_EX)
        try:
            if target.is_file():
                try:
                    raw = target.read_text(encoding='utf-8')
                except OSError as error:
                    return {'error': f'cannot read {target}: {error}'}
                try:
                    state = json.loads(raw)
                except ValueError:
                    return {'error': f'{target} is not valid JSON'}
                if not isinstance(state, dict):
                    return {'error': f'{target} does not hold a decisions state'}
            else:
                state = {}
            state = tool_usage_decisions_store_state_keep(state, keep_days=keep_days, now=now)
            saved = {}
            for entry_id in ids:
                prior = state.get(entry_id)
                entry = build(entry_id, prior if isinstance(prior, dict) else None)
                if entry is None:
                    continue
                if not isinstance(entry, dict):
                    return {'error': f'build returned {type(entry).__name__} for {entry_id}'}
                state[entry_id] = entry
                saved[entry_id] = entry
            if not saved:
                return {}
            migrated = tool_usage_decisions_store_migrate_state(state)
            if not _write_state(migrated, target):
                return {'error': f'cannot write {target}'}
            return {entry_id: migrated[entry_id] for entry_id in saved}
        finally:
            fcntl.flock(handle, fcntl.LOCK_UN)

def _write_state(state: dict, target: Path) -> bool:
    """Write the (already migrated) state atomically, backing up a legacy file first. Never throws."""
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        if target.is_file():
            raw = target.read_text(encoding='utf-8')
            try:
                old = json.loads(raw)
            except ValueError:
                old = None
            if not (isinstance(old, dict)
                    and old.get(TOOL_USAGE_DECISIONS_STATE_SCHEMA_KEY) == TOOL_USAGE_DECISIONS_STATE_SCHEMA):
                file_write_atomic(str(target.with_name(target.name + '.bak')), raw, mode=0o600)
        file_write_atomic(str(target), json.dumps(state, ensure_ascii=False, indent=1),
                          mode=0o600)
        return True
    except (OSError, TypeError, ValueError):
        return False
