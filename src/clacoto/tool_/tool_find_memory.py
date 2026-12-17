"""Search memory, the read side (M3, M4): `cct find` reads the learned memory and a result cache.

Search: search memory read side, learned outcome block first, find result cache, inventory
fingerprint, cache hit miss, stale learned record re-learning, new since last time,
learned memory virtual entry, wording variant finds the learned outcome, similar learned block.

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

M4 adds the wording variants (design §1 P1): every TRUSTED record becomes a virtual catalog entry
of the SAME ranking corpus — its `Outcome:` phrase and all the query keys that led to it act as one
Search line, scored by the normal scorer and judged by the normal verdict rules. No separate
similarity engine, no new threshold. When the learned entry is the confident top hit and no exact
(L1) record answers the query, the Outcome block prints first marked "✓ learned (similar: '…')" —
the stored wording it reached. When the entry ranks but is not confident, one row "learned: <Outcome>"
sits among the tools, never above a confident real tool. Drafts are not indexed (unproven), a record
whose Do tool is gone is not indexed either, and the result-cache key carries the trusted records,
so learning or forgetting invalidates the cache. The trusted records join the corpus inside
`tool_find`; the returned list is the tools alone, so no caller and no consumer bench that has no
memory notices anything at all.
"""
import contextvars
import functools
import hashlib
import json
import os
import time

from pathlib import Path

from clacoto.tool_.outcome.outcome import (OutcomeRecord, outcome_intent_id, outcome_query_norm,
                                           outcome_render, outcome_stale_tools,
                                           outcome_stale_tools_all)
from clacoto.tool_.outcome.outcome_store import (outcome_store_dirs, outcome_store_local_ignore,
                                                 outcome_store_local_load, outcome_store_local_save,
                                                 outcome_store_lock, outcome_store_trusted_load,
                                                 outcome_store_trusted_one, outcome_store_trusted_save)
from clacoto.tool_.tool_usage import tool_usage_is_probe

TOOL_FIND_CACHE_DIR_ENV = 'TOOL_FIND_CACHE_DIR'   # absolute cache dir override (tests, measurement)
TOOL_FIND_CACHE_FOLDER = 'find-cache'
TOOL_FIND_CACHE_MAX = 500                          # LRU bound: the least recently used entry goes out
TOOL_FIND_CACHE_VERSION = 2                        # cache payload format; editing the shape — +1
TOOL_FIND_MEMORY_ENV = 'TOOL_FIND_MEMORY'          # '0' — the read side off (memory and cache)

# The cache status of the most recent `tool_find` call in this context: 'hit' | 'miss'. A probe or
# a bypass ranks fresh and reads as 'miss'. The search bodies read it right after the call to journal
# `find.show` with `cache: hit|miss`; a ContextVar keeps parallel chains from crossing wires.
_CACHE_STATUS = contextvars.ContextVar('tool_find_memory_cache_status', default='miss')

# The merged ranking of the last `tool_find` call (search memory M4): the tools AND the learned rows
# as one list, in the corpus order. `tool_find` returns the tools alone; the memory read side decides
# what to show from this list. A ContextVar keeps parallel chains from crossing wires.
_LAST_RANK = contextvars.ContextVar('tool_find_memory_last_rank', default=None)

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


def tool_find_memory_rank(merged=None) -> list:
    """Record (set) or read (get) the merged ranking of the last `tool_find` in this context.

    Search: merged ranking of the last search, memory rows context, learned row placement.

    The set side is `tool_find`: every path (cache hit included) stores the full ranked list —
    tools AND learned rows, in corpus order. The get side is the memory read side: it sees the very
    ranking the search was built by, including the learned rows the search filters out of its own
    output. None — nothing has ranked in this context yet.
    """
    if merged is not None:
        _LAST_RANK.set(merged)
    return _LAST_RANK.get()


def tool_find_memory_entries(bases=None) -> list:
    """The trusted records as virtual catalog entries of the ranking corpus (search memory M4).

    Search: trusted record virtual catalog entry, learned outcome search lines, memory entries ranking corpus

    Design §1 P1: every TRUSTED record of the project joins the SAME corpus the tools rank in — its
    `Outcome:` phrase and every query key that led to it act as one Search line, judged by the normal
    scorer and the normal verdict rules; no separate similarity engine exists. Drafts are not indexed
    (unproven), and a record whose Do tool is gone is not indexed either (the search must not
    remember a tool that no longer exists). An entry carries no body and no run line: it can rank
    and be shown, it can never be executed.

    Args:
        bases: `tool_find._roots`'s list — its bases feed the staleness catalog check; None — the
            check runs over `tool_find`'s own roots.

    Returns:
        list[dict]: corpus records `{kind: 'memory', name, summary, where, search, memory}`; the
            `memory` payload (`intent`, `outcome`, `record`) is for the renderers. Empty — nothing
            to remember (no store, off switch, no trusted records, or all of them stale).
    """
    if tool_find_memory_off():
        return []
    dirs = outcome_store_dirs()
    if dirs is None:
        return []
    trusted = outcome_store_trusted_load(dirs[0])
    if not trusted:
        return []
    items = sorted(trusted.items())
    roots = [one['base'] for one in bases] if bases else None
    gone = outcome_stale_tools_all([data for _, data in items], roots)
    entries = []
    for (intent, data), missing in zip(items, gone):
        if missing:
            continue
        record = OutcomeRecord.from_dict(data)
        lines = [record.outcome] + [q for q in record.queries if q]
        if not any(line.strip() for line in lines):
            continue
        entries.append({'kind': 'memory', 'name': f'learned:{intent[:10]}', 'summary': '',
                        'where': f'.clacoto/memory/{intent[:16]}.json',
                        'search': ' ; '.join(lines),
                        'memory': {'intent': intent, 'outcome': record.outcome, 'record': data}})
    return entries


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
    ranking — the merged list, learned rows included (`tool_find` filters its answer); any fault — a
    missing dir, a broken file, a foreign key — reads as a miss.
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

    A probe/bench and the off switch never write. The payload carries the key components, the merged
    `found` ranking (learned rows included, tools first as ranked) and its verdict; a temporary
    sibling and `os.replace` keep a parallel reader whole. The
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
    """Read the project's memory for a query's intent: trusted, similar, draft or none.

    Search: read the learned memory, trusted draft none, intent lookup, stale record demotion,
    learned similar record, wording variant memory read.

    Two levels, one store. L1: the query is normalized to the intent id M1 uses
    (`outcome_intent_id`); a trusted record whose Do tools all still exist → `memory: 'trusted'`
    with the record; a gone Do tool demotes it (marked for re-learning in `local/`, `gone` names
    the modules) and falls through. L2 (search memory M4): no exact record answers, but a learned
    entry of another intent ranked in the last merged search → `memory: 'similar'` with
    `similar: {intent, outcome, record, matched, confident}`; `confident` means the learned row is
    the top of the merged ranking AND the normal verdict calls it confident. A draft only →
    `memory: 'draft'` (the `record` still carries it, the row rendering does not hide it). No
    `.clacoto/`, the off switch, or nothing found → `memory: 'none'`. `learn_fp` is the inventory
    fingerprint stored at learning (baselined on the first read when absent).
    """
    out = {'memory': 'none', 'intent': '', 'record': None, 'relearn': False,
           'learn_fp': '', 'root': None, 'gone': [], 'similar': None}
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
            return out                        # the exact record speaks for itself: no similar noise
    state = outcome_store_local_load(root, intent)
    if state and isinstance(state.get('record'), dict) and state['record'].get('outcome'):
        out['memory'], out['record'] = 'draft', state['record']
    _memory_l2(out, query)                    # wording variants: a learned entry of another intent
    return out


def tool_find_memory_lines(read, found=(), verdict='', bases=None) -> list:
    """The lines to print above the ranking: the learned block, the draft hint, the new-tool notice.

    Search: render the learned block, outcome block first, draft unconfirmed line, memory print,
    learned similar block.

    A trusted record → "✓ learned (search memory):" then `outcome_render` (Outcome/Kind/Do/Look/
    Avoid/Guard), with a "new since last time" line first when a confident new tool outranks it. A
    confident similar (M4) → "✓ learned (similar: 'the stored wording')" and the same block; a
    similar that only ranked has no block — its voice is the row inside the list
    (`tool_find_memory_rows`). A draft → one grey line "last time (unconfirmed): <Outcome>
    (<kind>)". None → no lines: the search output is exactly what it was before memory existed.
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
    if memory == 'similar':
        similar = read.get('similar') or {}
        if similar.get('confident'):
            wording = similar.get('matched') or similar.get('outcome') or ''
            return [f"✓ learned (similar: '{wording}'):",
                    outcome_render(OutcomeRecord.from_dict(similar.get('record') or {}))]
        if read.get('record'):                # a draft of the exact intent still tells its line
            record = OutcomeRecord.from_dict(read['record'])
            return [f'last time (unconfirmed): {record.outcome} ({record.kind})']
        return []
    if memory == 'draft':
        record = OutcomeRecord.from_dict(read['record'])
        return [f'last time (unconfirmed): {record.outcome} ({record.kind})']
    return []


def tool_find_memory_rows(read, found, verdict='') -> list:
    """The printed list with the ranked learned records as `learned:` rows among the tools (M4).

    Search: learned candidate row among tools, learned row never above a confident tool, memory row placement

    The record the block already showed (the exact one, or the confident-similar top) does not row
    again — one voice per record. The rest join the list by weight, never force-placed; and where a
    real tool the verdict calls confident sits first, a learned row never climbs above it. With no
    learned rows — or no memory at all — the list comes back exactly as the tools stand.
    """
    merged = tool_find_memory_rank() or []
    if not any(row.get('kind') == 'memory' for row in merged):
        return list(found)
    hidden = {read.get('intent')}                      # the exact record: the block is its voice
    similar = read.get('similar') or {}
    if similar.get('confident'):
        hidden.add(similar.get('intent'))              # the block above the list speaks for it
    rows = [row for row in merged if row.get('kind') == 'memory'
            and (row.get('memory') or {}).get('intent') not in hidden]
    if not rows:
        return list(found)
    out = list(found)
    for row in rows:                                   # the merged order holds: the best row first
        index = next((i for i, item in enumerate(out)
                      if item.get('weight', 0.0) < row.get('weight', 0.0)), len(out))
        if index == 0 and out and verdict == 'confident':
            index = 1                                  # a confident real tool keeps the first line
        out.insert(index, row)
    return out


# The memory bench rows: the read side's own accuracy check, in the `tool_find_bench` shape — one
# row per behaviour, a failure names the row. The ranking benches (`tool_find_bench`, the project
# consumer regressions) stay separate: memory prints above the ranking, it never reorders it.
MEMORY_BENCH_QUERY = 'find a tool by intent in words'


def tool_find_memory_bench(root, query: str = MEMORY_BENCH_QUERY, bases=None) -> list:
    """Bench the read side: the learned block, staleness, and the M4 wording variants, for real.

    Search: memory bench rows, learned block first bench, stale record ignored bench,
    paraphrase reaches learned record bench, unrelated query misses memory bench.

    Writes trusted records into `root`'s store (a temp project in tests) and reads them back from
    inside that project (run with the cwd at `root` — the store and the search resolve there):
    a fresh record surfaces as the "✓ learned" block first; a record whose Do tool is gone must not.
    The M4 rows rank for real: a Russian paraphrase of a learned English query must reach the record
    (the same corpus, the same scorer), an unrelated query must not reach any record, and a query a
    confident real tool answers must keep the learned row below that tool, not above it. `bases`
    feeds the staleness catalog check (None — the layer alone).
    Returns rows `{name, ok, detail}` — `ok` False names the behaviour that broke.
    """
    from clacoto.tool_.tool_find import tool_find          # local: the module imports us at the top
    roots = [one['base'] for one in bases] if bases else None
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

    # ── M4: wording variants reach the record through the corpus itself ──
    learned = OutcomeRecord(outcome='Resend the failed payment callback', kind='tool',
                            do=['cct tool_.tool_find "<query>"'], look=[], avoid=[], guard=[],
                            queries=['send the callback again for the failed payment'])
    outcome_store_trusted_save(root, outcome_intent_id('send the callback again for the failed payment'),
                               learned)
    paraphrase = 'отправить колбэк по платежу'         # different words, the same intent: RU words, EN record
    tool_find(paraphrase, roots=roots)
    read = tool_find_memory_read(paraphrase, bases)
    similar = read.get('similar') or {}
    ok = (read['memory'] == 'similar' and similar.get('matched')
          and similar['matched'] != paraphrase)        # reached by a stored wording, not by itself
    rows.append({'name': 'paraphrase (Russian words) reaches the learned record', 'ok': ok,
                 'detail': f"memory={read['memory']}, matched={similar.get('matched')!r}"})
    unrelated = 'rotate the api signing key'
    tool_find(unrelated, roots=roots)
    read = tool_find_memory_read(unrelated, bases)
    ok = read['memory'] == 'none' and not read.get('similar')
    rows.append({'name': 'unrelated query does not reach the learned records', 'ok': ok,
                 'detail': f"memory={read['memory']}, similar={bool(read.get('similar'))}"})

    weak = OutcomeRecord(outcome='Package the tool as a wheel', kind='tool',
                         do=['cct tool_.tool_find "<query>"'], look=[], avoid=[], guard=[],
                         queries=['install the tool from a wheel'])
    outcome_store_trusted_save(root, outcome_intent_id('install the tool from a wheel'), weak)
    found = tool_find(query, roots=roots)
    read = tool_find_memory_read(query, bases)
    from clacoto.tool_.tool_find import tool_find_confidence, tool_find_query_groups
    verdict, _weight = tool_find_confidence(found, words=len(tool_find_query_groups(query)))
    shown = tool_find_memory_rows(read, found, verdict)
    row_at = next((i for i, one in enumerate(shown) if one.get('kind') == 'memory'), -1)
    ok = (verdict == 'confident' and shown and shown[0].get('kind') != 'memory'
          and read['memory'] == 'similar' and row_at > 0)
    rows.append({'name': 'confident real tool stays above a weak learned row', 'ok': ok,
                 'detail': f'verdict={verdict}, first={shown[0].get("kind") if shown else "(none)"}, '
                           f'memory={read["memory"]}, learned row at={row_at}'})
    return rows


def _memory_l2(out, query) -> None:
    """The wording-variant half of the read (search memory M4): a learned entry ranked, not the intent.

    The rows are already in the merged ranking `tool_find` left in the context — the normal scorer
    decided their places, no second pass. The record whose intent the L1 branch just handled is not
    "similar", it is exact, so its own row is not the answer here. Confident top means the very top
    of the merged list is a learned row and the normal verdict, run over the merged list, calls it
    confident — then the Outcome block prints first; otherwise the row simply sits in the list.
    """
    merged = tool_find_memory_rank() or []
    rows = [row for row in merged if row.get('kind') == 'memory'
            and (row.get('memory') or {}).get('intent') != out['intent']]
    if not rows:
        return
    from clacoto.tool_.tool_find import tool_find_confidence, tool_find_query_groups
    verdict, _weight = tool_find_confidence(merged, words=len(tool_find_query_groups(query)))
    best = rows[0]['memory']
    confident = bool(merged and merged[0].get('kind') == 'memory' and verdict == 'confident')
    out['memory'] = 'similar'
    out['similar'] = {'intent': best.get('intent', ''), 'outcome': best.get('outcome', ''),
                      'record': best.get('record') or {},
                      'matched': _matched_wording(query, best.get('record') or {}),
                      'confident': confident}


def _matched_wording(query, record: dict) -> str:
    """The stored wording a learned block was reached by: the one sharing most concepts, or the Outcome.

    Search: stored query wording for learned similar, which query led to the record, matched wording.
    """
    from clacoto.tool_.tool_find import tool_find_shared_concepts
    wordings = [str(q) for q in (record.get('queries') or []) if str(q).strip()]
    wordings.append(str(record.get('outcome') or ''))
    best, best_score = '', -1
    for wording in wordings:
        if not wording.strip():
            continue
        score = tool_find_shared_concepts(query, wording)
        if score > best_score:
            best, best_score = wording, score
    return best or str(record.get('outcome') or '')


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

    The key is the normalized query + the project root + the inventory fingerprint + the trusted
    records the learned entries are built from + the find code version + the options (limit, tests).
    The components ride in the payload so a hash collision is rejected by comparison, never served
    as a foreign answer.
    """
    directory = tool_find_memory_cache_dir()
    if directory is None:
        return None, '', {}
    dirs = outcome_store_dirs()
    root = str(dirs[0]) if dirs is not None else str(Path.cwd())
    components = {'q': outcome_query_norm(query), 'root': root,
                  'fp': tool_find_memory_inventory_fingerprint(bases),
                  'mem': _memory_digest(root), 'v': tool_find_memory_code_version(),
                  'limit': int(limit), 'tests': bool(tests)}
    blob = json.dumps(components, sort_keys=True, ensure_ascii=False)
    key = hashlib.sha256(blob.encode('utf-8')).hexdigest()[:32]
    return directory, key, components


def _memory_digest(root=None) -> str:
    """A content hash of the trusted records — the learned entries' share of the cache key.

    Search: trusted records in cache key, learning invalidates cache, forgetting invalidates cache.

    A new trusted record, an edit, or a forget changes the hash, so a cached ranking computed before
    the memory changed misses and ranks with the new learned entries. Content (not mtime) is hashed:
    a `git pull` that only touches timestamps keeps the cache whole. Empty string — no trusted store.
    """
    dirs = outcome_store_dirs(root)
    if dirs is None:
        return ''
    digest = hashlib.sha256()
    for intent, data in sorted(outcome_store_trusted_load(dirs[0]).items()):
        digest.update(intent.encode('utf-8'))
        try:
            digest.update(json.dumps(data, sort_keys=True, ensure_ascii=False).encode('utf-8'))
        except (TypeError, ValueError):
            digest.update(b'?')
    return digest.hexdigest()[:32]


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
