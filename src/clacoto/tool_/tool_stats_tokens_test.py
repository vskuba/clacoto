"""Tests for the transcript token collector: counts only, dedup, the mtime/size cache, incremental
reads, the per-day buckets and the hook overhead share."""
import json
import os
from datetime import datetime, timezone

import pytest

from clacoto.tool_ import tool_stats_tokens as T
from clacoto.tool_.tool_stable_test_clock import tool_stable_test_clock_now

NOW = tool_stable_test_clock_now()


@pytest.fixture
def transcripts(tmp_path, monkeypatch):
    """Point the transcript index at a temp projects tree; return a writer for one session file."""
    root = tmp_path / 'projects'
    monkeypatch.setattr('clacoto.claude_.session.claude_session_transcript.CLAUDE_SESSION_TRANSCRIPT_ROOT',
                        str(root))
    folder = root / '-home-user-proj'
    folder.mkdir(parents=True)

    def write(sid, rows):
        path = folder / (sid + '.jsonl')
        with open(path, 'w', encoding='utf-8') as out:
            for row in rows:
                out.write(json.dumps(row) + '\n')
        # Stamp the mtime with the stable clock: the collector's wall span is `mtime - first entry`
        # and the entries sit before NOW, so a raw-clock mtime from a run before noon would make the
        # span negative (clamped to zero) and the `span_ms > 0` assertions fail.
        os.utime(path, (NOW, NOW))
        return str(path)

    return write


def test_collect_counts_and_dedup(transcripts, tmp_path):
    """Only assistant usage rows count; a reply's duplicate lines dedup by message.id; counts only."""
    path = transcripts('sess-a', [
        {'type': 'last-prompt', 'prompt': 'secret prompt text'},
        {'type': 'user', 'timestamp': _ts(NOW - 7200), 'cwd': '/home/user/proj',
         'message': {'content': 'secret answer text'}},
        _assistant('m1', 100, 20, 5000, 300, NOW - 7000),
        _assistant('m1', 100, 20, 5000, 300, NOW - 7000),  # duplicate reply line
        _assistant('m2', 50, 10, 6000, 0, NOW - 3600),
    ])
    cache = str(tmp_path / 'cache.json')
    res = T.tool_stats_tokens_collect(since=NOW - 86400, cache_path=cache)
    info = res['sess-a']
    assert info['total'] == 11480           # m1 once + m2: 150/30/11000/300
    assert info['project'] == 'proj'
    day = datetime.fromtimestamp(NOW - 7000).strftime('%Y-%m-%d')
    assert info['days'][day] == [150, 30, 11000, 300]
    assert info['span_ms'] > 0
    blob = json.dumps(res)
    assert 'secret prompt text' not in blob and 'secret answer text' not in blob


def test_cache_hit_and_incremental(transcripts, tmp_path):
    """An unchanged file is served from the cache; a grown file is read from the last offset."""
    path = transcripts('sess-b', [_assistant('m1', 10, 5, 100, 0, NOW - 3600)])
    cache = str(tmp_path / 'cache.json')
    first = T.tool_stats_tokens_collect(since=NOW - 86400, cache_path=cache)
    assert first['sess-b']['total'] == 115
    assert os.path.exists(cache)
    again = T.tool_stats_tokens_collect(since=NOW - 86400, cache_path=cache)
    assert again['sess-b']['total'] == 115      # cache hit, same counts
    with open(path, 'a', encoding='utf-8') as out:
        out.write(json.dumps(_assistant('m2', 1, 2, 300, 0, NOW - 600)) + '\n')
    os.utime(path, (NOW, NOW))
    grown = T.tool_stats_tokens_collect(since=NOW - 86400, cache_path=cache)
    assert grown['sess-b']['total'] == 115 + 303


def test_shrunk_file_recounts(transcripts, tmp_path):
    """A replaced or shrunk transcript is recounted from zero, not read past its new end."""
    path = transcripts('sess-c', [_assistant('m1', 10, 5, 100, 0, NOW - 3600),
                                  _assistant('m2', 10, 5, 100, 0, NOW - 1800)])
    cache = str(tmp_path / 'cache.json')
    assert T.tool_stats_tokens_collect(since=NOW - 86400, cache_path=cache)['sess-c']['total'] == 230
    transcripts('sess-c', [_assistant('m9', 1, 1, 1, 0, NOW - 600)])  # shorter, new content
    os.utime(path, (NOW, NOW))
    assert T.tool_stats_tokens_collect(since=NOW - 86400, cache_path=cache)['sess-c']['total'] == 3


def test_window_skips_old_files(transcripts, tmp_path):
    """A transcript with no write since the window start is skipped entirely."""
    path = transcripts('sess-old', [_assistant('m1', 10, 5, 100, 0, NOW - 86400 * 30)])
    os.utime(path, (NOW - 86400 * 30, NOW - 86400 * 30))
    cache = str(tmp_path / 'cache.json')
    res = T.tool_stats_tokens_collect(since=NOW - 86400 * 7, cache_path=cache)
    assert 'sess-old' not in res


def test_zero_token_session_skipped(transcripts, tmp_path):
    """A session whose usage rows all count zero carries nothing and is left out."""
    transcripts('sess-zero', [_assistant('m1', 0, 0, 0, 0, NOW - 3600)])
    transcripts('sess-real', [_assistant('m2', 10, 5, 100, 0, NOW - 3600)])
    cache = str(tmp_path / 'cache.json')
    res = T.tool_stats_tokens_collect(since=NOW - 86400, cache_path=cache)
    assert 'sess-zero' not in res and 'sess-real' in res


def test_buckets_and_overhead_share(transcripts, tmp_path):
    """The four counts and tokens_total are additive; hook_ms pairs with the span spread by tokens."""
    transcripts('sess-d', [_assistant('m1', 100, 20, 5000, 300, NOW - 7000),
                           _assistant('m2', 50, 10, 6000, 0, NOW - 3600)])
    cache = str(tmp_path / 'cache.json')
    tokens = T.tool_stats_tokens_collect(since=NOW - 86400, cache_path=cache)
    data, items = {}, {}
    hooks = [{'session': 'sess-d', 't': NOW - 3600, 'payload': {'total_ms': 25.0}},
             {'session': 'sess-d', 't': NOW - 7000, 'payload': {'total_ms': 15.0}}]
    T.tool_stats_tokens_buckets(tokens, hooks, data, items)
    tot = {}
    for by_proj in data.values():
        for bucket in by_proj.values():
            for key, value in bucket.items():
                if key != 'session_tokens':
                    tot[key] = tot.get(key, 0) + value
    assert tot['tokens_total'] == 11480
    assert tot['tokens_input'] == 150 and tot['tokens_output'] == 30
    assert tot['tokens_cache_read'] == 11000 and tot['tokens_cache_creation'] == 300
    assert abs(tot['hook_ms'] - 40.0) < 1e-6
    assert abs(tot['span_ms'] - tokens['sess-d']['span_ms']) < 1.0
    assert 'sess-d' in items['session_tokens']
    assert items['session_tokens']['sess-d']['short'] == 'sess-d'[:8]   # the short label for the page


def test_empty_tree_returns_empty(tmp_path, monkeypatch):
    """No transcripts — an empty result and no cache file written."""
    monkeypatch.setattr('clacoto.claude_.session.claude_session_transcript.CLAUDE_SESSION_TRANSCRIPT_ROOT',
                        str(tmp_path / 'absent'))
    cache = str(tmp_path / 'cache.json')
    assert T.tool_stats_tokens_collect(since=NOW - 86400, cache_path=cache) == {}
    assert not os.path.exists(cache)


def _ts(epoch):
    return datetime.fromtimestamp(epoch, timezone.utc).strftime('%Y-%m-%dT%H:%M:%S.000Z')


def _assistant(mid, tin, tout, tread, twrite, epoch, cwd='/home/user/proj'):
    return {'type': 'assistant', 'timestamp': _ts(epoch), 'cwd': cwd,
            'message': {'id': mid, 'usage': {'input_tokens': tin, 'output_tokens': tout,
                        'cache_read_input_tokens': tread, 'cache_creation_input_tokens': twrite}}}
