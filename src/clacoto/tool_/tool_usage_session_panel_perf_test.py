"""The panel build under load: a synthetic cache with dead transcript paths and a large tools journal.

The regression this guards: the status-line builder (`table --rows 99`, once per ~2 s) and the click
server re-resolved every dead cached transcript path with a glob per session, parsed the whole journal
tail on every build, and walked every `sys.path` floor whole on every extension call — a big floor
(like `/tmp` with tens of thousands of entries) turned one build into seconds of CPU and the server
stopped answering clicks. Here: one index per pass, the counts cached by the journal's mtime/size,
the extension walk memoized — a build stays far under the limits even with a big junk floor on the path.
"""
import json
import os
import re
import sys
import time

import pytest

from clacoto.claude_.session import claude_session_live as live
from clacoto.claude_.session import claude_session_switch as switch
from clacoto.claude_.session import claude_session_tokens as tokens
from clacoto.claude_.session import claude_session_transcript as tr
from clacoto.tool_ import tool_usage_session as us
from clacoto.tool_.tool_usage_session import tool_usage_session_counts

SESSIONS = 12          # live sessions with a dead cached transcript path each
NOISE_PROJECTS = 60    # other project folders the scan must not walk per session
JOURNAL_EVENTS = 30000  # a large journal: the tail read and parsed whole on every uncached build
JUNK_DIRS = 12000      # a big floor on sys.path: directories without a dot — the old walk opened each
JUNK_FILES = 2000
# Wall limits for one build on the synthetic world. Measured on the unfixed code: ~1.8 s first,
# ~1.5 s second (a glob per dead session, the journal parsed per build, every floor listed whole
# per extension call); fixed: ~0.2 s first, ~0.005 s second. The margins cover a loaded CI machine;
# the structural asserts below (one index, one journal read) guard the regression deterministically.
LIMIT_FIRST_BUILD = 1.0
LIMIT_SECOND_BUILD = 0.5


@pytest.fixture()
def panel_world(tmp_path, monkeypatch):
    """A temporary HOME with the synthetic panel world; tmux and the IDE probes are doubles."""
    monkeypatch.setenv('HOME', str(tmp_path))
    # The default journal path is fixed at import time (Path.home() then) — the env override is
    # read per call and points the counts at the synthetic journal.
    monkeypatch.setenv('TOOL_USAGE_FILE', str(tmp_path / '.cache' / 'tool_usage' / 'usage.jsonl'))
    projects = tmp_path / '.claude' / 'projects'
    projects.mkdir(parents=True)
    sessions_dir = tmp_path / '.claude' / 'sessions'
    sessions_dir.mkdir(parents=True)
    cache = {}
    rows = []
    now = time.time()
    for number in range(SESSIONS):
        sid = f'perf-sid-{number:02d}'
        old_cwd = tmp_path / 'work' / f'old-{number}'
        new_cwd = tmp_path / 'work' / f'new-{number}'
        old_folder = projects / _slug(old_cwd)
        old_folder.mkdir()                        # the folder is there, the transcript is not: the guess misses
        new_folder = projects / _slug(new_cwd)
        new_folder.mkdir()
        moved = new_folder / f'{sid}.jsonl'
        moved.write_text(_reply(f'{sid}-a', now - 60) + '\n' + _reply(f'{sid}-b', now - 30) + '\n',
                         encoding='utf-8')
        cache[sid] = {'path': str(old_folder / f'{sid}.jsonl')}   # dead: the project folder was "renamed"
        rows.append({'sessionId': sid, 'cwd': str(old_cwd)})
        (sessions_dir / f'{number}.json').write_text(json.dumps(
            {'pid': os.getpid(), 'sessionId': sid, 'cwd': str(old_cwd), 'name': f'perf {number}',
             'status': 'idle', 'kind': 'interactive', 'statusUpdatedAt': now - number}), encoding='utf-8')
    for number in range(NOISE_PROJECTS):
        folder = projects / f'-noise-project-{number}'
        folder.mkdir()
        for copy in range(2):
            (folder / f'noise-{number}-{copy}.jsonl').write_text('{}\n', encoding='utf-8')
    tokens_cache = tmp_path / '.cache' / 'claude-session-tokens.json'
    tokens_cache.parent.mkdir(parents=True, exist_ok=True)
    tokens_cache.write_text(json.dumps(cache), encoding='utf-8')
    # A large tools journal: runs, finds and recipes of the same sessions.
    journal = tmp_path / '.cache' / 'tool_usage' / 'usage.jsonl'
    journal.parent.mkdir(parents=True, exist_ok=True)
    with journal.open('w', encoding='utf-8') as handle:
        for number in range(JOURNAL_EVENTS):
            sid = f'perf-sid-{number % SESSIONS:02d}'
            kind = ('run', 'find', 'recipe')[(number // SESSIONS) % 3]
            event = {'t': now - number, 'kind': kind, 'session': sid, 'project': 'perf'}
            if kind == 'run':
                event.update(name=f'perf_.perf_tool_{number % 7}', rc=number % 5 == 0)
            handle.write(json.dumps(event, separators=(',', ':')) + '\n')
    # A fresh rate snapshot: the window columns work as on a real machine.
    rate = tmp_path / '.cache' / 'claude-rate'
    rate.mkdir(parents=True)
    (rate / 'perf-sid-00.json').write_text(json.dumps(
        {'session_id': 'perf-sid-00', 'at': now,
         'rate_limits': {'five_hour': {'resets_at': now + 3600}, 'seven_day': {'resets_at': now + 86400}}}),
        encoding='utf-8')
    # A big junk floor on sys.path — the stand-in for /tmp: the old walk listed it whole and opened
    # every dotless subdirectory on every extension call (dozens of calls per build).
    junk = tmp_path / 'junk-floor'
    junk.mkdir()
    for number in range(JUNK_DIRS):
        (junk / f'junkdir{number:05d}').mkdir()
    for number in range(JUNK_FILES):
        (junk / f'junkfile{number:05d}').write_text('x', encoding='utf-8')
    monkeypatch.syspath_prepend(str(junk))
    # The walk sees only the controlled floors: a real harness extension installed on the machine
    # (its floor rides the interpreter's site configuration) must not answer here — its host calls
    # are foreign side effects, and its answers would drift with the machine's live cards.
    monkeypatch.setattr(sys, 'path', [str(junk), str(tmp_path)])
    # The environment probes are doubles: tmux, the IDE host, the process ancestors, the snapshot.
    monkeypatch.setattr(live, 'tmux_panes', lambda: [])
    monkeypatch.setattr(live, 'tmux_clients', lambda: [])
    monkeypatch.setattr(live, 'tmux_pane_of_pid', lambda pid, panes: '')
    monkeypatch.setattr(live, 'tmux_pane_label', lambda *args: None)
    monkeypatch.setattr(live, 'proc_ps_ancestors', lambda pid: [])
    monkeypatch.setattr(live, 'claude_session_host', lambda *args, **kwargs: '')
    monkeypatch.setattr(live, '_CLAUDE_SESSION_LIVE_AGENTS', {})
    monkeypatch.setattr(live, '_CLAUDE_SESSION_LIVE_COUNTS_PROVIDER', None)
    monkeypatch.setattr(switch, 'claude_session_restore_snapshot', lambda every: None)
    live.claude_session_live_counts_provider(tool_usage_session_counts)
    return {'rows': rows, 'cache': cache, 'journal': journal, 'tokens_cache': tokens_cache,
            'projects': projects, 'tmp_path': tmp_path}


def test_table_build_with_dead_paths_and_large_journal_under_limits(panel_world, monkeypatch):
    """Two builds of the whole table: dead paths recovered, the tools column filled, and the second
    build (nothing changed) far under the limit — one index per pass, the journal counted once,
    the extension floors walked once."""
    tail_reads = []
    real_tail = us._tool_usage_session_tail
    monkeypatch.setattr(us, '_tool_usage_session_tail', lambda path: tail_reads.append(path) or real_tail(path))
    index_builds = []
    real_index = tr.claude_session_transcript_index
    monkeypatch.setattr(tr, 'claude_session_transcript_index', lambda: index_builds.append(1) or real_index())

    start = time.perf_counter()
    first = switch.claude_session_switch_table(99)
    first_took = time.perf_counter() - start
    start = time.perf_counter()
    second = switch.claude_session_switch_table(99)
    second_took = time.perf_counter() - start

    assert first_took < LIMIT_FIRST_BUILD, f'the first build took {first_took:.2f}s'
    assert second_took < LIMIT_SECOND_BUILD, f'the second build took {second_took:.2f}s'
    # The dead paths were resolved through ONE index of the pass, not a scan per session; the second
    # build found every path alive and built no index at all.
    assert len(index_builds) == 1
    # The unchanged journal was read and parsed once, not per build.
    assert len(tail_reads) == 1
    # Correctness alongside the speed: the counts recovered from the moved transcripts, the tools
    # column carries the journal numbers.
    assert '⚒' in second
    rows = {row['sessionId']: row for row in live.claude_session_live_list()}
    for sid in (row['sessionId'] for row in panel_world['rows']):
        assert rows[sid]['tokens_in'] == 100 and rows[sid]['tokens_out'] == 200
        assert rows[sid]['tools']['runs'] > 0 and rows[sid]['tools']['finds'] > 0
    state = json.loads(panel_world['tokens_cache'].read_text(encoding='utf-8'))
    for sid, item in panel_world['cache'].items():
        assert state[sid]['path'] != item['path'], 'the dead cached path was replaced by the live one'


def test_dead_paths_of_one_pass_share_a_single_index(panel_world, monkeypatch):
    """A pass with every cached path dead builds the transcript index once for all sessions."""
    builds = []
    real_index = tr.claude_session_transcript_index
    monkeypatch.setattr(tr, 'claude_session_transcript_index', lambda: builds.append(1) or real_index())
    digest = tokens.claude_session_tokens(panel_world['rows'])
    assert len(builds) == 1, 'one scan of the projects tree for the whole pass, not one per session'
    assert all(digest[row['sessionId']]['tokens_in'] == 100 for row in panel_world['rows'])


def _slug(path) -> str:
    return re.sub(r'[^A-Za-z0-9]', '-', str(path))


def _reply(mid: str, at: float) -> str:
    return json.dumps({'type': 'assistant', 'timestamp': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime(at)),
                       'message': {'id': mid, 'usage': {'input_tokens': 50, 'output_tokens': 100}}},
                      separators=(',', ':'))
