"""The summary of a Claude Code session from its transcript, read further as it grows: tokens, title, background commands.

The transcript is found by `claude_session_transcript_path`; every model answer has `message.usage`.
The count is separate: "input" is the input without the cache plus the write into the cache, "output" is
what the model wrote. On top — the weighted price of a session (`units`, the price weights
`CLAUDE_SESSION_TOKENS_WEIGHTS`, with cache reading): the subscription window percentage comes from it.
The harness extension tops it up with its own weights (`savings_weights`, see `docs/claude_plugin_ext.md`).
Reading from the cache (`cache_read_input_tokens`) is not included: it repeats the whole context at every
step and runs into tens of millions per hour while saying nothing about the work.

⚠ One model answer is written into the transcript by several lines (per content block) with one
`message.id` and the same `usage` — without picking by `id` the count comes out several times too big.
The title is what Claude Code puts into the header of the terminal tab: the last `custom-title` entry
(a human renamed the session), otherwise the last `ai-title`.
⚠ The `custom-title` entry was never met in the wild: the field name (`customTitle` or `title`) follows
`ai-title`/`aiTitle` by analogy, both are accepted.

The background commands (`shells`, `{number: {desc, at}}`) are the ones running now: a Bash call with
`run_in_background` gives a description (`description`), its answer gives the task number
(`toolUseResult.backgroundTaskId`), and a `<task-notification>` with that number says the task has ended
(any status: completed, failed, killed). ⚠ The notification is written twice (the `queue-operation` queue
and a message) — removing it twice is harmless. ⚠ A number with no notification stays even after the
Claude Code process dies: the caller trims it by the process start time (`at`).

The next round of a goal (`wakeup`, `{at, stop, delay}`; `delay` is the frequency of rounds) is the last call
of `ScheduleWakeup` (`/loop` without an interval): the time of the entry plus `delaySeconds`, clamped into
[60, 3600] as Claude Code does; `stop` means the rounds are stopped.

⚠ Transcripts are long (tens of MB) and the status line calls the counter once per second: the file is read
on from the place of the last stop, the state lives in `CLAUDE_SESSION_TOKENS_CACHE`.
"""
import json
import os
import re
import time
from datetime import datetime

from claude_plugin import claude_plugin_ext
from claude_.session.claude_session_transcript import claude_session_transcript_path

# The state of reading on: {sessionId: {path, offset, tin, tout, units, buckets, ids_tail, ai, custom}}.

# The Anthropic price per token unit relative to the input (the cache is a share of the price): the base of
# the weighted basket `units`. The harness extension tops it up with its own — see `_weights` below.
CLAUDE_SESSION_TOKENS_WEIGHTS = {'input': 1.0, 'output': 5.0, 'cache_read': 0.1, 'cache_write': 1.25}

# The baskets of weighted tokens by the time of the entry: width and how many to keep (the subscription window is 5 h).
CLAUDE_SESSION_TOKENS_BUCKET = 600
CLAUDE_SESSION_TOKENS_KEEP = 6 * 3600
CLAUDE_SESSION_TOKENS_CACHE = '~/.cache/claude-session-tokens.json'

# How many last answer ids to remember, so as not to count the tail of an answer twice.
CLAUDE_SESSION_TOKENS_IDS = 64
# How many background command calls to remember until the answer with the task number arrives.
CLAUDE_SESSION_TOKENS_PENDING = 32


def claude_session_tokens(sessions: list) -> dict:
    """The tokens, title and background commands of sessions: `{sessionId: {tokens_in, tokens_out, units, title, shells}}`.

    `units` is the weighted price in input tokens (with cache reading), over the whole life of the session;
    `buckets`, `buckets_in`, `buckets_out` are the price, the input and the output over 10-minute baskets
    (`{basket start: number}`, the last 6 h) — for the **current** 5-hour window
    (`claude_session_tokens_since`). `shells` are the running background commands `{number: {desc, at}}`;
    `wakeup` is the next round of `/loop`: `{at, stop}`.

    Args:
        sessions: `[{sessionId, cwd}]` — `cwd` is needed to find the transcript without a walk.

    A session without a transcript — zeroes and an empty title. It is read on from the previous place, the
    shared cache sits on disk.
    """
    cache = _claude_session_tokens_load()
    result = {}
    for row in sessions:
        sid = row.get('sessionId') or ''
        if not sid:
            continue
        state = cache.get(sid) or {}
        path = state.get('path') or claude_session_transcript_path(sid, row.get('cwd') or '')
        if not path:
            result[sid] = {'tokens_in': 0, 'tokens_out': 0, 'units': 0.0, 'buckets': {},
                           'buckets_in': {}, 'buckets_out': {}, 'title': '', 'shells': {}, 'wakeup': {}}
            continue
        state = _claude_session_tokens_read(path, state)
        cache[sid] = state
        result[sid] = {'tokens_in': state['tin'], 'tokens_out': state['tout'], 'units': state['units'],
                       'buckets': state['buckets'], 'buckets_in': state['buckets_in'],
                       'buckets_out': state['buckets_out'],
                       'title': state['custom'] or state['ai'], 'shells': state['shells'],
                       'wakeup': state['wakeup']}
    _claude_session_tokens_save(cache)
    return result


def claude_session_tokens_since(buckets: dict, since: float) -> float:
    """The weighted price of a session since `since` (the start of the subscription window) — over the baskets of the summary."""
    edge = since - since % CLAUDE_SESSION_TOKENS_BUCKET
    return sum(value for key, value in (buckets or {}).items() if int(key) >= edge)


def _claude_session_tokens_bucket(stamp) -> int:
    # The start of a 10-minute basket by the mark of the entry (ISO, `…Z`); no mark — now.
    try:
        moment = datetime.fromisoformat(str(stamp).replace('Z', '+00:00')).timestamp()
    except ValueError:
        moment = time.time()
    return int(moment - moment % CLAUDE_SESSION_TOKENS_BUCKET)


def _claude_session_tokens_weights() -> dict:
    # The harness extension weights are topped onto the price base (`savings_weights`,
    # docs/claude_plugin_ext.md): the extension is broken or absent — the base stays.
    return claude_plugin_ext.claude_plugin_ext_merge(claude_plugin_ext.CLAUDE_PLUGIN_EXT_SESSION, 'savings_weights',
                                       default=CLAUDE_SESSION_TOKENS_WEIGHTS)


def _claude_session_tokens_read(path: str, state: dict) -> dict:
    offset, tin, tout = int(state.get('offset') or 0), int(state.get('tin') or 0), int(state.get('tout') or 0)
    units = float(state.get('units') or 0)
    buckets = dict(state.get('buckets') or {})
    buckets_in, buckets_out = dict(state.get('buckets_in') or {}), dict(state.get('buckets_out') or {})
    seen = list(state.get('ids_tail') or [])
    titles = {'ai': state.get('ai') or '', 'custom': state.get('custom') or ''}
    shells, pending = dict(state.get('shells') or {}), dict(state.get('pending') or {})
    wakeup = dict(state.get('wakeup') or {})
    try:
        size = os.path.getsize(path)
        # The file was rewritten or the cache entry is older than the separate count and the background commands — start over.
        # A `wakeup` entry without `delay` is older than the frequency of rounds — also start over.
        stale = 'wakeup' not in state or (state['wakeup'] and 'delay' not in state['wakeup'])
        if size < offset or 'buckets_out' not in state or stale:
            offset, tin, tout, units, seen, titles = 0, 0, 0, 0.0, [], {'ai': '', 'custom': ''}
            buckets, buckets_in, buckets_out = {}, {}, {}
            shells, pending, wakeup = {}, {}, {}
        with open(path, 'rb') as handle:
            handle.seek(offset)
            chunk = handle.read()
    except OSError:
        return {'path': path, 'offset': offset, 'tin': tin, 'tout': tout, 'units': units,
                'buckets': buckets, 'buckets_in': buckets_in, 'buckets_out': buckets_out,
                'ids_tail': seen, 'shells': shells, 'pending': pending, 'wakeup': wakeup, **titles}
    end = chunk.rfind(b'\n') + 1  # leave the unfinished line until the next time
    weights = _claude_session_tokens_weights()  # the extension is called once per read-on, not per line
    for line in chunk[:end].splitlines():
        if b'<task-notification>' in line:
            for number in re.findall(r'<task-id>(\w+)</task-id>', line.decode('utf-8', 'replace')):
                shells.pop(number, None)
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
            'ids_tail': seen, 'shells': shells, 'pending': pending, 'wakeup': wakeup, **titles}


def _claude_session_tokens_shells(entry: dict, shells: dict, pending: dict) -> None:
    # A Bash call in the background — remember the description until the answer; an answer with a number means the command started.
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
    # A ScheduleWakeup call: when it wakes (`at`) or that the rounds are stopped (`stop`).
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
