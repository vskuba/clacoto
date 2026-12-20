"""The meaning matcher: the one shared function, the `memory.similarity` accessor, the wording
cache, the owner laws (trusted hand-solved answers honestly, drafts never answer, universal pool
only for layer-tool outcomes from real project roots).

Every test pins an encoder (the isolation's fake — a bag of words, no model) or an injected
counting wrapper; the machine-wide client is never spawned here. The pool goes to a temp dir
through `CLACOTO_MEMORY_POOL_DIR`; the threshold through `CLACOTO_MEMORY_SIMILARITY`.
"""
import json
import math

import pytest

from clacoto.tool_.outcome import outcome_match as M
from clacoto.tool_.outcome.outcome import OutcomeRecord, outcome_intent_id
from clacoto.tool_.outcome.outcome_store import (outcome_store_trusted_drop,
                                                 outcome_store_trusted_save)


@pytest.fixture
def fake(fake_encoder):
    """The isolation's fake encoder, wrapped so `encoder=` callers get a stable model tag."""
    def encode(texts):
        return [list(v) for v in fake_encoder(list(texts))]
    encode.model_tag = f'fake-{id(encode):x}'
    return encode


# ── the one matcher ──


def test_paraphrase_hits_the_record_by_meaning(fake, monkeypatch):
    """The same need in other words reaches the record: the best wording, the stored line."""
    monkeypatch.setenv(M.OUTCOME_MATCH_SIMILARITY_ENV, '0.6')
    pool = {'i-chart': ['export the sales chart to png weekly'],
            'i-key': ['rotate the api signing key quarterly']}
    hit = M.outcome_match_best('export sales chart into png weekly report', pool, encoder=fake)
    assert hit and hit['key'] == 'i-chart'
    assert hit['matched'] == 'export the sales chart to png weekly'
    assert hit['score'] >= 0.6


def test_unrelated_query_misses(fake, monkeypatch):
    """No shared concept, no answer: a distant wording stays below even a lowered floor."""
    monkeypatch.setenv(M.OUTCOME_MATCH_SIMILARITY_ENV, '0.5')
    pool = {'i-chart': ['export the sales chart to png weekly']}
    assert M.outcome_match_best('rotate the api signing key quarterly', pool, encoder=fake) is None


def test_threshold_edge_counts_as_a_hit(fake):
    """score == threshold is a hit (the calibrated floor includes its edge); above the edge, a miss.

    The edge value is taken from the matcher's own first answer, so float paths compare equal —
    the check is the `>=` law itself, not a hand-computed cosine.
    """
    pool = {'x': ['one two three five']}
    first = M.outcome_match_best('one two three four', pool, threshold=0.1, encoder=fake)
    assert first and 0.5 < first['score'] < 0.95
    assert _cos(fake, 'one two three four', 'one two three five') == pytest.approx(first['score'],
                                                                                   abs=1e-6)
    assert M.outcome_match_best('one two three four', pool,
                                threshold=first['score'], encoder=fake) is not None
    assert M.outcome_match_best('one two three four', pool,
                                threshold=first['score'] + 1e-4, encoder=fake) is None


def test_encode_returns_one_vector_per_input_even_with_duplicates():
    """A repeated wording keeps its place in the result while the encoder sees it once."""
    calls = []

    def enc(texts):
        calls.append(list(texts))
        return [[float(len(t)), 1.0] for t in texts]

    vectors = M.outcome_match_encode(['dup-one-9f3', 'dup-one-9f3', 'dup-two-9f3'], encoder=enc)
    assert len(vectors) == 3 and vectors[0] == vectors[1]
    assert calls == [['dup-one-9f3', 'dup-two-9f3']]


def test_candidate_answers_by_its_closest_wording(fake, monkeypatch):
    """A record with several wordings is judged by the nearest one (query keys count, not just Outcome)."""
    monkeypatch.setenv(M.OUTCOME_MATCH_SIMILARITY_ENV, '0.6')
    pool = {'i': ['totally distant prose about knots', 'export the sales chart to png weekly']}
    hit = M.outcome_match_best('export sales chart into png weekly', pool, encoder=fake)
    assert hit['matched'] == 'export the sales chart to png weekly'


def test_no_encoder_means_a_quiet_miss():
    """An unreachable encoder answers None — every caller's lexical path stands on its own."""
    def dead(_texts):
        return None
    dead.model_tag = 'dead'
    assert M.outcome_match_best('anything at all', {'k': ['anything at all']},
                                threshold=0.1, encoder=dead) is None


def test_empty_inputs_need_no_encoder(fake):
    """An empty pool, an empty query or matching off (≤ 0) — None without a single encode."""
    assert M.outcome_match_best('', {'k': ['words']}, encoder=fake) is None
    assert M.outcome_match_best('words', {}, encoder=fake) is None
    assert M.outcome_match_best('words', {'k': ['words']}, threshold=0, encoder=fake) is None


# ── the short-query lexical/subset fallback ──


def test_short_query_subset_fallback_is_separate_and_testable():
    """A one-two word need contained in a longer wording answers without the encoder; longer queries do not."""
    hit = M.outcome_match_subset('precheck', {'i': ['precheck stops before merge']})
    assert hit and hit['fallback'] is True and hit['key'] == 'i'
    assert hit['matched'] == 'precheck stops before merge'
    assert M.outcome_match_subset('precheck stops before merge',
                                  {'i': ['precheck stops before merge']}) is None
    assert M.outcome_match_subset('precheck', {'i': ['merge the release branch']}) is None
    assert M.outcome_match_subset('precheck', {'i': ['precheck stops', 'precheck stops before merge']}
                                  )['matched'] == 'precheck stops'
    assert M.outcome_match_subset('', {'i': ['precheck']}) is None


# ── the setting seam ──


def test_similarity_accessor_precedence(monkeypatch):
    """env > default; a non-number falls back; the value ≤ 0 stays the off switch for the caller."""
    monkeypatch.delenv(M.OUTCOME_MATCH_SIMILARITY_ENV, raising=False)
    assert M.outcome_match_similarity() == M.OUTCOME_MATCH_SIMILARITY_DEFAULT
    monkeypatch.setenv(M.OUTCOME_MATCH_SIMILARITY_ENV, '0.42')
    assert M.outcome_match_similarity() == pytest.approx(0.42)
    monkeypatch.setenv(M.OUTCOME_MATCH_SIMILARITY_ENV, 'not-a-number')
    assert M.outcome_match_similarity() == M.OUTCOME_MATCH_SIMILARITY_DEFAULT
    monkeypatch.setenv(M.OUTCOME_MATCH_SIMILARITY_ENV, '0')
    assert M.outcome_match_similarity() == 0.0


def test_matching_off_encodes_nothing(fake):
    """`memory.similarity` ≤ 0 switches meaning matching off before any encoding happens."""
    def boom(_texts):
        raise AssertionError('the encoder must not be asked when matching is off')
    boom.model_tag = 'boom'
    assert M.outcome_match_best('a query', {'k': ['a query']}, threshold=0, encoder=boom) is None


# ── the embeddings cache (per record wording, invalidated by content) ──


def test_disk_round_trip_serves_a_cleared_memo():
    """Save/load of the vector npz: a cleared process memo returns from disk, not from the encoder.

    The naming trap `np.savez` carries — it appends `.npz` to a temp name that lacks the suffix,
    so an atomic replace of the given temp silently misses and the cache never lands (this was
    caught live on 21.12.2026, not by any earlier unit pass).
    """
    pytest.importorskip('numpy')
    tag = 'unit-roundtrip-tag'
    key = ('unit-roundtrip-tag', 'a' * 40)
    saved = [1.0, 0.0, 0.0]
    M._VECTORS[key] = saved
    M._save_disk(tag)
    assert M._vectors_path(tag).is_file()
    M._VECTORS.pop(key)
    M._LOADED.discard(tag)
    M._load_disk(tag)
    assert M._VECTORS[key] == saved
    M._VECTORS.pop(key, None)
    M._LOADED.discard(tag)


def test_embeddings_cached_until_the_text_changes():
    """The same wordings encode once; a changed wording re-encodes only its own new text."""
    asked = []

    def counting(texts):
        asked.extend(texts)
        import hashlib
        out = []
        for text in texts:
            vec = [0.0] * 8
            for word in text.lower().split():
                vec[int(hashlib.md5(word.encode()).hexdigest(), 16) % 8] += 1.0
            n = math.sqrt(sum(v * v for v in vec)) or 1.0
            out.append([v / n for v in vec])
        return out
    counting.model_tag = 'counting-tag-unique'      # a private memo slice, no cross-test reuse
    pool = {'r': ['alpha beta gamma words']}
    first = list(pool['r'])
    M.outcome_match_best('alpha beta gamma words here', dict(pool), threshold=0.5, encoder=counting)
    assert sorted(set(asked)) == sorted({'alpha beta gamma words here', *first})
    asked.clear()
    M.outcome_match_best('alpha beta gamma words here', dict(pool), threshold=0.5, encoder=counting)
    assert asked == []                              # the whole pool rides the cache now
    pool['r'] = ['alpha beta delta words now']      # the record's text changed — only new lines encode
    M.outcome_match_best('alpha beta gamma words here', dict(pool), threshold=0.5, encoder=counting)
    assert asked == ['alpha beta delta words now']


# ── the owner laws: what may answer, what may travel ──


def test_trusted_hand_solved_records_answer_a_repeat():
    """Trusted own-code / shell outcomes answer too (honest label on the read side); no wording — no."""
    assert M.outcome_match_answers(OutcomeRecord(outcome='Do it', kind='tool',
                                                 do=['cct demo_.demo run'], queries=['do it']))
    assert M.outcome_match_answers({'kind': 'other-tool', 'outcome': 'Use the other',
                                    'queries': ['use the other tool']})
    assert M.outcome_match_answers(OutcomeRecord(outcome='Wrote code', kind='own-code',
                                                 do=['wrote a script'], queries=['wrote code']))
    assert M.outcome_match_answers({'kind': 'shell', 'outcome': 'Ran a command',
                                    'queries': ['ran a command']})
    assert not M.outcome_match_answers({'kind': 'tool'})          # no wording at all: nothing to match


def test_shareable_only_layer_tools(fake, monkeypatch):
    """A universal (layer-tool) outcome is shareable; a project tool or a hand solve never is."""
    universal = OutcomeRecord(outcome='Search by meaning', kind='tool',
                              do=['cct tool_.tool_find "<query>"'], queries=['search by meaning'])
    assert M.outcome_match_shareable(universal)
    project = OutcomeRecord(outcome='Audit the widget', kind='tool',
                            do=['cct acme_.acme_widget "<id>"'], queries=['audit the widget'])
    assert not M.outcome_match_shareable(project)
    hand = OutcomeRecord(outcome='Solved in code', kind='own-code',
                         do=['cct tool_.tool_find "<q>"'], queries=['solved in code'])
    assert not M.outcome_match_shareable(hand)


def test_pool_mirror_lifecycle(tmp_path, monkeypatch):
    """Trusted saves mirror universal outcomes into the pool and forget removes them; a project
    record never enters, and a project reading the pool never sees its own rows twice."""
    pool = tmp_path / 'pool'
    monkeypatch.setenv(M.OUTCOME_MATCH_POOL_ENV, str(pool))
    monkeypatch.setattr(M, 'outcome_match_pool_root_allowed', lambda root: True)
    root_a, root_b = tmp_path / 'proj-a', tmp_path / 'proj-b'
    intent_u = outcome_intent_id('search by meaning')
    intent_p = outcome_intent_id('audit the widget')
    universal = OutcomeRecord(outcome='Search by meaning', kind='tool',
                              do=['cct tool_.tool_find "<query>"'], queries=['search by meaning'])
    project = OutcomeRecord(outcome='Audit the widget', kind='tool',
                            do=['cct acme_.acme_widget "<id>"'], queries=['audit the widget'])
    assert outcome_store_trusted_save(root_a, intent_u, universal)
    assert outcome_store_trusted_save(root_a, intent_p, project)
    assert (pool / f'{intent_u}.json').is_file()
    assert not (pool / f'{intent_p}.json').is_file()    # a project tool never leaves the project
    assert intent_u in M.outcome_match_pool_load(exclude_root=root_b)
    assert M.outcome_match_pool_load(exclude_root=root_a) == {}   # own rows are not "another project"
    outcome_store_trusted_drop(root_a, intent_u)
    assert not (pool / f'{intent_u}.json').exists()


def test_pool_noop_without_a_dir(monkeypatch, tmp_path):
    """Under pytest with no pool override the store writes no pool (the real home stays untouched)."""
    monkeypatch.delenv(M.OUTCOME_MATCH_POOL_ENV, raising=False)
    assert M.outcome_match_pool_dir() is None
    M.outcome_match_pool_sync(tmp_path, 'deadbeef' * 2, {'kind': 'tool', 'outcome': 'x',
                                                         'do': ['cct tool_.tool_find q']})   # silence
    assert M.outcome_match_pool_load() == {}


def test_pool_keeps_another_projects_row(tmp_path, monkeypatch):
    """Project B forgetting its record must not delete the row project A mirrored under one intent."""
    pool = tmp_path / 'pool'
    monkeypatch.setenv(M.OUTCOME_MATCH_POOL_ENV, str(pool))
    monkeypatch.setattr(M, 'outcome_match_pool_root_allowed', lambda root: True)
    root_a, root_b = tmp_path / 'proj-a', tmp_path / 'proj-b'
    intent = outcome_intent_id('search by meaning')
    record = OutcomeRecord(outcome='Search by meaning', kind='tool',
                           do=['cct tool_.tool_find "<query>"'], queries=['search by meaning'])
    outcome_store_trusted_save(root_a, intent, record)
    outcome_store_trusted_drop(root_b, intent)
    assert (pool / f'{intent}.json').is_file()
    outcome_store_trusted_drop(root_a, intent)
    assert not (pool / f'{intent}.json').exists()


def test_pool_rejects_scratch_sandbox_and_probe_roots(tmp_path, monkeypatch):
    """A /tmp, DSH-temporary, sandbox or probe root neither mirrors into nor reads from the universal pool."""
    pool = tmp_path / 'pool'
    monkeypatch.setenv(M.OUTCOME_MATCH_POOL_ENV, str(pool))
    assert not M.outcome_match_pool_root_allowed('/tmp/c-123/proj')
    assert not M.outcome_match_pool_root_allowed('/home/user/.dsh/tmp/card/proj')
    assert not M.outcome_match_pool_root_allowed('/tmp/clacoto-tests-sandbox-x/project')
    assert not M.outcome_match_pool_root_allowed('/home/user/projects/probe/checkout')
    assert M.outcome_match_pool_root_allowed('/home/user/projects/real')
    root = tmp_path / 'proj'
    intent = outcome_intent_id('search by meaning')
    record = OutcomeRecord(outcome='Search by meaning', kind='tool',
                           do=['cct tool_.tool_find "<query>"'], queries=['search by meaning'])
    assert outcome_store_trusted_save(root, intent, record)
    assert not (pool / f'{intent}.json').exists()                 # scratch project never mirrored
    pool.mkdir(parents=True)
    leaked = OutcomeRecord(outcome='Leaked', kind='tool',
                           do=['cct tool_.tool_find "<query>"'], queries=['leaked need'])
    leak_id = outcome_intent_id('leaked need')
    (pool / f'{leak_id}.json').write_text(json.dumps(
        {'project': '/tmp/leak/proj', 'record': leaked.to_dict()}), encoding='utf-8')
    assert leak_id not in M.outcome_match_pool_load()


def _cos(fake, a: str, b: str) -> float:
    """The fake encoder's own cosine of two texts — a sanity bound, not the edge value itself."""
    va, vb = fake([a, b])
    return sum(x * y for x, y in zip(va, vb))
