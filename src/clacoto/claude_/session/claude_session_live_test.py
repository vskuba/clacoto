"""Tests of `claude_session_live`: the table of live sessions, hidden orphans, the subscription window, subagents.

`~/.claude/sessions`, the `rate_limits` snapshots and the subagent cache live in a temporary `HOME`;
`tmux`, `/proc`, the transcripts, the tools journal and the extension points are doubles. The module
own logic is checked: the choice of live files, the order of lines, the signs of visibility and
hiddenness, a window into a background session, the account by the weekly window reset, the share of
the 5-hour window, the summary of the "bg" column. Parsing the subagent cards is the logic of an overlay
plugin that depends on clacoto: it lives on the `hooks/`/`scripts/` floors of that plugin, outside the layer repository.
"""
import json
import os
import time

import pytest

import clacoto.claude_.session.claude_session_live as live

NOW = time.time()
FIVE_H = 5 * 3600
DAY = 86400


@pytest.fixture(autouse=True)
def sandbox(tmp_path, monkeypatch):
    """The whole `~` sits in a temporary directory; the subagent cache of one run is not inherited.

    The discovery of extension points is muted: the plugin conftest puts its floor on `sys.path` for the
    whole run, while here Clacoto lives alone — without foreign cards and calibrations.
    """
    monkeypatch.setenv('HOME', str(tmp_path))
    monkeypatch.setattr(live, '_CLAUDE_SESSION_LIVE_AGENTS', {})
    monkeypatch.setattr(live, '_CLAUDE_SESSION_LIVE_COUNTS_PROVIDER', None)
    monkeypatch.setattr(live.claude_plugin_ext, 'claude_plugin_ext_modules', lambda prefix='': [])
    return tmp_path


# ————— the counts provider door —————

def test_counts_provider_registry_sets_and_reads(monkeypatch):
    """The core registers its counter once; a read without an argument returns the registered one."""
    assert live.claude_session_live_counts_provider() is None
    def probe():
        return {'s': {'runs': 1}}
    assert live.claude_session_live_counts_provider(probe) is probe
    assert live.claude_session_live_counts_provider() is probe


def test_tools_column_takes_the_registered_provider(tmp_path, monkeypatch):
    """The `tools` column comes from the provider, not from a module-level core import."""
    _session(tmp_path, 101, 's1', status='busy')
    _patch_table(monkeypatch, alive=(101,), tools={'s1': {'runs': 2, 'finds': 3}})
    rows = live.claude_session_live_list()
    assert rows[0]['tools'] == {'runs': 2, 'finds': 3}


# ————— the pane title —————

def test_pane_title_strips_claude_icons_and_placeholder():
    """The Claude Code glyphs at the start (✳, a spinner) and the service "Claude Code" do not live in the title."""
    panes = [_pane('dev:0.1', 101, title='✳ Report build'),
             _pane('dev:0.2', 102, title='⠂⠄⡀ Quiet session'),
             _pane('dev:0.3', 103, title='✳ Claude Code')]
    assert live._claude_session_live_pane_title('dev:0.1', panes) == 'Report build'
    assert live._claude_session_live_pane_title('dev:0.2', panes) == 'Quiet session'
    assert live._claude_session_live_pane_title('dev:0.3', panes) == ''


def test_pane_title_of_unknown_pane_is_empty():
    """The pane is not in the list (or does not exist at all) — there is no title, not an exception."""
    assert live._claude_session_live_pane_title('', [_pane('dev:0.1', 101)]) == ''
    assert live._claude_session_live_pane_title('dev:9.9', [_pane('dev:0.1', 101)]) == ''


# ————— the window looking into a background session —————

def test_viewer_row_takes_state_of_bg_session():
    """A window with the same title as the background one carries its state, tokens and subagents."""
    bg = _row('bg-1', 201, kind='bg', title='Night walk', status='busy', tokens_in=900,
              question='yes or no', agents=[{'motor': 2}], updated=55)
    viewer = _row('win-1', 202, title='Night walk', pane='dev:0.1', status='idle', updated=10)
    live._claude_session_live_viewers([bg, viewer])
    assert viewer['job'] == 'bg-1'
    assert (viewer['status'], viewer['question'], viewer['tokens_in'], viewer['updated']) == \
        ('busy', 'yes or no', 900, 55)
    assert viewer['agents'] == [{'motor': 2}]
    assert viewer['pane'] == 'dev:0.1', 'the pane stays its own'
    assert bg['job'] == '' and bg['status'] == 'busy', 'the background session stays itself'


def test_viewer_link_needs_pane_and_matching_title():
    """Without a pane (by voice from a terminal) and with a foreign title the window looks into no background session."""
    bg = _row('bg-1', 201, kind='bg', title='Night walk')
    no_pane = _row('win-1', 202, title='Night walk')
    other_title = _row('win-2', 203, title='Another tab', pane='dev:0.2')
    unnamed_bg = _row('bg-2', 204, kind='bg', pane='dev:0.3')
    live._claude_session_live_viewers([bg, no_pane, other_title, unnamed_bg])
    assert no_pane['job'] == '' and other_title['job'] == '' and unnamed_bg['job'] == ''


# ————— a nested launch —————

def test_nested_launch_is_not_a_person_session(monkeypatch):
    """The Agent SDK and a process descended from another live session are twins; the table must not hold them."""
    monkeypatch.setattr(live, 'proc_ps_ancestors', lambda pid, *a: {500: [700], 502: [800]}.get(pid, []))
    assert live._claude_session_live_nested({'entrypoint': 'sdk-py', 'pid': 999}, {700}) is True
    assert live._claude_session_live_nested({'entrypoint': '', 'pid': 500}, {700}) is True
    assert live._claude_session_live_nested({'entrypoint': 'cli', 'pid': 502}, {700}) is False


# ————— the background work (the "bg" column) —————

def test_agents_empty_without_extensions():
    """There are no harness extensions — the column is empty: that is normal, Clacoto lives alone."""
    assert live._claude_session_live_agents_fetch() == {}


def test_agents_merge_extension_results(monkeypatch):
    """What each extension gave is summed by owners, the order of lists follows the extension."""
    monkeypatch.setattr(live.claude_plugin_ext, 'claude_plugin_ext_call',
                        lambda prefix, name, *a, **k: [{'sess-a': [{'motor': 1}], 'sess-b': [{'motor': 2}]},
                                                       {'sess-b': [{'motor': 3}]}])
    assert live._claude_session_live_agents_fetch() == {
        'sess-a': [{'motor': 1}], 'sess-b': [{'motor': 2}, {'motor': 3}]}


def test_agents_fetch_returns_none_when_host_unreachable(monkeypatch):
    """The extension host is down — None, not an empty dict: otherwise the table would say there are no subagents."""
    monkeypatch.setattr(live.claude_plugin_ext, 'claude_plugin_ext_call', lambda prefix, name, *a, **k: [None])
    assert live._claude_session_live_agents_fetch() is None


def test_agents_fall_back_to_cache_when_host_down(tmp_path, monkeypatch):
    """The host did not answer — the column takes the past successful answer while it is fresh."""
    # the age counts from the write moment, not from the module import: a slow suite before this
    # file leaves a gap bigger than the freshness window.
    _agents_cache(tmp_path, {'at': time.time() - 60, 'agents': {'sess-a': [{'motor': 1}]}})
    monkeypatch.setattr(live, '_claude_session_live_agents_fetch', lambda: None)
    assert live._claude_session_live_agents() == {'sess-a': [{'motor': 1}]}


def test_agents_cache_older_than_stale_is_dropped(tmp_path, monkeypatch):
    """A past answer older than CLAUDE_SESSION_LIVE_AGENTS_STALE is no longer the truth: the column empties."""
    _agents_cache(tmp_path, {'at': time.time() - live.CLAUDE_SESSION_LIVE_AGENTS_STALE - 10,
                             'agents': {'sess-a': [{'motor': 1}]}})
    monkeypatch.setattr(live, '_claude_session_live_agents_fetch', lambda: None)
    assert live._claude_session_live_agents() == {}


def test_agents_answer_is_cached_on_disk(tmp_path, monkeypatch):
    """A successful answer lands on disk: the host poll is one per run, the column does not empty within it."""
    (tmp_path / '.cache').mkdir()
    monkeypatch.setattr(live, '_claude_session_live_agents_fetch', lambda: {'sess-a': []})
    assert live._claude_session_live_agents() == {'sess-a': []}
    assert live._CLAUDE_SESSION_LIVE_AGENTS['value'] == {'sess-a': []}, 'the second call does not pull the host'
    assert _agents_cache(tmp_path)['agents'] == {'sess-a': []}


# ————— the subscription window and the share of a session —————

def test_window_start_is_reset_minus_five_hours(tmp_path):
    """The start of the window is `resets_at` of the session own snapshot minus five hours."""
    _snapshot(tmp_path, 'sess-a', NOW + 2 * 3600)
    assert live._claude_session_live_window_start('sess-a') == int(NOW + 2 * 3600) - FIVE_H


def test_window_start_of_other_session_takes_freshest_snapshot(tmp_path):
    """With no snapshot of its own the window belongs to the account, so the freshest snapshot by `at` is taken."""
    _snapshot(tmp_path, 'sess-b', NOW + 3600, at=NOW - 30)
    _snapshot(tmp_path, 'sess-c', NOW + 7200, at=NOW - 5)
    assert live._claude_session_live_window_start('sess-a') == int(NOW + 7200) - FIVE_H


def test_window_start_ignores_snapshot_with_expired_window(tmp_path):
    """The window of the snapshot expired — its spend cannot be taken: that window began long ago."""
    _snapshot(tmp_path, 'sess-a', NOW - 60)
    assert live._claude_session_live_window_start('sess-a') == 0.0
    _snapshot(tmp_path, 'sess-b', NOW + 3600)
    assert live._claude_session_live_window_start('sess-a') == int(NOW + 3600) - FIVE_H


def test_window_start_without_snapshots_is_zero(tmp_path):
    """Not a single snapshot — there is no window start; everything that depends on it yields zero."""
    assert live._claude_session_live_window_start('sess-a') == 0.0


def test_window_start_survives_broken_snapshot(tmp_path):
    """A broken snapshot file is skipped, it does not drop the table."""
    _snapshot(tmp_path, 'sess-b', NOW + 3600)
    (tmp_path / '.cache' / 'claude-rate' / 'broken.json').write_text('{not json', encoding='utf-8')
    assert live._claude_session_live_window_start('sess-a') == int(NOW + 3600) - FIVE_H


def test_session_pct_counts_only_current_window(monkeypatch):
    """The window share is the spend since the start of the current window divided by the price of a percent of this account."""
    _calibrate(monkeypatch, {'five_hour': {'per_pct': 250.0}})
    monkeypatch.setattr(live, '_claude_session_live_window_start', lambda session_id: NOW - 1800)
    buckets = {NOW - 3600: 100.0, NOW - 60: 50.0}          # the basket an hour ago is outside the window
    assert live._claude_session_live_pct('sess-a', {'buckets': buckets}) == pytest.approx(50.0 / 250.0)


def test_session_pct_empty_without_calibration_or_spending(monkeypatch):
    """Neither calibration nor spend — empty: a percent without the price of a percent is not rendered."""
    monkeypatch.setattr(live, '_claude_session_live_window_start', lambda session_id: NOW - 1800)
    _calibrate(monkeypatch, {'five_hour': {'per_pct': None}})
    assert live._claude_session_live_pct('sess-a', {'buckets': {NOW: 10.0}}) is None
    _calibrate(monkeypatch, {'five_hour': {'per_pct': 250.0}})
    assert live._claude_session_live_pct('sess-a', {'buckets': {}}) is None
    monkeypatch.setattr(live, '_claude_session_live_window_start', lambda session_id: 0.0)
    assert live._claude_session_live_pct('sess-a', {'buckets': {NOW: 10.0}}) is None


def test_account_label_groups_weekly_reset_drift(monkeypatch):
    """The weekly window reset shifted by an hour — the account is the same; the marker is the smallest reset."""
    drift = live.CLAUDE_SESSION_LIVE_ACCOUNT_DRIFT
    base = int(NOW) + 6 * DAY
    resets = {'sess-a': str(base), 'sess-b': str(base + drift - 1),
              'sess-c': str(base + 3 * DAY), 'sess-d': ''}
    monkeypatch.setattr(live, '_claude_session_live_reset', lambda session_id: resets[session_id])
    rows = [{'sessionId': sid, 'job': ''} for sid in resets]
    live._claude_session_live_accounts(rows)
    by = {row['sessionId']: row['account'] for row in rows}
    assert by['sess-a'] == by['sess-b'] == str(base)
    assert by['sess-c'] and by['sess-c'] != by['sess-a']
    assert by['sess-d'] == ''


def test_account_of_viewer_row_follows_bg_session(monkeypatch):
    """A window into a background session carries the account of that session: its subscription window is its own."""
    seen = []
    base = int(NOW) + 6 * DAY

    def reset_of(session_id):
        seen.append(session_id)
        return str(base) if session_id == 'bg-1' else ''

    monkeypatch.setattr(live, '_claude_session_live_reset', reset_of)
    row = {'sessionId': 'win-1', 'job': 'bg-1'}
    live._claude_session_live_accounts([row])
    assert row['account'] == str(base) and seen == ['bg-1']


def test_reset_reads_weekly_snapshot_of_session(tmp_path):
    """The account marker is the `resets_at` of the weekly window from the session snapshot; no snapshot — empty."""
    _snapshot(tmp_path, 'sess-a', NOW + 5 * DAY)
    assert live._claude_session_live_reset('sess-a') == str(int(NOW + 5 * DAY))
    assert live._claude_session_live_reset('sess-missing') == ''


# ————— the start of a process —————

def test_born_reads_start_time_of_process():
    """The birth time of a process comes from `/proc`: by it the background commands of past launches are cut off."""
    assert 0 < live._claude_session_live_born(os.getpid()) <= time.time() + 1
    assert live._claude_session_live_born(4_000_000_000) == 0.0, 'a nonexistent process — 0'


# ————— the table of live sessions —————

def test_list_keeps_only_alive_sessions_with_id(tmp_path, monkeypatch):
    """The file outlives the process: aliveness goes by `/proc`; broken JSON and a line without an id — skipped."""
    _session(tmp_path, 101, 'sess-alive', status='idle', updated=NOW)
    _session(tmp_path, 102, 'sess-dead', status='busy', updated=NOW)
    _session(tmp_path, 103, status='busy')
    (tmp_path / '.claude' / 'sessions' / '104.json').write_text('{not json', encoding='utf-8')
    _patch_table(monkeypatch, alive={101})
    assert [row['sessionId'] for row in live.claude_session_live_list()] == ['sess-alive']


def test_list_orders_by_status_then_freshness(tmp_path, monkeypatch):
    """First those waiting for an answer, then working ones, then a background command and idle; inside — fresh on top."""
    for pid, sid, status, updated in ((101, 'stale-busy', 'busy', NOW - 100),
                                      (102, 'fresh-wait', 'waiting', NOW - 5),
                                      (103, 'stale-wait', 'waiting', NOW - 50),
                                      (104, 'shell-run', 'shell', NOW),
                                      (105, 'quiet-idle', 'idle', NOW),
                                      (106, 'odd-status', 'unknown', NOW)):
        _session(tmp_path, pid, sid, status=status, updated=updated)
    _patch_table(monkeypatch, alive={101, 102, 103, 104, 105, 106})
    assert [row['sessionId'] for row in live.claude_session_live_list()] == \
        ['fresh-wait', 'stale-wait', 'stale-busy', 'shell-run', 'quiet-idle', 'odd-status']


def test_list_fills_question_name_and_tokens(tmp_path, monkeypatch):
    """The question is visible only from the session file; a name without a name — the start of the id; tokens — from the transcript digest."""
    _session(tmp_path, 101, 'sess-a', status='waiting', waitingFor='Allow the run?', updated=NOW)
    _session(tmp_path, 102, 'sess-bb000000-0000', status='busy', updated=NOW)
    _patch_table(monkeypatch, alive={101, 102}, digest={'sess-a': {'tokens_in': 10, 'tokens_out': 3}})
    rows = {row['sessionId']: row for row in live.claude_session_live_list()}
    assert rows['sess-a']['question'] == 'Allow the run?'
    assert (rows['sess-a']['tokens_in'], rows['sess-a']['tokens_out']) == (10, 3)
    assert rows['sess-bb000000-0000']['name'] == 'sess-bb0'
    assert rows['sess-bb000000-0000']['question'] == '', 'it is working — there is no question'
    assert rows['sess-a']['window_pct'] is None and rows['sess-a']['window_in'] == 0


def test_list_question_falls_back_when_waiting_for_absent(tmp_path, monkeypatch):
    """It waits but did not write a reason — "question" shows: an empty line would hide the waiting."""
    _session(tmp_path, 101, 'sess-a', status='waiting', updated=NOW)
    _patch_table(monkeypatch, alive={101})
    assert live.claude_session_live_list()[0]['question'] == 'question'


def test_list_drops_bg_shells_of_previous_launch(tmp_path, monkeypatch):
    """The background commands of past launches do not count: the number lives in the transcript even after `/resume`."""
    _session(tmp_path, 101, 'sess-a', status='shell', updated=NOW)
    shells = {'1': {'desc': 'npm test', 'at': 1_000},
              '2': {'desc': 'pytest -q', 'at': 2_000},
              '3': {'desc': 'build.sh', 'at': 3_000}}
    _patch_table(monkeypatch, alive={101}, born=1_500, digest={'sess-a': {'shells': shells}})
    assert live.claude_session_live_list()[0]['shells'] == ['pytest -q', 'build.sh']


def test_list_custom_name_wins_and_labels_the_tab(tmp_path, monkeypatch):
    """The own name (`t …`) outweighs the Claude Code title and labels the terminal tab."""
    _session(tmp_path, 101, 'sess-a', status='busy', updated=NOW)
    panes = [_pane('dev:0.1', 101, title='✳ Claude Code', label='Old header')]
    calls = _patch_table(monkeypatch, alive={101}, panes=panes, pane_of={101: 'dev:0.1'},
                         names={'pid:101': 'Own name'})
    [row] = live.claude_session_live_list()
    assert row['title'] == 'Own name' and row['pane'] == 'dev:0.1' and row['visible'] is True
    assert calls['labels'] == [('dev:0.1', 'Own name')]


def test_list_tab_label_untouched_when_already_right(tmp_path, monkeypatch):
    """The tab header already equals the own name — there is no reason to touch tmux."""
    _session(tmp_path, 101, 'sess-a', status='busy', updated=NOW)
    panes = [_pane('dev:0.1', 101, title='✳ Something', label='Own name')]
    calls = _patch_table(monkeypatch, alive={101}, panes=panes, pane_of={101: 'dev:0.1'},
                         names={'sess-a': 'Own name'})
    [row] = live.claude_session_live_list()
    assert row['title'] == 'Own name' and calls['labels'] == []


def test_list_detached_tmux_session_is_hidden_not_visible(tmp_path, monkeypatch):
    """The tab was closed: the process is alive, nobody shows the pane — the line is hidden, not visible."""
    _session(tmp_path, 101, 'sess-a', status='busy', updated=NOW)
    panes = [_pane('dev:0.1', 101, attached=False)]
    _patch_table(monkeypatch, alive={101}, panes=panes, pane_of={101: 'dev:0.1'})
    [row] = live.claude_session_live_list()
    assert row['hidden'] is True and row['visible'] is False and row['host'] == ''


def test_list_nested_sdk_row_is_neither_visible_nor_hidden(tmp_path, monkeypatch):
    """A nested launch lives in the pane of its owner — not a line: neither visible nor hidden."""
    _session(tmp_path, 101, 'sess-sdk', status='busy', updated=NOW, entrypoint='sdk-py')
    _patch_table(monkeypatch, alive={101}, panes=[_pane('dev:0.1', 101)], pane_of={101: 'dev:0.1'})
    [row] = live.claude_session_live_list()
    assert row['visible'] is False and row['hidden'] is False


def test_list_bg_session_inherits_host_of_viewer_panel(tmp_path, monkeypatch):
    """A window looking into a background session takes its state; the app comes from the pane of the window itself."""
    _session(tmp_path, 101, 'win-1', status='idle', updated=NOW - 90)
    _session(tmp_path, 102, 'bg-1', status='busy', kind='bg', updated=NOW)
    panes = [_pane('dev:0.1', 101, title='✳ Night walk')]
    _patch_table(monkeypatch, alive={101, 102}, panes=panes, pane_of={101: 'dev:0.1', 102: ''},
                 digest={'win-1': {'title': 'Night walk'},
                         'bg-1': {'title': 'Night walk', 'tokens_in': 40, 'tokens_out': 7}})
    rows = {row['sessionId']: row for row in live.claude_session_live_list()}
    assert rows['win-1']['job'] == 'bg-1' and rows['win-1']['status'] == 'busy'
    assert rows['win-1']['updated'] == NOW and rows['win-1']['host'] == 'PyCharm'
    assert rows['bg-1']['visible'] is False, 'a background session has no terminal'


def test_list_ready_sees_only_panels_touched_recently(tmp_path, monkeypatch):
    """"On screen" is the tmux session actually looked at: a client without movement for 20 s is not a viewer."""
    _session(tmp_path, 101, 'sess-seen', status='idle', updated=NOW)
    _session(tmp_path, 102, 'sess-away', status='idle', updated=NOW)
    panes = [_pane('dev:0.1', 101, shown=True), _pane('away:0.1', 102, shown=True)]
    # a fresh client is judged by the run clock: the module could have been imported a minute before the test
    clients = [{'pid': 9, 'name': 'tty1', 'session': 'dev', 'activity': time.time() - 5},
               {'pid': 8, 'name': 'tty2', 'session': 'away', 'activity': NOW - 3600}]
    calls = _patch_table(monkeypatch, alive={101, 102}, panes=panes, clients=clients,
                         pane_of={101: 'dev:0.1', 102: 'away:0.1'})
    live.claude_session_live_list()
    assert calls['shown'] == [{'dev:0.1'}]


def test_list_custom_name_of_bg_session_shows_in_viewer_row(tmp_path, monkeypatch):
    """A name set in a background session shows in the window looking into it too."""
    _session(tmp_path, 101, 'win-1', status='idle', updated=NOW - 10)
    _session(tmp_path, 102, 'bg-1', status='busy', kind='bg', updated=NOW)
    panes = [_pane('dev:0.1', 101, title='✳ Night walk')]
    _patch_table(monkeypatch, alive={101, 102}, panes=panes, pane_of={101: 'dev:0.1'},
                 digest={'bg-1': {'title': 'Night walk'}}, names={'bg-1': 'Own name'})
    rows = {row['sessionId']: row for row in live.claude_session_live_list()}
    assert rows['win-1']['job'] == 'bg-1' and rows['win-1']['title'] == 'Own name'


def test_list_shows_goal_of_bg_session_in_viewer_row(tmp_path, monkeypatch):
    """A window that `/resume`d a background session carries its state — and the goal of the background one too."""
    _session(tmp_path, 101, 'win-1', status='idle', updated=NOW - 10)
    _session(tmp_path, 102, 'bg-1', status='busy', kind='bg', updated=NOW)
    panes = [_pane('dev:0.1', 101, title='✳ Night walk')]
    _patch_table(monkeypatch, alive={101, 102}, panes=panes, pane_of={101: 'dev:0.1'},
                 digest={'win-1': {'title': 'Night walk'}, 'bg-1': {'title': 'Night walk'}},
                 goals={'bg-1': {'goal': 'wait for the report', 'at': NOW}})
    rows = {row['sessionId']: row for row in live.claude_session_live_list()}
    assert rows['win-1']['job'] == 'bg-1'
    assert rows['win-1']['goal'] == {'goal': 'wait for the report', 'at': NOW}


# ————— finding a session —————

def test_find_matches_prefix_and_prefers_visible_copy(monkeypatch):
    """A conversation opened by two processes — the visible copy is taken: an invisible one pulls a foreign tab away."""
    _patch_list(monkeypatch, [_row('sess-a1', 1, visible=False), _row('sess-a2', 2, visible=True),
                              _row('sess-b', 3, visible=True)])
    assert live.claude_session_live_find('sess-a')['pid'] == 2
    assert live.claude_session_live_find('sess-b')['pid'] == 3
    assert live.claude_session_live_find('') == {}
    assert live.claude_session_live_find('net-takogo') == {}


# ————— the orphans —————

def test_orphans_count_hidden_copies_and_skip_untitled(monkeypatch):
    """Twins of one conversation — a single line with the number of copies; an empty hidden session is not a line."""
    _patch_orphans(monkeypatch)
    rows = [_row('dup-1', 1, hidden=True, visible=False, title='Twin', cwd='/home/u/proj-a'),
            _row('dup-1', 2, hidden=True, visible=False, title='Twin', cwd='/home/u/proj-a'),
            _row('quiet-1', 3, hidden=True, visible=False, title='', cwd='/home/u/proj-b')]
    [orphan] = live.claude_session_live_orphans(rows)
    assert orphan['owner'] == 'dup-1' and orphan['copies'] == 2 and orphan['state'] == 'hidden'
    assert orphan['project'] == 'proj-a' and orphan['pid'] == 1


def test_orphans_skip_hidden_copy_that_a_visible_row_shows(monkeypatch):
    """A twin is visible through a window looking into the same background session — no separate line is needed."""
    _patch_orphans(monkeypatch)
    rows = [_row('bg-1', 1, hidden=True, visible=False, title='Background', cwd='/p/a'),
            _row('win-1', 2, visible=True, job='bg-1', title='Background', cwd='/p/a')]
    assert live.claude_session_live_orphans(rows) == []


def test_orphans_add_agent_owners_hidden_or_closed(monkeypatch):
    """An owner of subagents without a line in the table — a "hidden" or "closed" line with its project."""
    _patch_orphans(monkeypatch, agents={'sess-hidden': [{'motor': 1}], 'sess-gone': [{'motor': 2}]},
                   transcript_cwd={'sess-gone': '/home/u/project-b/'})
    rows = [_row('sess-hidden', 1, cwd='/home/u/project-a', title='Something', visible=False)]
    out = {item['owner']: item for item in live.claude_session_live_orphans(rows)}
    assert out['sess-hidden']['state'] == 'hidden' and out['sess-hidden']['project'] == 'project-a'
    assert out['sess-gone']['state'] == 'closed' and out['sess-gone']['project'] == 'project-b'
    assert out['sess-gone']['pid'] == 0 and out['sess-gone']['agents'] == [{'motor': 2}]


def test_orphans_title_prefers_custom_name_over_transcript(monkeypatch):
    """A hidden session is labelled by its own name, otherwise — by the transcript title."""
    _patch_orphans(monkeypatch, agents={'sess-a': [], 'sess-b': []}, names={'sess-a': 'Own name'},
                   tokens={'sess-b': {'title': 'Transcript title'}})
    out = {item['owner']: item for item in live.claude_session_live_orphans([])}
    assert out['sess-a']['title'] == 'Own name'
    assert out['sess-b']['title'] == 'Transcript title'


def test_orphans_unowned_card_is_gray_row_sorted_after_projects(monkeypatch):
    """A motor without an owner — a gray "no owner" line with the task caption, after the real projects."""
    _patch_orphans(monkeypatch, agents={'card:zz': [{'name': 'Gate check', 'motor': 4}],
                                        'sess-x': [{'motor': 1}]},
                   transcript_cwd={'sess-x': '/home/u/zeta/'})
    out = live.claude_session_live_orphans([])
    assert [item['owner'] for item in out] == ['sess-x', 'card:zz']
    assert out[1]['state'] == 'no owner' and out[1]['project'] == '—' and out[1]['pid'] == 0
    assert out[1]['title'] == 'Gate check'


# ————— the stand-ins —————

def _session(tmp_path, pid, session_id=None, **fields):
    """The session file `~/.claude/sessions/<pid>.json` in the shape Claude Code keeps it."""
    folder = tmp_path / '.claude' / 'sessions'
    folder.mkdir(parents=True, exist_ok=True)
    data = {'pid': pid, 'statusUpdatedAt': fields.pop('updated', NOW)}
    if session_id is not None:
        data['sessionId'] = session_id
    data.update(fields)
    (folder / f'{pid}.json').write_text(json.dumps(data), encoding='utf-8')


def _pane(target, pane_pid, attached=True, shown=False, title='', label=''):
    """A line of `tmux_panes()` — only those fields the table reads."""
    return {'pane_pid': pane_pid, 'target': target, 'session': target.split(':')[0],
            'window': '0', 'name': 'zsh', 'attached': attached, 'shown': shown,
            'title': title, 'label': label}


def _row(session_id, pid, **fields):
    """A table line already assembled by `claude_session_live_list` (for finding and the hidden ones)."""
    row = {'sessionId': session_id, 'pid': pid, 'cwd': '', 'title': '', 'job': '', 'hidden': False,
           'visible': True, 'status': 'idle', 'kind': '', 'pane': '', 'name': session_id[:8],
           'tokens_in': 0, 'tokens_out': 0, 'window_in': 0, 'window_out': 0, 'window_pct': None,
           'agents': [], 'updated': NOW}
    row.update(fields)
    return row


def _snapshot(tmp_path, session_id, resets_at, at=None):
    """The `rate_limits` snapshot of the status line — `~/.cache/claude-rate/<sessionId>.json`."""
    folder = tmp_path / '.cache' / 'claude-rate'
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f'{session_id}.json').write_text(json.dumps(
        {'session_id': session_id, 'at': int(NOW if at is None else at),
         'rate_limits': {'five_hour': {'resets_at': int(resets_at)},
                         'seven_day': {'resets_at': int(resets_at)}}}), encoding='utf-8')


def _agents_cache(tmp_path, data=None):
    """The subagent cache `~/.cache/claude-session-agents.json`: write (when given) or read."""
    path = tmp_path / '.cache' / 'claude-session-agents.json'
    if data is not None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data), encoding='utf-8')
    return json.loads(path.read_text(encoding='utf-8'))


def _calibrate(monkeypatch, data):
    """The window calibration comes from the extension point (`calibrate`); its other queries stay silent."""
    monkeypatch.setattr(live.claude_plugin_ext, 'claude_plugin_ext_first',
                        lambda prefix, name, *a, default=None, **k: data if name == 'calibrate' else default)


def _patch_table(monkeypatch, *, alive=(), panes=(), clients=(), pane_of=None, digest=None,
                 agents=None, tools=None, goals=None, names=None, born=0.0, host='PyCharm'):
    """The external mechanics of the table go by doubles; the file paths already point into a temporary `HOME`.

    Returns:
        `{'labels': […], 'shown': […]}` — the calls of `tmux_pane_label` and the set taken as "on screen".
    """
    calls = {'labels': [], 'shown': []}
    alive_pids = set(alive)
    real_exists = os.path.exists

    def exists(path):
        name = str(path)
        if name.startswith('/proc/'):
            head = name[len('/proc/'):].split('/')[0]
            return head.isdigit() and int(head) in alive_pids
        return real_exists(path)

    monkeypatch.setattr(live.os.path, 'exists', exists)
    monkeypatch.setattr(live, 'tmux_panes', lambda: list(panes))
    monkeypatch.setattr(live, 'tmux_clients', lambda: list(clients))
    monkeypatch.setattr(live, 'tmux_pane_of_pid', lambda pid, ps=None: (pane_of or {}).get(pid, ''))
    monkeypatch.setattr(live, 'tmux_pane_label', lambda target, label: calls['labels'].append((target, label)))
    monkeypatch.setattr(live, 'claude_session_tokens', lambda sessions: dict(digest or {}))
    monkeypatch.setattr(live, '_claude_session_live_agents', lambda: dict(agents or {}))
    monkeypatch.setattr(live, '_CLAUDE_SESSION_LIVE_COUNTS_PROVIDER', lambda: dict(tools or {}))
    monkeypatch.setattr(live, 'claude_session_goal_get', _first_of(goals or {}, 'goal'))
    monkeypatch.setattr(live, 'claude_session_name_get', _first_of(names or {}, 'name'))
    monkeypatch.setattr(live, 'claude_session_host', lambda pid, tmux_session='', c=None: host)
    monkeypatch.setattr(live, 'proc_ps_ancestors', lambda pid, *a: [])
    _calibrate(monkeypatch, {})
    monkeypatch.setattr(live, '_claude_session_live_born', lambda pid: born)
    monkeypatch.setattr(live, 'claude_session_ready_mark',
                        lambda rows, shown: calls['shown'].append(set(shown)))
    return calls


def _first_of(store, field):
    """A double of `claude_session_goal_get`/`claude_session_name_get`: the value by the first key found."""
    def read(*keys):
        for key in keys:
            row = store.get(key) if key else None
            if isinstance(row, dict) and (row.get(field) or not field):
                return row
            if isinstance(row, str) and row:
                return row
        return ''
    return read


def _patch_list(monkeypatch, rows):
    monkeypatch.setattr(live, 'claude_session_live_list', lambda: [dict(row) for row in rows])


def _patch_orphans(monkeypatch, agents=None, names=None, tokens=None, transcript_cwd=None):
    monkeypatch.setattr(live, '_claude_session_live_agents', lambda: dict(agents or {}))
    monkeypatch.setattr(live, 'claude_session_name_get', _first_of(names or {}, 'name'))
    monkeypatch.setattr(live, 'claude_session_tokens', lambda sessions: dict(tokens or {}))
    monkeypatch.setattr(live, 'claude_session_transcript_cwd',
                        lambda session_id: (transcript_cwd or {}).get(session_id, '/home/u/other'))
