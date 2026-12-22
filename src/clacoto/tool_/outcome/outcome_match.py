"""Outcome matching by MEANING: the one embedding matcher for the memory read and the decisions merge.

Search: match outcome records by meaning, embedding similarity a repeat search to the learned
record, memory.similarity threshold accessor, cached outcome embeddings invalidate on text
change, machine pool of universal outcomes, one need different words in decisions signals
Documentation: tool_outcome

The intent id (`outcome_intent_id`) keys records lexically: the same normalized words — the same
record, for free — that is the fast exact path. A repeated need in different words is what this
module answers: the new query and the stored wordings are embedded through the ONE machine-wide
search encoder (`tool_.tool_semantic_encoder`'s client — bge-m3, no second model), and a record
whose closest wording reaches the `memory.similarity` threshold is the match. `outcome_match_best`
is the one function both consumers use: the memory read feeds it the search query and the trusted
records' wordings (`tool_find_memory`), the decisions merge feeds it a contributed signal and the
standing CREATE rows (`tool_usage_decisions`) — so signals about one need asked in different words
group into one decision wherever the token overlap fails.

Embeddings are cached per record wording: the in-process memo is keyed by the encoder's model tag
and the text hash, persisted to an npz under the machine cache — a changed wording hashes apart
and re-encodes, so invalidation is by content, never by stamps or versions. Disk caching serves
only the shared client's vectors (a test-injected encoder and the model guard keep the memo in
process); a disk fault is silence — the cache is speed, never the answer.

Owner law (design §2, approved 20.12.2026): memory is per project; an outcome solved with a
UNIVERSAL tool may answer a repeat search in another project (mirrored into the machine's
universal pool when the trusted record is written — `outcome_match_pool_sync`, called from
`outcome_base_store_trusted_save`), a project-tool outcome never leaves its project. A TRUSTED
hand-solved outcome (`own-code`, `shell`) answers too, labelled honestly `solved by hand before`;
drafts never answer. Scratch, sandbox and probe roots never travel through the pool. When the
encoder is unreachable or the threshold is switched off
(`memory.similarity` ≤ 0), the answer is None and every caller's lexical path stands alone.

The setting `memory.similarity`: read by the tiny accessor `outcome_match_similarity()` — env
`CLACOTO_MEMORY_SIMILARITY` over the settings store over the default. The owner set the default
to 0.70 on the retro-miss calibration (precision 0.95 / recall 0.15 on the token-overlap label
proxy); the separate short-query subset fallback covers the partial repeats below the floor.
The accessor is the seam: no caller reads the setting anywhere else.
"""
import hashlib
import json
import os
import time

from pathlib import Path

from clacoto.tool_.outcome.outcome_base import (
    OutcomeRecord, outcome_base_query_norm, outcome_base_stale_tools_all)

# The env name of the knob — declared in the registry row `memory.similarity` (rule 9 names this
# file the reader; the store reads the variable, the tests set it).
OUTCOME_MATCH_SIMILARITY_ENV = 'CLACOTO_MEMORY_SIMILARITY'

# The default `memory.similarity`: owner decision 22.12.2026 after the retro-miss calibration
# (176 retro-miss items + 358 later find wordings, bge-m3 int8 via the shared client, token-overlap
# label proxy): at 0.70 precision 0.950 / recall 0.153. The separate short-query subset fallback
# covers the partial repeats below the floor; 0.80 stays available through the setting.
OUTCOME_MATCH_SIMILARITY_DEFAULT = 0.70

# Where the universal pool lives (tests and measurement point it elsewhere); unset — the machine cache.
OUTCOME_MATCH_POOL_ENV = 'CLACOTO_MEMORY_POOL_DIR'

# The kinds whose solver worked by hand — a trusted record of these kinds still answers (owner law
# 22.12.2026: honest `solved by hand before` label and the create feed stays), while a draft of any
# kind never answers as trusted.
OUTCOME_MATCH_HAND_KINDS = ('own-code', 'shell')

# The short-query lexical/subset fallback: the query's normalized tokens all appear in a stored
# wording. It is separate from the cosine floor (`memory.similarity`) and judged on its own tests.
OUTCOME_MATCH_SHORT_MAX_WORDS = 2

# Pool hygiene: no scratch/sandbox/probe root may write to or be read from the universal pool.
OUTCOME_MATCH_POOL_SKIP_PREFIXES = ('/tmp/', '/var/tmp/', '/dev/shm/', '/private/tmp/')
OUTCOME_MATCH_POOL_SKIP_MARKERS = ('/.dsh/tmp/', 'clacoto-tests-sandbox', '/pytest-', 'pytest-of-',
                                   '/sandbox/', '/probe/')

# The vector cache file under the machine cache; the disk bound (entries, insertion-trimmed).
OUTCOME_MATCH_VECTORS_REL = ('clacoto', 'memory-match', 'vectors.npz')
OUTCOME_MATCH_CACHE_MAX = 8000

# The process memo: (model tag, sha1 of the text) -> list of floats; and the loaded tags.
_VECTORS: dict = {}
_LOADED: set = set()
_MATRIX: dict = {}      # ('pool', tuple of vector ids) -> the stacked candidate matrix
_ROWS: dict = {}        # id(vector list) -> its unit-normalized float32 row
_ENCODER = None         # the slot tests pin in place of the shared client (no service, no model)
_NP = None              # numpy, once, or False when it is not importable (the pure-Python dot)


def outcome_match_similarity() -> float:
    """The `memory.similarity` threshold: env over the settings store over the calibrated default.

    Search: memory similarity threshold accessor, where the meaning match threshold is read,
    CLACOTO_MEMORY_SIMILARITY precedence, the settings seam for memory.similarity

    The ONE read of the setting — callers never touch the env, the file or the constant. The store
    (`config_/config_setting.py`) answers env > setting > default; a non-number env falls back to
    the default, a number stands as typed (bounds govern the page and the file, not an operator's
    export), and a value ≤ 0 switches meaning matching off — `outcome_match_best` then answers
    None without encoding anything.
    """
    from clacoto_tools.config_.config_setting import config_setting_get  # noqa: PLC0415 — the store
    return float(config_setting_get('memory.similarity',
                                    default=OUTCOME_MATCH_SIMILARITY_DEFAULT))


def outcome_match_texts(record) -> list[str]:
    """The record's wordings for meaning matching: the Outcome phrase and every query key.

    Search: outcome record stored wordings, the texts a record answers by

    The same lines the M4 virtual entry indexes (`tool_find_memory_corpus`) — the match runs over
    the wording, not over a digest of it; empty items drop out, the order is kept.
    """
    record = record if isinstance(record, OutcomeRecord) else OutcomeRecord.from_dict(record or {})
    return [t for t in ([record.outcome] + list(record.queries)) if str(t or '').strip()]


def outcome_match_answers(record) -> bool:
    """Whether this record may answer a repeat search by meaning: any TRUSTED record with wording.

    Search: own code outcome answers a repeated need, which records answer by meaning,
    hand-solved outcome solved by hand label, draft never answers

    The owner law (22.12.2026): a TRUSTED `own-code` or `shell` outcome answers a repeated need
    too — the read side labels it honestly `solved by hand before: <do>`, counts it as
    answered-by-memory, and it remains create-proposal material for the decisions feed. Tool /
    other-tool / web / subagent / answer-only records state an answer as before. Drafts are not
    passed to this predicate at all (the corpus and pool hold trusted records only); a record
    without any wording still cannot answer.
    """
    record = record if isinstance(record, OutcomeRecord) else OutcomeRecord.from_dict(record or {})
    return bool(outcome_match_texts(record))


def outcome_match_shareable(record) -> bool:
    """Whether the outcome was solved with universal tools only — eligible across projects.

    Search: universal tool outcome cross project share, project tool outcome never shared,
    is the record solved by a layer tool

    A record is shareable when its Kind names a catalog tool (`tool` / `other-tool`), it has a Do
    step, and EVERY module the Do lines name lives in the shared layer — the layer's own catalog
    is the judge (a tool gone from it is not evidence of universality). A project tool, a bare
    prose line, a hand-solved kind ties the outcome to its project: it never enters the pool.
    """
    data = record.to_dict() if isinstance(record, OutcomeRecord) else dict(record or {})
    if str(data.get('kind') or '') not in ('tool', 'other-tool'):
        return False
    if not [x for x in data.get('do') or [] if str(x).strip()]:
        return False
    from clacoto.tool_.tool_catalog import TOOL_CATALOG_ROOT
    return not outcome_base_stale_tools_all([data], [TOOL_CATALOG_ROOT])[0]


def outcome_match_pool_root_allowed(root) -> bool:
    """Whether a project root may mirror/read universal outcomes: no scratch, sandbox or probe root.

    Search: universal pool rejects tmp project, pool hygiene sandbox root, never share scratch outcomes

    The universal pool is machine-wide and read by every project; a record learned in `/tmp`,
    the DSH temporary tree, a test sandbox or a probe tree is not a real project's knowledge and must never
    travel. The check reads the resolved path's shape (it needs no file to exist), so callers can
    apply it before any write.
    """
    raw = str(root or '').strip()
    if not raw:
        return False
    path = os.path.realpath(os.path.expanduser(raw)).replace('\\', '/').rstrip('/') or '/'
    home = os.path.realpath(os.path.expanduser('~')).replace('\\', '/').rstrip('/')
    if path == '/' or path == home:
        return False
    for prefix in OUTCOME_MATCH_POOL_SKIP_PREFIXES:
        if path == prefix.rstrip('/') or path.startswith(prefix):
            return False
    probe = path + '/'
    if any(marker in probe or marker in path for marker in OUTCOME_MATCH_POOL_SKIP_MARKERS):
        return False
    return True


def outcome_match_pool_dir() -> Path | None:
    """The machine's universal-outcome pool directory, or None when this context has no pool.

    Search: universal outcomes pool location, cross project memory dir, CLACOTO_MEMORY_POOL_DIR

    `CLACOTO_MEMORY_POOL_DIR` wins (tests and measurement point it at a temp place). With no
    override under pytest the answer is None — the suite never writes a real home's pool, exactly
    the law `tool_find_memory_cache_dir` uses for the result cache. Otherwise the pool sits beside
    the machine's other memory caches: `~/.cache/clacoto/memory/universal/`.
    """
    override = str(os.environ.get(OUTCOME_MATCH_POOL_ENV, '')).strip()
    if override:
        return Path(override).expanduser()
    if 'PYTEST_CURRENT_TEST' in os.environ:
        return None
    return Path.home() / '.cache' / 'clacoto' / 'memory' / 'universal'


def outcome_match_pool_sync(root, intent: str, record=None) -> None:
    """Mirror a trusted record into the universal pool when it is universal; drop the mirror otherwise.

    Search: universal outcome pool write, mirror trusted record cross project, forget removes the mirror

    Called by the trusted store right after a write or a drop (`outcome_base_store_trusted_save`,
    `outcome_base_store_trusted_drop`) — failure-soft by law: the pool is an addition, a store
    fault never breaks the project's own record. No pool directory for this context — a no-op.
    A row belongs to the project that saved it: a drop removes only the row this project wrote
    (the same intent learned elsewhere keeps its mirror), while a fresh universal save overwrites
    the row — for one intent id any wording-normalized store holds the same intent, and the newer
    pattern is the fresher answer.
    """
    directory = outcome_match_pool_dir()
    if directory is None or not intent or not outcome_match_pool_root_allowed(root):
        return
    path = directory / f'{intent}.json'
    try:
        if record is None or not outcome_match_shareable(record):
            if path.is_file():
                try:
                    owner = str(json.loads(path.read_text(encoding='utf-8')).get('project') or '')
                except (OSError, ValueError):
                    owner = str(root)          # unreadable row: it has to go with the record
                if owner == str(root):
                    path.unlink(missing_ok=True)
            return
        directory.mkdir(parents=True, exist_ok=True)
        payload = {'intent': intent, 'project': str(root), 'saved': int(time.time()),
                   'record': record.to_dict() if isinstance(record, OutcomeRecord)
                   else dict(record)}
        text = json.dumps(payload, ensure_ascii=False, sort_keys=True, indent=1) + '\n'
        tmp = path.with_name(f'{path.name}.{os.getpid()}.tmp')
        tmp.write_text(text, encoding='utf-8')
        os.replace(tmp, path)
    except OSError:
        try:
            tmp.unlink()
        except (OSError, UnboundLocalError):
            pass


def outcome_match_pool_load(exclude_root=None) -> dict:
    """The universal outcomes of OTHER projects: `{intent: record dict}` — failure-soft.

    Search: read cross project universal outcomes, the universal pool load, another project
    learned outcome

    Own entries (the pool row saved by `exclude_root`) are skipped — the project's own trusted
    store already carries them and its local state (redundancy, counters) is the fresher voice.
    A broken or half-written file is skipped like the trusted store skips it. The per-project law
    stands: nothing here reads another project's store — only the pool this project's own saves
    filled, and only rows that passed `outcome_match_shareable` on the way in.
    """
    directory = outcome_match_pool_dir()
    out: dict = {}
    if directory is None:
        return out
    own = str(exclude_root) if exclude_root is not None else ''
    try:
        files = sorted(directory.glob('*.json'))
    except OSError:
        return out
    for path in files:
        try:
            payload = json.loads(path.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            continue
        if not isinstance(payload, dict) or not payload.get('record'):
            continue
        owner = str(payload.get('project') or '')
        if own and owner == own:
            continue
        if not outcome_match_pool_root_allowed(owner):
            continue                                  # a scratch/sandbox/probe row never travels
        out[path.stem] = payload['record']
    return out


def outcome_match_encode(texts, encoder=None) -> list | None:
    """Embed texts through the ONE machine-wide encoder client, cached by (model tag, text hash).

    Search: cached batch embeddings for memory match, encode texts with the shared encoder,
    vector cache invalidate on text change, encoder unreachable no vectors

    Args:
        texts: the strings to embed (duplicates fold into one cache entry).
        encoder: callable `(texts) -> vectors` for tests and benches; empty — the shared client
            (the service first, the in-process model as the fallback, None when neither answers).

    Returns:
        list[list[float]] | None: one vector per input text, in order; None when the encoder is
        unreachable — meaning matching skips and the caller's lexical path stands.
    """
    enc = _resolve_encoder(encoder)
    if enc is None:
        return None
    tag = str(getattr(enc, 'model_tag', 'anon'))
    keep, missing, queued = [], [], set()
    for raw in texts or []:
        text = str(raw or '')
        key = (tag, hashlib.sha1(text.encode('utf-8')).hexdigest())
        keep.append(key)
        if key not in _VECTORS and key not in queued:
            queued.add(key)
            missing.append((key, text))
    if missing:
        if tag != 'anon' and _pool_uses_disk(enc):
            _load_disk(tag)
            missing = [(key, text) for key, text in missing if key not in _VECTORS]
        if missing:
            try:
                vectors = enc([text for _, text in missing])
            except Exception:
                return None
            if vectors is None or len(vectors) != len(missing):
                return None
            for (key, _text), vector in zip(missing, vectors):
                _VECTORS[key] = [float(v) for v in vector]
            if tag != 'anon' and _pool_uses_disk(enc):
                _save_disk(tag)
    return [_VECTORS[key] for key in keep] if keep or not texts else None


def outcome_match_best(query: str, candidates, threshold=None, encoder=None) -> dict | None:
    """The one matcher both consumers use: the nearest candidate to a query by embedding cosine.

    Search: match a query to stored records by meaning, fold a signal into the decision of one
    need in different words, embedding cosine threshold, the shared meaning matcher function

    A candidate is judged by its closest wording: `candidates` maps a caller key (an intent id, a
    decision id) to one text or a list of texts; the query is the new wording (a search query, a
    contributed signal). The score is the cosine of bge-m3-normalized vectors, so it needs no
    re-normalization for the shared encoder — and the match counts at `score >= threshold`
    (the edge IS a hit — it is the calibrated floor).

    Args:
        query: the new wording; empty — no answer.
        candidates: {key: text-or-[texts]} or an iterable of (key, text-or-[texts]) pairs, in the
            caller's order (a tie keeps the earlier candidate).
        threshold: the cosine floor; empty — `outcome_match_similarity()` (`memory.similarity`);
            ≤ 0 — matching off (None, no encoding happens).
        encoder: tests pin a callable `(texts) -> vectors`; empty — the shared machine-wide client.

    Returns:
        dict | None: `{key, score, matched}` of the best candidate at or above the threshold, the
        matched wording included; None when nothing matches, the pool is empty, or no encoder is
        reachable — a quiet miss: every caller's lexical path stands on its own.
    """
    if threshold is None:
        threshold = outcome_match_similarity()
    if threshold <= 0:
        return None
    words = str(query or '').strip()
    if not words:
        return None
    index: list = []
    if isinstance(candidates, dict):
        items = list(candidates.items())
    else:
        items = [pair if isinstance(pair, (tuple, list)) and len(pair) == 2
                 else (pair, '') for pair in candidates or []]
    for key, wordings in items:
        one = [wordings] if isinstance(wordings, str) else list(wordings or [])
        for text in one:
            text = str(text or '').strip()
            if text:
                index.append((key, text))
    if not index:
        return None
    vectors = outcome_match_encode([words] + [text for _, text in index], encoder=encoder)
    if not vectors:
        return None
    best: dict | None = None
    np = _np()
    if np is not None:
        matrix = _matrix(vectors[1:])
        query = np.asarray(vectors[0], dtype=np.float32)
        norm = float(np.linalg.norm(query))
        if norm:
            query = query / norm
        scores = matrix @ query
        for (key, text), score in zip(index, scores):
            score = float(score)
            if score >= threshold and (best is None or score > best['score']):
                best = {'key': key, 'score': score, 'matched': text}
        return best
    if len(index) > 4000:
        # no numpy and a crowd: the Python dot would go quadratic against the search — the
        # caller's lexical path stands (a consumer without numpy has no in-process encoder either)
        return None
    for (key, text), vector in zip(index, vectors[1:]):
        score = _cosine(vectors[0], vector)
        if score >= threshold and (best is None or score > best['score']):
            best = {'key': key, 'score': score, 'matched': text}
    return best


def outcome_match_subset(query: str, candidates) -> dict | None:
    """The short-query lexical/subset fallback: every query word appears in a stored wording.

    Search: short query memory match, subset fallback precheck, one word query stored phrase

    Separate from the embedding cosine and its `memory.similarity` floor: a one- or two-word need
    ("precheck") is a subset of a longer wording ("precheck stops before merge") even when the
    cosine is 0.708, below the default 0.70 floor. The candidate shape is the same as `outcome_match_best`
    ({key: text-or-[texts]}); the answer is `{key, score, matched, fallback: True}` or None. The
    score is the share of the stored wording's tokens covered by the query (the shortest matching
    wording wins), so a prompt with more context is still preferred. No encoder is called.
    """
    words = outcome_base_query_norm(query).split()
    if not words or len(words) > OUTCOME_MATCH_SHORT_MAX_WORDS:
        return None
    if isinstance(candidates, dict):
        items = list(candidates.items())
    else:
        items = [pair if isinstance(pair, (tuple, list)) and len(pair) == 2
                 else (pair, '') for pair in candidates or []]
    best: dict | None = None
    for key, wordings in items:
        one = [wordings] if isinstance(wordings, str) else list(wordings or [])
        for text in one:
            text = str(text or '').strip()
            if not text:
                continue
            tokens = outcome_base_query_norm(text).split()
            if not tokens or len(tokens) < len(words):
                continue
            if not all(word in tokens for word in words):
                continue
            score = len(words) / len(tokens)
            if best is None or score > best['score']:
                best = {'key': key, 'score': score, 'matched': text, 'fallback': True}
    return best


def _resolve_encoder(encoder):
    """The encoder for this call: the argument, the pinned test slot, the shared client; None when unreachable."""
    if encoder is not None:
        return encoder
    if _ENCODER is not None:
        return _ENCODER
    from clacoto.tool_.tool_semantic_encoder import tool_semantic_encoder_encode
    return tool_semantic_encoder_encode


def _pool_uses_disk(enc) -> bool:
    """Only the shared client's vectors persist to disk: a test encoder and the model guard stay in memory."""
    from clacoto_tools.tests_.tests_model_guard import clacoto_model_guard_active
    if clacoto_model_guard_active():
        return False
    from clacoto.tool_.tool_semantic_encoder import tool_semantic_encoder_encode
    return enc is tool_semantic_encoder_encode


def _np():
    """numpy once (or False): the matmul for large candidate pools; the dots run in Python without it."""
    global _NP
    if _NP is None:
        try:
            import numpy
            _NP = numpy
        except ImportError:
            _NP = False
    return _NP or None


def _matrix(vectors) -> list | None:
    """The stacked candidate matrix (unit-normalized rows), memoized per pool of cached vectors.

    The rows are keyed by the identity of the vector lists, which the process memo holds for the
    process's life — the same pool with the same vectors rebuilds nothing; a changed wording is a
    different list, so the rebuild follows the content, never a stamp. A growing pool (the
    decisions merge adds rows as it folds) pays one cheap stack per shape change, not per query.
    """
    np = _np()
    if np is None:
        return None
    sig = tuple(map(id, vectors))
    saved = _MATRIX.get('pool')
    if saved and saved[0] == sig:
        return saved[1]
    rows = []
    for vector in vectors:
        row = _ROWS.get(id(vector))
        if row is None:
            row = np.asarray(vector, dtype=np.float32)
            norm = float(np.linalg.norm(row))
            row = row / norm if norm else row
            _ROWS[id(vector)] = row
        rows.append(row)
    matrix = np.stack(rows) if rows else np.zeros((0, 0), dtype=np.float32)
    _MATRIX['pool'] = (sig, matrix)
    return matrix


def _cosine(left, right) -> float:
    """The cosine of two vectors — normalization kept for the defensive case, not assumed."""
    dot = sum(a * b for a, b in zip(left, right))
    nl = sum(a * a for a in left) ** 0.5
    nr = sum(b * b for b in right) ** 0.5
    return dot / (nl * nr) if nl and nr else 0.0


def _vectors_path(tag: str) -> Path:
    """The cache file of one encoder tag — the model's vectors never mix with another's."""
    stem = hashlib.sha1(tag.encode('utf-8')).hexdigest()[:12]
    return Path.home() / '.cache' / Path(*OUTCOME_MATCH_VECTORS_REL[:-1]) / f'vectors-{stem}.npz'


def _load_disk(tag: str) -> None:
    """Hash → vector into the process memo once per tag; a foreign-model or broken file reads as empty."""
    if tag in _LOADED:
        return
    _LOADED.add(tag)
    np = _np()
    if np is None:
        return
    try:
        with np.load(_vectors_path(tag), allow_pickle=False) as data:
            if str(data['model']) != tag:
                return
            for key, vector in zip(data['keys'], data['vectors']):
                _VECTORS.setdefault((tag, str(key)), [float(v) for v in vector])
    except (OSError, KeyError, ValueError):
        return


def _save_disk(tag: str) -> None:
    """The memo's vectors for this tag to the cache file — atomic, bounded, failure-soft."""
    np = _np()
    if np is None:
        return
    pairs = [(key[1], vector) for key, vector in list(_VECTORS.items()) if key[0] == tag]
    if len(pairs) > OUTCOME_MATCH_CACHE_MAX:
        pairs = pairs[-OUTCOME_MATCH_CACHE_MAX:]
    path = _vectors_path(tag)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        # the temp sibling keeps the `.npz` tail: `np.savez` appends it to a name that lacks one,
        # and the replace must find the file exactly where it was told to write
        tmp = path.with_name(f'{path.name}.{os.getpid()}.tmp.npz')
        np.savez(tmp, keys=np.array([key for key, _ in pairs], dtype='<U40'),
                 vectors=np.stack([vector for _, vector in pairs]),
                 model=np.array(tag))
        os.replace(tmp, path)
    except (OSError, ValueError):
        try:
            tmp.unlink()
        except (OSError, UnboundLocalError):
            pass
