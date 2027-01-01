"""Search memory, the read side (M3, M4): `cct find` reads the learned memory and a result cache.

Search: search memory read side, learned outcome block first, find result cache, inventory
fingerprint, cache hit miss, stale learned record re-learning, new since last time,
learned memory virtual entry, wording variant finds the learned outcome, similar learned block.
Documentation: tool_outcome

M1 wrote the OUTCOME pattern, M2 captured drafts and promoted the proven ones to trusted
records. This is the read side: a search normalizes its query to the same intent id M1 uses,
and when the project holds a trusted record for that intent the answer is printed
FIRST — a tool/other-tool record as "from memory: <tool> ✓", an own-code/shell record honestly
as "solved by hand before: <do>" — with Do/Look/Avoid/Guard above the normal ranking. A draft only
(the intent was seen but not proven) earns one dimmed "prior attempt (draft): …" line and never
counts as answered. The
search never auto-executes anything: the block is advice, the ranking below is still computed
fresh. No `.clacoto/` at the project root — nothing changes (the design's no-op).

Staleness (design §2, P3): a trusted record whose Do tool no longer exists in the catalog is
not shown as learned — `outcome_stale_tools` names the gone modules (a LOOK on read, unlike the
write-side STOP), and a normal search forgets the stale record at once (local state and pool
mirror included). A record whose Do has no module (own code or shell) is never stale. The
inventory fingerprint changing since learning does not suppress the learned block; but when a
NEW or CHANGED tool ranks confident above the learned one, it is announced first with "new
since last time".

The result cache lives in `<project>/.clacoto/memory/local/find-cache/`, keyed by the normalized
query + the project root + the inventory fingerprint (a per-root content hash of the `tool_catalog`'s
ranking slice — tool names, docstring first lines, Search lines — no file stamps, no body code) +
the find code version + the options. A hit reuses the ranking (the verdict rides along); a tool
added, renamed or reworded in its indexed lines changes the fingerprint and misses, while a body
edit or a checkout that only rewrites mtimes leaves every project's cached answers whole.
`--probe` and the benches bypass the cache, read AND write (`tool_usage_is_probe`). The
store is a bounded LRU (`TOOL_FIND_CACHE_MAX` entries), written atomically and failure-soft — a cache
fault changes speed, never the answer. Linked worktrees use the main repo's local dir, exactly as the
M1 store does (`outcome_store_dirs`). `TOOL_FIND_CACHE_DIR` points the cache elsewhere (tests,
measurement); `TOOL_FIND_MEMORY=0` turns the whole read side off.

M4 adds the wording variants (design §1 P1): every TRUSTED record becomes a virtual catalog entry
of the SAME ranking corpus — its `Outcome:` phrase and all the query keys that led to it act as one
Search line, scored by the normal scorer and judged by the normal verdict rules. No separate
similarity engine, no new threshold. When the learned entry is the confident top hit and no exact
(L1) record answers the query, the Outcome block prints first with the answer label (a tool:
`from memory: <tool> ✓`, a hand solve: `solved by hand before: <do>`) and the stored wording it
reached noted; when the entry ranks but is not confident, one row "learned: <Outcome>"
sits among the tools, never above a confident real tool. Drafts are not indexed (unproven), a record
whose Do tool is gone is not indexed either, and the result-cache key carries the trusted records,
so learning or forgetting invalidates the cache. The trusted records join the corpus inside
`tool_find`; the returned list is the tools alone, so no caller and no consumer bench that has no
memory notices anything at all.

Card 2 (tool-loop, 21.12.2026) adds the meaning half of L2: when no exact intent and no confident
lexical variant answers, `outcome_match_best` measures the query against the stored wordings of the
trusted records through the ONE machine-wide search encoder (bge-m3, no second model), on a
`memory.similarity` threshold (env `CLACOTO_MEMORY_SIMILARITY`, tiny accessor, the settings-store
seam). Trusted hand-solved outcomes (own-code/shell) answer a repeated need too, labelled honestly
`solved by hand before: <do>` and still feeding retro/decisions; drafts never answer as trusted.
A short query also has a separate lexical/subset fallback (`outcome_match_subset`) for a one-two
word need contained in a longer stored wording. Memory stays per project; only outcomes solved
with universal (layer) tools are mirrored into the machine pool (scratch/sandbox roots never) and
may answer in another project — project-tool ones never. The lexical key remains the fast exact
path (L1), and the matcher is silent when no encoder answers and no short-query fallback hits:
every old behaviour stands untouched.

M5 makes the learned outcomes improve the tools (design §1 P5). Two read-side effects live here:
* Redundancy — once the tool an other-tool record points at ranks confident for the record's queries
  by itself, the record is marked `redundant` in `local/` (`tool_find_memory_redundant_mark`, written
  by the decisions feed / the apply command, never auto-applied on a search). A redundant record is
  not indexed and its learned block is not shown first: the search falls through to the fresh ranking,
  so memory never becomes a crutch hiding a ranking that now works. The mark rides the cache key.
* Avoid penalty — a trusted record whose Avoid names a catalog tool demotes that tool for the record's
  own intent (`TOOL_FIND_AVOID_PENALTY`, a small bounded multiplier). It only lowers the weight, never
  removes the tool from the corpus, and only for the exact intent the Avoid was learned about. No
  memory, no penalty: the layer and consumer benches without a store rank exactly as before.

M6 answers what the memory page asks about a record: how often it is read, when last, and whether the
reads come from its own intent or from wording variants. Each answer counts one read in the record's
`local/` state (`_mark_read`) — the counters are machine-local, so the committed pattern stays free of
them. `tool_stats` reads the store and ships the rows; the dashboard's page edits and forgets them.
"""
import contextlib
import contextvars
import functools
import hashlib
import json
import os
import time

from pathlib import Path

from clacoto.tool_.outcome.outcome import (OutcomeRecord, outcome_avoid_tool, outcome_avoid_tool_keys,
                                           outcome_intent_id, outcome_query_norm, outcome_render,
                                           outcome_stale_tools, outcome_stale_tools_all)
from clacoto.tool_.outcome.outcome_match import (outcome_match_answers, outcome_match_best,
                                                 outcome_match_pool_load,
                                                 outcome_match_similarity, outcome_match_subset,
                                                 outcome_match_texts)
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

# The read levels counted in a record's `local/` state (search memory M6): `exact` — the search's own
# intent hit the trusted record (L1); `similar` — another wording reached the record through the
# ranking corpus (L2); `draft` — the grey unconfirmed line. Machine-local evidence: the counters ride
# the `local/` file, never the committed pattern, which ships no counters and no timestamps.
TOOL_FIND_MEMORY_READ_LEVELS = ('exact', 'similar', 'draft')

# The Avoid penalty (search memory M5): a trusted record's Avoid names a tool the search wrongly
# offered for this intent. For that intent the named tool's weight is multiplied by this factor —
# small and bounded (0 < factor < 1): it demotes the tool below better matches but never zeroes it,
# so the tool stays in the corpus and can still be found. One multiplier, applied once per record;
# no memory (no store / off switch) means no penalty at all.
TOOL_FIND_AVOID_PENALTY = 0.8

# The cache status of the most recent `tool_find` call in this context: 'hit' | 'miss'. A probe or
# a bypass ranks fresh and reads as 'miss'. The search bodies read it right after the call to journal
# `find.show` with `cache: hit|miss`; a ContextVar keeps parallel chains from crossing wires.
_CACHE_STATUS = contextvars.ContextVar('tool_find_memory_cache_status', default='miss')

# The merged ranking of the last `tool_find` call (search memory M4): the tools AND the learned rows
# as one list, in the corpus order. `tool_find` returns the tools alone; the memory read side decides
# what to show from this list. A ContextVar keeps parallel chains from crossing wires.
_LAST_RANK = contextvars.ContextVar('tool_find_memory_last_rank', default=None)
# A search with explicit `--root` roots is an inspection, not a project search: it never forgets
# a record. The CLI sets this around its search; the default lets a normal read forget.
_FORGET_GONE = contextvars.ContextVar('tool_find_memory_forget_gone', default=True)


@contextlib.contextmanager
def tool_find_memory_forget_gone_scope(allowed: bool = True):
    """Allow or forbid forgetting gone records inside one search (explicit `--root` forbids).

    Search: allow forgetting memory records in a scope, keep memory records during an inspection
    """
    token = _FORGET_GONE.set(bool(allowed))
    try:
        yield
    finally:
        _FORGET_GONE.reset(token)

# The inventory fingerprint's slice: the catalog fields the ranking reads. The scorer indexes
# `name`, `summary` (the docstring's first line) and `search` (the «Search: …» line) heavily and
# `where` lightly; `kind` decides the test filter, the memory-row trim and the run line. The whole
# docstring (`text`, weight 1.0), the file bodies and the file stamps are deliberately NOT hashed:
# an edit that moves no indexed word must not invalidate every cached answer of every project.
TOOL_FIND_FP_FIELDS = ('kind', 'where', 'name', 'summary', 'search')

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
    (unproven), a record whose Do tool is gone is not indexed either (the search must not remember a
    tool that no longer exists), and a redundant record (M5: its tool now ranks confident by itself)
    is not indexed — the fresh ranking speaks. An entry carries no body and no run line: it can rank
    and be shown, it can never be executed.

    Args:
        bases: `tool_find._roots`'s list — its bases feed the staleness catalog check; None — the
            check runs over `tool_find`'s own roots.

    Returns:
        list[dict]: corpus records `{kind: 'memory', name, summary, where, search, memory}`; the
            `memory` payload (`intent`, `outcome`, `record`) is for the renderers. Empty — nothing
            to remember (no store, off switch, no trusted records, or all stale/redundant).
    """
    return tool_find_memory_corpus('', bases)[0]


def tool_find_memory_corpus(query, bases=None) -> tuple:
    """The learned entries AND the Avoid penalties for a query, from ONE store read (M4 + M5).

    Search: memory corpus entries and penalties, one store read for ranking, avoid penalty for the intent

    The ranking needs two things from the same trusted store: the virtual entries every fresh,
    non-redundant record contributes (M4), and the small Avoid penalty the record matching this
    query's intent applies to the tool it names (M5). Resolving the store and walking the catalog
    once for both keeps a search miss from paying the git root resolution twice. The penalty is
    intent-scoped: only the record whose intent id equals the query's contributes, and only when its
    Avoid names a real catalog tool. A redundant record still penalizes its Avoid tool (the wrong-tool
    claim stands) but contributes no entry. No store / off switch / no trusted records — `([], {})`.

    Args:
        query: the search query (its intent id selects the penalty record); '' — entries only.
        bases: `tool_find._roots`'s list for the staleness / catalog checks; None — tool_find's roots.

    Returns:
        (entries, penalties): entries as `tool_find_memory_entries`; penalties `{tool key form:
            multiplier}` for `tool_find` to fold into the ranking boost (empty — nothing to demote).
    """
    if tool_find_memory_off():
        return [], {}
    dirs = outcome_store_dirs()
    if dirs is None:
        return [], {}
    root = dirs[0]
    trusted = outcome_store_trusted_load(root)
    if not trusted:
        return [], {}
    items = sorted(trusted.items())
    # The bases dicts go through as they are: their scanned `records` are the very lists
    # `_outcome_catalog_modules` caches on by identity, so the module set is built once
    # per process. Stripping them to plain paths rebuilt the whole catalog per query.
    roots = bases if bases else None
    gone = outcome_stale_tools_all([data for _, data in items], roots)
    intent = outcome_intent_id(query) if str(query or '').strip() else ''
    entries, penalties = [], {}
    for (iid, data), missing in zip(items, gone):
        if missing:
            continue
        record = OutcomeRecord.from_dict(data)
        if not tool_find_memory_redundant(root, iid):
            lines = [record.outcome] + [q for q in record.queries if q]
            if any(line.strip() for line in lines):
                entries.append({'kind': 'memory', 'name': f'learned:{iid[:10]}', 'summary': '',
                                'where': f'.clacoto/memory/{iid[:16]}.json',
                                'search': ' ; '.join(lines),
                                'memory': {'intent': iid, 'outcome': record.outcome, 'record': data}})
        if intent and iid == intent:
            for form in outcome_avoid_tool_keys(record, roots):
                penalties[form] = TOOL_FIND_AVOID_PENALTY
    return entries, penalties


def tool_find_memory_penalties(query, bases=None) -> dict:
    """The Avoid penalty map for a query's intent: `{tool key form: multiplier}` (search memory M5).

    Search: avoid penalty map for a query, demote the wrongly offered tool, intent scoped ranking penalty

    The standalone form of the penalty half of `tool_find_memory_corpus` — for the decisions feed and
    the benches. A trusted record for the query's exact intent whose Avoid names a catalog tool yields
    its key forms at `TOOL_FIND_AVOID_PENALTY`; nothing learned, no Avoid, a gone tool, the off switch
    or no store — an empty map (the ranking is untouched).
    """
    return tool_find_memory_corpus(query, bases)[1]


def tool_find_memory_redundant(root, intent: str) -> bool:
    """Whether a trusted record is marked redundant in `local/` (its tool now ranks confident alone).

    Search: is a learned record redundant, redundant mark read, learned record faded from the top

    The mark is machine-local evidence (`local/`, gitignored), written by the decisions feed / the
    apply command once the tool the record points at ranks confident for the record's queries by
    itself. A redundant record stops being shown first and stops being indexed — the fresh ranking
    speaks. Failure-soft: an unreadable local state reads as not redundant.
    """
    try:
        state = outcome_store_local_load(root, intent) or {}
    except OSError:
        return False
    return bool(state.get('redundant'))


def tool_find_memory_redundant_mark(root, intent: str) -> None:
    """Mark a trusted record redundant in `local/` — failure-soft, under the store lock (M5).

    Search: mark a learned record redundant, fade the record once its tool ranks confident, redundant write

    Written only by the improvement flow (the decisions feed probe / the apply command), never by a
    search: nothing is auto-applied on the read side. The trusted record itself is untouched — the
    mark is local evidence, so a `git pull` of the pattern never carries a machine's redundancy state.
    """
    try:
        with outcome_store_lock(root, intent):
            state = outcome_store_local_load(root, intent) or {}
            state['redundant'] = True
            outcome_store_local_save(root, intent, state)
    except OSError:
        pass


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


def tool_find_memory_root_fingerprint(base, records, tag: str = '') -> str:
    """One root's slice of the inventory fingerprint: content of the ranking fields, no file stamps.

    Search: per root catalog fingerprint, content hash of ranking fields, no mtime stamp fingerprint

    The hash takes the resolved root path, the root's role (`tag`) and, per record sorted by
    `where`/`name`, only the fields the ranking reads (`TOOL_FIND_FP_FIELDS`). Content, not stamps:
    a `git checkout` or a build that rewrites mtimes without changing any indexed word leaves the
    digest — and every cached answer keyed on it — whole. An empty records list (a missing root)
    still digests, so a root that appears or empties moves the fingerprint.
    """
    digest = hashlib.sha256()
    digest.update(str(Path(base)).encode('utf-8'))
    digest.update(b'\x1f')
    digest.update(str(tag or '').encode('utf-8'))
    for record in sorted(records, key=lambda r: (r.get('where') or '', r.get('name') or '')):
        for field in TOOL_FIND_FP_FIELDS:
            digest.update(str(record.get(field) or '').encode('utf-8'))
            digest.update(b'\x1f')
        digest.update(b'\x1e')
    return digest.hexdigest()[:16]


def tool_find_memory_inventory_fingerprint(bases) -> str:
    """The inventory fingerprint: per root, a hash of what the ranking reads — content, not stamps.

    Search: inventory fingerprint, catalog hash for the cache key, tool added edited invalidation,
    stable fingerprint, per root cache survives layer edits.

    `bases` is `tool_find._roots`'s list (`{base, tag, records}`). Each root digests on its own
    (`tool_find_memory_root_fingerprint`) and the inventory hashes the roots' digests in the bases
    order: an edit in one repository can only move that repository's slice, never another's, and
    most edits move none at all. A tool added, removed, renamed, moved, or reworded in its first
    docstring line or Search line changes the fingerprint, so the result cache misses and ranks
    fresh. What does NOT change it: a code-body edit (no indexed word moved), a mtime-only touch —
    a checkout, a build, a pull that rewrites stamps —, a docstring's middle prose (the 1.0-weight
    remainder of the scorer against the 5.0 and 8.0 of name/search; an accepted staleness, healed
    by any naming edit or by the find code version), and the topics index file outside its Contents
    rows (the rows themselves ride the fingerprint as records). Memoized per run by the base paths
    (the inventory is stable within a run).
    """
    # The memo follows the inventory's identity, not just the paths: a command scope re-scans
    # the roots, and a re-resolved `records` list of the same base is a different inventory —
    # answering the old fingerprint here would keep the result cache serving a stale ranking
    # after a tool file was edited. The lists are kept: an address of a freed list could come
    # back as another one's (the same guard as `_outcome_catalog_modules`).
    key = tuple((str(one['base']), id(one['records'])) for one in bases)
    saved = _FP_MEMO.get(key)
    if saved is not None:
        return saved[0]
    digest = hashlib.sha256()
    for one in bases:
        digest.update(tool_find_memory_root_fingerprint(
            one['base'], one['records'], one.get('tag', '')).encode('ascii'))
        digest.update(b'\x1f')
    out = digest.hexdigest()[:32]
    _FP_MEMO[key] = (out, [one['records'] for one in bases])
    while len(_FP_MEMO) > 8:
        _FP_MEMO.pop(next(iter(_FP_MEMO)))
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

    Search: read the learned memory, trusted draft none, intent lookup, stale record forgetting,
    learned similar record, wording variant memory read.

    Two levels, one store. L1: the query is normalized to the intent id M1 uses
    (`outcome_intent_id`); a trusted record whose Do tools all still exist → `memory: 'trusted'`
    with the record; a gone Do tool forgets the record (`gone` names the modules) and the
    search falls through to the fresh ranking. A redundant record (M5: marked once its tool ranks confident
    for the queries by itself) also falls through — `redundant: True`, the fresh ranking speaks,
    the learned block is not shown first. L2 (search memory M4): no exact record answers, but a learned
    entry of another intent ranked in the last merged search → `memory: 'similar'` with
    `similar: {intent, outcome, record, matched, confident}`; `confident` means the learned row is
    the top of the merged ranking AND the normal verdict calls it confident. When nothing lexical is
    confident, L2 also runs BY MEANING (tool-loop card 2): the shared embedding matcher
    (`outcome_match_best`, threshold `memory.similarity`) measures the query against every fresh,
    non-redundant trusted record (hand-solved ones included — they answer as `solved by hand
    before`) and against the machine's universal-outcome pool — a hit answers `memory: 'similar'`
    with `score`, `pool` and the short-query `fallback` flag. No encoder, matching off, or nothing
    close → the lexical result stands (unless the separate short-query subset fallback hits). A
    draft only → `memory: 'draft'` (the `record` still carries it, rendered as a dimmed prior
    attempt, never counted as answered). No `.clacoto/`, the off switch, or nothing found →
    `memory: 'none'`. `learn_fp` is the inventory
    fingerprint stored at learning (baselined on the first read when absent).

    Every answer counts one read of the record that spoke (M6): `_mark_read` writes the counters into
    that intent's `local/` state, so the report's learned-outcome card can say how often a record is
    read, when last, and by what — the record's own intent or a wording variant. A demoted record
    (gone tools, redundant) speaks, so it is not counted.
    """
    out = {'memory': 'none', 'intent': '', 'record': None,
           'learn_fp': '', 'root': None, 'gone': [], 'similar': None, 'redundant': False}
    if tool_find_memory_off():
        return out
    dirs = outcome_store_dirs()
    if dirs is None:
        return out
    root = dirs[0]
    intent = outcome_intent_id(query)
    out['intent'], out['root'] = intent, root
    # The same law as in `tool_find_memory_corpus`: the bases dicts go through as they are, so
    # the staleness check answers from their scanned `records` instead of calling `tool_catalog`
    # for every root on every read.
    roots = bases if bases else None
    trusted = outcome_store_trusted_one(root, intent)
    if trusted:
        gone = outcome_stale_tools(trusted, roots)
        if gone:
            out['gone'] = gone
            if _FORGET_GONE.get():
                try:
                    from clacoto.tool_.tool_usage_memory import tool_usage_memory_forget_gone
                    tool_usage_memory_forget_gone(root)
                except Exception:              # noqa: BLE001 — memory cleanup never breaks a search
                    pass
        elif tool_find_memory_redundant(root, intent):
            out['redundant'] = True                # M5: its tool ranks confident alone — the record
            # fades: not shown first, falls through to the draft / similar / fresh ranking below
        else:
            out['memory'], out['record'] = 'trusted', trusted
            state = outcome_store_local_load(root, intent) or {}
            if state.get('source'):
                out['source'] = str(state.get('source'))
            learn_fp = str(state.get('fp') or '')
            if not learn_fp and bases:
                learn_fp = tool_find_memory_inventory_fingerprint(bases)
                _store_learn_fp(root, intent, learn_fp)
            out['learn_fp'] = learn_fp
            _mark_read(root, intent, 'exact')       # the record answered its own intent: one read
            return out                        # the exact record speaks for itself: no similar noise
    state = outcome_store_local_load(root, intent)
    if state and isinstance(state.get('record'), dict) and state['record'].get('outcome'):
        out['memory'], out['record'] = 'draft', state['record']
        _mark_read(root, intent, 'draft')           # the grey line showed: counted, not yet learned
    _memory_l2(out, query)                    # wording variants: a learned entry of another intent
    if not (out['similar'] or {}).get('confident'):
        _memory_meaning(out, query, bases)    # L2 by meaning: the shared embedding matcher
    if out['similar'] and not out['similar'].get('pool'):
        # the record lives in this project's store: its read counts (M6); a pool record (another
        # project's universal outcome) is not counted here — its home store owns its counters
        _mark_read(root, str(out['similar'].get('intent') or ''), 'similar')
    return out


def tool_find_memory_lines(read, found=(), verdict='', bases=None) -> list:
    """The lines to print above the ranking: the learned answer, the draft hint, the new-tool notice.

    Search: render the learned block, outcome block first, draft prior attempt line, memory print,
    learned similar block.

    A trusted record → `from memory: <tool> ✓` for a tool/other-tool answer, or `solved by hand
    before: <do>` for an own-code/shell answer, then `outcome_render` (Outcome/Kind/Do/Look/
    Avoid/Guard), with a "new since last time" line first when a confident new tool outranks it. A
    confident similar (M4 / meaning) → the same answer label and block; one reached from the
    universal pool is noted as shared after the label. A similar that only ranked has no block —
    its voice is the row inside the list (`tool_find_memory_rows`). A draft → one dimmed line
    "prior attempt (draft): <Outcome> (<kind>)", never counted as answered. None → no lines: the
    search output is exactly what it was before memory existed.
    """
    memory = read.get('memory')
    if memory == 'trusted':
        record = OutcomeRecord.from_dict(read['record'])
        lines = []
        new = _new_since_last_time(read, found, verdict, bases)
        if new:
            lines.append(new)
        lines.append(_memory_answer_label(record))
        lines.append(outcome_render(record))
        if read.get('source') == 'chosen' or _memory_chosen(read.get('root'), read.get('intent')):
            lines.append('(from memory)')
        return lines
    if memory == 'similar':
        similar = read.get('similar') or {}
        if similar.get('confident'):
            record = OutcomeRecord.from_dict(similar.get('record') or {})
            lines = [_memory_answer_label(record)]
            wording = similar.get('matched') or similar.get('outcome') or ''
            if similar.get('pool'):
                lines.append(f"shared wording: '{wording}'")
            elif similar.get('fallback'):
                lines.append(f"short-query match: '{wording}'")
            elif wording:
                lines.append(f"matched wording: '{wording}'")
            lines.append(outcome_render(record))
            if _memory_chosen(read.get('root'), similar.get('intent')):
                lines.append('(from memory)')
            return lines
        if read.get('record'):                # a draft of the exact intent still tells its line
            record = OutcomeRecord.from_dict(read['record'])
            return [f'prior attempt (draft): {record.outcome} ({record.kind})']
        return []
    if memory == 'draft':
        record = OutcomeRecord.from_dict(read['record'])
        return [f'prior attempt (draft): {record.outcome} ({record.kind})']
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
    """Bench the read side: the learned block, staleness, the M4 wording variants, the M5 laws, for real.

    Search: memory bench rows, learned block first bench, stale record ignored bench,
    paraphrase reaches learned record bench, unrelated query misses memory bench,
    avoid penalty demotes not removes bench, redundant record fades bench.

    Writes trusted records into `root`'s store (a temp project in tests) and reads them back from
    inside that project (run with the cwd at `root` — the store and the search resolve there):
    a fresh record surfaces as its answer block (`from memory` / `solved by hand before`) first; a
    record whose Do tool is gone must not.
    The M4 rows rank for real: a Russian paraphrase of a learned English query must reach the record
    (the same corpus, the same scorer), an unrelated query must not reach any record, and a query a
    confident real tool answers must keep the learned row below that tool, not above it. The M5 rows
    prove the Avoid penalty demotes the wrongly offered tool but never removes it, and a redundant
    record (its tool now ranks confident alone) stops being shown first. `bases` feeds the staleness
    catalog check (None — the layer alone).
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
    ok = read['memory'] == 'trusted' and bool(lines) and lines[0].startswith('from memory:')
    rows.append({'name': 'trusted learned block printed first', 'ok': ok,
                 'detail': f"memory={read['memory']}, first line={lines[0] if lines else '(none)'!r}"})
    stale = OutcomeRecord(outcome='Search the layer by intent', kind='tool',
                          do=['cct tool_.no_such_module_xyz "<query>"'], look=[], avoid=[], guard=[],
                          queries=[query])
    outcome_store_trusted_save(root, intent, stale)
    read = tool_find_memory_read(query, bases)
    lines = tool_find_memory_lines(read)
    ok = (read['memory'] != 'trusted'
          and not any(line.startswith(('from memory:', 'solved by hand before', '✓ learned'))
                      for line in lines))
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

    # ── M5: the Avoid penalty demotes but never removes; a redundant record fades ──
    import shutil
    import tempfile
    from clacoto.tool_.tool_catalog import tool_catalog
    from clacoto.tool_.tool_find import _tool_find_rank
    cat = Path(tempfile.mkdtemp())
    try:
        (cat / 'acme_').mkdir()
        (cat / 'acme_' / 'acme_widget.py').write_text(
            'def acme_widget(name):\n    """Render a widget by name.\n\n'
            '    Search: render a widget; draw a widget by name."""\n', encoding='utf-8')
        (cat / 'notify_').mkdir()
        (cat / 'notify_' / 'notify_send.py').write_text(
            'def notify_send(text):\n    """Send a widget notification to a channel.\n\n'
            '    Search: send a widget notification; notify a widget channel."""\n', encoding='utf-8')
        mbases = [{'base': cat, 'tag': 'project', 'default': False, 'records': tool_catalog(cat)}]
        mquery = 'send a widget notification'
        mintent = outcome_intent_id(mquery)
        outcome_store_trusted_save(root, mintent, OutcomeRecord(
            outcome='Render the widget', kind='other-tool', do=['cct acme_.acme_widget "<query>"'],
            avoid='notify_.notify_send — offered by the search, not used', queries=[mquery]))
        extra = tool_find_memory_entries(mbases)
        penalties = tool_find_memory_penalties(mquery, mbases)
        without = _tool_find_rank(mquery, mbases, 10, False, extra=extra)
        withp = _tool_find_rank(mquery, mbases, 10, False, extra=extra, penalties=penalties)
        before = next((r for r in without if r['name'] == 'notify_send'), None)
        after = next((r for r in withp if r['name'] == 'notify_send'), None)
        ok = (penalties.get('notify_.notify_send') == TOOL_FIND_AVOID_PENALTY
              and before is not None and after is not None
              and after['weight'] < before['weight'] and after['weight'] > 0)
        rows.append({'name': 'avoid penalty demotes the wrong tool but never removes it', 'ok': ok,
                     'detail': f"penalty={penalties.get('notify_.notify_send')}, "
                               f"weight {before['weight'] if before else None} -> "
                               f"{after['weight'] if after else None}, present={after is not None}"})
        outcome_store_trusted_save(root, mintent, OutcomeRecord(
            outcome='The learned widget flow', kind='other-tool',
            do=['cct acme_.acme_widget "<query>"'], queries=[mquery]))
        shown_before = tool_find_memory_read(mquery, mbases)['memory'] == 'trusted'
        tool_find_memory_redundant_mark(root, mintent)
        read = tool_find_memory_read(mquery, mbases)
        ok = (shown_before and read['memory'] != 'trusted' and read.get('redundant')
              and not any(line.startswith(('from memory:', 'solved by hand before', '✓ learned'))
                          for line in tool_find_memory_lines(read)))
        rows.append({'name': 'redundant learned record stops being shown first', 'ok': ok,
                     'detail': f"shown before={shown_before}, memory={read['memory']}, "
                               f"redundant={read.get('redundant')}"})
    finally:
        shutil.rmtree(cat, ignore_errors=True)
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


def _memory_meaning(out, query, bases=None) -> None:
    """The meaning half of L2 (tool-loop card 2): the query vs the stored records by embedding.

    The lexical key is the fast exact path; this answers when the need returns in different words.
    The candidates are the project's fresh, non-redundant trusted records (the M4 corpus already
    filters both, staleness and redundancy included) — including trusted own-code/shell records,
    which answer honestly as "solved by hand before" and stay create material for the decisions
    feed — plus the machine's universal pool: trusted outcomes of OTHER projects whose Do steps
    name layer tools only. A project-tool record can never reach this list from another project
    (it is never mirrored into the pool). The match runs through `outcome_match_best` — the same
    single function the decisions merge uses; the threshold is the `memory.similarity` setting.
    When the cosine misses, a separate short-query lexical/subset fallback
    (`outcome_match_subset`) may answer a one-two word need contained in a stored wording. No
    store, no candidates (the common case — an unlearned project pays nothing, the encoder is not
    even asked), the matcher switched off, or nothing close → the caller's lexical result stands.
    """
    if tool_find_memory_off() or not str(query or '').strip():
        return
    dirs = outcome_store_dirs()
    if dirs is None:
        return
    root = dirs[0]
    candidates, meta = [], {}
    entries, _penalties = tool_find_memory_corpus('', bases)
    for entry in entries:
        payload = entry.get('memory') or {}
        intent, record = str(payload.get('intent') or ''), payload.get('record') or {}
        if not intent or intent == out['intent'] or not outcome_match_answers(record):
            continue
        wordings = outcome_match_texts(record)
        if wordings:
            candidates.append((intent, wordings))
            meta[intent] = (record, False)
    pool = outcome_match_pool_load(exclude_root=root)
    if pool:
        items = sorted(pool.items())
        gone = outcome_stale_tools_all([data for _iid, data in items])
        for (iid, data), missing in zip(items, gone):
            if missing or iid in meta or iid == out['intent'] or not outcome_match_answers(data):
                continue
            wordings = outcome_match_texts(data)
            if wordings:
                candidates.append((iid, wordings))
                meta[iid] = (data, True)
    hit = outcome_match_best(query, candidates)
    if not hit and outcome_match_similarity() > 0:
        hit = outcome_match_subset(query, candidates)
    if not hit:
        return
    record, pooled = meta[hit['key']]
    out['memory'] = 'similar'
    out['similar'] = {'intent': hit['key'], 'outcome': str(record.get('outcome') or ''),
                      'record': record, 'matched': hit['matched'], 'confident': True,
                      'score': round(hit['score'], 3), 'pool': pooled,
                      'fallback': bool(hit.get('fallback'))}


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
    the memory changed misses and ranks with the new learned entries. The redundant marks (M5) ride
    along: marking a record redundant drops its entry, so the cached ranking must miss too. Content
    (not mtime) is hashed: a `git pull` that only touches timestamps keeps the cache whole. Empty
    string — no trusted store.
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
        if tool_find_memory_redundant(dirs[0], intent):
            digest.update(b'redundant')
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


def _store_learn_fp(root, intent: str, fp: str) -> None:
    """Record the inventory fingerprint at learning (the baseline for "new since last time")."""
    try:
        with outcome_store_lock(root, intent):
            state = outcome_store_local_load(root, intent) or {}
            state['fp'] = fp
            outcome_store_local_save(root, intent, state)
    except OSError:
        pass


def _mark_read(root, intent: str, level: str) -> None:
    """Count one search that read this record — `reads`, the per-level split and `last_read`.

    Search: count learned record reads, last read time of a memory record, exact similar read split

    The counters ride the intent's `local/` state (machine-local, never the committed pattern), so
    the report's learned-outcome card answers "is this record earning its place, and how is it
    reached" without a second store. `reads` counts every read; `reads_exact` / `reads_similar` /
    `reads_draft` split them by the level that spoke (`TOOL_FIND_MEMORY_READ_LEVELS`). A probe
    (`cct find --probe`, `CLACOTO_USAGE_PROBE=1`) counts nothing: a search run to CHECK the ranking
    is not a search that needed the answer. Failure-soft and under the intent's lock — a search
    that cannot write its mark still answers. No intent — no mark.
    """
    if not intent or level not in TOOL_FIND_MEMORY_READ_LEVELS or tool_usage_is_probe():
        return
    try:
        with outcome_store_lock(root, intent):
            state = outcome_store_local_load(root, intent) or {}
            state['reads'] = int(state.get('reads') or 0) + 1
            key = f'reads_{level}'
            state[key] = int(state.get(key) or 0) + 1
            state['last_read'] = time.time()
            # The lifetime total alone cannot date a read: the same day bucket the report
            # uses (one place, `tool_stats_base_day_key`) keeps a per-day split beside it.
            from clacoto.tool_.tool_stats_base import tool_stats_base_day_key  # noqa: PLC0415
            by_day = state.setdefault('reads_by_day', {})
            if isinstance(by_day, dict):
                day = tool_stats_base_day_key(state['last_read'])
                by_day[day] = int(by_day.get(day) or 0) + 1
            outcome_store_local_save(root, intent, state)
    except (OSError, TypeError, ValueError):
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


def _memory_chosen(root, intent) -> bool:
    """Whether the record came from a listed-choice pick (immediate or used_after_pick)."""
    if not root or not intent:
        return False
    try:
        state = outcome_store_local_load(str(root), str(intent)) or {}
        return state.get('source') == 'chosen'
    except Exception:                                      # noqa: BLE001 — a read must not break the render
        return False


def _memory_answer_label(record) -> str:
    """The first-line answer label of a trusted record: tool vs hand-solved, honest on both.

    Search: from memory label, solved by hand before label, learned answer first line

    Tool/other-tool records answer as `from memory: <tool> ✓` (the Do module when present, else
    the first Do step or the Outcome phrase). Own-code/shell records answer as `solved by hand
    before: <do>` — they count as answered-by-memory and still feed the decisions/create side.
    Other trusted kinds keep the older learned label.
    """
    if record.kind in ('tool', 'other-tool'):
        from clacoto.tool_.outcome.outcome_base import OUTCOME_DO_MODULE  # noqa: PLC0415
        tool = ''
        for step in record.do:
            match = OUTCOME_DO_MODULE.search(step)
            if match:
                tool = match.group(1)
                break
        tool = tool or (record.do[0] if record.do else '') or record.outcome or record.kind or 'tool'
        return f'from memory: {tool} ✓'
    if record.kind in ('own-code', 'shell'):
        do = record.do[0] if record.do else (record.outcome or record.kind or 'hand-solved')
        return f'solved by hand before: {do}'
    return '✓ learned (search memory):'
