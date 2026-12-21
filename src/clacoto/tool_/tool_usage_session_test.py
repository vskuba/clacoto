"""tool_usage_session_test: the journal tally by session and the overall split."""
from clacoto.tool_.tool_usage import TOOL_USAGE_SESSION_ENV, tool_usage_log
from clacoto.tool_.tool_usage_session import tool_usage_session_counts


def test_counts_by_session_from_environment(tmp_path, monkeypatch):
    path = tmp_path / 'u.jsonl'
    monkeypatch.delenv('TOOL_USAGE_OFF', raising=False)
    for name in TOOL_USAGE_SESSION_ENV:
        monkeypatch.delenv(name, raising=False)  # "without a session — nobody's" needs a clean console environment
    monkeypatch.setenv('CLAUDE_CODE_SESSION_ID', 's1')
    tool_usage_log('run', 'app', str(path), name='a_.a_x', rc=0, sec=1)
    tool_usage_log('run', 'app', str(path), name='a_.a_x', rc=2, sec=1)
    tool_usage_log('find', 'app', str(path), query='q', hits=[])
    monkeypatch.delenv('CLAUDE_CODE_SESSION_ID', raising=False)
    tool_usage_log('run', 'app', str(path), name='b_.b_y', rc=0, sec=1)  # without a session — nobody's
    path.open('a').write('garbage\n')
    assert tool_usage_session_counts(str(path)) == {
        's1': {'runs': 2, 'finds': 1, 'failed': 1, 'recipes': 0, 'tools': {'a_.a_x': 2},
               'projects': {'app': {'a_.a_x': 2}}}}


def test_missing_journal_is_empty(tmp_path):
    assert tool_usage_session_counts(str(tmp_path / 'absent.jsonl')) == {}


def test_overall_counts_everyone_within_days(tmp_path):
    from clacoto.tool_.tool_usage_session import tool_usage_session_overall
    path = tmp_path / 'u.jsonl'
    path.write_text('\n'.join([
        '{"t": 1, "kind": "run", "name": "old_.old", "rc": 0}',
        '{"t": 9999999999, "kind": "run", "name": "a_.a_x", "rc": 1, "session": "s1"}',
        '{"t": 9999999999, "kind": "run", "name": "a_.a_x", "rc": 0}',
        '{"t": 9999999999, "kind": "run", "name": "b_.b_y", "rc": 0}',
        '{"t": 9999999999, "kind": "find", "query": "q"}']) + '\n')
    assert tool_usage_session_overall(str(path), days=7) == {
        'runs': 3, 'finds': 1, 'failed': 1, 'recipes': 0, 'tools': {'a_.a_x': 2, 'b_.b_y': 1},
        'projects': {'?': {'a_.a_x': 2, 'b_.b_y': 1}}, 'days': 7}


def test_projects_split_shared_layer_last(tmp_path, monkeypatch):
    """The hint: the project's tools on top, the shared layer's (`clacoto`) — below."""
    import json as _json
    from clacoto.tool_.tool_usage_session import tool_usage_session_counts
    journal = tmp_path / 'usage.jsonl'
    rows = [{'t': 1, 'kind': 'run', 'project': 'clacoto', 'name': 'clacoto_tools.web_.web_shot', 'session': 's'}] * 3 + \
           [{'t': 1, 'kind': 'run', 'project': 'app', 'name': 'db_.db_query', 'session': 's'}]
    journal.write_text(''.join(_json.dumps(row) + '\n' for row in rows))
    item = tool_usage_session_counts(str(journal))['s']
    assert list(item['projects']) == ['app', 'clacoto']
    assert item['projects']['clacoto'] == {'clacoto_tools.web_.web_shot': 3} and item['runs'] == 4


def test_recipe_records_count_into_recipes_not_tools(tmp_path, monkeypatch):
    """A shown recipe is «℞»; it does not enter runs, finds and the tool top.

    Two recipes shown in one answer — two records, +2. Records of the former kinds
    (`run`/`find`) are counted exactly as before: the «⚒» column does not drift from the new records.
    """
    journal = tmp_path / 'usage.jsonl'
    monkeypatch.delenv('TOOL_USAGE_OFF', raising=False)
    monkeypatch.setenv('CLAUDE_CODE_SESSION_ID', 's1')
    tool_usage_log('run', 'app', str(journal), name='a_.a_x', rc=0, sec=1)
    tool_usage_log('find', 'app', str(journal), query='q', hits=[])
    tool_usage_log('recipe', 'app', str(journal), recipe='tool_.chain:chain', root='/clacoto')
    tool_usage_log('recipe', 'app', str(journal), recipe='db_.chain:dump', root='/clacoto')
    item = tool_usage_session_counts(str(journal))['s1']
    assert item['runs'] == 1 and item['finds'] == 1 and item['failed'] == 0
    assert item['recipes'] == 2
    assert item['tools'] == {'a_.a_x': 1} and item['projects'] == {'app': {'a_.a_x': 1}}


def test_recipe_records_without_session_are_nobody(tmp_path):
    """A recipe without a session number is nobody's, like a run from a manual terminal."""
    import json as _json
    from clacoto.tool_.tool_usage_session import tool_usage_session_counts
    journal = tmp_path / 'usage.jsonl'
    journal.write_text(_json.dumps({'t': 1, 'kind': 'recipe', 'project': 'app',
                                    'recipe': 'x', 'root': '/'}) + '\n')
    assert tool_usage_session_counts(str(journal)) == {}


def test_service_modules_are_not_runs(tmp_path):
    """Service modules of search and diagnostics are not runs: diagnostics is not work with tools,
    and the finding is already counted in `finds` (the search writes the journal itself). Old records
    are cleaned by the same rule."""
    import json as _json
    from clacoto.tool_.tool_usage_session import tool_usage_session_counts
    journal = tmp_path / 'usage.jsonl'
    rows = [{'t': 1, 'kind': 'run', 'name': name, 'session': 's1', 'project': 'clacoto'}
            for name in ('clacoto.tool_.tool_usage', 'clacoto.tool_.tool_usage_bash', 'clacoto.tool_.tool_usage_session',
                         'clacoto.tool_.tool_find', 'clacoto.tool_.recipe.tool_recipe_store')] + \
           [{'t': 1, 'kind': 'run', 'name': 'clacoto_tools.web_.web_shot', 'session': 's1', 'project': 'clacoto'},
            {'t': 1, 'kind': 'find', 'query': 'q', 'session': 's1', 'project': 'clacoto'}]
    journal.write_text(''.join(_json.dumps(row) + '\n' for row in rows))
    item = tool_usage_session_counts(str(journal))['s1']
    assert item['runs'] == 1 and item['finds'] == 1 and item['failed'] == 0
    assert item['tools'] == {'clacoto_tools.web_.web_shot': 1} and item['projects'] == {'clacoto': {'clacoto_tools.web_.web_shot': 1}}


# ————— the counts cache: the unchanged journal is not read twice —————

def test_counts_cached_while_journal_mtime_and_size_stay(tmp_path, monkeypatch):
    """The panel asks for the counts on every table build (~2 s): an unchanged journal is answered
    from the cache, the tail is not read and parsed again."""
    import clacoto.tool_.tool_usage_session as us
    journal = tmp_path / 'usage.jsonl'
    journal.write_text('{"t": 1, "kind": "run", "name": "a_.a_x", "rc": 0, "session": "s1"}\n')
    reads = []
    real_tail = us._tool_usage_session_tail
    monkeypatch.setattr(us, '_tool_usage_session_tail', lambda path: reads.append(path) or real_tail(path))
    first = us.tool_usage_session_counts(str(journal))
    second = us.tool_usage_session_counts(str(journal))
    assert first == second == {'s1': {'runs': 1, 'finds': 0, 'failed': 0, 'recipes': 0,
                                      'tools': {'a_.a_x': 1}, 'projects': {'?': {'a_.a_x': 1}}}}
    assert len(reads) == 1, 'the unchanged journal is counted once, not per call'


def test_counts_recounted_after_the_journal_grows(tmp_path, monkeypatch):
    """An append changes the size (and mtime): the next call counts again and sees the new record."""
    import clacoto.tool_.tool_usage_session as us
    journal = tmp_path / 'usage.jsonl'
    journal.write_text('{"t": 1, "kind": "run", "name": "a_.a_x", "rc": 0, "session": "s1"}\n')
    assert us.tool_usage_session_counts(str(journal))['s1']['runs'] == 1
    with journal.open('a') as handle:
        handle.write('{"t": 2, "kind": "find", "query": "q", "session": "s1"}\n')
    assert us.tool_usage_session_counts(str(journal))['s1']['finds'] == 1


def test_counts_of_missing_journal_are_empty_and_not_cached(tmp_path):
    """No file — an empty answer; when the file appears the count sees it (nothing was cached)."""
    import clacoto.tool_.tool_usage_session as us
    journal = tmp_path / 'usage.jsonl'
    assert us.tool_usage_session_counts(str(journal)) == {}
    journal.write_text('{"t": 1, "kind": "run", "name": "a_.a_x", "rc": 0, "session": "s1"}\n')
    assert us.tool_usage_session_counts(str(journal))['s1']['runs'] == 1


# ————— the reader cutover: the unified journal tail and its cache key —————

def test_counts_cache_keys_on_journal_live_segment(tmp_path, monkeypatch):
    """The cutover cache keys on the unified journal's live segment `(mtime_ns, size)`: a
    journal-only append (the legacy fallback file unchanged) invalidates the cache, and the
    recount sees the new event."""
    import clacoto.tool_.tool_usage_session as us
    from clacoto.clacoto.clacoto_journal import clacoto_journal_append
    monkeypatch.delenv('TOOL_USAGE_OFF', raising=False)
    usage = tmp_path / 'usage.jsonl'
    monkeypatch.setenv('TOOL_USAGE_FILE', str(usage))
    monkeypatch.setenv('CLACOTO_JOURNAL_FILE', str(tmp_path / 'events.jsonl'))
    assert tool_usage_log('run', 'app', str(usage), name='a_.a_x', rc=0, session='s1')
    assert us.tool_usage_session_counts()['s1']['runs'] == 1
    reads = []
    real_tail = us._tool_usage_session_tail
    monkeypatch.setattr(us, '_tool_usage_session_tail', lambda path: reads.append(path) or real_tail(path))
    assert us.tool_usage_session_counts()['s1']['runs'] == 1
    assert reads == []                                  # cached on the live segment stamp
    clacoto_journal_append(kind='tool.find', payload={'query': 'q', 'hits': []}, session='s1', project='app')
    counts = us.tool_usage_session_counts()             # the journal grew, the legacy file did not
    assert counts['s1']['finds'] == 1 and len(reads) == 1


def test_counts_tail_spans_rotated_segments_and_legacy_history(tmp_path, monkeypatch):
    """The tail reads the unified journal across rotated segments plus the legacy fallback
    history: a session from a rotated segment, one from the live segment, and a pre-journal
    legacy row all count; the dual-written pairs are not doubled."""
    import json as _json
    import time as _time
    import clacoto.tool_.tool_usage_session as us
    from clacoto.clacoto.clacoto_journal import clacoto_journal_rotate
    monkeypatch.delenv('TOOL_USAGE_OFF', raising=False)
    usage = tmp_path / 'usage.jsonl'
    events = tmp_path / 'events.jsonl'
    monkeypatch.setenv('TOOL_USAGE_FILE', str(usage))
    monkeypatch.setenv('CLACOTO_JOURNAL_FILE', str(events))
    now = _time.time()
    usage.write_text(_json.dumps({'t': int(now - 86400), 'kind': 'run', 'project': 'app',
                                  'name': 'old_.old_x', 'rc': 0, 'session': 's0'}) + '\n')
    assert tool_usage_log('run', 'app', str(usage), name='a_.a_x', rc=0, session='s1')
    clacoto_journal_rotate(path=str(events), max_bytes=0)     # move the live segment aside
    assert tool_usage_log('run', 'app', str(usage), name='b_.b_y', rc=0, session='s2')
    counts = us.tool_usage_session_counts()
    assert counts['s0']['runs'] == 1 and counts['s1']['runs'] == 1 and counts['s2']['runs'] == 1
