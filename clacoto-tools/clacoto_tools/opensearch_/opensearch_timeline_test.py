"""Tests of the opensearch_timeline feed and the query string parsing of opensearch_filters (no network)."""
import pytest

from clacoto_tools.opensearch_.opensearch_ import opensearch_filters
from clacoto_tools.opensearch_.opensearch_timeline import opensearch_timeline_format, opensearch_timeline_rows

POD = 'app-daemon-consumer.check-statusmxzhf'


def test_opensearch_filters_lucene_string_becomes_query_string():
    """A non-JSON string goes into query_string, not down the JSON parsing."""
    parts = opensearch_filters('jsonPayload.message:*nack*')
    assert parts == [{'query_string': {'query': 'jsonPayload.message:*nack*'}}]


def test_opensearch_filters_all_and_json_kept():
    """all/* — match_all, the JSON clause — as is."""
    assert opensearch_filters('*') == [{'match_all': {}}]
    assert opensearch_filters('{"term": {"a": 1}}') == [{'term': {'a': 1}}]


def test_opensearch_filters_broken_json_fails_loudly():
    """A string with `{`, but broken — an error, not a quiet query_string."""
    with pytest.raises(SystemExit):
        opensearch_filters('{"bad')


def test_opensearch_timeline_rows_hides_sql_keeps_rollback():
    """The DEBUG SQL noise is hidden, Rolling back — the error trace — is left."""
    rows = opensearch_timeline_rows([
        _hit('2026-11-17T12:12:02.682000+00:00', 'Executing statement: UPDATE orders', 'DEBUG'),
        _hit('2026-11-17T12:12:02.683000+00:00', 'Beginning transaction', 'DEBUG'),
        _hit('2026-11-17T12:12:02.719000+00:00', 'Rolling back transaction', 'DEBUG'),
    ])
    assert [r['message'] for r in rows] == ['Rolling back transaction']


def test_opensearch_timeline_rows_sql_flag_shows_everything():
    """--sql returns the DEBUG SQL."""
    rows = opensearch_timeline_rows([_hit('t1', 'Executing statement: SELECT 1', 'DEBUG')], sql=True)
    assert len(rows) == 1


def test_opensearch_timeline_rows_merges_duplicated_records():
    """Two records with the same time and text (different insertId) — one row."""
    hit = _hit('2026-11-17T12:12:02.493897+00:00', 'Trace created')
    assert len(opensearch_timeline_rows([hit, dict(hit)])) == 1


def test_opensearch_timeline_rows_stderr_and_not_info():
    """The stderr trace is visible with the level '-', --not-info throws out INFO, but not stderr."""
    rows = opensearch_timeline_rows([
        _hit('t1', 'Start check status', 'INFO'),
        _hit('t2', 'Gateway check status returned status error', 'NOTICE'),
        _hit('t3', text='  The EntityManager is closed.  '),
        _hit('t4', text='   '),
    ], not_info=True)
    assert [(r['level'], r['message']) for r in rows] == [
        ('NOTICE', 'Gateway check status returned status error'),
        ('-', 'The EntityManager is closed.')]


def test_opensearch_timeline_format_clock_and_pod_tail():
    """The row: the clock to milliseconds, the pod tail, the message in one row."""
    row = opensearch_timeline_rows([_hit('2026-11-17T12:12:02.719000+00:00', 'a\nb', 'DEBUG')],
                                   sql=True)[0]
    assert opensearch_timeline_format(row) == '12:12:02.719  mxzhf  DEBUG    a b'


def _hit(ts, message=None, level='INFO', text=None):
    """A hit in the opensearch_hits shape: jsonPayload, or the stderr textPayload."""
    src = {'resource': {'labels': {'pod_name': POD}}, 'timestamp': ts}
    if text is not None:
        src['textPayload'] = text
    else:
        src['jsonPayload'] = {'logLevel': level, 'message': message}
    return {'ts': ts, '_source': src}
