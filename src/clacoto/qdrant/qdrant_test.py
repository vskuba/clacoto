"""`qdrant__test`: the Qdrant layer offline — the client and encoders are stand-ins, the rules are ours.

Strategy: a live Qdrant and fastembed weights are unavailable, so we replace
`AsyncQdrantClient` (in the module — fastembed in `sys.modules` before import) with a
double that records calls. We check what in a live run shows up only as quiet data corruption:
deterministic point UUIDs, the `must`/`should` filter split, protection against a
full collection clean, `tags` splitting, vector names from the collection scheme.
"""
import asyncio
import os
import sys
import types
import uuid
from pathlib import Path

# pytest slips this file's directory into sys.path, and `import qdrant_` trips
# over the neighbouring `qdrant_.py`; we unfold the paths the way the layer modules do.
_here = str(Path(__file__).resolve().parent)
sys.path[:] = [item for item in sys.path if item not in ('', '.', _here)]
sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
import clacoto_path  # noqa: F401,E402  — it lays out hooks/, scripts/ and src/ on the path itself

import pytest

# fastembed may not be installed (the weights cannot be pulled anyway); the stub
# is set before the module import, and its constructors fail — so that no test
# accidentally initializes the real encoder.
if 'fastembed' not in sys.modules:
    _stub = types.ModuleType('fastembed')

    class _NoModel:
        def __init__(self, *args, **kwargs):
            raise AssertionError('in tests the encoders are initialized only by monkeypatch')

    _stub.TextEmbedding = _NoModel
    _stub.SparseTextEmbedding = _NoModel
    sys.modules['fastembed'] = _stub


# ————— stand-ins —————


class FakeClient:
    """A Qdrant client with call recording: `self.calls` are the names, `self.kwargs` by name."""

    def __init__(self, exists=True, col_info=None, points=(), add_error=None):
        self.calls = []
        self.kwargs = {}
        self.exists = exists
        self.col_info = col_info or _ColInfo(
            _NamedVectors({'fast-dense-multilingual': {}}),
            {'fast-sparse-bm25-ILg2yS': {}},
        )
        self.points = list(points)
        self.add_error = add_error

    # the high-level fastembed wrapper is called synchronously
    def set_model(self, model):
        self.kwargs.setdefault('set_model', []).append(model)

    def set_sparse_model(self, model):
        self.kwargs.setdefault('set_sparse_model', []).append(model)

    async def add(self, **kwargs):
        self.calls.append('add')
        self.kwargs['add'] = kwargs
        if self.add_error:
            raise self.add_error

    async def collection_exists(self, name):
        self.calls.append('collection_exists')
        return self.exists

    async def get_collection(self, name):
        self.calls.append('get_collection')
        return self.col_info

    async def query_points(self, **kwargs):
        self.calls.append('query_points')
        self.kwargs['query_points'] = kwargs
        return types.SimpleNamespace(points=list(self.points))

    async def delete(self, **kwargs):
        self.calls.append('delete')
        self.kwargs['delete'] = kwargs
        return {'status': 'ok'}


METADATA = {
    'id': {'table_name': 'fact'},
    'document_id': {'table_name': 'fact'},
    'owner_id': {'table_name': 'fact'},
    'tags': {'table_name': 'fact'},
    'score': {'table_name': 'fact'},       # fact, but not `_id`/`id`/`document_id`/`tags`
    'category': {'table_name': 'girl'},    # a foreign table
}


@pytest.fixture
def client(monkeypatch):
    """The module thinks the client is already created by the singleton; in fact it is a stand-in."""
    fake = FakeClient()
    monkeypatch.setattr(mod, '_qdrant_db_get_client', lambda: fake)
    return fake


# ————— import and client singleton —————


def test_import_forces_huggingface_offline():
    """The module forbids weight downloads at import: HF_HUB_OFFLINE=1, otherwise the first
    call on a machine without the cache would go to the network."""
    assert os.environ.get('HF_HUB_OFFLINE') == '1'
    assert os.environ.get('HF_HUB_DISABLE_SYMLINKS_WARNING') == '1'


def test_client_is_singleton_built_once(monkeypatch):
    """`_qdrant_db_get_client` creates the client exactly once and reuses it."""
    built = []

    class CountingClient:
        def __init__(self, *args, **kwargs):
            built.append((args, kwargs))

    monkeypatch.setattr(mod, 'AsyncQdrantClient', CountingClient)
    monkeypatch.setattr(mod, 'qdrant_client', None)
    try:
        first = mod._qdrant_db_get_client()
        second = mod._qdrant_db_get_client()
        assert first is second
        assert len(built) == 1
        assert built[0] == ((), {'host': 'qdrant', 'port': 6333})
    finally:
        mod.qdrant_client = None


# ————— qdrant_save: payloads and deterministic ids —————


def test_save_deterministic_ids_and_payloads(client):
    """The point id = uuid5 of `fact_id_<mysql id>` — a repeated delivery of the same fact
    overwrites its point instead of breeding duplicates; `document` goes into docs, not into payload."""
    data = [
        {'id': 42, 'document': 'text one', 'tags': 'a, b ,,', 'category': 'x'},
        {'id': 43, 'document': 'text two', 'tags': ['p', 'q'], 'category': 'y'},
    ]
    count = asyncio.run(mod.qdrant_save('facts', {'tags': {}, 'category': {}}, data))

    assert count == 2
    added = client.kwargs['add']
    assert added['ids'] == [
        str(uuid.uuid5(uuid.NAMESPACE_DNS, 'fact_id_42')),
        str(uuid.uuid5(uuid.NAMESPACE_DNS, 'fact_id_43')),
    ]
    assert added['documents'] == ['text one', 'text two']
    # the tags string is cut on commas with spaces and empties, the list stays as it is
    assert added['metadata'][0]['tags'] == ['a', 'b']
    assert added['metadata'][1]['tags'] == ['p', 'q']
    # document is not duplicated in payload, the rest of the fields pass
    assert 'document' not in added['metadata'][0]
    assert added['metadata'][0]['category'] == 'x'
    # the client's high-level API encodes the texts itself — the models must be named
    assert client.kwargs['set_model'] == [mod.EMBEDDING_MODEL]
    assert client.kwargs['set_sparse_model'] == [mod.SPARSE_MODEL]


def test_save_without_mysql_id_falls_back_to_doc_hash(client):
    """Without `id` the point is still deterministic: uuid5 of the document text."""
    data = [{'document': 'just text without an id'}]
    asyncio.run(mod.qdrant_save('facts', {}, data))

    assert client.kwargs['add']['ids'] == [
        str(uuid.uuid5(uuid.NAMESPACE_DNS, 'fact_doc_hash_just text without an id'))
    ]


def test_save_id_zero_uses_doc_hash_fallback(client):
    """id=0 is not a mysql identifier, otherwise the zero points of all tables would merge into one."""
    data = [{'id': 0, 'document': 'text'}]
    asyncio.run(mod.qdrant_save('facts', {}, data))

    assert client.kwargs['add']['ids'] == [
        str(uuid.uuid5(uuid.NAMESPACE_DNS, 'fact_doc_hash_text'))
    ]


def test_save_missing_document_names_index(client):
    """No mandatory `document` — a KeyError with the object index, not a quiet skip."""
    data = [{'id': 1, 'document': 'present'}, {'id': 2, 'tags': 'a'}]
    with pytest.raises(KeyError, match='at index 1'):
        asyncio.run(mod.qdrant_save('facts', {}, data))
    assert client.calls == []  # the insert never happened


def test_save_missing_metadata_field_names_field_and_index(client):
    """A field is declared in the metadata but absent from the object — an explicit synchronization error."""
    data = [{'document': 't', 'category': 'x'}, {'document': 't2'}]
    with pytest.raises(KeyError, match="'category'"):
        asyncio.run(mod.qdrant_save('facts', {'category': {}}, data))
    assert client.calls == []


def test_save_add_failure_becomes_runtime_error(client):
    """An insert failure is not swallowed and not a bare traceback: a RuntimeError with the cause."""
    client.add_error = ValueError('collection is read-only')
    with pytest.raises(RuntimeError, match='Qdrant blocked the batch insert'):
        asyncio.run(mod.qdrant_save('facts', {}, [{'document': 't'}]))


# ————— qdrant_search: the must/should split —————


def test_search_missing_collection_returns_empty(client, monkeypatch):
    """No collection — an empty list and not a single request beyond the existence check."""
    client.exists = False
    _patch_encoders(monkeypatch)
    assert asyncio.run(mod.qdrant_search('q', 'facts', METADATA, {'id': 1})) == []
    assert client.calls == ['collection_exists']


def test_search_system_fields_must_others_should(monkeypatch, client):
    """System fields of the fact table (`_id`, `id`, `document_id`, `tags`) narrow the results
    through must; everything else is only should, that is order, not a filter."""
    kwargs, result = _run_search(monkeypatch, client, {
        'id': 7, 'owner_id': [1, 2], 'tags': ['a'],   # must
        'score': 5, 'category': 'cute',               # should
        'unknown_field': 9,                           # absent from the metadata — skipped
        'document_id': None,                          # None — skipped
    }, limit=3)

    filt = kwargs['prefetch'][0].filter
    assert {c.key for c in filt.must} == {'id', 'owner_id', 'tags'}
    assert {c.key for c in filt.should} == {'score', 'category'}
    by_key = {c.key: c.match for c in filt.must}
    assert isinstance(by_key['id'], models.MatchValue) and by_key['id'].value == 7
    assert isinstance(by_key['owner_id'], models.MatchAny) and by_key['owner_id'].any == [1, 2]
    # there are no empty sections in the filter
    assert _run_search(monkeypatch, client, {'score': 1})[0]['prefetch'][0].filter.must is None


def test_search_prefetch_hybrid_rrf(monkeypatch, client):
    """Hybrid: two prefetches (dense + BM25) with a doubled limit, RRF merge,
    on output — the response points as they are."""
    client.points = ['p1', 'p2']
    kwargs, result = _run_search(monkeypatch, client, {'id': 7}, limit=4)

    assert result == ['p1', 'p2']
    dense, sparse = kwargs['prefetch']
    assert kwargs['query'].fusion == models.Fusion.RRF
    assert kwargs['limit'] == 4
    assert dense.limit == sparse.limit == 8
    assert dense.query == [0.1, 0.2, 0.3]
    assert dense.using == 'fast-dense-multilingual'
    assert sparse.using == 'fast-sparse-bm25-ILg2yS'
    assert sparse.query.indices == [1, 2] and sparse.query.values == [0.5, 0.25]
    assert dense.filter == sparse.filter  # the same filter for both prefetches


def test_search_vector_names_from_collection_scheme(monkeypatch, client):
    """Vector names are taken from the collection scheme: a dict for dense also works,
    for sparse without a scheme — the former default name."""
    client.col_info = _ColInfo({'vec-a': {}, 'vec-b': {}}, None)
    kwargs, _ = _run_search(monkeypatch, client, {'id': 1})
    assert kwargs['prefetch'][0].using == 'vec-a'
    assert kwargs['prefetch'][1].using == 'fast-sparse-bm25'


# ————— qdrant_remove_by: protection against a full clean —————


def test_remove_missing_collection_no_delete(client):
    """No collection — None and not a single delete call."""
    client.exists = False
    assert asyncio.run(mod.qdrant_remove_by('facts', METADATA, {'id': 1})) is None
    assert client.calls == ['collection_exists']


def test_remove_empty_filter_blocks_wipe(client):
    """A filter from None/unknown fields is an empty filter; a delete without it
    would wipe the collection entirely."""
    assert asyncio.run(mod.qdrant_remove_by('facts', METADATA, {'id': None,
                                                                'ghost': 1})) is None
    assert 'delete' not in client.kwargs


def test_remove_all_conditions_are_must_and(client):
    """All the deleter's filters are must (logical AND); a list unfolds into
    several conditions, single values — MatchValue."""
    out = asyncio.run(mod.qdrant_remove_by('facts', METADATA,
                                          {'id': 5, 'tags': ['a', 'b'], 'category': 'x'}))
    assert out == {'status': 'ok'}
    must = client.kwargs['delete']['points_selector'].filter.must
    assert [(c.key, c.match.value) for c in must] == [
        ('id', 5), ('tags', 'a'), ('tags', 'b'), ('category', 'x'),
    ]


# ————— private helpers —————

class _Arr:
    """A mini `numpy.array`: only `.tolist()`, like the real fastembed outputs."""

    def __init__(self, items):
        self._items = list(items)

    def tolist(self):
        return list(self._items)


class _SparseOut:
    def __init__(self, indices, values):
        self.indices = _Arr(indices)
        self.values = _Arr(values)


class _Encoder:
    def __init__(self, out):
        self._out = out

    def embed(self, texts):
        yield self._out


class _NamedVectors:
    """Like `VectorsConfig` for named vectors: it has the `.map` attribute."""

    def __init__(self, mapping):
        self.map = mapping


class _Params:
    def __init__(self, vectors, sparse):
        self.vectors = vectors
        self.sparse_vectors = sparse


class _ColInfo:
    def __init__(self, vectors, sparse):
        self.config = types.SimpleNamespace(params=_Params(vectors, sparse))


@pytest.fixture(autouse=True)
def _quiet(monkeypatch):
    """We silence the module log: the check goes by structured data, not by logs."""
    monkeypatch.setattr(mod, 'logger_info', lambda msg, **kw: None)


def _patch_encoders(monkeypatch):
    monkeypatch.setattr(mod, '_init_encoders', lambda: None)
    monkeypatch.setattr(mod, 'dense_encoder', _Encoder(_Arr([0.1, 0.2, 0.3])))
    monkeypatch.setattr(mod, 'sparse_encoder', _Encoder(_SparseOut([1, 2], [0.5, 0.25])))


def _run_search(monkeypatch, client, metadata_filter, limit=5):
    _patch_encoders(monkeypatch)
    result = asyncio.run(mod.qdrant_search('query', 'facts', METADATA, metadata_filter,
                                          limit=limit))
    return client.kwargs['query_points'], result


@pytest.fixture(autouse=True, scope='module')
def _qdrant_modules():
    """The heavy imports at run time, not at collection: `qdrant_client` costs ~70 MB,
    and every xdist worker collects every file — a collection-time import would land in
    all workers at once. With `--dist loadfile` only the worker that owns this file pays.
    The fastembed stub above is already in `sys.modules` before the module import.
    """
    global mod, models
    import clacoto.qdrant.qdrant as mod
    from qdrant_client.http import models
    yield
