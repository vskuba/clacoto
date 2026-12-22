"""Transcript token counts for the stats report: per day, session and project — counts only.

Search: transcript token counts per day session project, tokens collector for the stats report,
cache transcript tokens by mtime and size, hook overhead share of the session wall span.
Documentation: tool_report

The Claude Code transcript (`~/.claude/projects/<slug>/<sessionId>.jsonl`) carries `message.usage`
on assistant rows: `input_tokens`, `output_tokens`, `cache_read_input_tokens`,
`cache_creation_input_tokens`. This module counts those numbers and nothing else — it never reads
or stores prompt or answer text (the counting pattern of `claude_session_tokens`: one reply is
several lines with an identical `usage`, so rows are deduplicated by `message.id`).

The collection reuses `claude_session_transcript_index` (one scan of the projects tree) and keeps
an on-disk cache keyed by each file's device, inode, mtime and size: an unchanged file is not read
again, a grown file is read from the last offset, a replaced or shrunk file is recounted from zero.
That keeps `cct stats` fast over a large transcripts tree — only the changed bytes are parsed.

The session wall span is the transcript's last write (mtime) minus its first entry timestamp; the
hooks section pairs `hook.timing` total_ms against it for the overhead share.

Privacy: only the four token counts, the session id, the project (the cwd's basename) and the
timestamps leave this module — no query, prompt, answer or title text.
"""
import json
import os
import time
from datetime import datetime
from pathlib import Path

from clacoto.claude_.session.claude_session_transcript import claude_session_transcript_index
from clacoto.tool_.tool_stats_base import _tool_stats_repo_name

# The on-disk cache: {transcript path: {dev, ino, mtime, size, offset, days, ids_tail, first_t, project}}.
TOOL_STATS_TOKENS_CACHE = '~/.cache/clacoto/stats-tokens.json'
# The cache's own version: the project label a record carries is the OUTCOME OF THE PROJECT RULE, so
# a change of that rule invalidates every record — the same discipline `tool_stats_time` follows.
TOOL_STATS_TOKENS_CACHE_V = 2
# How many recent reply ids to remember so a reply tail is not counted twice across incremental reads.
TOOL_STATS_TOKENS_IDS = 64
# The head probe budget: the first timestamp and cwd usually sit in the first few records.
TOOL_STATS_TOKENS_HEAD_BYTES = 16384
# The per-day count tuple order: input (uncached), output, cache read, cache creation.
TOOL_STATS_TOKENS_SPLITS = ('input', 'output', 'cache_read', 'cache_creation')


def tool_stats_tokens_collect(since: float = 0.0, cache_path: str = '') -> dict:
    """Count transcript tokens per session: `{sessionId: {project, days, first_t, last_t, span_ms, total}}`.

    Search: collect transcript tokens per session, tokens per day from the transcripts,
    the stats tokens collector

    One scan of the projects tree (`claude_session_transcript_index`); each file is read only when
    its mtime/size moved past the cache. `days` maps a local day label to the four counts
    `[input, output, cache_read, cache_creation]`; `total` is their sum over the window; `span_ms`
    is the session wall span (last write minus first entry). A file with no activity since `since`
    is skipped, as is a session whose counted tokens sum to zero (nothing to report). Failure-soft:
    an unreadable file is passed by, the cache never breaks the report.

    Args:
        since: the window start (epoch seconds); 0 — the whole transcript retention.
        cache_path: the cache file; empty — `~/.cache/clacoto/stats-tokens.json` (the test home
            isolates it). The cache is pruned to the transcripts still present in the tree.

    Returns:
        dict: `{sessionId: {'project', 'days', 'first_t', 'last_t', 'span_ms', 'total'}}`;
        no transcripts — an empty dict.
    """
    index = claude_session_transcript_index()
    if not index:
        return {}
    cache = _tool_stats_tokens_cache_load(cache_path)
    since_day = datetime.fromtimestamp(since).strftime('%Y-%m-%d') if since else ''
    out = {}
    for sid, path in index.items():
        try:
            info = os.stat(path)
        except OSError:
            continue
        if since and info.st_mtime < since:
            continue
        state = cache.get(path) or {}
        unchanged = (state.get('dev') == info.st_dev and state.get('ino') == info.st_ino
                     and state.get('mtime') == info.st_mtime and state.get('size') == info.st_size
                     and isinstance(state.get('days'), dict))
        if not unchanged:
            state = _tool_stats_tokens_read(path, state, info)
            cache[path] = state
        days = {day: row for day, row in (state.get('days') or {}).items()
                if not since_day or day >= since_day}
        if not days:
            continue
        total = sum(sum(row) for row in days.values())
        if total <= 0:
            continue  # a session with no counted tokens carries nothing for this section
        first_t = float(state.get('first_t') or 0.0)
        last_t = float(info.st_mtime)
        out[sid] = {
            'project': _tool_stats_repo_name(str(state.get('cwd') or ''),
                                             str(state.get('project') or '')),
            'days': days, 'first_t': first_t, 'last_t': last_t,
            'span_ms': max(0.0, (last_t - first_t) * 1000) if first_t else 0.0,
            'total': total,
        }
    live = set(index.values())
    cache = {path: state for path, state in cache.items() if path in live}
    _tool_stats_tokens_cache_save(cache, cache_path)
    return out


def tool_stats_tokens_buckets(tokens: dict, hook_events: list, data: dict, items: dict) -> None:
    """Fill the tokens section's per-day×project buckets and the session item metadata.

    Search: bucket transcript tokens per day and project, tokens section data, hook overhead share buckets

    The four counts and a `tokens_total` are additive per day. The hook overhead share pairs each
    session's `hook.timing` total_ms (bucketed by the event day) against its wall span: the span is
    spread over the session's active days in proportion to the day's tokens, so `hook_ms` and
    `span_ms` stay additive and any interval's ratio is meaningful. Only sessions with a transcript
    contribute hook time — a session without a wall span cannot carry a share. The per-session tuple
    is `[total, input, output, cache_read, cache_creation, hook_ms, span_ms]`.

    Args:
        tokens: the `tool_stats_tokens_collect` result.
        hook_events: the live `hook.timing` journal envelopes (session, t, payload.total_ms).
        data: the section data dict (`data['tokens'][day][project]`).
        items: the section items dict (`items['tokens']['session_tokens'][sid]`).
    """
    hook_by_session: dict = {}
    for event in hook_events:
        sid = str(event.get('session') or '')
        if not sid:
            continue
        day = datetime.fromtimestamp(float(event.get('t') or 0)).strftime('%Y-%m-%d')
        ms = float((event.get('payload') or {}).get('total_ms') or 0)
        slot = hook_by_session.setdefault(sid, {})
        slot[day] = slot.get(day, 0.0) + ms
    metas = items.setdefault('session_tokens', {})
    for sid, info in tokens.items():
        proj = info['project']
        total = info['total'] or 0
        span = float(info.get('span_ms') or 0.0)
        metas.setdefault(sid, {'project': proj, 'first_t': info.get('first_t') or 0.0,
                               'short': sid[:8]})
        days = info['days']
        last_day = max(days) if days else ''
        hooks = hook_by_session.get(sid) or {}
        for day, row in days.items():
            tin, tout, tread, twrite = (list(row) + [0, 0, 0, 0])[:4]
            day_total = tin + tout + tread + twrite
            if total > 0:
                span_share = span * day_total / total
            else:
                span_share = span if day == last_day else 0.0
            hook_ms = hooks.get(day, 0.0)
            bucket = data.setdefault(day, {}).setdefault(proj, {})
            bucket['tokens_input'] = bucket.get('tokens_input', 0) + tin
            bucket['tokens_output'] = bucket.get('tokens_output', 0) + tout
            bucket['tokens_cache_read'] = bucket.get('tokens_cache_read', 0) + tread
            bucket['tokens_cache_creation'] = bucket.get('tokens_cache_creation', 0) + twrite
            bucket['tokens_total'] = bucket.get('tokens_total', 0) + day_total
            bucket['hook_ms'] = bucket.get('hook_ms', 0.0) + hook_ms
            bucket['span_ms'] = bucket.get('span_ms', 0.0) + span_share
            sess = bucket.setdefault('session_tokens', {}).setdefault(sid, [0, 0, 0, 0, 0, 0.0, 0.0])
            sess[0] += day_total
            sess[1] += tin
            sess[2] += tout
            sess[3] += tread
            sess[4] += twrite
            sess[5] += hook_ms
            sess[6] += span_share


def _tool_stats_tokens_read(path: str, state: dict, info) -> dict:
    """Read one transcript from the cached offset (or from zero) into per-day counts; the new state.

    A grown file of the same device+inode continues from `offset`; a shrunk or replaced file starts
    over. Only assistant rows with `message.usage` are parsed (a bytes filter skips the rest), and
    `message.id` deduplicates the several lines of one reply. The first timestamp and the project
    come from a small head probe; the wall span's end is the file's mtime.
    """
    same_file = state.get('dev') == info.st_dev and state.get('ino') == info.st_ino
    offset = int(state.get('offset') or 0) if same_file else 0
    if not same_file or info.st_size < offset:
        offset = 0
    if offset:
        days = {day: list(row) for day, row in (state.get('days') or {}).items()}
        ids_tail = list(state.get('ids_tail') or [])
        first_t = float(state.get('first_t') or 0.0)
        cwd = str(state.get('cwd') or '')
        project = str(state.get('project') or '')
    else:
        days, ids_tail = {}, []
        first_t, cwd = _tool_stats_tokens_head(path)
        project = _tool_stats_repo_name(cwd, '')
    seen = set(ids_tail)
    try:
        with open(path, 'rb') as handle:
            handle.seek(offset)
            chunk = handle.read()
    except OSError:
        return {'dev': info.st_dev, 'ino': info.st_ino, 'mtime': info.st_mtime, 'size': info.st_size,
                'offset': offset, 'days': days, 'ids_tail': ids_tail, 'first_t': first_t,
                'cwd': cwd, 'project': project}
    end = chunk.rfind(b'\n') + 1  # leave an unfinished line for the next pass
    for line in chunk[:end].splitlines():
        if b'"usage"' not in line:
            continue
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        if entry.get('type') != 'assistant':
            continue
        message = entry.get('message') or {}
        usage, mid = message.get('usage') or {}, message.get('id')
        if not usage or (mid and mid in seen):
            continue
        if mid:
            seen.add(mid)
            ids_tail = (ids_tail + [mid])[-TOOL_STATS_TOKENS_IDS:]
        moment = _tool_stats_tokens_stamp(entry.get('timestamp'))
        if not moment:
            continue
        if not cwd:
            cwd = str(entry.get('cwd') or '')
        day = datetime.fromtimestamp(moment).strftime('%Y-%m-%d')
        row = days.setdefault(day, [0, 0, 0, 0])
        row[0] += int(usage.get('input_tokens') or 0)
        row[1] += int(usage.get('output_tokens') or 0)
        row[2] += int(usage.get('cache_read_input_tokens') or 0)
        row[3] += int(usage.get('cache_creation_input_tokens') or 0)
    return {'v': TOOL_STATS_TOKENS_CACHE_V,
            'dev': info.st_dev, 'ino': info.st_ino, 'mtime': info.st_mtime, 'size': info.st_size,
            'offset': offset + end, 'days': days, 'ids_tail': ids_tail, 'first_t': first_t,
            'cwd': cwd, 'project': _tool_stats_repo_name(cwd, project)}


def _tool_stats_tokens_head(path: str):
    """The first entry timestamp and the working folder from the head of a transcript."""
    first_t, cwd = 0.0, ''
    try:
        with open(path, 'rb') as handle:
            chunk = handle.read(TOOL_STATS_TOKENS_HEAD_BYTES)
    except OSError:
        return first_t, cwd
    for line in chunk.splitlines()[:40]:
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        if not first_t:
            first_t = _tool_stats_tokens_stamp(entry.get('timestamp'))
        if not cwd:
            cwd = str(entry.get('cwd') or '')
        if first_t and cwd:
            break
    return first_t, cwd


def _tool_stats_tokens_stamp(value) -> float:
    """An ISO transcript timestamp (`…Z`) as epoch seconds; unparsable — 0."""
    try:
        return datetime.fromisoformat(str(value).replace('Z', '+00:00')).timestamp()
    except (ValueError, TypeError):
        return 0.0


def _tool_stats_tokens_cache_file(cache_path: str = '') -> Path:
    """The cache file: an explicit path or the default layout (the home is read at call time)."""
    if cache_path:
        return Path(cache_path)
    return Path(os.path.expanduser(TOOL_STATS_TOKENS_CACHE))


def _tool_stats_tokens_cache_load(cache_path: str = '') -> dict:
    """The cache dict of the current version; a missing, broken or stale file — an empty cache.

    Search: tokens cache load, tokens cache invalidation, project rule version.

    Records written by an older rule carry a project label the report no longer uses, so they are
    dropped rather than trusted: a full recount is correct and cheap, a half-old model is not.
    """
    try:
        data = json.loads(_tool_stats_tokens_cache_file(cache_path).read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict):
        return {}
    return {path: state for path, state in data.items()
            if isinstance(state, dict) and state.get('v') == TOOL_STATS_TOKENS_CACHE_V}


def _tool_stats_tokens_cache_save(cache: dict, cache_path: str = '') -> None:
    """Write the cache atomically (a temp file beside it, then rename); failure-soft."""
    target = _tool_stats_tokens_cache_file(cache_path)
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp = target.with_name(f'{target.name}.{os.getpid()}.tmp')
        tmp.write_text(json.dumps(cache, ensure_ascii=False, separators=(',', ':')), encoding='utf-8')
        os.replace(tmp, target)
    except OSError:
        pass
