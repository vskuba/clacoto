"""Tests for the read-only search-outcome classifier: the run window, the transcript categories,
the next-find/gap cut, privacy (categories only) and the mtime/size parse cache."""
import json
import os
from datetime import datetime, timezone

import pytest

from clacoto.tool_ import tool_find_outcome as O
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
        return str(path)

    return write


def test_found_tool_used(tmp_path):
    """A run of a found hit inside the window → used, naming the tool that ran."""
    find = _find('tool statistics', ['clacoto.tool_.tool_stats'], NOW - 3600)
    res = _one([find, _run('clacoto.tool_.tool_stats', NOW - 3500)], tmp_path)
    assert res[id(find)] == {'kind': 'used', 'found': 'clacoto.tool_.tool_stats',
                             'used': 'tool_.tool_stats'}


def test_other_tool_is_inferred_miss(tmp_path):
    """A different tool of the SAME namespace ran within 5 min → other (inferred): found X, used Y."""
    find = _find('send callback', ['clacoto.provider_.provider_callback'], NOW - 3600)
    res = _one([find, _run('clacoto.provider_.provider_list', NOW - 3500)], tmp_path)
    assert res[id(find)] == {'kind': 'other', 'found': 'clacoto.provider_.provider_callback',
                             'used': 'provider_.provider_list', 'how': 'nothing'}


def test_other_affinity_via_top3_hits(tmp_path):
    """Affinity also holds when the different tool shares a namespace with a top-3 hit (not the top)."""
    find = _find('q', ['clacoto.whatsapp_.whatsapp_send', 'clacoto.db_.db_query'], NOW - 3600)
    res = _one([find, _run('clacoto.db_.db_remote', NOW - 3500)], tmp_path)
    assert res[id(find)]['kind'] == 'other'      # db_ matches the second hit's namespace


def test_different_namespace_is_unclear(tmp_path):
    """A different tool of ANOTHER namespace ran soon → unclear (grey), not a ranking miss."""
    find = _find('send callback', ['clacoto.provider_.provider_callback'], NOW - 3600)
    res = _one([find, _run('clacoto.whatsapp_.whatsapp_send', NOW - 3500)], tmp_path)
    assert res[id(find)] == {'kind': 'unclear', 'found': 'clacoto.provider_.provider_callback',
                             'used': '', 'how': 'nothing'}


def test_a_run_of_a_neighbour_step_is_not_the_outcome_of_this_one(tmp_path):
    """Steps of one call: a run offered to one step is not laid at the door of another; nor do they cut a window."""
    call = {'chain_id': 'c1'}
    pdf = {**_find('build a pdf report', ['pdf_.pdf_report'], 100.0), **call}
    jira = {**_find('comment a task', ['jira_.jira_api'], 100.0002), **call}
    run = _run('clacoto_tools.jira_.jira_api', 103.0)
    res = _one([pdf, jira, run], tmp_path)
    assert res[id(pdf)] == {'kind': 'unclear', 'found': 'pdf_.pdf_report', 'used': '', 'how': 'nothing'}
    assert res[id(jira)]['kind'] == 'used' and res[id(jira)]['used'] == 'jira_.jira_api'
    guess = _run('pdf_.pdf_other', 110.0)      # after a neighbour's run the next one is only a guess
    assert _one([pdf, jira, run, guess], tmp_path)[id(pdf)] == {'kind': 'unclear', 'found': 'pdf_.pdf_report', 'used': '', 'how': 'nothing'}
    late = _run('pdf_.pdf_report', 130.0)
    assert _one([pdf, jira, run, late], tmp_path)[id(pdf)]['used'] == 'pdf_.pdf_report'


def test_late_different_tool_is_unclear(tmp_path):
    """A same-namespace different tool ran AFTER 5 min (but inside the 15-min gap) → unclear."""
    find = _find('q', ['clacoto.tool_.tool_stats'], NOW - 3600)
    late = _run('clacoto.tool_.tool_usage', NOW - 3600 + O.TOOL_FIND_OUTCOME_OTHER_MIN * 60 + 30)
    assert _one([find, late], tmp_path)[id(find)]['kind'] == 'unclear'
    soon = _run('clacoto.tool_.tool_usage', NOW - 3600 + O.TOOL_FIND_OUTCOME_OTHER_MIN * 60 - 30)
    assert _one([find, soon], tmp_path)[id(find)]['kind'] == 'other'


def test_transcript_categories(transcripts, tmp_path):
    """No tool ran → the transcript's next actions classify the outcome, one category per kind."""
    from clacoto_tools.config_.config_setting import config_setting_set
    config_setting_set({'retro.channels': [
        {'name': 'toy', 'tool': 'Bash', 'out': '^toytask (new|ask)',
         'in': '^toytask (wait|answer)'}]})
    cases = [
        ([_use('Edit', NOW - 3500)], 'own_code'),
        ([_use('Write', NOW - 3500)], 'own_code'),
        ([_use('Bash', NOW - 3500, {'command': 'git status'})], 'shell'),
        ([_use('WebFetch', NOW - 3500)], 'web'),
        ([_use('WebSearch', NOW - 3500)], 'web'),
        ([_use('Agent', NOW - 3500)], 'subagent'),
        ([_use('Task', NOW - 3500)], 'subagent'),
        ([_use('Bash', NOW - 3500, {'command': 'toytask new'})], 'subagent'),
        # IN-only: the card's status looked at, work not handed to a card — no outcome.
        ([_use('Bash', NOW - 3500, {'command': 'toytask wait'})], 'nothing'),
        ([_text(NOW - 3500)], 'answer'),
        ([], 'nothing'),
    ]
    for rows, kind in cases:
        transcripts('s1', rows)
        find = _find('q', ['clacoto.tool_.tool_stats'], NOW - 3600)
        res = _one([find], tmp_path)
        assert res[id(find)]['kind'] == kind, (rows, kind)


def test_category_priority(transcripts, tmp_path):
    """When several actions follow, the solving priority wins: code over shell over web over agent."""
    transcripts('s1', [_use('Bash', NOW - 3500, {'command': 'ls'}),
                       _use('WebFetch', NOW - 3400), _use('Edit', NOW - 3300)])
    find = _find('q', ['clacoto.tool_.tool_stats'], NOW - 3600)
    assert _one([find], tmp_path)[id(find)]['kind'] == 'own_code'


def test_an_unlinked_run_still_tells_what_the_agent_did(transcripts, tmp_path):
    """A run of another tool leaves the need open, and `how` names the work of the agent itself."""
    transcripts('s1', [_use('Edit', NOW - 3400)])
    find = _find('send callback', ['clacoto.provider_.provider_callback'], NOW - 3600)
    far = _one([find, _run('clacoto.whatsapp_.whatsapp_send', NOW - 3500)], tmp_path)[id(find)]
    assert (far['kind'], far['how']) == ('unclear', 'own_code')
    near = _one([find, _run('clacoto.provider_.provider_list', NOW - 3500)], tmp_path)[id(find)]
    assert (near['kind'], near['how']) == ('other', 'own_code')


def test_cct_bash_is_not_shell(transcripts, tmp_path):
    """A Bash through cct/clacoto is a tool run (journaled elsewhere), not shell work."""
    transcripts('s1', [_use('Bash', NOW - 3500, {'command': 'cct tool_.tool_stats'})])
    find = _find('q', ['clacoto.tool_.tool_stats'], NOW - 3600)
    assert _one([find], tmp_path)[id(find)]['kind'] == 'nothing'


def test_window_cut_at_next_find(tmp_path):
    """A run after the NEXT find of the session belongs to that find, not this one."""
    first = _find('first', ['clacoto.tool_.tool_stats'], NOW - 3600)
    second = _find('second', ['clacoto.tool_.tool_usage'], NOW - 3000)
    run = _run('clacoto.tool_.tool_usage', NOW - 2900)   # after the second find, a hit of it
    res = _one([first, second, run], tmp_path)
    assert res[id(first)]['kind'] == 'nothing'
    assert res[id(second)]['kind'] == 'used'


def test_a_found_tool_counts_for_an_hour_and_another_one_for_the_gap(tmp_path):
    """A build may stand between a search and its tool; a late run of another tool says nothing."""
    find = _find('q', ['clacoto.tool_.tool_stats'], NOW - 7200)
    late = NOW - 7200 + O.TOOL_FIND_OUTCOME_GAP_MIN * 60 + 60
    found = _one([find, _run('clacoto.tool_.tool_stats', late)], tmp_path)[id(find)]
    assert (found['kind'], found['used']) == ('used', 'tool_.tool_stats')
    assert _one([find, _run('clacoto.tool_.tool_usage', late)], tmp_path)[id(find)]['kind'] == 'nothing'
    too_late = NOW - 7200 + O.TOOL_FIND_OUTCOME_FOUND_MIN * 60 + 60
    assert _one([find, _run('clacoto.tool_.tool_stats', too_late)], tmp_path)[id(find)]['kind'] == 'nothing'
    other = _find('next', ['clacoto.web_.web_shot'], late - 30)
    assert _one([find, other, _run('clacoto.tool_.tool_stats', late)], tmp_path)[id(find)]['kind'] == 'nothing'


def test_privacy_categories_only(transcripts, tmp_path):
    """Neither the result nor the parse cache carries a command body or a transcript text."""
    transcripts('s1', [_use('Bash', NOW - 3500, {'command': 'echo SECRET_TOKEN_123'}),
                       _text(NOW - 3400, 'secret answer text')])
    find = _find('q', [], NOW - 3600)
    cache = str(tmp_path / 'outcomes.json')
    res = O.tool_find_outcome_collect([find], cache_path=cache)
    blob = json.dumps(res) + open(cache, encoding='utf-8').read()
    assert 'SECRET_TOKEN_123' not in blob and 'secret answer text' not in blob
    assert res[id(find)]['kind'] == 'shell'


def test_cache_hit_reuses_unchanged(transcripts, tmp_path):
    """An unchanged transcript is served from the parse cache; a changed one is re-read."""
    path = transcripts('s1', [_use('Edit', NOW - 3500)])
    cache = str(tmp_path / 'outcomes.json')
    find = _find('q', [], NOW - 3600)
    first = O.tool_find_outcome_collect([find], cache_path=cache)
    assert first[id(find)]['kind'] == 'own_code'
    assert os.path.exists(cache)
    again = O.tool_find_outcome_collect([find], cache_path=cache)
    assert again[id(find)]['kind'] == 'own_code'
    transcripts('s1', [_use('WebFetch', NOW - 3500)])      # replaced content
    os.utime(path, (NOW, NOW))
    changed = O.tool_find_outcome_collect([find], cache_path=cache)
    assert changed[id(find)]['kind'] == 'web'


def test_cache_incremental_append_reads_new_lines_only(transcripts, tmp_path, monkeypatch):
    """An append updates the cached offset and merges new actions without re-reading old bytes."""
    path = transcripts('s1', [_use('Edit', NOW - 3500)])
    cache = str(tmp_path / 'outcomes.json')
    find = _find('q', [], NOW - 3600)
    first = O.tool_find_outcome_collect([find], cache_path=cache)
    assert first[id(find)]['kind'] == 'own_code'
    before = json.loads(open(cache, encoding='utf-8').read())[path]
    assert before['v'] == 3 and before['offset'] == os.path.getsize(path)
    starts = []
    real_scan = O._outcome_scan

    def _scan(path_arg, start, prior, limit=0):
        starts.append(start)
        return real_scan(path_arg, start, prior, limit)

    monkeypatch.setattr(O, '_outcome_scan', _scan)
    with open(path, 'ab') as out:
        out.write((json.dumps(_use('WebFetch', NOW - 3400)) + '\n').encode('utf-8'))
    os.utime(path, (NOW + 1, NOW + 1))
    changed = O.tool_find_outcome_collect([find], cache_path=cache)
    assert changed[id(find)]['kind'] == 'own_code'      # the old Edit still wins over the Web
    assert starts == [before['offset']]                   # only the appended bytes were scanned
    after = json.loads(open(cache, encoding='utf-8').read())[path]
    assert after['offset'] == os.path.getsize(path)
    assert len(after['actions']) == 2


def test_a_stopped_reader_continues_from_the_last_slice(transcripts, tmp_path, monkeypatch):
    """A reader cut by the time ceiling keeps the slices it read; the next one never starts from byte zero."""
    path = tmp_path / 'long.jsonl'
    path.write_text(''.join(json.dumps(_use('Edit', 1000 + one)) + '\n' for one in range(40)), encoding='utf-8')
    cache = str(tmp_path / 'slices.json')
    monkeypatch.setattr(O, 'TOOL_FIND_OUTCOME_SLICE_BYTES', path.stat().st_size // 4)
    real, starts = O._outcome_scan, []

    class Cut(BaseException):
        """The ceiling of the dispatcher."""

    def scan(where, start, prior, limit=0):
        starts.append(start)
        if len(starts) == 3:
            raise Cut
        return real(where, start, prior, limit)

    monkeypatch.setattr(O, '_outcome_scan', scan)
    with pytest.raises(Cut):
        O._outcome_cached_state({}, str(path), cache)
    state = O._outcome_cached_state(O._outcome_cache_load(cache), str(path), cache)
    assert starts[3] == starts[2] > starts[1] > starts[0] == 0
    assert len(state['actions']) == len(state['tool_lines']) == 40 and state['offset'] == path.stat().st_size
    O._outcome_cached_state(O._outcome_cache_load(cache), str(path), cache)
    assert len(starts) == 6                                    # a finished transcript is not read again


def test_cache_rewrite_falls_back_to_a_full_read(transcripts, tmp_path):
    """A replaced transcript (shorter or with changed bytes) is read from byte zero."""
    path = transcripts('s1', [_use('Edit', NOW - 3500), _use('Bash', NOW - 3400, {'command': 'ls'})])
    cache = str(tmp_path / 'outcomes.json')
    find = _find('q', [], NOW - 3600)
    assert O.tool_find_outcome_collect([find], cache_path=cache)[id(find)]['kind'] == 'own_code'
    transcripts('s1', [_use('WebFetch', NOW - 3500)])      # truncated replacement
    os.utime(path, (NOW + 1, NOW + 1))
    assert O.tool_find_outcome_collect([find], cache_path=cache)[id(find)]['kind'] == 'web'
    record = json.loads(open(cache, encoding='utf-8').read())[path]
    assert record['offset'] == os.path.getsize(path)
    assert record['actions'] == [[NOW - 3500, 'web']]


def test_cache_partial_line_waits_for_its_completion(transcripts, tmp_path):
    """A trailing line without a newline is not consumed until the append completes it."""
    path = transcripts('s1', [_use('Edit', NOW - 3500)])
    cache = str(tmp_path / 'outcomes.json')
    find = _find('q', [], NOW - 3600)
    assert O.tool_find_outcome_collect([find], cache_path=cache)[id(find)]['kind'] == 'own_code'
    second = json.dumps(_use('WebFetch', NOW - 3400)) + '\n'
    cut = len(second) // 2
    with open(path, 'ab') as out:
        out.write(second[:cut].encode('utf-8'))
    first_read = O.tool_find_outcome_collect([find], cache_path=cache)
    assert first_read[id(find)]['kind'] == 'own_code'
    record = json.loads(open(cache, encoding='utf-8').read())[path]
    assert record['offset'] == os.path.getsize(path) - cut   # the partial line is not consumed
    assert len(record['actions']) == 1
    with open(path, 'ab') as out:
        out.write(second[cut:].encode('utf-8'))
    completed = O.tool_find_outcome_collect([find], cache_path=cache)
    assert completed[id(find)]['kind'] == 'own_code'
    final = json.loads(open(cache, encoding='utf-8').read())[path]
    assert final['offset'] == os.path.getsize(path)
    assert len(final['actions']) == 2


def test_no_finds_empty(tmp_path):
    """No find events — an empty map and no cache file written."""
    cache = str(tmp_path / 'outcomes.json')
    assert O.tool_find_outcome_collect([_run('clacoto.tool_.tool_stats', NOW)], cache_path=cache) == {}
    assert not os.path.exists(cache)


def test_zero_hit_find_unclear(tmp_path):
    """A zero-result search has no found tool and no hits → no affinity → a tool run is unclear, not a miss."""
    find = _find('nothing here', [], NOW - 3600)
    res = _one([find, _run('clacoto.tool_.tool_usage', NOW - 3500)], tmp_path)
    assert res[id(find)] == {'kind': 'unclear', 'found': '', 'used': '', 'how': 'nothing'}


def test_actions_window_and_inputs(transcripts, tmp_path):
    """The window-actions reader returns the end and the tool_use (name, input) inside the window."""
    transcripts('s1', [_use('Bash', NOW - 3500, {'command': 'cct demo_.demo_tool run <uuid>'}),
                       _use('Read', NOW - 3400, {'file_path': '/p/docs/guide.md'}),
                       _use('Edit', NOW - 2600, {})])      # outside the gap window (end NOW-2700)
    find = _find('q', ['clacoto.demo_.demo_tool'], NOW - 3600)
    end, actions = O.tool_find_outcome_actions(find, [find])
    assert end == NOW - 3600 + O.TOOL_FIND_OUTCOME_GAP_MIN * 60
    names = [name for _t, name, _inp in actions]
    assert names == ['Bash', 'Read']                       # the late Edit is outside the window
    assert actions[0][2]['command'].startswith('cct demo_.demo_tool')
    assert actions[1][2]['file_path'] == '/p/docs/guide.md'


def test_actions_cut_at_next_find(transcripts):
    """A next find of the session cuts the window — actions after it belong to the next find."""
    transcripts('s1', [_use('Read', NOW - 3500, {'file_path': 'a.md'}),
                       _use('Read', NOW - 2900, {'file_path': 'b.md'})])
    first = _find('first', [], NOW - 3600)
    second = _find('second', [], NOW - 3000)
    end, actions = O.tool_find_outcome_actions(first, [first, second])
    assert end == NOW - 3000
    assert [inp['file_path'] for _t, _n, inp in actions] == ['a.md']


def test_actions_no_transcript_empty(tmp_path):
    """No transcript for the session — the end is still computed, the actions are empty."""
    find = _find('q', [], NOW - 3600, session='absent')
    end, actions = O.tool_find_outcome_actions(find, [find])
    assert end == NOW - 3600 + O.TOOL_FIND_OUTCOME_GAP_MIN * 60
    assert actions == []

def test_actions_large_transcript_reads_incrementally(transcripts, tmp_path, monkeypatch):
    """A long transcript is parsed once into saved offsets; a warm window/appended line is not
    re-read from byte zero and still returns the tool_use inputs in memory only."""
    rows = [_use('Read', NOW - 9000 + i // 20,
                 {'file_path': '/p/old-%d.md' % i, 'padding': 'x' * 240})
            for i in range(4000)]
    rows += [_use('Read', NOW - 3500, {'file_path': '/p/a.md'}),
             _use('Edit', NOW - 3400, {'file_path': '/p/b.py'})]
    path = transcripts('s1', rows)
    cache = str(tmp_path / 'outcomes.json')
    find = _find('q', [], NOW - 3600)
    O.tool_find_outcome_collect([find], cache_path=cache)
    state = json.loads(open(cache, encoding='utf-8').read())[path]
    assert state['offset'] == os.path.getsize(path) > 500_000
    assert len(state['tool_lines']) == len(rows)               # timestamps + offsets, no inputs
    assert '/p/a.md' not in open(cache, encoding='utf-8').read()

    starts = []
    real_scan = O._outcome_scan

    def _scan(path_arg, start, prior, limit=0):
        starts.append(start)
        return real_scan(path_arg, start, prior, limit)

    monkeypatch.setattr(O, '_outcome_scan', _scan)
    end, actions = O.tool_find_outcome_actions(find, [find], cache_path=cache)
    assert starts == []                                        # unchanged: no scan at all
    assert [name for _t, name, _inp in actions] == ['Read', 'Edit']
    assert actions[0][2]['file_path'] == '/p/a.md'

    second = _find('new q', [], NOW - 300)
    append = _use('Read', NOW - 200, {'file_path': '/p/new.md'})
    before = state['offset']
    with open(path, 'ab') as out:
        out.write((json.dumps(append) + '\n').encode('utf-8'))
    os.utime(path, (NOW + 1, NOW + 1))
    end, actions = O.tool_find_outcome_actions(second, [find, second], cache_path=cache)
    assert starts == [before]                                  # only the appended bytes were scanned
    assert [inp['file_path'] for _t, _n, inp in actions] == ['/p/new.md']


def test_card_search_without_transcript_is_nothing_not_an_error(transcripts, tmp_path):
    """A card session has no transcript in the Claude folder: a search of a card with no run of
    the found tool is `'nothing'`, never an error and never a guessed category."""
    find = _find('q', ['clacoto.tool_.tool_stats'], NOW - 3600,
                 session='continuous-11111111-2222-3333-4444-555555555555')
    assert _one([find], tmp_path)[id(find)]['kind'] == 'nothing'


def test_channel_category_out_only(transcripts, tmp_path):
    """Only the OUT pattern of a retro channel is work handed to a card; IN-only gives ''."""
    channels = [{'name': 'toy', 'tool': 'Bash', 'out': '^toytask (new|ask)',
                 'in': '^toytask (wait|answer)'}]
    assert O._outcome_tool_category('Bash', {'command': 'toytask new'}, channels=channels) == 'agent'
    assert O._outcome_tool_category('Bash', {'command': 'toytask ask'}, channels=channels) == 'agent'
    assert O._outcome_tool_category('Bash', {'command': 'toytask wait'}, channels=channels) == ''
    assert O._outcome_tool_category('Bash', {'command': 'toytask answer'}, channels=channels) == ''


def _ts(epoch):
    return datetime.fromtimestamp(epoch, timezone.utc).strftime('%Y-%m-%dT%H:%M:%S.000Z')


def _use(name, epoch, tool_input=None):
    return {'type': 'assistant', 'timestamp': _ts(epoch),
            'message': {'content': [{'type': 'tool_use', 'name': name, 'input': tool_input or {}}]}}


def _text(epoch, text='an answer'):
    return {'type': 'assistant', 'timestamp': _ts(epoch),
            'message': {'content': [{'type': 'text', 'text': text}]}}


def _find(query, hits, t, session='s1', shown=None):
    return {'kind': 'find', 't': t, 'session': session, 'query': query,
            'hits': hits, 'shown': shown if shown is not None else hits}


def _run(name, t, session='s1'):
    return {'kind': 'run', 't': t, 'session': session, 'name': name, 'rc': 0}


def _one(events, tmp_path, since=0.0):
    cache = str(tmp_path / 'outcomes.json')
    return O.tool_find_outcome_collect(events, since=since, cache_path=cache)
