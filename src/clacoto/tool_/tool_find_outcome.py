"""What really happened after a search — the outcome of each find, read-only.

Search: search outcome classification, what solved the task after a find, found tool used vs other
tool vs solved without a tool, the outcome behind the search log right column.
Documentation: tool_outcome

A find returns a tool (a green confident hit or a yellow weak one). The outcome is what solved the
task NEXT in the same session, from the find until the next find or a gap
(`TOOL_FIND_OUTCOME_GAP_MIN`; a run of a found tool counts for longer, `TOOL_FIND_OUTCOME_FOUND_MIN`):

* a found tool ran (the usage runs, the same source the Tools section counts) → ``used`` (✓ tool);
* a DIFFERENT clacoto tool ran within ``TOOL_FIND_OUTCOME_OTHER_MIN`` of the find AND sharing a
  namespace with the found tool or the query's top-3 hits → ``other`` (↪ tool?) — an INFERRED,
  unverified ranking miss (grey, never green);
* a different tool ran but fails that time/affinity test → ``unclear`` (?) — grey, NOT a ranking miss;
* no tool ran → the Claude transcript's next actions classify it: Edit/Write of code → ``own_code``,
  a Bash not through cct/clacoto → ``shell``, WebFetch/WebSearch → ``web``, a subagent
  (Agent/Task/a configured subagent command) → ``subagent``, only assistant text → ``answer``, nothing at all → ``nothing``.

Only ``used`` (the found tool itself ran) is a verified outcome. ``other`` is an inference — a
different tool that ran soon and in the same namespace might have solved the task, but the journal
cannot prove it (the run may be unrelated orchestrator work), so it is shown grey and unverified.

This module is read-only: it classifies outcomes from the journal/usage events and the transcripts
and persists NO learned store. The only file it writes is a transcript parse cache keyed by each
file's device/inode/mtime/size (the discipline of `tool_stats_tokens`), so an unchanged transcript is
not read again — that cache holds categories, timestamps and the byte offsets of tool_use lines,
never a learned outcome or a tool input.

`tool_find_outcome_actions` reads one find's window a second way — the tool_use actions themselves
(name + input, in memory only) — the raw material the outcome draft (`tool_.outcome.outcome_draft`)
masks into Do/Look before anything is stored. The classification stays here, one source of truth.

Privacy: only the category, the tool names, the timestamps and the tool_use line byte offsets leave
this module in the persisted cache. A Bash command is inspected to tell cct/clacoto and a configured
subagent command from ordinary shell work, but only the resulting category is cached — never a
command body, a file content or a transcript text. The window-actions reader seeks the cached
offsets and returns the typed inputs in memory only; its caller masks values to placeholders before
any storage (design P6, `docs/guide/search_memory.md`).

Self-contained: the classification, the kinds and the transcript action reader live here so the
stats search log (and, later, the search itself) import one source of truth.
"""
import hashlib
import json
import os
from datetime import datetime
from pathlib import Path

from clacoto.claude_.session.claude_session_transcript import (claude_session_transcript_index,
                                                               claude_session_transcript_path)
from clacoto.clacoto.clacoto_retro import (
    _clacoto_retro_channel_command_match, _clacoto_retro_channels_get)
from clacoto.tool_.tool_stats_time import tool_stats_time_cls_head
from clacoto.tool_.tool_usage import tool_usage_name_key

# The window after a find: until the next find of the session or this many minutes, whichever first.
TOOL_FIND_OUTCOME_GAP_MIN = 15
# A FOUND tool is the search's own answer: it still counts this many minutes after the find (a build or a
# review often stands between the two), again only until the next find of the session.
TOOL_FIND_OUTCOME_FOUND_MIN = 60
# A DIFFERENT tool counts as an inferred 'other' outcome only if it ran within this many minutes of
# the find (and shares a namespace). A later or unrelated run is 'unclear', not a ranking miss.
TOOL_FIND_OUTCOME_OTHER_MIN = 5
# The outcome kinds, in the fixed order the search log row carries their counts.
TOOL_FIND_OUTCOME_KINDS = ('used', 'other', 'unclear', 'own_code', 'shell', 'web', 'subagent',
                           'answer', 'nothing')
# The kinds that mean the task was solved WITHOUT running a found clacoto tool.
TOOL_FIND_OUTCOME_SOLVED = ('own_code', 'shell', 'web', 'subagent', 'answer')
# How many of the query's top hits feed the namespace-affinity test for an inferred 'other'.
TOOL_FIND_OUTCOME_AFFINITY_HITS = 3
# The transcript parse cache (categories + timestamps only; NOT a learned-outcome store).
TOOL_FIND_OUTCOME_CACHE = '~/.cache/clacoto/stats-outcomes.json'
# Bound the cached actions per transcript so a long session cannot grow the cache without limit.
TOOL_FIND_OUTCOME_ACTIONS_CAP = 4000
# Bound the cached tool-use line offsets too: the offsets are small, but a long session still must
# not grow the cache without a ceiling. Only timestamps/offsets are kept, never a tool input.
TOOL_FIND_OUTCOME_TOOL_LINES_CAP = 20000
# One slice of a transcript: the cache is saved after each, so a reader stopped by the hook's time
# ceiling continues from the last slice the next time instead of starting from byte zero.
TOOL_FIND_OUTCOME_SLICE_BYTES = 16 * 1024 * 1024
# Bytes hashed at the start and at the cached offset to tell an append from a rewrite.
_OUTCOME_FINGERPRINT_BYTES = 256

# Assistant tool_use names that mean code was written (the task solved by hand).
_OUTCOME_CODE_TOOLS = ('Edit', 'Write', 'MultiEdit', 'NotebookEdit')
# Assistant tool_use names that mean the web answered.
_OUTCOME_WEB_TOOLS = ('WebFetch', 'WebSearch')
# Assistant tool_use names that mean a subagent took the task.
_OUTCOME_AGENT_TOOLS = ('Agent', 'Task')


def tool_find_outcome_collect(events: list, since: float = 0.0, cache_path: str = '') -> dict:
    """Classify the outcome of every find event: ``{id(event): {'kind', 'found', 'used'}}``.

    Search: collect search outcomes from the journal, outcome per find event, found-used other-tool
    own-code shell web subagent answer classification.

    Read-only over the journal and the transcripts. The key is the find event object's identity, so
    the caller (the stats buckets pass) looks up the outcome of the very event it iterates — the
    events list is held alive for the whole collection. `found` is the top shown/hit tool label (the
    left column's tool); `used` is the tool that actually ran for ``used``/``other`` (empty for ``unclear``,
    the transcript categories and ``nothing``). An ``other``/``unclear`` outcome also carries `how`:
    what the transcript says the agent did itself in the window (``nothing`` when it says nothing).

    Args:
        events: the live usage events (finds and runs; the same merged source the Tools section uses).
        since: the window start (epoch seconds); transcript actions older than it are not kept.
        cache_path: the transcript parse cache file; empty — `~/.cache/clacoto/stats-outcomes.json`
            (the test home isolates it). Failure-soft: a broken cache never breaks the collection.

    Returns:
        dict: ``{id(find_event): {'kind', 'found', 'used'[, 'how']}}``; no finds — an empty dict.
    """
    finds = [e for e in events if str(e.get('kind') or '') == 'find']
    if not finds:
        return {}
    sessions = {str(e.get('session') or '') for e in finds if e.get('session')}
    actions = _outcome_actions(sessions, since, cache_path) if sessions else {}
    runs_by: dict = {}
    for event in events:
        if str(event.get('kind') or '') != 'run':
            continue
        session = str(event.get('session') or '')
        name = tool_usage_name_key(str(event.get('name') or ''))
        if session and name:
            runs_by.setdefault(session, []).append((float(event.get('t') or 0), name))
    finds_by: dict = {}
    for event in finds:
        session = str(event.get('session') or '')
        if session:
            finds_by.setdefault(session, []).append(float(event.get('t') or 0))
    for rows in runs_by.values():
        rows.sort()
    for rows in finds_by.values():
        rows.sort()
    gap = TOOL_FIND_OUTCOME_GAP_MIN * 60
    chains = _outcome_chains(finds)
    return {id(event): _outcome_classify(event, runs_by, finds_by, actions, gap,
                                         chains.get(_outcome_chain_key(event), [])) for event in finds}


def tool_find_outcome_actions(find: dict, events: list, cache_path: str = '') -> tuple:
    """One find's window end and its tool_use actions — the outcome draft's raw material.

    Search: window actions of a find, tool_use inputs after a search, the draft Do Look source.

    The window is the classifier's own (`_outcome_end`: the next find of the session or the gap).
    The actions are the assistant tool_use blocks inside it as ``(epoch, name, input)`` — Read
    paths for Look, Bash commands for the Do argv. The typed inputs are assembled in memory from
    the transcript lines the parse cache points at (timestamps + byte offsets only are persisted;
    never a name input, command body or transcript text), and an unchanged/appended transcript is
    not re-read from byte zero: the saved offset advances past the lines already consumed. The
    caller (`tool_.outcome.outcome_draft`) masks values to placeholders before any storage
    (design P6). Failure-soft: an unreadable transcript contributes no actions.

    Args:
        find: the find event whose window is read.
        events: the live usage events (the next find of the session cuts the window).
        cache_path: the transcript parse cache file; empty — the default layout.

    Returns:
        (end, actions): the window end epoch and the sorted, capped action list.
    """
    moment = float(find.get('t') or 0)
    session = str(find.get('session') or '')
    gap = TOOL_FIND_OUTCOME_GAP_MIN * 60
    finds_by: dict = {}
    for event in events:
        if str(event.get('kind') or '') == 'find' and event.get('session'):
            finds_by.setdefault(str(event['session']), []).append(float(event.get('t') or 0))
    for rows in finds_by.values():
        rows.sort()
    chain = _outcome_chains([e for e in events if str(e.get('kind') or '') == 'find']).get(
        _outcome_chain_key(find), [])
    end = _outcome_end(moment, finds_by, session, gap, chain)
    path = claude_session_transcript_path(session, str(find.get('cwd') or ''))
    if not path:
        path = claude_session_transcript_index().get(session, '')
    if not path:
        return end, []
    cache = _outcome_cache_load(cache_path)
    state = _outcome_cached_state(cache, path, cache_path)
    if not state:
        return end, []
    rows = [(float(t), int(off)) for t, off in (state.get('tool_lines') or [])
            if moment < float(t) <= end]
    if not rows:
        return end, []
    actions = _outcome_actions_from_offsets(path, rows, moment, end)
    return end, actions


def _outcome_actions_from_offsets(path: str, rows: list, moment: float, end: float) -> list:
    """Read only the cached assistant lines of the window; parse their tool_use blocks in memory."""
    actions: list = []
    try:
        with open(path, 'rb') as handle:
            for offset in sorted({int(off) for _t, off in rows}):
                handle.seek(offset)
                line = handle.readline()
                if not line.endswith(b'\n'):
                    continue                              # incomplete line: not consumed yet
                try:
                    entry = json.loads(line.decode('utf-8'))
                except (ValueError, UnicodeDecodeError):
                    continue
                if not isinstance(entry, dict) or entry.get('type') != 'assistant':
                    continue
                stamp = _outcome_stamp(entry.get('timestamp'))
                if not stamp or not moment < stamp <= end:
                    continue
                content = (entry.get('message') or {}).get('content')
                if not isinstance(content, list):
                    continue
                for block in content:
                    if isinstance(block, dict) and block.get('type') == 'tool_use':
                        actions.append((stamp, str(block.get('name') or ''),
                                        block.get('input') or {}))
    except OSError:
        pass
    actions.sort(key=lambda row: row[0])
    return actions[-TOOL_FIND_OUTCOME_ACTIONS_CAP:]


def _outcome_chain_key(event: dict) -> tuple:
    """The call a find belongs to: its session and chain id; empty for a search of one step."""
    chain = str(event.get('chain_id') or '')
    return (str(event.get('session') or ''), chain) if chain else ()


def _outcome_chains(finds: list) -> dict:
    """The finds of every call that asked several steps at once, by `_outcome_chain_key`."""
    chains: dict = {}
    for event in finds:
        key = _outcome_chain_key(event)
        if key:
            chains.setdefault(key, []).append(event)
    return chains


def _outcome_classify(event: dict, runs_by: dict, finds_by: dict, actions: dict, gap: float,
                      chain: list) -> dict:
    """One find → its outcome: a found tool run is verified; a different tool is inferred or unclear.

    `chain` — the finds asked in the same call. A run of a tool that was offered to a neighbour step
    belongs to that step and says nothing about this one.
    """
    moment = float(event.get('t') or 0)
    session = str(event.get('session') or '')
    raw_hits = event.get('hits') or []
    hitset = {tool_usage_name_key(str(h)) for h in raw_hits if h}
    shown = event.get('shown') or []
    found = str(shown[0] if shown else (raw_hits[0] if raw_hits else ''))
    end = _outcome_end(moment, finds_by, session, gap, chain)
    runs = runs_by.get(session, [])
    window = [(t, name) for t, name in runs if moment < t <= end]
    found_end = _outcome_end(moment, finds_by, session, TOOL_FIND_OUTCOME_FOUND_MIN * 60, chain)
    for t, name in runs:
        if moment < t <= found_end and name in hitset:
            return {'kind': 'used', 'found': found, 'used': name}
    how = _outcome_by_hand({cat for t, cat in actions.get(session, []) if moment < t <= end})
    if window:
        # A different tool ran. It is an inferred ranking miss ('other') only if it ran soon
        # (within OTHER_MIN) AND shares a namespace with the found tool or the top-3 hits; the run
        # may be unrelated orchestrator work, so otherwise the outcome is 'unclear' (grey, no miss).
        # An unclear run is not named: the first run after a search is a guess, not its tool.
        neighbours = {tool_usage_name_key(str(h)) for one in chain if one is not event
                      for h in one.get('hits') or [] if h}
        first_t, first_name = window[0]
        affinity = _outcome_affinity_namespaces(found, raw_hits)
        soon = first_t <= moment + TOOL_FIND_OUTCOME_OTHER_MIN * 60
        if soon and first_name not in neighbours and _outcome_namespace(first_name) in affinity:
            return {'kind': 'other', 'found': found, 'used': first_name, 'how': how}
        return {'kind': 'unclear', 'found': found, 'used': '', 'how': how}
    return {'kind': how, 'found': found, 'used': ''}


def _outcome_by_hand(cats: set) -> str:
    """The kind the transcript categories of a window give: what the agent did without a tool."""
    for cat, kind in (('code', 'own_code'), ('bash', 'shell'), ('web', 'web'),
                      ('agent', 'subagent'), ('text', 'answer')):
        if cat in cats:
            return kind
    return 'nothing'


def _outcome_end(moment: float, finds_by: dict, session: str, gap: float, chain: list) -> float:
    """The window end of a find: the next find of its session, or the gap — whichever first.

    The steps of one call are written one after another; they do not cut each other's window.
    """
    asked = max([moment, *(float(one.get('t') or 0) for one in chain)])
    next_find = min((t for t in finds_by.get(session, []) if t > asked), default=None)
    end = moment + gap
    if next_find is not None:
        end = min(end, next_find)
    return end


def _outcome_namespace(name: str) -> str:
    """The namespace prefix of a tool key — the part before the first dot ('whatsapp_.send' → 'whatsapp_')."""
    return str(name or '').split('.', 1)[0]


def _outcome_affinity_namespaces(found: str, raw_hits: list) -> set:
    """The namespaces a different tool must share to be an inferred 'other': the found tool's and the
    top-3 hits'. An empty found/hit contributes nothing, so a zero-result search can never infer a miss."""
    affinity = set()
    if found:
        affinity.add(_outcome_namespace(tool_usage_name_key(found)))
    for hit in raw_hits[:TOOL_FIND_OUTCOME_AFFINITY_HITS]:
        if hit:
            affinity.add(_outcome_namespace(tool_usage_name_key(str(hit))))
    affinity.discard('')
    return affinity


def _outcome_actions(sessions: set, since: float, cache_path: str) -> dict:
    """Per-session transcript actions ``{sid: [(t, category), …]}`` sorted by time, cached incrementally.

    Only the sessions that have a find are read; an unchanged transcript reuses its cached actions,
    an appended transcript reads only the bytes past the last complete cached line, and a rewritten
    or truncated transcript falls back to a full read. The cache is pruned to the transcripts still
    present in the tree.
    """
    index = claude_session_transcript_index()
    if not index:
        return {}
    cache = _outcome_cache_load(cache_path)
    out: dict = {}
    for sid in sessions:
        path = index.get(sid)
        if not path:
            continue
        state = _outcome_cached_state(cache, path, cache_path)
        if not state:
            continue
        rows = [(float(t), str(c)) for t, c in state['actions'] if not since or float(t) >= since]
        if rows:
            out[sid] = rows
    live = set(index.values())
    cache = {path: state for path, state in cache.items() if path in live}
    _outcome_cache_save(cache, cache_path)
    return out


def _outcome_cached_state(cache: dict, path: str, cache_path: str = '') -> dict:
    """The cached parse state of one transcript, refreshed only for appended/new bytes.

    A missing/unreadable file gives {}; an unchanged file reuses its cached actions and tool-line
    offsets; an append scans only the bytes past the saved offset; a rewrite/truncation falls back
    to a full read. New bytes are read by slices and the cache is saved after each one: whoever
    stops this reader in the middle loses one slice, never the whole work.
    """
    try:
        info = os.stat(path)
    except OSError:
        return {}
    state = cache.get(path) or {}
    unchanged = (state.get('dev') == info.st_dev and state.get('ino') == info.st_ino
                 and state.get('mtime') == info.st_mtime and state.get('size') == info.st_size
                 and isinstance(state.get('actions'), list)
                 and isinstance(state.get('tool_lines'), list))
    if unchanged:
        return state
    while True:
        before = state.get('offset')
        state = cache[path] = _outcome_cache_read(path, info, state)
        _outcome_cache_save(cache, cache_path)
        if state['mtime'] is not None or state['offset'] == before:
            return state


def _outcome_cache_read(path: str, info, old: dict) -> dict:
    """Read a transcript into its cache record, continuing from the old offset when it is an append.

    An append is trusted only when the device/inode still match, the new size did not shrink and
    the bytes around the old offset still hash to the old head/tail fingerprints. Anything else is
    a rewrite and is read from byte zero. One call reads one slice; a record that has not reached
    the end carries no `mtime`, so it is never taken for a finished one.
    """
    offset = old.get('offset')
    can_append = (
        old.get('v') == 3
        and old.get('dev') == info.st_dev and old.get('ino') == info.st_ino
        and isinstance(offset, int) and 0 < offset <= info.st_size
        and isinstance(old.get('actions'), list)
        and isinstance(old.get('tool_lines'), list)
        and _outcome_append_matches(path, offset, old.get('head'), old.get('tail'))
    )
    start = offset if can_append else 0
    prior = old.get('actions') if can_append else []
    actions, new_offset, head, tail, new_lines = _outcome_scan(path, start, prior, TOOL_FIND_OUTCOME_SLICE_BYTES)
    whole = new_offset - start < TOOL_FIND_OUTCOME_SLICE_BYTES
    lines = (list(old.get('tool_lines') or []) if can_append else []) + list(new_lines)
    lines.sort(key=lambda row: row[0])
    return {'v': 3, 'dev': info.st_dev, 'ino': info.st_ino,
            'mtime': info.st_mtime if whole else None, 'size': info.st_size, 'offset': new_offset, 'head': head, 'tail': tail,
            'actions': actions, 'tool_lines': lines[-TOOL_FIND_OUTCOME_TOOL_LINES_CAP:]}


def _outcome_append_matches(path: str, offset: int, head: str | None, tail: str | None) -> bool:
    """Whether the current file still carries the cached head and pre-offset tail fingerprints."""
    if not isinstance(head, str) or not isinstance(tail, str):
        return False
    try:
        with open(path, 'rb') as handle:
            handle.seek(0)
            got_head = hashlib.sha256(handle.read(min(_OUTCOME_FINGERPRINT_BYTES, offset))).hexdigest()
            if got_head != head:
                return False
            handle.seek(max(0, offset - _OUTCOME_FINGERPRINT_BYTES))
            got_tail = hashlib.sha256(
                handle.read(min(_OUTCOME_FINGERPRINT_BYTES, offset))).hexdigest()
            return got_tail == tail
    except OSError:
        return False


def _outcome_scan(path: str, start: int, prior: list, limit: int = 0) -> tuple:
    """Read complete lines from ``start``; answer (actions, offset, head, tail, tool_lines).

    The actions are categories only; `tool_lines` is the byte offset of each assistant line with a
    tool_use block paired with its timestamp — never a tool input. A trailing line without a
    newline is left for the next read: the new offset points at its first byte, so a later append
    completes it without duplicating or losing it. `limit` stops after so many bytes; 0 — the whole file.
    """
    actions = list(prior)
    tool_lines: list = []
    offset = start
    channels = _outcome_retro_channels_get()
    try:
        with open(path, 'rb') as handle:
            handle.seek(start)
            while not limit or offset - start < limit:
                line_start = handle.tell()
                line = handle.readline()
                if not line:
                    break
                if not line.endswith(b'\n'):
                    offset = line_start
                    break
                offset = handle.tell()
                _outcome_consume_line(line, actions, tool_lines, line_start, channels)
            head = _outcome_fingerprint(handle, 0, min(_OUTCOME_FINGERPRINT_BYTES, offset))
            tail = _outcome_fingerprint(
                handle, max(0, offset - _OUTCOME_FINGERPRINT_BYTES),
                min(_OUTCOME_FINGERPRINT_BYTES, offset))
    except OSError:
        return actions[-TOOL_FIND_OUTCOME_ACTIONS_CAP:], start, '', '', []
    actions.sort(key=lambda row: row[0])
    tool_lines.sort(key=lambda row: row[0])
    return (actions[-TOOL_FIND_OUTCOME_ACTIONS_CAP:], offset, head, tail,
            tool_lines[-TOOL_FIND_OUTCOME_TOOL_LINES_CAP:])


def _outcome_retro_channels_get() -> list:
    """Resolve the retro channel rows once per transcript scan (failed resolution — empty)."""
    try:
        return list(_clacoto_retro_channels_get())
    except Exception:                                  # noqa: BLE001 — matching is failure-soft
        return []


def _outcome_fingerprint(handle, start: int, length: int) -> str:
    """SHA-256 of one byte range of the open transcript; a digest, never the raw content."""
    handle.seek(start)
    return hashlib.sha256(handle.read(max(0, length))).hexdigest()


def _outcome_consume_line(line: bytes, actions: list, tool_lines: list = None,
                          offset: int = 0, channels: list = None) -> None:
    """Append one complete transcript line's category actions; malformed/non-assistant lines drop.

    An assistant line with a tool_use block also records its timestamp and byte offset in
    `tool_lines` (the window-actions reader seeks there instead of re-reading the file).
    """
    if b'"tool_use"' not in line and b'"text"' not in line:
        return
    if b'assistant' not in line:
        return
    try:
        entry = json.loads(line.decode('utf-8'))
    except (ValueError, UnicodeDecodeError):
        return
    if not isinstance(entry, dict) or entry.get('type') != 'assistant':
        return
    moment = _outcome_stamp(entry.get('timestamp'))
    if not moment:
        return
    content = (entry.get('message') or {}).get('content')
    if not isinstance(content, list):
        return
    saw_tool = False
    for block in content:
        if not isinstance(block, dict):
            continue
        if block.get('type') == 'tool_use':
            saw_tool = True
            cat = _outcome_tool_category(str(block.get('name') or ''),
                                         block.get('input') or {}, channels=channels)
            if cat:
                actions.append((moment, cat))
        elif block.get('type') == 'text' and str(block.get('text') or '').strip():
            actions.append((moment, 'text'))
    if saw_tool and tool_lines is not None:
        tool_lines.append([moment, int(offset)])


def _outcome_read(path: str) -> list:
    """Read one transcript's assistant actions as ``[(epoch, category), …]``; categories only, no text."""
    actions, _offset, _head, _tail, _lines = _outcome_scan(path, 0, [])
    return actions


def _outcome_tool_category(name: str, tool_input: dict, channels: list = None) -> str:
    """An assistant tool_use → its outcome category, or '' for a read-only/other tool that solves nothing.

    A Bash command is inspected only to classify it: only the OUT pattern of a retro channel
    → a subagent (work handed to a card); an IN-only match (the card's status looked at) → ''
    — a tool run, journaled elsewhere; a cct/clacoto invocation → ''; anything else → shell.
    The command text is never stored. `channels` is the already-resolved retro channel list of a
    transcript scan (None resolves it for a one-off call).
    """
    if name in _OUTCOME_CODE_TOOLS:
        return 'code'
    if name in _OUTCOME_WEB_TOOLS:
        return 'web'
    if name in _OUTCOME_AGENT_TOOLS:
        return 'agent'
    if name == 'Bash':
        command = tool_stats_time_cls_head(tool_input)
        if _clacoto_retro_channel_command_match(command, channels=channels, direction='out'):
            return 'agent'
        if _clacoto_retro_channel_command_match(command, channels=channels, direction='in'):
            return ''
        if _outcome_is_clacoto_command(command):
            return ''
        return 'bash'
    return ''


def _outcome_is_clacoto_command(command: str) -> bool:
    """Whether a Bash command invokes clacoto (cct / python -m clacoto|tool_) — a tool run, not shell."""
    low = command.lower()
    return ('cct ' in low or low.startswith('cct') or 'clacoto' in low
            or '-m tool_' in low or '-m clacoto' in low)


def _outcome_stamp(value) -> float:
    """An ISO transcript timestamp (`…Z`) as epoch seconds; unparsable — 0."""
    try:
        return datetime.fromisoformat(str(value).replace('Z', '+00:00')).timestamp()
    except (ValueError, TypeError):
        return 0.0


def _outcome_cache_file(cache_path: str = '') -> Path:
    """The parse cache file: an explicit path or the default layout (the home is read at call time)."""
    return Path(cache_path) if cache_path else Path(os.path.expanduser(TOOL_FIND_OUTCOME_CACHE))


def _outcome_cache_load(cache_path: str = '') -> dict:
    """The cache dict; a missing or broken file — an empty cache (a full re-read, never a crash)."""
    try:
        data = json.loads(_outcome_cache_file(cache_path).read_text(encoding='utf-8'))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _outcome_cache_save(cache: dict, cache_path: str = '') -> None:
    """Write the parse cache atomically (a temp sibling, then rename); failure-soft."""
    target = _outcome_cache_file(cache_path)
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp = target.with_name(f'{target.name}.{os.getpid()}.tmp')
        tmp.write_text(json.dumps(cache, ensure_ascii=False, separators=(',', ':')), encoding='utf-8')
        os.replace(tmp, target)
    except OSError:
        pass
