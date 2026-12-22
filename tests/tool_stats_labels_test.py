"""Model labels for audit items 4, 8 and 11: events vs store, measured run time, Time units."""
import json
import time

import clacoto_tools.path  # noqa: F401 — lays out the layers from this checkout
from clacoto.tool_.tool_stable_test_clock import tool_stable_test_clock_now
from clacoto.tool_.tool_stats import _tool_stats_aggregate, _tool_stats_sections, tool_stats_model
from clacoto.tool_.tool_stats_time import (TOOL_STATS_TIME_COLS, TOOL_STATS_TIME_IDLE,
                                           TOOL_STATS_TIME_ORDER, TOOL_STATS_TIME_SPAN)
import clacoto.tool_.tool_stats as stats

NOW = tool_stable_test_clock_now()


def test_flag_rules_name_their_target_page_and_moved_suite_time():
    """X02/TS02: every flag rule carries the target page title, and a suite-time trend that moved
    says so instead of calling the changed medians steady."""
    sections = _tool_stats_sections()
    titles = {s['id']: s['title'] for s in sections}
    rules = []
    for section in sections:
        for widget in section.get('widgets') or []:
            if widget.get('type') != 'flags':
                continue
            for rule in widget.get('rules') or []:
                if rule.get('page'):
                    rules.append(rule)
                    assert rule.get('page_label') == titles[rule['page']], (section['id'], rule['id'])
    assert rules
    slowing = next(r for r in rules if r['id'] == 'slowing')
    assert slowing['clear_moved'] == 'Suite time went from {t} s to {d} s'


def test_tools_run_time_label_measured_and_crash_columns():
    """Item 8: the run-time tile says median/measured; failures are crashes, non-zero exits apart."""
    tools = next(s for s in _tool_stats_sections() if s['id'] == 'tools')
    widgets = {w['id']: w for w in tools['widgets']}
    tile = widgets['t_time']
    assert tile['label'] == 'Run time (median, measured)'
    assert tile['stat'] == 'median' and tile['sub_stat'] == 'p95'
    assert tile['scope'] == {'num': 'measured_runs', 'den': 'runs'}
    assert 'measured runs' in tile['note'] and 'sec > 0' in tile['note']
    table = widgets['tools_table']
    labels = [c['label'] for c in table['columns']]
    assert 'Failures (crashes)' in labels and 'Non-zero exits' in labels
    assert 'Median sec (measured)' in labels
    assert 'crashes' in widgets['failtable']['info']


def test_time_labels_units_idle_and_top_project_denominators():
    """Item 11: open-session wait is named, cut-next is seconds/duration, denominators are labelled."""
    secs = {s['id']: s for s in _tool_stats_sections()}
    time_sec = secs['time']
    widgets = {w['id']: w for w in time_sec['widgets']}
    counted = widgets['counted_hours']
    assert counted['sub']['left_open'] == 'hr_wait'
    assert 'not counted' in counted['sub']['left_open_label']
    assert 'hr_wait' in counted['sub']['left_open_label']
    rule = widgets['time_flags']['rules'][0]
    assert rule['culprits']['unit'] == 'sec' and rule['culprits']['format'] == 'dur'
    projects = rule['projects']
    assert projects['num'] == 'hr_poll' and projects['den'] == 'hr_total'
    assert projects['num_label'] and projects['den_label']
    assert projects['category_den'] == 'category'
    assert projects['category_label'] and projects['category_den_label']
    assert widgets['time_projects']['idle_label'] == 'no counted time'
    overview = secs['overview']
    proj_table = next(w for w in overview['widgets'] if w.get('id') == 'proj_table')
    assert proj_table['idle_label'] == 'no runs or searches'


def test_memory_labels_are_events_and_audit_counts(tmp_path):
    """Item 4: 372 draft / 85 trusted / 0 demoted are journal events, not store size."""
    rows = []
    for i in range(372):
        rows.append({'v': 1, 't': NOW - 100 - i, 'kind': 'memory.draft', 'session': 's1',
                     'project': '', 'cwd': '/tmp', 'payload': {'intent': f'i{i}'}})
    for i in range(85):
        rows.append({'v': 1, 't': NOW - 500 - i, 'kind': 'memory.trusted', 'session': 's1',
                     'project': '', 'cwd': '/tmp', 'payload': {'intent': f'i{i}'}})
    model = _model(tmp_path, journal_rows=rows)
    sea = next(s for s in model['sections'] if s['id'] == 'search')
    agg = _tool_stats_aggregate(model, 'search', model['days'])['metrics']
    assert agg['mem_draft'] == 372 and agg['mem_trusted_new'] == 85
    assert agg.get('mem_demoted', 0) == 0 and agg['mem_nop'] == 372
    widgets = {w['id']: w for w in sea['widgets']}
    pipe = widgets['search_pipe'] if 'search_pipe' in widgets else next(
        w for w in sea['widgets'] if w['type'] == 'pipeline')
    stage = next(s for s in pipe['stages'] if s.get('step') == '5 · Learned')
    assert stage['title'] == 'Outcome memory events'
    assert stage['value']['unit_word'] == 'trusted events'
    labels = {r['label']: r['metric'] for r in stage['rows']}
    assert labels['draft events'] == 'mem_draft'
    assert labels['demoted events'] == 'mem_demoted'
    assert labels['draft events with no project'] == 'mem_nop'
    facts = widgets['mem_facts']
    assert facts['title'] == 'Search memory store'
    assert 'event counts' in facts['info'] and 'not store size' in facts['info']
    assert any('draft events' in n['text'] for n in facts['notes'])
    day = widgets['mem_day']
    assert day['title'] == 'Memory events per day'
    assert [s['label'] for s in day['series']] == [
        'Draft events', 'Trusted events', 'Demoted events']
    assert widgets['memory_list']['title'] == 'Learned outcomes — current store'


def test_section_data_first_is_scoped_not_global(tmp_path, monkeypatch):
    """Item 11: Overview's data start comes from its run/search buckets, not an older Time day."""
    old_day = time.strftime('%Y-%m-%d', time.localtime(NOW - 6 * 86400))
    today = time.strftime('%Y-%m-%d', time.localtime(NOW))
    row = [0.0] * TOOL_STATS_TIME_COLS
    row[TOOL_STATS_TIME_ORDER.index('poll')] = 1800
    row[TOOL_STATS_TIME_SPAN] = 3600
    row[TOOL_STATS_TIME_IDLE] = 0
    records = {'sess-old': {'project': 'proj', 'rows': {old_day: row},
                            'hours': {}, 'meta': {'start': NOW - 6 * 86400}}}
    monkeypatch.setattr(stats, 'tool_stats_time_collect', lambda **kw: records)
    usage = [{'kind': 'run', 't': NOW - 60, 'cwd': str(tmp_path / 'proj'), 'session': 's1',
              'name': 'tool_.tool_stats', 'rc': 0, 'sec': 1.0}]
    model = _model(tmp_path, usage_rows=usage, monkeypatch=monkeypatch, time_records=records)
    secs = {s['id']: s for s in model['sections']}
    assert secs['time']['data_first'] == old_day
    assert secs['overview']['data_first'] == today
    assert secs['tools']['data_first'] == today
    assert model['meta']['data_first'] == old_day

def _model(tmp_path, journal_rows=(), usage_rows=(), monkeypatch=None, time_records=None):
    proj = tmp_path / 'proj'
    proj.mkdir(exist_ok=True)
    usage = tmp_path / 'u.jsonl'
    usage.write_text('\n'.join(json.dumps(r) for r in usage_rows) + '\n', encoding='utf-8')
    journal = tmp_path / 'j.jsonl'
    journal.write_text('\n'.join(json.dumps(r) for r in journal_rows) + '\n', encoding='utf-8')
    for name in ('r.jsonl', 'm.jsonl'):
        (tmp_path / name).write_text('', encoding='utf-8')
    if monkeypatch is not None:
        monkeypatch.setattr(stats, 'tool_stats_time_collect',
                            lambda **kw: time_records if time_records is not None else {})
    return tool_stats_model(days=7, root=str(proj), now=NOW, catalog=[],
                            usage_path=str(usage), recipes_path=str(tmp_path / 'r.jsonl'),
                            missing_path=str(tmp_path / 'm.jsonl'),
                            journal_path=str(journal),
                            tokens_cache_path=str(tmp_path / 't.json'))
