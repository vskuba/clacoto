"""Search memory, the read side (M3): `cct find` reads the learned memory and a result cache.

Search: search memory read side, learned outcome block first, find result cache, inventory
fingerprint, cache hit miss, stale learned record re-learning, new since last time.

M1 wrote the OUTCOME pattern, M2 captured drafts and promoted the proven ones to trusted
records. This is the read side: a search normalizes its query to the same intent id M1 uses,
and when the project holds a trusted record for that intent the Outcome block is printed
FIRST — marked "✓ learned", with Do/Look/Avoid/Guard — above the normal ranking. A draft only
(the intent was seen but not proven) earns one grey line "last time (unconfirmed): …". The
search never auto-executes anything: the block is advice, the ranking below is still computed
fresh. No `.clacoto/` at the project root — nothing changes (the design's no-op).

Staleness (design §2, P3): a trusted record whose Do tool no longer exists in the catalog is
not shown as learned — `outcome_stale_tools` names the gone modules (a LOOK on read, unlike the
write-side STOP), and the intent is marked for re-learning in `local/`. The inventory fingerprint
changing since learning does not suppress the learned block; but when a NEW or CHANGED tool ranks
confident above the learned one, it is announced first with "new since last time".

The result cache lives in `<project>/.clacoto/memory/local/find-cache/`, keyed by the normalized
query + the project root + the inventory fingerprint (a `tool_catalog` hash of the layer, project
and extension tool files, their docstrings and Search lines) + the find code version + the options.
A hit reuses the ranking (the verdict rides along); any tool added or edited changes the fingerprint
and misses. `--probe` and the benches bypass the cache, read AND write (`tool_usage_is_probe`). The
store is a bounded LRU (`TOOL_FIND_CACHE_MAX` entries), written atomically and failure-soft — a cache
fault changes speed, never the answer. Linked worktrees use the main repo's local dir, exactly as the
M1 store does (`outcome_store_dirs`). `TOOL_FIND_CACHE_DIR` points the cache elsewhere (tests,
measurement); `TOOL_FIND_MEMORY=0` turns the whole read side off.
"""
import contextvars
import functools
import hashlib
import json
import os
import time

from pathlib import Path

from clacoto.tool_.outcome.outcome import (OutcomeRecord, outcome_intent_id, outcome_query_norm,
                                           outcome_render, outcome_stale_tools)
from clacoto.tool_.outcome.outcome_store import (outcome_store_dirs, outcome_store_local_ignore,
                                                 outcome_store_local_load, outcome_store_local_save,
                                                 outcome_store_lock, outcome_store_trusted_one,
                                                 outcome_store_trusted_save)
from clacoto.tool_.tool_usage import tool_usage_is_probe

TOOL_FIND_CACHE_DIR_ENV = 'TOOL_FIND_CACHE_DIR'   # absolute cache dir override (tests, measurement)
TOOL_FIND_CACHE_FOLDER = 'find-cache'
TOOL_FIND_CACHE_MAX = 500                          # LRU bound: the least recently used entry goes out
TOOL_FIND_CACHE_VERSION = 1                        # cache payload format; editing the shape — +1
TOOL_FIND_MEMORY_ENV = 'TOOL_FIND_MEMORY'          # '0' — the read side off (memory and cache)

# The cache status of the most recent `tool_find` call in this context: 'hit' | 'miss'. A probe or
# a bypass ranks fresh and reads as 'miss'. The search bodies read it right after the call to journal
# `find.show` with `cache: hit|miss`; a ContextVar keeps parallel chains from crossing wires.
_CACHE_STATUS = contextvars.ContextVar('tool_find_memory_cache_status', default='miss')

# The inventory fingerprint memo, keyed by the resolved base paths. The inventory is stable within
# one run (the catalog itself is process-cached by `tool_find._ROOTS_SCAN`); across runs it is rebuilt
# and the fingerprint recomputed, so an edited tool always misses. Cleared between tests (conftest).
_FP_MEMO: dict = {}


def tool_find_memory_cache_status() -> str:
    """The cache status of the last `tool_find` call here: 'hit' or 'miss' (a bypass reads 'miss').

    Search: cache status of the last search, hit or miss flag for the journal, find cache verdict.
    """
    return _CACHE_STATUS.get()


def tool_find_memory_off() -> bool:
    """Whether the read side is switched off (`TOOL_FIND_MEMORY=0`) — no memory block, no cache.

    Search: search memory off switch, disable learned block and cache, TOOL_FIND_MEMORY zero.
    """
    return str(os.environ.get(TOOL_FIND_MEMORY_ENV, '')).strip() == '0'


def tool_find_memory_cache_dir(root=None):
    """The find-cache directory, or None when there is nowhere to cache.

    Search: find cache directory, result cache location, cache dir override, no clacoto no cache.

    `TOOL_FIND_CACHE_DIR` wins (an absolute dir, created on demand — tests and measurement point it
    at a temp place). Otherwise the cache lives under the project's local memory dir, so a linked
    worktree shares the main repo's cache (`outcome_store_dirs`). No `.clacoto/` and no override —
    None. Under pytest without an override — None: the suite never writes a real project's cache.
    """
    override = str(os.environ.get(TOOL_FIND_CACHE_DIR_ENV, '')).strip()
    if override:
        path = Path(override).expanduser()
        return path if path.is_absolute() else (Path.cwd() / path).resolve()
    if 'PYTEST_CURRENT_TEST' in os.environ:
        return None
    dirs = outcome_store_dirs(root)
    if dirs is None:
        return None
    return dirs[2] / TOOL_FIND_CACHE_FOLDER


@functools.lru_cache(maxsize=1)
def tool_find_memory_code_version() -> str:
    """The find code version: a hash of `tool_find.py`'s bytes — any ranking edit invalidates the cache.

    Search: find code version, ranking code hash, cache invalidation on find edit.
    """
    path = Path(__file__).with_name('tool_find.py')
    try:
        digest = hashlib.sha256(path.read_bytes()).hexdigest()[:16]
    except OSError:
        digest = 'unknown'
    return f'{TOOL_FIND_CACHE_VERSION}.{digest}'


def tool_find_memory_inventory_fingerprint(bases) -> str:
    """The inventory fingerprint: a hash of every root's tool files, docstrings and Search lines.

    Search: inventory fingerprint, catalog hash for the cache key, tool added edited invalidation.

    `bases` is `tool_find._roots`'s list (`{base, tag, records}`). For each root the hash takes the
    resolved path, then every record's `where`/`name`/`summary`/`search` and a hash of its docstring
    (`text`), then the `(mtime_ns, size)` stamp of each tool file and the topics index. A tool added,
    removed, renamed or edited — even a body-only edit — changes the fingerprint, so the result cache
    misses and ranks fresh. Memoized per run by the base paths (the inventory is stable within a run).
    """
    key = tuple(str(one['base']) for one in bases)
    saved = _FP_MEMO.get(key)
    if saved is not None:
        return saved
    digest = hashlib.sha256()
    for one in bases:
        base = Path(one['base'])
        digest.update(str(base).encode('utf-8'))
        digest.update(b'\x1f')
        records = sorted(one['records'], key=lambda r: (r.get('where') or '', r.get('name') or ''))
        seen = set()
        for record in records:
            for field in ('where', 'name', 'summary', 'search'):
                digest.update(str(record.get(field) or '').encode('utf-8'))
                digest.update(b'\x1f')
            digest.update(hashlib.sha1(str(record.get('text') or '').encode('utf-8')).digest())
            digest.update(b'\x1e')
            where = record.get('where') or ''
            if where.endswith('.py') and where not in seen:
                seen.add(where)
                _fp_stamp(digest, base / where)
        _fp_stamp(digest, base / 'docs' / 'readme.md')
    out = digest.hexdigest()[:32]
    _FP_MEMO[key] = out
    return out


def tool_find_memory_cache_lookup(query, bases, limit, tests):
    """The cached ranking of a search, or None — and sets the cache status ('hit' | 'miss').

    Search: find cache lookup, reuse the ranking on a hit, cache read bypass probe.

    A probe or a bench (`tool_usage_is_probe`) and the off switch bypass the cache: the ranking is
    computed fresh and the status reads 'miss'. A hit touches the entry (LRU) and returns the stored
    `found` list; any fault — a missing dir, a broken file, a foreign key — reads as a miss.
    """
    if tool_find_memory_off() or tool_usage_is_probe():
        _CACHE_STATUS.set('miss')
        return None
    directory, key, components = _cache_place(query, bases, limit, tests)
    if directory is None:
        _CACHE_STATUS.set('miss')
        return None
    path = directory / f'{key}.json'
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        _CACHE_STATUS.set('miss')
        return None
    if not isinstance(data, dict) or data.get('key') != components or not isinstance(data.get('found'), list):
        _CACHE_STATUS.set('miss')
        return None
    try:
        os.utime(path, None)                       # a hit marks the entry used: the LRU keeps it
    except OSError:
        pass
    _CACHE_STATUS.set('hit')
    return data['found']


def tool_find_memory_cache_store(query, bases, limit, tests, found, verdict='') -> None:
    """Write a search's ranking into the cache — atomic, bounded LRU, failure-soft.

    Search: find cache store, write the ranking atomically, cache LRU trim, cache write bypass.

    A probe/bench and the off switch never write. The payload carries the key components, the `found`
    ranking and its verdict; a temporary sibling and `os.replace` keep a parallel reader whole. The
    directory holds at most `TOOL_FIND_CACHE_MAX` entries — the least recently used go out. In the
    default home the local dir gets its self-ignore first (`outcome_store_local_ignore`) — a cache
    write never dirties the project's git. Any write fault is swallowed: the cache is an acceleration,
    the answer does not depend on it.
    """
    if tool_find_memory_off() or tool_usage_is_probe():
        return
    directory, key, components = _cache_place(query, bases, limit, tests)
    if directory is None:
        return
    dirs = outcome_store_dirs()
    if dirs is not None and directory.parent == dirs[2]:
        outcome_store_local_ignore(dirs[0])         # the default home: keep the project git-clean
    payload = {'key': components, 'found': found, 'verdict': verdict, 't': time.time()}
    text = json.dumps(payload, ensure_ascii=False, separators=(',', ':'))
    path = directory / f'{key}.json'
    tmp = path.with_name(f'{path.name}.{os.getpid()}.{os.urandom(4).hex()}.tmp')
    try:
        directory.mkdir(parents=True, exist_ok=True)
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, 'w', encoding='utf-8') as handle:
            handle.write(text)
        os.replace(tmp, path)
        _cache_trim(directory)
    except (OSError, TypeError, ValueError):
        try:
            os.unlink(tmp)
        except OSError:
            pass


def tool_find_memory_read(query, bases=None) -> dict:
    """Read the project's memory for a query's intent: trusted, draft or none, with staleness.

    Search: read the learned memory, trusted draft none, intent lookup, stale record demotion.

    The query is normalized to the intent id M1 uses (`outcome_intent_id`). A trusted record whose
    Do tools all still exist → `memory: 'trusted'` with the record; a gone Do tool demotes it (marked
    for re-learning in `local/`, `gone` names the modules) and falls through to a draft. A draft only
    → `memory: 'draft'`. No `.clacoto/`, the off switch, or no record → `memory: 'none'`. `learn_fp`
    is the inventory fingerprint stored at learning (baselined on the first read when absent).
    """
    out = {'memory': 'none', 'intent': '', 'record': None, 'relearn': False,
           'learn_fp': '', 'root': None, 'gone': []}
    if tool_find_memory_off():
        return out
    dirs = outcome_store_dirs()
    if dirs is None:
        return out
    root = dirs[0]
    intent = outcome_intent_id(query)
    out['intent'], out['root'] = intent, root
    roots = [one['base'] for one in bases] if bases else None
    trusted = outcome_store_trusted_one(root, intent)
    if trusted:
        gone = outcome_stale_tools(trusted, roots)
        if gone:
            out['gone'], out['relearn'] = gone, True
            _mark_relearn(root, intent)            # demoted: not shown as learned, re-learn it
        else:
            out['memory'], out['record'] = 'trusted', trusted
            state = outcome_store_local_load(root, intent) or {}
            learn_fp = str(state.get('fp') or '')
            if not learn_fp and bases:
                learn_fp = tool_find_memory_inventory_fingerprint(bases)
                _store_learn_fp(root, intent, learn_fp)
            out['learn_fp'] = learn_fp
            return out
    state = outcome_store_local_load(root, intent)
    if state and isinstance(state.get('record'), dict) and state['record'].get('outcome'):
        out['memory'], out['record'] = 'draft', state['record']
    return out


def tool_find_memory_lines(read, found=(), verdict='', bases=None) -> list:
    """The lines to print above the ranking: the learned block, the draft hint, the new-tool notice.

    Search: render the learned block, outcome block first, draft unconfirmed line, memory print.

    A trusted record → "✓ learned (search memory):" then `outcome_render` (Outcome/Kind/Do/Look/
    Avoid/Guard), with a "new since last time" line first when a confident new tool outranks it. A
    draft → one grey line "last time (unconfirmed): <Outcome> (<kind>)". None → no lines: the search
    output is exactly what it was before memory existed.
    """
    memory = read.get('memory')
    if memory == 'trusted':
        record = OutcomeRecord.from_dict(read['record'])
        lines = []
        new = _new_since_last_time(read, found, verdict, bases)
        if new:
            lines.append(new)
        lines.append('✓ learned (search memory):')
        lines.append(outcome_render(record))
        return lines
    if memory == 'draft':
        record = OutcomeRecord.from_dict(read['record'])
        return [f'last time (unconfirmed): {record.outcome} ({record.kind})']
    return []


# The memory bench rows: the read side's own accuracy check, in the `tool_find_bench` shape — one
# row per behaviour, a failure names the row. The ranking benches (`tool_find_bench`, the project
# consumer regressions) stay separate: memory prints above the ranking, it never reorders it.
MEMORY_BENCH_QUERY = 'find a tool by intent in words'


def tool_find_memory_bench(root, query: str = MEMORY_BENCH_QUERY, bases=None) -> list:
    """Bench the read side: the learned block prints first for a trusted record, ignored for a stale one.

    Search: memory bench rows, learned block first bench, stale record ignored bench.

    Writes two trusted records into `root`'s store (a temp project in tests) and reads them back:
    a fresh record whose Do tool exists must surface as the "✓ learned" block first; a record whose
    Do tool is gone must not. `bases` feeds the staleness catalog check (None — the layer alone).
    Returns rows `{name, ok, detail}` — `ok` False names the behaviour that broke.
    """
    intent = outcome_intent_id(query)
    rows = []
    fresh = OutcomeRecord(outcome='Search the layer by intent', kind='tool',
                          do=['cct tool_.tool_find "<query>"'], look=[], avoid=[], guard=[],
                          queries=[query])
    outcome_store_trusted_save(root, intent, fresh)
    read = tool_find_memory_read(query, bases)
    lines = tool_find_memory_lines(read)
    ok = read['memory'] == 'trusted' and bool(lines) and lines[0].startswith('✓ learned')
    rows.append({'name': 'trusted learned block printed first', 'ok': ok,
                 'detail': f"memory={read['memory']}, first line={lines[0] if lines else '(none)'!r}"})
    stale = OutcomeRecord(outcome='Search the layer by intent', kind='tool',
                          do=['cct tool_.no_such_module_xyz "<query>"'], look=[], avoid=[], guard=[],
                          queries=[query])
    outcome_store_trusted_save(root, intent, stale)
    read = tool_find_memory_read(query, bases)
    lines = tool_find_memory_lines(read)
    ok = read['memory'] != 'trusted' and not any('✓ learned' in line for line in lines)
    rows.append({'name': 'stale record ignored (not learned)', 'ok': ok,
                 'detail': f"memory={read['memory']}, gone={read['gone']}"})
    return rows


def _fp_stamp(digest, path: Path) -> None:
    """One file's `(mtime_ns, size)` into the fingerprint hash; an unreachable file adds a marker."""
    try:
        stat = path.stat()
        digest.update(f'{stat.st_mtime_ns}:{stat.st_size}'.encode('utf-8'))
    except OSError:
        digest.update(b'gone')
    digest.update(b'\x1e')


def _cache_place(query, bases, limit, tests):
    """The cache slot of a search: `(directory, key hash, components)` — directory None when off.

    The key is the normalized query + the project root + the inventory fingerprint + the find code
    version + the options (limit, tests). The components ride in the payload so a hash collision is
    rejected by comparison, never served as a foreign answer.
    """
    directory = tool_find_memory_cache_dir()
    if directory is None:
        return None, '', {}
    dirs = outcome_store_dirs()
    root = str(dirs[0]) if dirs is not None else str(Path.cwd())
    components = {'q': outcome_query_norm(query), 'root': root,
                  'fp': tool_find_memory_inventory_fingerprint(bases), 'v': tool_find_memory_code_version(),
                  'limit': int(limit), 'tests': bool(tests)}
    blob = json.dumps(components, sort_keys=True, ensure_ascii=False)
    key = hashlib.sha256(blob.encode('utf-8')).hexdigest()[:32]
    return directory, key, components


def _cache_trim(directory: Path) -> None:
    """Keep at most `TOOL_FIND_CACHE_MAX` entries: the least recently used (by mtime) go out."""
    try:
        slots = sorted((f.stat().st_mtime_ns, f) for f in directory.iterdir()
                       if f.is_file() and f.name.endswith('.json'))
    except OSError:
        return
    for _, stale in slots[:-TOOL_FIND_CACHE_MAX]:
        try:
            stale.unlink()
        except OSError:
            pass


def _mark_relearn(root, intent: str) -> None:
    """Mark an intent for re-learning in `local/` (a stale trusted record) — failure-soft."""
    try:
        with outcome_store_lock(root, intent):
            state = outcome_store_local_load(root, intent) or {}
            state['relearn'] = True
            outcome_store_local_save(root, intent, state)
    except OSError:
        pass


def _store_learn_fp(root, intent: str, fp: str) -> None:
    """Record the inventory fingerprint at learning (the baseline for "new since last time")."""
    try:
        with outcome_store_lock(root, intent):
            state = outcome_store_local_load(root, intent) or {}
            state['fp'] = fp
            outcome_store_local_save(root, intent, state)
    except OSError:
        pass


def _new_since_last_time(read, found, verdict, bases) -> str:
    """The "new since last time" line: a confident new/changed tool above the learned one, or ''.

    Only when the inventory fingerprint changed since learning AND the fresh top hit is confident
    AND it is not the learned Do tool itself. The learned block still prints below — the new tool is
    announced first so a person sees the ranking moved, not a stale answer presented as current.
    """
    if verdict != 'confident' or not found or not bases:
        return ''
    fp = tool_find_memory_inventory_fingerprint(bases)
    learn_fp = read.get('learn_fp') or ''
    if not learn_fp or fp == learn_fp:
        return ''
    top = found[0]
    name = str(top.get('name') or '')
    do = ' '.join((read.get('record') or {}).get('do') or [])
    if not name or name in do:
        return ''
    return f'new since last time: {name} — ranks confident above the learned tool'
