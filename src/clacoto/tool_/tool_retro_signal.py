"""The core's retro signal store: parsed retro blocks as decisions material, never trusted memory.

Search: retro decision signals, retro signal store, content hash dedupe, retro signals to decisions.
Documentation: tool_usage

The core PostToolUse hook parses one ```retro block and calls `tool_retro_signal_add`. Every retro
item becomes one contributed decision signal: `searched_not_found` and a reusable `hand_written`
can open a create row; `hook_block` / `suggestion` add weight to a matching row, and a `time_sink`
adds its lost minutes. The entries are SIGNAL material only: they never promote to a
trusted search-memory record by themselves. A content hash dedupes the same retro delivered more
than once, and every row names the session and project it arrived at.

The store lives outside any repository (`~/.cache/clacoto/usage/retro-signals.jsonl`); the report
reads it beside the plugins' signal providers.
"""
import fcntl
import hashlib
import json
import os
import time
from pathlib import Path

# The store file outside any repository; read at call time so a temporary HOME redirects it.
TOOL_RETRO_SIGNAL_FILE = '~/.cache/clacoto/usage/retro-signals.jsonl'
# The record schema version carried by the store.
TOOL_RETRO_SIGNAL_SCHEMA = 1
# The `source` every core retro signal carries in the decisions report.
TOOL_RETRO_SIGNAL_SOURCE = 'retro'
# Retro item key to the decisions signal kind; `time_sinks` plural keeps its minutes. The old
# `gate_blocks` key of stored rows maps to the same `hook_block` kind as the new `hook_blocks`.
TOOL_RETRO_SIGNAL_KINDS = {
    'searched_not_found': 'searched_not_found',
    'hand_written': 'hand_written',
    'hook_blocks': 'hook_block',
    'gate_blocks': 'hook_block',
    'time_sinks': 'time_sink',
    'suggestions': 'suggestion',
}


def tool_retro_signal_path() -> Path:
    """The signal store path, resolved at call time.

    Search: retro signal store path, where retro signals are kept.
    """
    return Path(os.path.expanduser(TOOL_RETRO_SIGNAL_FILE))


def tool_retro_signal_add(normalized: dict, *, session: str = '', project: str = '',
                          ts: float = None) -> bool:
    """Store one normalized retro block once; True — a new record landed, False — duplicate.

    The content hash is canonical over the normalized object, so the same retro delivered in a
    second answer, through a second channel or on a later day lands only once. The record keeps
    the arriving session and project; every item keeps its full shape.

    Search: add a retro signal, ingest a retro block, store retro decision material once.
    """
    if not isinstance(normalized, dict):
        return False
    key = tool_retro_signal_hash(normalized)
    target = tool_retro_signal_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    lock = target.with_name(target.name + '.lock')
    with open(lock, 'a+', encoding='utf-8') as handle:
        fcntl.flock(handle, fcntl.LOCK_EX)
        try:
            if key in {record.get('key') for record in tool_retro_signal_records()}:
                return False
            record = {'schema': TOOL_RETRO_SIGNAL_SCHEMA, 'key': key,
                      'ts': float(ts if ts is not None else time.time()),
                      'session': str(session or ''), 'project': str(project or ''),
                      'items': normalized}
            with open(target, 'a', encoding='utf-8') as out:
                out.write(json.dumps(record, ensure_ascii=False, sort_keys=True) + '\n')
            os.chmod(target, 0o600)
            return True
        finally:
            fcntl.flock(handle, fcntl.LOCK_UN)


def tool_retro_signal_hash(normalized: dict) -> str:
    """The canonical content hash of one normalized retro block.

    Search: retro signal content hash, dedupe hash for a stored retro.
    """
    payload = json.dumps(normalized if isinstance(normalized, dict) else {},
                         sort_keys=True, ensure_ascii=False, separators=(',', ':'))
    return hashlib.sha256(payload.encode('utf-8')).hexdigest()


def tool_retro_signal_records() -> list:
    """The stored signal records; a missing or broken line is skipped, never a crash.

    Search: read retro signal records, stored retro signals, load retro signal jsonl.
    """
    target = tool_retro_signal_path()
    try:
        lines = target.read_text(encoding='utf-8', errors='replace').splitlines()
    except OSError:
        return []
    out = []
    for line in lines:
        try:
            record = json.loads(line)
        except ValueError:
            continue
        if isinstance(record, dict) and record.get('key') and isinstance(record.get('items'), dict):
            out.append(record)
    return out


def tool_retro_signal_all_records(window: dict | None = None) -> list:
    """Every retro record the report reads: the core store plus installed extension sources.

    Search: merged retro records, extension retro sources, card retro records for report.

    The core store is one provider, not the whole feed: the extension seam
    `clacoto_retro_sources(window)` returns normalized card/retro records from the installed
    plugins and sidecars. A broken source contributes nothing (the seam is failure-soft); an
    exact duplicate identity is folded once so a source that also mirrors the core store never
    doubles the report.
    """
    out, seen = [], set()

    def _add(record: dict) -> None:
        if not isinstance(record, dict) or not isinstance(record.get('items'), dict):
            return
        key = str(record.get('key') or '')
        if key:
            identity = ('key', key)
        else:
            identity = ('record', str(record.get('source') or ''),
                        str(record.get('card') or ''), str(record.get('session') or ''),
                        str(record.get('project') or ''), str(record.get('ts') or ''),
                        tool_retro_signal_hash(record['items']))
        if identity in seen:
            return
        seen.add(identity)
        out.append(record)

    for record in tool_retro_signal_records():
        _add(record)
    try:
        from clacoto.clacoto.clacoto_stats_sections import (  # noqa: PLC0415
            clacoto_retro_sources)
        contributed = clacoto_retro_sources(dict(window or {}))
    except Exception:                    # noqa: BLE001 — an unreadable seam means core records only
        contributed = []
    for record in contributed or []:
        _add(record)
    return out


def tool_retro_signal_rows() -> list:
    """The stored retro records as the decisions report's contributed-signal rows.

    Search: retro signals for decisions, contributed retro signal rows, retro store provider.
    """
    rows, seen = [], set()
    for record in tool_retro_signal_records():
        key = str(record.get('key') or '')
        if not key or key in seen:
            continue
        seen.add(key)
        rows.extend(_tool_retro_signal_rows(record))
    return rows


def _tool_retro_signal_rows(record: dict) -> list:
    """One stored retro record to zero-or-more signals rows; empty lists contribute nothing."""
    items = record.get('items') if isinstance(record.get('items'), dict) else {}
    source = TOOL_RETRO_SIGNAL_SOURCE
    base = {'source': source, 'ts': record.get('ts') or 0,
            'session': str(record.get('session') or ''),
            'project': str(record.get('project') or ''),
            'card': str(record.get('session') or '')}
    out = []
    for key, kind in TOOL_RETRO_SIGNAL_KINDS.items():
        for item in items.get(key) or []:
            if key != 'suggestions' and not isinstance(item, dict):
                continue
            row = _tool_retro_signal_row(key, kind, item)
            if row:
                out.append({**base, **row})
    return out


def _tool_retro_signal_row(key: str, kind: str, item: dict) -> dict | None:
    """One retro item to one signal row; an empty intent is dropped."""
    if key == 'searched_not_found':
        what = str(item.get('query') or '').strip()
        note = str(item.get('what_i_did_instead') or '').strip()
    elif key == 'hand_written':
        what = str(item.get('what') or '').strip()
        note = str(item.get('where') or '').strip()
    elif key in ('hook_blocks', 'gate_blocks'):
        what = str(item.get('hook') or item.get('gate') or '').strip()
        why = str(item.get('why') or '').strip()
        resolved = str(item.get('resolved') or '').strip()
        note = '; '.join(part for part in (why, resolved) if part)
    elif key == 'time_sinks':
        what = str(item.get('what') or '').strip()
        note = ''
    else:
        if isinstance(item, str):
            what = item.strip()
        elif isinstance(item, dict):
            what = str(item.get('suggestion') or item.get('what') or '').strip()
        else:
            what = ''
        note = ''
    if not what and kind != 'time_sink':
        return None
    out = {'kind': kind, 'what': what, 'note': note}
    if kind == 'hand_written':
        out['reusable'] = bool(item.get('reusable')) if isinstance(item, dict) else False
    if kind == 'time_sink':
        try:
            out['minutes'] = max(0.0, float(item.get('minutes') or 0))
        except (TypeError, ValueError):
            out['minutes'] = 0.0
    proposed = item.get('proposed') if isinstance(item, dict) else None
    if isinstance(proposed, dict) and str(proposed.get('name') or '').strip():
        out['proposed'] = {'name': str(proposed['name']).strip().lower(),
                           'namespace': str(proposed.get('namespace') or '').strip(),
                           'scope': str(proposed.get('scope') or '').strip()}
    return out
