"""Tests of the `tool_find` semantic top-up with a fake encoder — no model download.

The fixtures are a small project tree with two namespaces: the screen family (`ui_`) and the
database (`db_`). The encoder is fake: vectors by keywords, so the tests check the ranking, the
`shown` exclusion, the limit and the block rendering without bge-m3 and without the network. The
cache is a file in `tmp_path`: the tests check that only changed docstrings are re-encoded.
The `no_real_semantic_model` fixture guards the encoder slot on demand — a raiser instead of
the ~1 GB model; the regression test below pins it.
"""
import textwrap
from pathlib import Path

import pytest

import clacoto.tool_.tool_find_steps as steps_module
import clacoto.tool_.tool_find_semantic as sem
from clacoto.tool_.tool_find_semantic import ToolFindSemanticIndex, tool_find_semantic_block, tool_find_semantic_hits


@pytest.fixture
def tree(tmp_path):
    """A small project tree: two namespaces — the screen (`ui_`) and the database (`db_`)."""
    base = tmp_path / 'proj'
    _write(base / 'ui_/ui_screen.py', '''
        def ui_screen_shot():
            """Take a window screenshot."""

        def ui_screen_wake():
            """Wake the screen."""
    ''')
    _write(base / 'db_/db_run.py', '''
        def db_run(sql):
            """Run a single query.

            Search: database query; SQL run;
            """
        ''')
    return base


def test_switch_off_gives_no_block(monkeypatch):
    """`TOOL_FIND_SEMANTIC=0` — the top-up is off: no hits, the block is an empty string."""
    monkeypatch.setenv(sem.TOOL_FIND_SEMANTIC_ENV, '0')
    assert tool_find_semantic_hits('screen screenshot') == []
    assert tool_find_semantic_block('screen screenshot') == ''


def test_hint_names_the_flag_only_while_enabled(monkeypatch):
    """The top-up hint lives while meaning is on and the encoder is reachable; a switched-off meaning
    is not advertised, and an unreachable one is told honestly instead of promising the flag.
    Neither branch warms the model: the hint looks into env and a cheap reachability check."""
    import clacoto.tool_.tool_semantic_encoder as svc
    monkeypatch.delenv(sem.TOOL_FIND_SEMANTIC_ENV, raising=False)
    monkeypatch.setattr(svc, 'tool_semantic_encoder_available', lambda: True)
    assert sem.tool_find_semantic_hint() == f'  by meaning — `{sem.TOOL_FIND_SEMANTIC_FLAG}`'
    monkeypatch.setattr(svc, 'tool_semantic_encoder_available', lambda: False)
    assert sem.tool_find_semantic_hint() == sem.TOOL_FIND_SEMANTIC_HINT_OFF
    monkeypatch.setenv(sem.TOOL_FIND_SEMANTIC_ENV, '0')
    assert sem.tool_find_semantic_hint() == ''


def test_hits_ranked_shown_excluded(tree, tmp_path):
    """The hits are ordered by closeness, `shown` is not repeated, the cosine is no more than 1."""
    index = ToolFindSemanticIndex([tree], encoder=_fake_encoder, cache=tmp_path / 'hits.npz')
    hits = index.hits('screen screenshot', shown={'ui_screen_shot'}, limit=5)
    names = [hit['name'] for hit in hits]
    assert names == ['ui_screen_wake', 'db_run']
    assert hits[0]['coverage'] == 1.0
    assert hits[1]['coverage'] < hits[0]['coverage']
    assert all(hit['root'] == 'proj' for hit in hits)


def test_hits_limit_and_blank(tree, tmp_path):
    """`limit` truncates the list; an empty query — empty hits."""
    index = ToolFindSemanticIndex([tree], encoder=_fake_encoder, cache=tmp_path / 'limit.npz')
    assert [hit['name'] for hit in index.hits('screen screenshot', limit=1)] == ['ui_screen_shot']
    assert index.hits('   ') == []
    assert index.hits('') == []


def test_block_renders_header_and_hits(monkeypatch, tree):
    """The block: the "by meaning:" header, then the hits — name, root label, cosine, a description line."""
    monkeypatch.setattr(sem, 'TOOL_CATALOG_ROOT', tree)  # the shared layer is this tree: the test is hermetic
    block = tool_find_semantic_block('screen screenshot', roots=[tree])
    lines = block.split('\n')
    assert lines[0] == '  by meaning:'
    hit_lines = [line for line in lines if line.startswith('      🔧')]
    assert len(hit_lines) == sem.TOOL_FIND_SEMANTIC_TOP
    assert any('ui_screen_shot' in line for line in hit_lines)
    assert any('[proj]' in line for line in hit_lines)
    assert any('— Take a window screenshot' in line for line in hit_lines)
    assert any('0.77' in line for line in hit_lines)  # the db_run cosine is 0.77, rounded to hundredths
    assert not block.endswith('\n')


def test_cache_reencodes_only_changed_text(tmp_path, tree):
    """The cache by text hash: a rebuild without edits encodes nothing; an edit of one docstring — one vector."""
    cache = tmp_path / 'vec.npz'
    calls: list[str] = []

    def counting(texts):
        calls.extend(texts)
        return _fake_encoder(texts)

    ToolFindSemanticIndex([tree], encoder=counting, cache=cache)
    assert len(calls) == 5  # the summaries of two functions + the summary and two «Search» phrases of db_run
    calls.clear()

    ToolFindSemanticIndex([tree], encoder=counting, cache=cache)
    assert calls == []  # all vectors are already in the cache

    _write(tree / 'ui_/ui_screen.py', '''
        def ui_screen_shot():
            """Capture the window to a file."""

        def ui_screen_wake():
            """Wake the screen."""
    ''')
    ToolFindSemanticIndex([tree], encoder=counting, cache=cache)
    assert calls == ['Capture the window to a file.']  # only the changed summary was re-encoded


def test_cache_merges_across_roots(tmp_path, tree):
    """The cache is shared across roots: after indexing the second root the first's vectors stay in the file."""
    ToolFindSemanticIndex([tree], encoder=_fake_encoder)
    other = tmp_path / 'other'
    _write(other / 'api_/api_.py', '''
        def api_ping():
            """Answer the ping."""
    ''')
    ToolFindSemanticIndex([other], encoder=_fake_encoder)
    np = sem._semantic_np()
    with np.load(sem.TOOL_FIND_SEMANTIC_CACHE) as data:
        keys = {str(key) for key in data['keys']}
    assert len(keys) == 6  # five units of the first root and one of the second survived the rebuild


def test_broken_root_is_skipped(monkeypatch, tmp_path, tree):
    """A root whose inventory failed is skipped; the other roots are indexed as they are."""
    real = sem.tool_catalog

    def flaky(base):
        if base.name == 'broken':
            raise OSError('the root is broken')
        return real(base)

    monkeypatch.setattr(sem, 'tool_catalog', flaky)
    monkeypatch.setattr(sem, 'TOOL_CATALOG_ROOT', tmp_path / 'no_layer')   # the layer is empty: the test is about its own roots
    hits = tool_find_semantic_hits('screen screenshot', roots=[tree, tmp_path / 'broken'],
                                   limit=2, encoder=_fake_encoder)
    assert [hit['name'] for hit in hits] == ['ui_screen_shot', 'ui_screen_wake']


def test_project_block_splits_own_tree_and_shared_layer(monkeypatch, tmp_path):
    """The project block in halves: its own (up to `limit`) first, regardless of closeness; the layer — next, no more than two.

    The layer's «screenshot» summaries are closer to the query than its own: in a common closeness
    list the layer would take all the block's places (the Acme measure 07.12.2026 — the top-up
    added not a single own tool). The halves cure this: its own are always visible when they exist.
    """
    proj = tmp_path / 'proj'
    _write(proj / 'ui_/ui_screen.py', '''
        def ui_monitor_shot():
            """A picture of the monitor screen."""
    ''')
    _write(proj / 'db_/db_run.py', '''
        def db_run(sql):
            """Run a query."""
    ''')
    layer = tmp_path / 'layer'
    _write(layer / 'stream_/stream_.py', '''
        def stream_window():
            """Screenshot of a foreign window."""

        def stream_screen():
            """Screen in a broadcast stream."""

        def stream_monitor():
            """Monitor over the network."""

        def stream_noise():
            """A trifle off topic."""
    ''')
    monkeypatch.setattr(sem, 'TOOL_CATALOG_ROOT', layer)   # the shared layer is this tree: the test is hermetic
    monkeypatch.setattr(sem, 'TOOL_FIND_SEMANTIC_CACHE', tmp_path / 'halves.npz')
    hits = tool_find_semantic_hits('screen screenshot', roots=[proj], encoder=_fake_encoder)
    names = [hit['name'] for hit in hits]
    assert names == ['ui_monitor_shot', 'db_run', 'stream_window', 'stream_screen']
    assert [hit['root'] for hit in hits] == ['proj', 'proj', 'layer', 'layer']


def test_str_root_direct_index(tree):
    """An index created straight from a string root: the string is normalized to a path, the label — the directory name."""
    index = ToolFindSemanticIndex([str(tree)], encoder=_fake_encoder)
    hits = index.hits('screen screenshot', limit=2)
    assert [hit['name'] for hit in hits] == ['ui_screen_shot', 'ui_screen_wake']
    assert all(hit['root'] == 'proj' for hit in hits)


def test_vendor_copy_inside_project_is_not_indexed(tmp_path):
    """A vendored copy of clacoto inside a project gets no vectors of its own: the function is indexed once."""
    root = tmp_path / 'shop'
    _write(root / 'cart_/cart_.py', '''
        def cart_total():
            """Cart total."""
    ''')
    _write(root / 'clacoto' / 'tool_' / 'tool_.py', '''
        def tool_helper():
            """A helper from the vendored copy."""
    ''')
    index = ToolFindSemanticIndex([str(root)], encoder=_fake_encoder)
    hits = index.hits('cart total', limit=10)
    assert [hit['name'] for hit in hits] == ['cart_total']
    assert all(hit['root'] == 'shop' for hit in hits)


def test_empty_index_gives_no_hits(tmp_path):
    """An index without roots — empty hits; the block via the shared layer is meanwhile not empty."""
    index = ToolFindSemanticIndex([], encoder=_fake_encoder, cache=tmp_path / 'empty.npz')
    assert index.hits('anything') == []
    assert tool_find_semantic_block('screen screenshot', roots=[]).startswith('  by meaning:')


def test_steps_text_has_block_per_step(monkeypatch, tree):
    """The chain output: under each step a "by meaning:" block, the lexical header intact."""
    monkeypatch.setattr(steps_module, 'tool_find_affinity',
                        lambda roots=None, journal=None: {'pairs': {}})

    def search(text, limit):
        hits = []
        if 'скриншот' in text:  # cyrillic-key: tool_find_steps chain search — handled elsewhere
            hits.append(_rec('ui_screen_shot', 'ui_/ui_screen.py'))
        if 'запрос' in text or 'баз' in text:  # cyrillic-key: tool_find_steps chain search — handled elsewhere
            hits.append(_rec('db_run', 'db_/db_run.py'))
        return hits

    result = steps_module.tool_find_steps('скриншот экрана; потом запрос к базе',  # cyrillic-key: tool_find_steps Russian chain — handled elsewhere
                                          roots=[tree], search=search)
    text = steps_module.tool_find_steps_text(result, roots=[tree])
    assert 'Chain of 2' in text
    assert text.count('by meaning:') == 2  # a block under each step
    assert 'ui_screen_shot' in text  # the step's lexical pick stayed in the header



def test_vendor_copy_is_not_separate_root():
    """A vendored copy of `clacoto` inside a project is not a separate root; a standalone one — is kept."""
    roots = sem._semantic_roots(['/a/proj', '/a/proj/clacoto'])
    assert [base.name for base in roots] == ['proj', sem.TOOL_CATALOG_ROOT.name]
    single = sem._semantic_roots(['/a/clacoto'])
    assert single[0].name == 'clacoto' and sem.TOOL_CATALOG_ROOT.resolve() in single
    assert sem._semantic_roots(None) == [sem.TOOL_CATALOG_ROOT.resolve()]


@pytest.fixture
def no_real_semantic_model(_clean_state):
    """The encoder guard on demand: the slot raises instead of loading bge-m3 (~1 GB).

    Requested by the test that exercises the encoder slot itself; the module's fake
    encoder (`_clean_state` runs first) is replaced by a raiser and restored after.
    The always-on protection is the isolation plugin's temporary home: no model cache
    there, so an accidental top-up in any other test is skipped silently. The guard
    stays out of the root conftest on purpose — a conftest import of this module, even
    lazy, forces a full test run for any change along its dependency chain.
    """
    def _forbidden(texts):
        raise AssertionError('the real bge-m3 encoder must not load in tests; '
                             'pass a fake encoder or stub tool_find_semantic_hits')

    saved = sem._SEMANTIC_ENCODER
    sem._SEMANTIC_ENCODER = _forbidden
    yield
    sem._SEMANTIC_ENCODER = saved


def test_real_semantic_encoder_is_forbidden_in_tests(no_real_semantic_model):
    """The guard fixture holds: the encoder slot raises instead of loading bge-m3 (~1 GB)."""
    with pytest.raises(AssertionError, match='must not load in tests'):
        sem._SEMANTIC_ENCODER(['a query'])


def test_none_encoder_degrades_to_no_hits(tmp_path, tree, monkeypatch):
    """An encoder that answers None — the service is unreachable and there are no local deps:
    the index builds empty, hits and the block are empty; the top-up skips with a note, no crash."""
    monkeypatch.setattr(sem, 'TOOL_CATALOG_ROOT', tree)   # hermetic: the shared layer is this tree
    index = ToolFindSemanticIndex([tree], encoder=lambda texts: None, cache=tmp_path / 'none.npz')
    assert index.hits('screen screenshot') == []
    monkeypatch.setattr(sem, '_SEMANTIC_ENCODER', lambda texts: None)
    assert tool_find_semantic_block('screen screenshot', roots=[tree]) == ''


def test_unreachable_encoder_prints_one_lexical_note(tree, monkeypatch, capsys):
    """An encoder that answers None: the top-up prints one stderr note saying the answer is
    lexical-only, and repeats do not spam the process."""
    monkeypatch.setattr(sem, 'TOOL_CATALOG_ROOT', tree)   # hermetic: the shared layer is this tree
    monkeypatch.setattr(sem, '_SEMANTIC_ENCODER', lambda texts: None)
    assert tool_find_semantic_hits('screen screenshot', roots=[tree]) == []
    err = capsys.readouterr().err
    assert 'tool_find: semantic top-up skipped' in err and 'lexical' in err
    assert tool_find_semantic_hits('screen screenshot', roots=[tree]) == []
    assert capsys.readouterr().err == ''


@pytest.fixture(autouse=True)
def _clean_state(monkeypatch, tmp_path):
    """The top-up is on, there is no foreign environment, the encoder and cache are the test ones."""
    monkeypatch.delenv(sem.TOOL_FIND_SEMANTIC_ENV, raising=False)
    monkeypatch.delenv('TOOL_FIND_ROOTS', raising=False)  # foreign roots are not mixed into the top-up
    monkeypatch.setattr(sem, '_SEMANTIC_ENCODER', _fake_encoder)
    monkeypatch.setattr(sem, '_SEMANTIC_INDEXES', {})
    monkeypatch.setattr(sem, '_SEMANTIC_WARNED', False)
    monkeypatch.setattr(sem, 'TOOL_FIND_SEMANTIC_CACHE', tmp_path / 'vectors.npz')


def _fake_encoder(texts):
    """A keyword encoder: screen words — one vector, database — another, the rest — a third."""
    vectors = []
    for text in texts:
        low = text.lower()
        if 'screenshot' in low or 'screen' in low:
            vectors.append([1.0, 0.1, 0.0])
        elif 'query' in low or 'sql' in low:
            vectors.append([0.7, 0.7, 0.0])
        else:
            vectors.append([0.0, 1.0, 0.0])
    return vectors


def _write(path: Path, text: str) -> None:
    """Write a file, creating the parents; the triple-quote indentation is stripped."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(textwrap.dedent(text).lstrip('\n'), encoding='utf-8')


def _rec(name: str, where: str, weight: float = 5.0) -> dict:
    """A shared-layer hit record — the shape `tool_find()` returns."""
    return {'kind': 'func', 'where': where, 'name': name, 'summary': f'About function {name}',
            'text': '', 'search': '', 'cli': False, 'line': 1,
            'score': weight, 'coverage': 1.0, 'weight': weight}