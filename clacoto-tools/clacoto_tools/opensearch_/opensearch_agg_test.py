"""Tests of the agg printout: an empty result must be named, the data — as before (no network)."""
import sys

import clacoto_tools.opensearch_.opensearch_ as generic
import clacoto_tools.opensearch_.opensearch_agg as agg_mod
from clacoto_tools.opensearch_.opensearch_ import main
from clacoto_tools.opensearch_.opensearch_agg import opensearch_agg_report, opensearch_agg_rows


def test_report_zero_hits_names_index_and_window(monkeypatch):
    """Zero hits — an explicit row, not silence: "no documents" ≠ "broken query"."""
    monkeypatch.setattr(agg_mod, 'opensearch_search', _search(0))
    [line] = opensearch_agg_report('acme-stage-fpm-*', groups=['severity'],
                                   query='resource.labels.namespace_name:"nonexistent-ns"')
    assert line.startswith('# 0 documents for the query')
    assert 'acme-stage-fpm-*' in line and 'window not set' in line


def test_report_zero_hits_shows_time_window(monkeypatch):
    """The window in the explanation: the query bounds are visible in the same row."""
    monkeypatch.setattr(agg_mod, 'opensearch_search', _search(0))
    [line] = opensearch_agg_report('idx', groups=['severity'],
                                   time_from='2026-12-05T00:00:00Z', time_to='2026-12-05T12:00:00Z')
    assert '2026-12-05T00:00:00Z…2026-12-05T12:00:00Z' in line


def test_report_hits_but_empty_field_says_so(monkeypatch):
    """Hits exist, no buckets — this is a dead grouping field, the row says so right away."""
    monkeypatch.setattr(agg_mod, 'opensearch_search', _search(145))
    [line] = opensearch_agg_report('idx', groups=['severity'])
    assert line == '# 145 documents, but the field severity is empty — the wrong field?'


def test_report_several_empty_fields_listed(monkeypatch):
    """Several fields — all are listed."""
    monkeypatch.setattr(agg_mod, 'opensearch_search', _search(10))
    [line] = opensearch_agg_report('idx', groups=['a', 'b.keyword'])
    assert 'fields a, b.keyword are empty' in line


def test_report_total_bare_int_supported(monkeypatch):
    """The old cluster puts total as a bare number — the counter in the explanation must not crumble."""
    def fake(body, env=None, timeout=90):
        return {'hits': {'total': 7, 'hits': []}, 'aggregations': {'_g0': {'buckets': []}}}
    monkeypatch.setattr(agg_mod, 'opensearch_search', fake)
    [line] = opensearch_agg_report('idx', groups=['f'])
    assert line.startswith('# 7 documents')


def test_report_rows_shape_unchanged(monkeypatch):
    """A non-empty result — the former `count\\tpath` rows (a leaf of the nested chain), without `#` explanations."""
    buckets = [{'key': 'stage', 'doc_count': 5,
                '_g1': {'buckets': [{'key': 'ERROR', 'doc_count': 3}]}}]
    monkeypatch.setattr(agg_mod, 'opensearch_search', _search(5, buckets))
    out = opensearch_agg_report('idx', groups=['env', 'severity'])
    assert out == ['3\tstage\tERROR']


def test_cli_agg_zero_hits_prints_note(monkeypatch, capsys):
    """The CLI binding: `agg … --group …` at zero prints the explanation and exits with code 0, not silence."""
    monkeypatch.setattr(generic, 'opensearch_env', lambda env_file: {'url': 'x'})
    monkeypatch.setattr(agg_mod, 'opensearch_search', _search(0))
    monkeypatch.setattr(sys, 'argv', ['opensearch_', 'agg', 'acme-stage-fpm-*',
                                      'resource.labels.namespace_name:"nonexistent-ns"',
                                      '--group', 'severity'])
    main()
    out = capsys.readouterr().out
    assert '# 0 documents for the query' in out and 'acme-stage-fpm-*' in out


def test_cli_agg_hist_empty_field_says_so(monkeypatch, capsys):
    """CLI with --hist: hits exist, no date buckets — the date field is named."""
    monkeypatch.setattr(generic, 'opensearch_env', lambda env_file: {'url': 'x'})
    monkeypatch.setattr(agg_mod, 'opensearch_search', _search(42, agg_key='_hist'))
    monkeypatch.setattr(sys, 'argv', ['opensearch_', 'agg', 'idx', 'all', '--hist', 'ts'])
    main()
    assert '# 42 documents, but the field ts is empty — the wrong field?' in capsys.readouterr().out


def test_agg_rows_missing_aggregations_block_is_empty():
    """A zero-hit window answers with no `aggregations` block at all — an empty result, not a
    KeyError (the background agg loop crash of 2026-12-04)."""
    assert opensearch_agg_rows({'hits': {'total': {'value': 0}}}, groups=['severity']) == []
    assert opensearch_agg_rows({'hits': {'total': {'value': 0}}}, hist='timestamp') == []


def test_agg_rows_missing_top_node_is_empty():
    """The block is present but the grouping node is not — still an empty result, no KeyError."""
    assert opensearch_agg_rows({'aggregations': {}}, groups=['severity']) == []
    assert opensearch_agg_rows({'aggregations': {'_g0': {}}}, groups=['severity']) == []


def test_report_zero_hits_without_aggregations_block(monkeypatch):
    """The report path over a response that carries no aggregations block: the zero-hit note,
    not a traceback."""
    monkeypatch.setattr(agg_mod, 'opensearch_search', _search(0, agg_key=None))
    [line] = opensearch_agg_report('idx', groups=['severity'])
    assert line.startswith('# 0 documents for the query')


def test_report_zero_hits_single_bound_window_not_doubled(monkeypatch):
    """One open time bound renders with a single ellipsis, not a doubled `now-3m……`."""
    monkeypatch.setattr(agg_mod, 'opensearch_search', _search(0, agg_key=None))
    [line] = opensearch_agg_report('idx', groups=['severity'], time_from='now-3m')
    assert 'now-3m…' in line and 'now-3m……' not in line


def _search(total, buckets=None, agg_key='_g0'):
    """The cluster stand-in: total hits, buckets `buckets`; agg_key=None — without an agg node at all."""
    def fake(body, env=None, timeout=90):
        res = {'hits': {'total': {'value': total, 'relation': 'eq'}, 'hits': []}}
        if agg_key:
            res['aggregations'] = {agg_key: {'buckets': buckets if buckets is not None else []}}
        return res
    return fake
