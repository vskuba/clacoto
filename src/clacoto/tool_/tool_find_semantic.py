"""Semantic top-up for `tool_find` — the "by meaning:" block over the lexical output.

Search: semantic top up for tool find, by meaning block over lexical output, meaning based search addition

Lexical search reduces words to fragments, and a person often names the task with words the
listing does not have: "grab a picture from the phone" will not find `adb_capture` if its docstring
says "screen shot". The block appends after the lexical output up to `TOOL_FIND_SEMANTIC_TOP`
findings it did not show: every listing record — its docstring first line and every "Search:"
phrase — has its own embedding vector (bge-m3, int8 ONNX, CPU, 1024 dimensions), and a function's
finding is chosen by the maximum cosine similarity of its units to the query.

⚠ The block is an addition, not a reranking (owner decision, prototype measurement 07.12.2026):
mixing embedding ranks with lexical ones dropped the measurement (Clacoto 23/25, Acme 7/17), while
the appended block after the lexical output left both green and raised the visibility of correct
answers on the dev set from 62% to 72% (Clacoto) and from 76% to 94% (Acme).

The top-up is called lazily: the index and the encoder cost the process about two seconds, so with
a confident lexical output (`tool_find.tool_find_semantic_needed`: no fewer than
`TOOL_FIND_SEMANTIC_HITS` findings and the best coverage not below `TOOL_FIND_WEAK`) it is not
called at all — instead of the block one line "by meaning — `--sem`" is printed. An explicit call is
forced by the `--sem` flag (like `--all`).

Gently: no onnxruntime/tokenizers, no model in `~/.cache`, or encoding failures — the block is
silently skipped (no more than one debug line to stderr), `tool_find` works as before. Disabled with
`TOOL_FIND_SEMANTIC=0`. Vectors are cached to disk by the hash of each unit's text
(`~/.cache/tool_find_semantic/`), so only changed docstrings are re-encoded — there is no "stale
index".

The encoder itself is shared machine-wide (owner decision 18.12): the base clacoto plugin owns one
bge-m3 service (`clacoto.tool_.tool_semantic_encoder` — a lazy daemon over an owner-only unix
socket), and every consumer asks it through a small client instead of loading its own copy. A
consumer without onnxruntime/tokenizers still gets the top-up: the client talks to the service; the
in-process model is only the fallback where the deps happen to be importable.

⚠ In the project search the index takes the project's own tree and the shared layer, but not the
vendored `clacoto` copy as a separate root: 1627 shared-layer units would drown the dozens of local
ones (prototype measurement), and the project's own tools would become invisible. The Acme
measurement (07.12.2026) showed the continuation of the same trouble: the shared layer is ~9 times
bigger than the local tree (178 local functions against ~1600 layer units), and in the shared
similarity list the layer took every block place — the top-up added not a single local tool (gain 0).
So in the project search the block is built in halves: local findings first (up to
`TOOL_FIND_SEMANTIC_TOP`), then the layer (up to `TOOL_FIND_SEMANTIC_SHARED`); search over a single
layer stays as it was — top `TOOL_FIND_SEMANTIC_TOP`.
"""
import hashlib
import os
import re
import sys
from pathlib import Path

from clacoto.tool_.tool_catalog import TOOL_CATALOG_ROOT, tool_catalog
from clacoto.project.project import (CLACOTO_DIR, CLACOTO_SRC_LEGACY_NAME, CLACOTO_TOOLS_NAME,
                               CLACOTO_SUBMODULE_DIR,
                               PROJECT_LEGACY_SUBMODULE_DIR, project_is_layer_dir)

TOOL_FIND_SEMANTIC_ENV = 'TOOL_FIND_SEMANTIC'    # the top-up switch: `0` — the block is not printed
TOOL_FIND_SEMANTIC_TOP = 3       # "by meaning:" findings after the lexical output (in the project one — its own)
TOOL_FIND_SEMANTIC_SHARED = 2    # shared-layer findings after its own: the project search block splits by layers
TOOL_FIND_SEMANTIC_MIN = 0.20    # lower cosine threshold: below — noise, not semantic closeness
TOOL_FIND_SEMANTIC_BRIEF = 80    # characters of the description line in the block: a line, not a paragraph

# layout floors in prose paths — the same cut as in `tool_find`: the description vector does not depend on the layout
TOOL_FIND_SEMANTIC_FLOOR = re.compile(r'(?<![\w.-])(?:tools/[a-z0-9_]+|plugins/[^/]+/(?:harness|hooks|scripts)|hooks|scripts|harness|plugin)/')
TOOL_FIND_SEMANTIC_MODEL = 'models--gpahal--bge-m3-onnx-int8'    # bge-m3 int8 ONNX in the HF cache
TOOL_FIND_SEMANTIC_CACHE = Path.home() / '.cache' / 'tool_find_semantic' / 'vectors.npz'
TOOL_FIND_SEMANTIC_MAXLEN = 96   # tokenizer truncation: a description unit is a line or two, more is not needed
TOOL_FIND_SEMANTIC_BATCH = 32    # encoder batch size
TOOL_FIND_SEMANTIC_THREADS = 8   # onnxruntime threads inside one operation
TOOL_FIND_SEMANTIC_VENDOR = (CLACOTO_SUBMODULE_DIR, PROJECT_LEGACY_SUBMODULE_DIR)    # a copy of the layer (on any layout): not a separate root in the project search
TOOL_FIND_SEMANTIC_FLAG = '--sem'    # an explicit call of the top-up: the block is printed even when the lexicon answered confidently
TOOL_FIND_SEMANTIC_HINT_OFF = ('  by meaning is off here — the shared encoder is not reachable; the base '
                               'clacoto plugin owns it (its venv needs onnxruntime and tokenizers)')


def tool_find_semantic_hint() -> str:
    """The line instead of the block when the top-up was not called: the lexicon answered confidently — "by meaning — `--sem`".

    Search: line instead of the block when top up not called, lexicon answered confidently hint, semantic skip hint

    The line is printed only when the top-up is enabled: with `TOOL_FIND_SEMANTIC=0` there is
    nothing to refer to — the flag would add nothing. The "call or not" decision is made by the
    caller (`tool_find.tool_find_semantic_needed`); here only the referral text. The flag is
    promised only while the encoder is actually reachable (`tool_semantic_encoder_available`);
    when it is not, one honest line says the top-up is off here and names its owner instead.
    """
    if not _semantic_enabled():
        return ''
    try:
        from clacoto.tool_.tool_semantic_encoder import tool_semantic_encoder_available
        reachable = tool_semantic_encoder_available()
    except Exception:
        reachable = True  # the check itself failed — do not punish the hint with silence
    if reachable:
        return f'  by meaning — `{TOOL_FIND_SEMANTIC_FLAG}`'
    return TOOL_FIND_SEMANTIC_HINT_OFF


def tool_find_semantic_block(query: str, shown=(), roots=None,
                             limit: int = TOOL_FIND_SEMANTIC_TOP) -> str:
    """The printable "by meaning:" block — up to `limit` findings the lexical output did not show.

    Search: printable by meaning block, semantic findings the lexical missed, the meaning block of a search

    Args:
        query: the query words — what to ask the meaning about; every chain step and the flat
            query give their own words, the block is printed after that step's output.
        shown: names of functions already visible in the lexical output — the block does not repeat them.
        roots: extra project roots (the same meaning as `--root` in `tool_find`);
            the shared `clacoto` layer is added by itself.
        limit: how many findings to show in the block.

    Returns:
        str: the block lines with the "by meaning:" header — name, root mark, cosine and a
        description line; an empty string when the top-up is off, unavailable or found nothing:
        the caller decides for itself what to print.
    """
    return tool_find_semantic_block_text(
        tool_find_semantic_hits(query, shown=shown, roots=roots, limit=limit))


def tool_find_semantic_block_text(hits: list[dict]) -> str:
    """The printable "by meaning:" block from ready semantic findings; empty — the block is not printed.

    Search: by meaning block from ready findings, render the semantic block, semantic block as text

    The same format as `tool_find_semantic_block`, but without the search: a caller that needs the
    findings too (reranker candidates, for example) prints the block with this helper once.
    An empty list — an empty string.
    """
    if not hits:
        return ''
    lines = ['  by meaning:']
    for hit in hits:
        line = f"      🔧 {hit['name']}"
        if hit.get('root'):
            line += f"  [{hit['root']}]"
        line += f"  {hit.get('coverage', 0.0):.2f}"
        if hit.get('summary'):
            line += f"  — {hit['summary'][:TOOL_FIND_SEMANTIC_BRIEF]}"
        lines.append(line)
    return '\n'.join(lines)


def tool_find_semantic_hits(query: str, shown=(), roots=None,
                            limit: int = TOOL_FIND_SEMANTIC_TOP, encoder=None) -> list[dict]:
    """Semantic findings of a query: listing records with `coverage` — the cosine of closeness to the query.

    Search: semantic findings with cosine coverage, meaning based search hits, semantic results of a query

    Args:
        query: the query words; an empty query — an empty output.
        shown: names of functions already shown by the lexicon — they are excluded from the semantic ones.
        roots: extra project roots; the shared layer is added by itself, the vendored
            `clacoto` copy is not indexed as a separate root.
        limit: how many findings to return; in the project search — how many LOCAL findings go
            first, the layer is appended after (up to `TOOL_FIND_SEMANTIC_SHARED`).
        encoder: callable `(texts) -> list of vectors` for tests — replaces the real
            bge-m3 model; empty — the real encoder (lazy, one per process).

    Returns:
        list[dict]: listing records in decreasing closeness, each with `coverage` (cosine)
        and `root` (the root mark); an empty list when the top-up is off, unavailable or
        encoding failed — any top-up failure does not touch the lexical search.
    """
    if not _semantic_enabled() or not (query or '').strip():
        return []
    try:
        return _semantic_index(roots, encoder).hits(query, shown, limit)
    except Exception as exc:    # any top-up failure — silence; the search works lexically
        _semantic_debug(exc)
        return []


class ToolFindSemanticIndex:
    """The listing index with vectors: one vector per description unit, the maximum closeness per function.

    The index is built once per root set and lives as long as the process: a chain and a
    measurement ask many questions of the same listing. Vectors are cached to disk by the hash of
    the unit text — a rebuild re-encodes only changed docstrings.

    Args:
        roots: the index roots (project ones and the shared layer, already free of duplicates).
        encoder: callable `(texts) -> list of vectors`, or None when the encoder is unreachable;
            empty — the shared encoder client (`_semantic_default_encoder`: the service first, the
            in-process model as the fallback). A None answer reads as "no semantic hits" — the
            top-up degrades quietly instead of raising.
        cache: path of the vectors file; empty — `TOOL_FIND_SEMANTIC_CACHE`.
    """

    def __init__(self, roots, encoder=None, cache=None):
        np = _semantic_np()
        self._np = np
        self._encoder = encoder if encoder is not None else _semantic_default_encoder()
        self._cache = Path(cache) if cache is not None else TOOL_FIND_SEMANTIC_CACHE
        self._units: list[dict] = []
        self._matrix = np.zeros((0, 0), dtype=np.float32)
        self._build(roots)

    def hits(self, query: str, shown=(), limit: int = TOOL_FIND_SEMANTIC_TOP) -> list[dict]:
        """Top-`limit` functions by closeness to the query; names from `shown` are not repeated.

        An index built over the project's own tree gives halves: local findings first (up to
        `limit`, by closeness), then the shared layer (up to `TOOL_FIND_SEMANTIC_SHARED`): the
        layer is many times bigger than the local tree and would take the whole block in the shared
        similarity list, so the local tools would not get in even as the first ones in their tree.
        A single-layer index (flat `tool_find` without roots) — as it was: top `limit` straight.
        """
        if not self._units or not (query or '').strip():
            return []
        np = self._np
        vectors = self._encoder([query.strip()])
        if vectors is None:
            return []   # the encoder is unreachable — the top-up degrades to no semantic hits
        query_vector = np.asarray(vectors[0], dtype=np.float32)
        norm = float(np.linalg.norm(query_vector))
        if norm:
            query_vector = query_vector / norm
        sims = self._matrix @ query_vector
        own: list[tuple[float, dict]] = []
        shared: list[tuple[float, dict]] = []
        for score, unit in sorted(((float(sims[unit['start']:unit['start'] + unit['count']].max()), unit)
                                   for unit in self._units if unit['record']['name'] not in shown),
                                  key=lambda pair: -pair[0]):
            if score < TOOL_FIND_SEMANTIC_MIN:
                break
            (shared if unit['shared'] else own).append((score, unit))
        if own:
            own, shared = own[:limit], shared[:TOOL_FIND_SEMANTIC_SHARED]
        else:
            shared = shared[:limit]     # one layer: the former top-`limit` in a row, without halves
        out = []
        for score, unit in own + shared:
            hit = dict(unit['record'])
            hit['coverage'] = round(score, 2)
            hit['root'] = unit['tag']
            out.append(hit)
        return out

    def _build(self, roots) -> None:
        """Describe the roots, gather the description units, fill in the cache vectors and save the cache."""
        np = self._np
        # Lazy import: a reverse import of `tool_find` at the top level would be a cycle.
        from clacoto.tool_.tool_find import _is_test, tool_find_is_self

        records = []
        shared_root = Path(TOOL_CATALOG_ROOT).resolve()   # the reference: the shared layer against its own tree
        for item in roots:
            if not item:
                continue  # an empty root — skip silently
            base = Path(item)  # the root may come as a string or a path
            is_shared = base.resolve() == shared_root
            # the root tag: `.clacoto/tools` is named in full — a bare `tools`/`src` is
            # indistinguishable from the former directories of an unmigrated project.
            tag = (f'{CLACOTO_DIR}/{base.name}' if base.parent.name == CLACOTO_DIR
                   and base.name in (CLACOTO_TOOLS_NAME, CLACOTO_SRC_LEGACY_NAME) else base.name)
            try:
                catalog = tool_catalog(base)
            except Exception:
                continue  # a broken root — skip; the other roots are indexed as they are
            for record in catalog:
                if (not _vendor_root(base) and any(
                        str(record['where']).startswith(one + '/')
                        for one in TOOL_FIND_SEMANTIC_VENDOR)):
                    continue  # a vendored copy of the layer inside the project — gets no vectors of its own
                if (record['kind'] == 'func' and not _is_test(record)
                        and not tool_find_is_self(record['where']) and self._unit_texts(record)):
                    records.append((record, tag, is_shared))

        texts: list[str] = []
        for record, _, _ in records:
            texts += self._unit_texts(record)

        keys = [hashlib.sha1(text.encode('utf-8')).hexdigest() for text in texts]
        cached = self._load_cache()
        fresh = list(dict.fromkeys(text for text, key in zip(texts, keys) if key not in cached))
        encoded = {}
        if fresh:
            vectors = self._encoder(fresh)
            if vectors is None:
                return   # the encoder is unreachable — no index this run; the top-up skips quietly
            encoded = {text: np.asarray(vector, dtype=np.float32)
                       for text, vector in zip(fresh, vectors)}
        vectors = [encoded.get(text) if key not in cached else np.asarray(cached[key], dtype=np.float32)
                   for text, key in zip(texts, keys)]
        matrix = np.stack(vectors) if vectors else np.zeros((0, 0), dtype=np.float32)
        norms = np.linalg.norm(matrix, axis=1, keepdims=True)
        self._matrix = matrix / np.where(norms > 0, norms, 1.0)

        start = 0
        for record, tag, is_shared in records:
            count = len(self._unit_texts(record))
            self._units.append({'record': record, 'tag': tag, 'shared': is_shared,
                                'start': start, 'count': count})
            start += count

        pairs = {}
        for text, key, vector in zip(texts, keys, vectors):
            pairs.setdefault(key, vector)
        # The cache is shared by all roots: other roots' vectors survive this one's rebuild.
        merged = dict(cached)
        merged.update(pairs)
        self._save_cache(merged)

    @staticmethod
    def _unit_texts(record: dict) -> list[str]:
        """The record's description units: the docstring first line and every "Search:" phrase."""
        parts = [record.get('summary') or '']
        parts += [part.strip() for part in (record.get('search') or '').split(';')]
        # paths in prose — without floors: the description vector must not depend on the layout
        return [TOOL_FIND_SEMANTIC_FLOOR.sub('', part) for part in parts if part]

    def _load_cache(self) -> dict:
        """Hash → vector from the cache file; empty when the file is missing or belongs to another model."""
        np = self._np
        try:
            with np.load(self._cache, allow_pickle=False) as data:
                if str(data['model']) != getattr(self._encoder, 'model_tag', 'anon'):
                    return {}
                return {str(key): vector for key, vector in zip(data['keys'], data['vectors'])}
        except (OSError, KeyError, ValueError):
            return {}

    def _save_cache(self, pairs: dict) -> None:
        """Vectors to the cache file atomically; a write error is no trouble — the cache is only an acceleration."""
        np = self._np
        if not pairs:
            return
        try:
            self._cache.parent.mkdir(parents=True, exist_ok=True)
            tmp = self._cache.with_suffix('.tmp.npz')
            np.savez(tmp, keys=np.array(list(pairs), dtype='<U40'),
                     vectors=np.stack(list(pairs.values())),
                     model=np.array(getattr(self._encoder, 'model_tag', 'anon')))
            os.replace(tmp, self._cache)
        except (OSError, ValueError):
            pass


def _semantic_enabled() -> bool:
    """The top-up is on: `TOOL_FIND_SEMANTIC=0` (or `false`/`no`/`off`) turns the block off."""
    value = os.environ.get(TOOL_FIND_SEMANTIC_ENV, '1').strip().lower()
    return value not in ('0', 'false', 'no', 'off')


def _vendor_root(base) -> bool:
    """The root is a copy of the shared layer (in any layout: `clacoto/`, `py_modules/`,
    `.clacoto/core/`): not a separate root in the project search."""
    return Path(base).name in TOOL_FIND_SEMANTIC_VENDOR or project_is_layer_dir(base)


def _semantic_roots(roots) -> list:
    """The index roots: project ones without duplicates and minus the vendored layer copy, plus the shared layer."""
    given = [roots] if isinstance(roots, (str, Path)) else list(roots or [])
    bases: list[Path] = []
    seen: set[str] = set()
    for item in given:
        if not isinstance(item, (str, Path)) or not str(item).strip():
            continue
        base = Path(str(item)).resolve()
        if str(base) not in seen:
            seen.add(str(base))
            bases.append(base)
    if len(bases) > 1:
        # A vendored copy of the layer inside the project is that very shared layer: as a
        # separate root it would double its units and drown the project's own tools.
        own = [base for base in bases if not _vendor_root(base)]
        bases = own or bases
    shared = TOOL_CATALOG_ROOT.resolve()
    if str(shared) not in seen:
        bases.append(shared)
    return bases


def _semantic_index(roots, encoder):
    """Index over a root set; the process cache saves a chain and a measurement from a rebuild."""
    bases = tuple(_semantic_roots(roots))
    if encoder is not None:
        return ToolFindSemanticIndex(bases, encoder=encoder)
    index = _SEMANTIC_INDEXES.get(bases)
    if index is None:
        index = ToolFindSemanticIndex(bases)
        _SEMANTIC_INDEXES[bases] = index
    return index


def _semantic_default_encoder():
    """The default encoder of the index: the shared service client first, the in-process model as the fallback.

    Search: default semantic encoder, service-first encoder for the find index, shared encoder client.

    The client (`clacoto.tool_.tool_semantic_encoder`) tries the machine-wide service, falls back
    to the in-process model when its deps are importable here, and answers `None` quietly when no
    encoder is reachable — a consumer project needs no deps of its own. It carries `model_tag`, so
    the vector cache keys on it like on any other encoder's. An already-loaded in-process encoder
    (the `_SEMANTIC_ENCODER` slot, also the seam tests pin) is used as it is — no service probe.
    """
    if _SEMANTIC_ENCODER is not None:
        return _SEMANTIC_ENCODER
    from clacoto.tool_.tool_semantic_encoder import tool_semantic_encoder_encode
    return tool_semantic_encoder_encode


def _semantic_encoder(threads: int = TOOL_FIND_SEMANTIC_THREADS):
    """The bge-m3 encoder (int8 ONNX, CPU): `(texts) -> list of normalized vectors`; lazy.

    The model is looked up in the huggingface cache (`~/.cache/huggingface/hub`), there is no
    download: no model — `FileNotFoundError`, and the top-up is silently skipped. A batch pads the
    sequences to the longest in it, the cutoff is `TOOL_FIND_SEMANTIC_MAXLEN`.
    """
    global _SEMANTIC_ENCODER
    if _SEMANTIC_ENCODER is not None:
        return _SEMANTIC_ENCODER
    # The ecosystem guard: a test session forbids the real model. Refuse LOUDLY before importing
    # onnxruntime, so no test process pays the ~1 GB load; the optional top-up and the recipe block
    # treat the refusal as their usual gentle "no embeddings" skip. The `clacoto_real_encoder`
    # marker lifts the switch for an explicit quality bench. One owner: clacoto_model_guard.
    from clacoto.clacoto.clacoto_model_guard import (clacoto_model_guard_active,
                                                     clacoto_model_guard_forbid)
    if clacoto_model_guard_active():
        clacoto_model_guard_forbid('bge-m3 encoder')
    np = _semantic_np()
    import onnxruntime as ort
    from tokenizers import Tokenizer

    home = Path.home() / '.cache' / 'huggingface' / 'hub' / TOOL_FIND_SEMANTIC_MODEL / 'snapshots'
    matches = sorted(snapshot for snapshot in home.glob('*/')
                     if (snapshot / 'model_quantized.onnx').exists()
                     and (snapshot / 'tokenizer.json').exists())
    if not matches:
        raise FileNotFoundError(f'model {TOOL_FIND_SEMANTIC_MODEL} not found in {home}')
    root = matches[-1]

    options = ort.SessionOptions()
    options.intra_op_num_threads = min(threads, os.cpu_count() or threads)
    options.inter_op_num_threads = 1
    session = ort.InferenceSession(str(root / 'model_quantized.onnx'), sess_options=options,
                                   providers=['CPUExecutionProvider'])
    outputs = session.get_outputs()
    dense = next((output for output in outputs if 'dense' in output.name), outputs[0])
    tokenizer = Tokenizer.from_file(str(root / 'tokenizer.json'))
    # tokenizers 1.x ships reworked bindings: the runnable encoder lives behind `compile()`, and the
    # 0.x `enable_truncation`/`enable_padding` switches do not exist there at all. Truncation and
    # padding are computed inside `encode` below, so the feed stays rectangular across versions.
    if not hasattr(tokenizer, 'encode_batch') and hasattr(tokenizer, 'compile'):
        tokenizer = tokenizer.compile()
    names = [entry.name for entry in session.get_inputs()]

    def encode(texts):
        vectors = []
        for start in range(0, len(texts), TOOL_FIND_SEMANTIC_BATCH):
            chunk = [text or '—' for text in texts[start:start + TOOL_FIND_SEMANTIC_BATCH]]
            encodings = tokenizer.encode_batch(chunk)
            ids = [list(enc.ids)[:TOOL_FIND_SEMANTIC_MAXLEN] for enc in encodings]
            width = max((len(row) for row in ids), default=0)
            feeds = {'input_ids': np.array([row + [1] * (width - len(row)) for row in ids],
                                           dtype=np.int64)}   # 1 is bge-m3's '[PAD]' (XLM-R family)
            if 'attention_mask' in names:
                feeds['attention_mask'] = np.array([[1] * len(row) + [0] * (width - len(row))
                                                    for row in ids], dtype=np.int64)
            if 'token_type_ids' in names:
                feeds['token_type_ids'] = np.zeros_like(feeds['input_ids'])
            result = session.run([dense.name], feeds)
            vectors.append(np.asarray(result[0], dtype=np.float32))
        matrix = np.concatenate(vectors) if vectors else np.zeros((0, 0), dtype=np.float32)
        norms = np.linalg.norm(matrix, axis=1, keepdims=True)
        return matrix / np.where(norms > 0, norms, 1.0)

    encode.model_tag = f'{TOOL_FIND_SEMANTIC_MODEL}@{root.name}'
    _SEMANTIC_ENCODER = encode
    return encode


def _semantic_np():
    """numpy lazily: the top-up does not become a hard dependency of `tool_find`."""
    global _SEMANTIC_NP
    if _SEMANTIC_NP is None:
        import numpy
        _SEMANTIC_NP = numpy
    return _SEMANTIC_NP


_SEMANTIC_INDEXES: dict = {}     # roots key → the ready index; the process lives — the index lives
_SEMANTIC_ENCODER = None         # one encoder per process: the model load is ~1.3 s
_SEMANTIC_NP = None              # one numpy per process
_SEMANTIC_WARNED = False         # the debug line about a skipped top-up — no more than one


def _semantic_debug(reason) -> None:
    """No more than one debug line to stderr per process: the top-up blindness is visible, the output is not polluted."""
    global _SEMANTIC_WARNED
    if not _SEMANTIC_WARNED:
        _SEMANTIC_WARNED = True
        print(f'tool_find: semantic top-up skipped: {reason}', file=sys.stderr)


def _main() -> None:
    """CLI: `python3 -m tool_.tool_find_semantic "query" [--root DIR]` — a single block, for debugging."""
    import argparse

    ap = argparse.ArgumentParser(
        description='Semantic top-up for tool_find: the "by meaning:" block for a query.')
    ap.add_argument('query', nargs='+', help='what to do, in ordinary words')
    ap.add_argument('--root', action='append', default=[], metavar='DIR',
                    help='project directory whose subdirectories are namespaces; repeatable')
    ns = ap.parse_args()
    print(tool_find_semantic_block(' '.join(ns.query), roots=ns.root)
          or '  (the semantic top-up added nothing)')


if __name__ == '__main__':
    _main()