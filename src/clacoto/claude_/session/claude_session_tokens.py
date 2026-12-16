"""Claude Code session summary from its transcript, read incrementally: tokens, title, background commands.

Search: session tokens from transcript, session title and background commands, generation speed tok/s, subscription window buckets.

The transcript is located by `claude_session_transcript_path`; every model reply carries
`message.usage`. Counted separately: "input" — uncached input + cache writes, "output" —
what the model wrote. On top of that — the weighted session cost (`units`, price weights
`CLAUDE_SESSION_TOKENS_WEIGHTS`, including cache reads): the subscription window percentage
comes from it. The harness extension adds its own weights (`savings_weights`, see `docs/claude_plugin_ext.md`).
Cache reads (`cache_read_input_tokens`) are left out of the counts: they repeat the whole context
on every step and pile up to tens of millions per hour, saying nothing about the work.

⚠ One model reply is written to the transcript as several lines (one per content block) with
one `message.id` and identical `usage` — without deduplication by `id` the count comes out
several times too high. The title is what Claude Code puts in the terminal tab header: the last
`custom-title` record (a human renamed the session), otherwise the last `ai-title`.
⚠ A `custom-title` record has never been seen live: the field name (`customTitle` or `title`) is
by analogy with `ai-title`/`aiTitle`; both are accepted.

Background commands (`shells`, `{number: {desc, at}}`) — the ones running now: a Bash call with
`run_in_background` carries a description (`description`), its result carries the task number
(`toolUseResult.backgroundTaskId`), and a `<task-notification>` with that number means it finished
(any status: completed, failed, killed). ⚠ The notification is written twice (the `queue-operation`
entry and the message) — removing it again is harmless. ⚠ A number without a notification survives
even after the Claude Code process dies: the caller prunes it — by the process start time (`at`).

The next goal round (`wakeup`, `{at, stop, delay}`; `delay` is the round frequency) — the last `ScheduleWakeup` call (`/loop`
without an interval): the record time plus `delaySeconds`, clamped to [60, 3600], as Claude Code
does; `stop` — the rounds are stopped.

Generation speed (`speed`, tok/s) — the session output divided by the reply time: from the request
being sent (the `api-request` line) to the last block of the same `message.id`. The time includes
waiting for the first token — this is the average speed as a human sees it. A reply longer than
`CLAUDE_SESSION_TOKENS_SPEED_GAP` (a dropped connection, machine sleep) is not counted. Each session's
speed is also written as a number to `CLAUDE_SESSION_TOKENS_SPEED_DIR/<id>` — the status line reads it
with the built-in `read`, without a process.

⚠ Transcripts are long (tens of MB) and the status line calls the count once a second: the file is
read on from where the last pass stopped; the state lives in `CLAUDE_SESSION_TOKENS_CACHE`.
A cached path that no longer exists (the project folder was renamed and the transcript moved) is
resolved again every pass, never frozen — through one transcript index built per pass, shared by
all sessions of the pass (`claude_session_transcript_pass`), not a scan per session: the same file
moved keeps the offset — its identity (device + inode, remembered at the last read) matches; a
different file, or an old record without the identity, is recounted from zero — one full pass,
correct counts and speed instead of a wrong offset on foreign content.
"""
import json
import os
import re
import time
from datetime import datetime

from clacoto.claude_.session.claude_session_transcript import claude_session_transcript_pass, \
    claude_session_transcript_path


# The harness extension module lives on the plugin's `scripts/` floor, which a wheel
# does not ship: there the name is None and a call fails at its site, never at import.
# (A module-level __getattr__ does not serve the module's own global lookups.)
try:
    from claude_plugin import claude_plugin_ext
except ImportError:
    claude_plugin_ext = None

# Incremental-read state: {sessionId: {path, offset, tin, tout, units, buckets, ids_tail, ai, custom,
# dev, ino}} — `dev`/`ino` are the transcript's device and inode at the last read: they tell a moved
# file (offset stays valid) from a different one (recount from zero).

# Anthropic prices per token relative to input (cache — fractions of the price): the base of the
# weighted basket `units`. The harness extension adds its own — see `_weights` below.
CLAUDE_SESSION_TOKENS_WEIGHTS = {'input': 1.0, 'output': 5.0, 'cache_read': 0.1, 'cache_write': 1.25}

# Weighted-token buckets by record time: width and how long to keep them (the subscription window is 5 h).
CLAUDE_SESSION_TOKENS_BUCKET = 600
CLAUDE_SESSION_TOKENS_KEEP = 6 * 3600
CLAUDE_SESSION_TOKENS_CACHE = '~/.cache/claude-session-tokens.json'

# How many recent reply ids to remember so a reply tail is not counted twice.
CLAUDE_SESSION_TOKENS_IDS = 64
# A reply longer than this many seconds does not enter the speed: a dropped connection, machine sleep, a retried request.
CLAUDE_SESSION_TOKENS_SPEED_GAP = 600
# Session speed as a number (tok/s) — one file per session, for the status line.
CLAUDE_SESSION_TOKENS_SPEED_DIR = '~/.cache/claude-session-speed'

# How many background-command calls to remember until the result with the task number arrives.
CLAUDE_SESSION_TOKENS_PENDING = 32


def claude_session_tokens(sessions: list) -> dict:
    """Tokens, title and background commands of sessions: `{sessionId: {tokens_in, tokens_out, units, title, shells}}`.

    Search: session token summary, tokens in out by session, session speed and title.

    `units` — the weighted cost in input tokens (including cache reads), over the whole life of the session;
    `buckets`, `buckets_in`, `buckets_out` — cost, input and output in 10-minute buckets
    (`{bucket start: number}`, the last 6 h) — for the **current** 5-hour window
    (`claude_session_tokens_since`). `shells` — running background commands `{number: {desc, at}}`;
    `wakeup` — the next `/loop` round: `{at, stop}`; `speed` — average generation speed, tok/s
    (0 — no measured replies yet).

    Args:
        sessions: `[{sessionId, cwd}]` — `cwd` is needed to find the transcript without a walk.

    A session without a transcript — zeroes and an empty title. Read on from the last position,
    with a shared on-disk cache.
    """
    cache = _claude_session_tokens_load()
    result = {}
    # One transcript index per pass: the dead paths of all sessions are resolved through a single
    # scan of the projects tree, not a glob per session (the status line builds the table every ~2 s).
    with claude_session_transcript_pass():
        for row in sessions:
            sid = row.get('sessionId') or ''
            if not sid:
                continue
            state = cache.get(sid) or {}
            path = state.get('path') or ''
            if not path or not os.path.exists(path):
                # The cached path is dead (a renamed project folder moved the transcript): resolve
                # again instead of freezing the state on the OSError branch forever.
                found = claude_session_transcript_path(sid, row.get('cwd') or '')
                if found and found != path:
                    state = _claude_session_tokens_relocate(state, found)
                path = found or path
            if not path:
                result[sid] = {'tokens_in': 0, 'tokens_out': 0, 'units': 0.0, 'buckets': {},
                               'buckets_in': {}, 'buckets_out': {}, 'title': '', 'shells': {}, 'wakeup': {},
                               'speed': 0.0}
                continue
            state = _claude_session_tokens_read(path, state)
            cache[sid] = state
            result[sid] = {'tokens_in': state['tin'], 'tokens_out': state['tout'], 'units': state['units'],
                           'buckets': state['buckets'], 'buckets_in': state['buckets_in'],
                           'buckets_out': state['buckets_out'],
                           'title': state['custom'] or state['ai'], 'shells': state['shells'],
                           'wakeup': state['wakeup'], 'speed': _claude_session_tokens_speed(state['speed'])}
            _claude_session_tokens_speed_save(sid, result[sid]['speed'])
    _claude_session_tokens_save(cache)
    return result


def claude_session_tokens_since(buckets: dict, since: float) -> float:
    """Weighted session cost since `since` (the start of the subscription window) — from the summary buckets."""
    edge = since - since % CLAUDE_SESSION_TOKENS_BUCKET
    return sum(value for key, value in (buckets or {}).items() if int(key) >= edge)


def _claude_session_tokens_bucket(stamp) -> int:
    # Start of the 10-minute bucket by the record stamp (ISO, `…Z`); no stamp — now.
    try:
        moment = datetime.fromisoformat(str(stamp).replace('Z', '+00:00')).timestamp()
    except ValueError:
        moment = time.time()
    return int(moment - moment % CLAUDE_SESSION_TOKENS_BUCKET)


def _claude_session_tokens_weights() -> dict:
    # The harness extension's weights are added to the price base (`savings_weights`,
    # docs/claude_plugin_ext.md): a broken or missing extension leaves the base.
    if claude_plugin_ext is None:
        return CLAUDE_SESSION_TOKENS_WEIGHTS
    return claude_plugin_ext.claude_plugin_ext_merge(claude_plugin_ext.CLAUDE_PLUGIN_EXT_SESSION, 'savings_weights',
                                       default=CLAUDE_SESSION_TOKENS_WEIGHTS)


def _claude_session_tokens_relocate(state: dict, path: str) -> dict:
    # The transcript was found at a new path. The same file moved (device and inode match the ones
    # remembered at the last read) keeps the offset and the counts; a different file — or an old
    # record without the identity — starts over from zero: a full re-read is one pass, while a
    # wrong offset on foreign content would corrupt the counts silently.
    try:
        info = os.stat(path)
    except OSError:
        return state
    if state.get('dev') == info.st_dev and state.get('ino') == info.st_ino:
        return dict(state, path=path)
    return {'path': path}


def _claude_session_tokens_read(path: str, state: dict) -> dict:
    offset, tin, tout = int(state.get('offset') or 0), int(state.get('tin') or 0), int(state.get('tout') or 0)
    units = float(state.get('units') or 0)
    buckets = dict(state.get('buckets') or {})
    buckets_in, buckets_out = dict(state.get('buckets_in') or {}), dict(state.get('buckets_out') or {})
    seen = list(state.get('ids_tail') or [])
    titles = {'ai': state.get('ai') or '', 'custom': state.get('custom') or ''}
    shells, pending = dict(state.get('shells') or {}), dict(state.get('pending') or {})
    wakeup = dict(state.get('wakeup') or {})
    # Speed measurement: {gen: seconds of replies, out: their output, start: request sent, mid, last, ok}.
    speed = dict(state.get('speed') or {})
    try:
        info = os.stat(path)
        size = info.st_size
        # The file was rewritten, or the cache record predates the split counts and background commands — start over.
        # A `wakeup` record without `delay` predates the round frequency: start over too.
        # A different inode at the same path — the transcript was replaced in place: start over as well.
        stale = 'wakeup' not in state or (state['wakeup'] and 'delay' not in state['wakeup'])
        replaced = state.get('ino') is not None and (info.st_dev, info.st_ino) != (state.get('dev'), state.get('ino'))
        if size < offset or replaced or 'buckets_out' not in state or 'speed' not in state or stale:
            offset, tin, tout, units, seen, titles = 0, 0, 0, 0.0, [], {'ai': '', 'custom': ''}
            buckets, buckets_in, buckets_out = {}, {}, {}
            shells, pending, wakeup, speed = {}, {}, {}, {}
        with open(path, 'rb') as handle:
            handle.seek(offset)
            chunk = handle.read()
    except OSError:
        return {'path': path, 'offset': offset, 'tin': tin, 'tout': tout, 'units': units,
                'buckets': buckets, 'buckets_in': buckets_in, 'buckets_out': buckets_out,
                'ids_tail': seen, 'shells': shells, 'pending': pending, 'wakeup': wakeup,
                'speed': speed, 'dev': state.get('dev'), 'ino': state.get('ino'), **titles}
    end = chunk.rfind(b'\n') + 1  # leave an unfinished line for the next pass
    weights = _claude_session_tokens_weights()  # call the extension once per read, not per line
    for line in chunk[:end].splitlines():
        if b'<task-notification>' in line:
            for number in re.findall(r'<task-id>(\w+)</task-id>', line.decode('utf-8', 'replace')):
                shells.pop(number, None)
        # The request being sent starts the reply for the speed measurement; the line is short, no JSON parsing.
        if line.startswith(b'{"type":"api-request"'):
            sent = re.search(rb'"timestamp":"([^"]+)"', line)
            if sent:
                speed['start'] = _claude_session_tokens_stamp(sent.group(1).decode())
        background = b'run_in_background' in line or b'backgroundTaskId' in line
        waking = b'"ScheduleWakeup"' in line
        if b'"usage"' not in line and b'-title"' not in line and not background and not waking:
            continue
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        if background:
            _claude_session_tokens_shells(entry, shells, pending)
        if waking:
            wakeup = _claude_session_tokens_wakeup(entry) or wakeup
        if entry.get('type') == 'ai-title':
            titles['ai'] = entry.get('aiTitle') or titles['ai']
            continue
        if entry.get('type') == 'custom-title':
            titles['custom'] = entry.get('customTitle') or entry.get('title') or titles['custom']
            continue
        message = entry.get('message') or {}
        usage, mid = message.get('usage') or {}, message.get('id')
        if usage and mid and entry.get('type') == 'assistant':
            _claude_session_tokens_speed_add(speed, mid, entry.get('timestamp'), int(usage.get('output_tokens') or 0))
        if not usage or (mid and mid in seen):
            continue
        if mid:
            seen = (seen + [mid])[-CLAUDE_SESSION_TOKENS_IDS:]
        fresh, write = int(usage.get('input_tokens') or 0), int(usage.get('cache_creation_input_tokens') or 0)
        out, read = int(usage.get('output_tokens') or 0), int(usage.get('cache_read_input_tokens') or 0)
        tin, tout = tin + fresh + write, tout + out
        cost = (fresh * weights['input'] + write * weights['cache_write']
                + out * weights['output'] + read * weights['cache_read'])
        units += cost
        bucket = str(_claude_session_tokens_bucket(entry.get('timestamp')))
        buckets[bucket] = buckets.get(bucket, 0.0) + cost
        buckets_in[bucket] = buckets_in.get(bucket, 0) + fresh + write
        buckets_out[bucket] = buckets_out.get(bucket, 0) + out
    edge = time.time() - CLAUDE_SESSION_TOKENS_KEEP
    buckets, buckets_in, buckets_out = ({key: value for key, value in table.items() if int(key) >= edge}
                                        for table in (buckets, buckets_in, buckets_out))
    return {'path': path, 'offset': offset + end, 'tin': tin, 'tout': tout, 'units': units,
            'buckets': buckets, 'buckets_in': buckets_in, 'buckets_out': buckets_out,
            'ids_tail': seen, 'shells': shells, 'pending': pending, 'wakeup': wakeup,
            'speed': speed, 'dev': info.st_dev, 'ino': info.st_ino, **titles}


def _claude_session_tokens_speed_add(speed: dict, mid: str, stamp, out: int) -> None:
    # A reply block: the first block of `mid` — timed from the request being sent, later ones — the increment since the previous block.
    at = _claude_session_tokens_stamp(stamp)
    if mid == speed.get('mid'):
        if speed.get('ok') and at > float(speed.get('last') or at):
            speed['gen'] = float(speed.get('gen') or 0) + at - float(speed['last'])
        speed['last'] = at
        return
    took = at - float(speed.get('start') or 0)
    speed.update(mid=mid, last=at, ok=0 < took <= CLAUDE_SESSION_TOKENS_SPEED_GAP)
    if speed['ok']:
        speed['gen'] = float(speed.get('gen') or 0) + took
        speed['out'] = int(speed.get('out') or 0) + out


def _claude_session_tokens_speed(speed: dict) -> float:
    gen = float((speed or {}).get('gen') or 0)
    return round(int(speed.get('out') or 0) / gen, 1) if gen > 0 else 0.0


def _claude_session_tokens_speed_save(sid: str, value: float) -> None:
    # The tok/s number into the session file — only on change (the table calls the count about once every 2 s).
    folder = os.path.expanduser(CLAUDE_SESSION_TOKENS_SPEED_DIR)
    path, text = os.path.join(folder, re.sub(r'[^\w-]', '', sid)), str(round(value)) if value else ''
    try:
        with open(path, encoding='utf-8') as handle:
            if handle.read() == text:
                return
    except OSError:
        pass
    try:
        os.makedirs(folder, exist_ok=True)
        with open(f'{path}.tmp', 'w', encoding='utf-8') as handle:
            handle.write(text)
        os.replace(f'{path}.tmp', path)
    except OSError:
        pass


def _claude_session_tokens_shells(entry: dict, shells: dict, pending: dict) -> None:
    # A background Bash call — remember the description until the result; a result with a number — the command is running.
    content = (entry.get('message') or {}).get('content')
    for block in content if isinstance(content, list) else []:
        if (block.get('type') == 'tool_use' and block.get('name') == 'Bash'
                and (block.get('input') or {}).get('run_in_background')):
            command = block['input'].get('command') or ''
            pending[block.get('id') or ''] = block['input'].get('description') or command[:80]
            for key in list(pending)[:-CLAUDE_SESSION_TOKENS_PENDING]:
                del pending[key]
        elif block.get('type') == 'tool_result' and block.get('tool_use_id') in pending:
            result = entry.get('toolUseResult')
            number = result.get('backgroundTaskId') if isinstance(result, dict) else ''
            desc = pending.pop(block['tool_use_id'])
            if number:
                shells[number] = {'desc': desc, 'at': _claude_session_tokens_stamp(entry.get('timestamp'))}


def _claude_session_tokens_wakeup(entry: dict) -> dict:
    # A ScheduleWakeup call: when it wakes up (`at`) or that the rounds are stopped (`stop`).
    content = (entry.get('message') or {}).get('content')
    for block in content if isinstance(content, list) else []:
        if block.get('type') == 'tool_use' and block.get('name') == 'ScheduleWakeup':
            given = block.get('input') or {}
            if given.get('stop'):
                return {'at': 0, 'stop': True, 'delay': 0}
            delay = min(max(float(given.get('delaySeconds') or 0), 60), 3600)
            return {'at': _claude_session_tokens_stamp(entry.get('timestamp')) + delay, 'stop': False, 'delay': delay}
    return {}


def _claude_session_tokens_stamp(stamp) -> float:
    try:
        return datetime.fromisoformat(str(stamp).replace('Z', '+00:00')).timestamp()
    except ValueError:
        return time.time()


def _claude_session_tokens_load() -> dict:
    try:
        with open(os.path.expanduser(CLAUDE_SESSION_TOKENS_CACHE), encoding='utf-8') as handle:
            return json.load(handle)
    except (OSError, ValueError):
        return {}


def _claude_session_tokens_save(cache: dict) -> None:
    path = os.path.expanduser(CLAUDE_SESSION_TOKENS_CACHE)
    tmp = f'{path}.{os.getpid()}.tmp'
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(tmp, 'w', encoding='utf-8') as handle:
            json.dump(cache, handle)
        os.replace(tmp, path)
    except OSError:
        pass
