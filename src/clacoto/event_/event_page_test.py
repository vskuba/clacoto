"""The Events section: buckets and items read from the journal alone, one table per kind.

Search: events section tests, events items newest first, events cap 2000, event.note record,
events kind table, event record unchanged.
"""
from datetime import datetime

from clacoto.event_.event_page import (EVENT_PAGE_ITEMS_CAP, EVENT_PAGE_RECORDS,
                                       event_page_collect, event_page_derived_subject,
                                       event_page_record)
from clacoto.event_.event_note import EVENT_NOTE_SUBJECT_CHARS
from clacoto.tool_.tool_stats_base import (TOOL_STATS_HOST_BUCKET, TOOL_STATS_LAYER_BUCKET,
                                           tool_stats_base_hour_key)


def test_collect_reads_only_the_journal_and_buckets_by_area_level_project():
    """Each journal row lands in its area/level; machine rows are ordinary journal rows and
    their envelope project is the bucket; buckets count by area and by level."""
    journal = [
        _row(1_700_000_000.0, 'tests.home_write',
             {'repo': 'clacoto', 'caller': 'precheck', 'count': 3, 'paths': ['~/.cache/x']}),
        _row(1_700_000_100.0, 'deploy.release',
             {'repo': 'clacoto', 'action': 'release', 'package': 'clacoto',
              'version_from': '1.0', 'version_to': '1.1', 'result': 'checked'}),
        _row(1_700_000_200.0, 'deploy.release',
             {'repo': 'clacoto', 'action': 'rollback', 'package': 'clacoto',
              'version_from': '1.1', 'version_to': '1.0', 'result': 'rolled_back'}),
        _row(1_700_000_300.0, 'setting.set', {'key': 'theme', 'old': 'dark', 'new': 'light'}),
        _row(1_700_000_400.0, 'machine.disk', {'repo': 'clacoto', 'free_gb': 0.5, 'need_gb': 2.0}),
        _row(1_700_000_500.0, 'machine.oom',
             {'name': 'python', 'pid': 7, 'limit': 'group', 'unit': 'app-foo.service', 'key': 'a'},
             project=TOOL_STATS_HOST_BUCKET),
        _row(1_700_000_600.0, 'machine.service',
             {'unit': 'clacoto-gateway.service', 'state': 'failed', 'key': 'b'},
             project=TOOL_STATS_LAYER_BUCKET),
    ]
    data, items = {}, {}
    event_page_collect(journal, data, items)
    (bucket,) = data.values()
    assert bucket['clacoto'] == {'events': 4, 'events_bad': 2, 'events_warn': 1, 'events_info': 1,
                                  'area_Tests': 1, 'area_Releases': 2, 'area_Disk': 1}
    assert bucket[TOOL_STATS_LAYER_BUCKET] == {'events': 1, 'events_bad': 1,
                                               'area_Services': 1}
    assert bucket[TOOL_STATS_HOST_BUCKET] == {'events': 2, 'events_bad': 1, 'events_info': 1,
                                              'area_Memory': 1, 'area_Settings': 1}
    rows = list(items['events'].values())
    assert [row['title'] for row in rows] == [
        'clacoto-gateway.service failed',
        'python was killed: app-foo.service reached the memory limit',
        'the disk ran below its warning line',
        'setting theme changed',
        'rollback to clacoto 1.0',
        'release clacoto 1.1 done',
        'tests wrote into the real home: 3 writes']
    assert rows[0]['at'] == datetime.fromtimestamp(rows[0]['t']).strftime('%Y-%m-%dT%H:%M')
    assert rows[0]['area'] == 'Services' and rows[0]['level'] == 'bad'
    assert rows[0]['detail'] == '' and rows[0]['project'] == TOOL_STATS_LAYER_BUCKET


def test_a_setting_row_without_a_name_is_not_an_event():
    """An old journal row cut to its size alone has nothing to tell."""
    data, items = {}, {}
    event_page_collect([_row(1_700_000_300.0, 'setting.set', {'truncated': True, 'bytes': 20000})],
                       data, items)
    assert not items.get('events') and not data


def test_collect_caps_items_at_two_thousand_newest_first():
    """`items.events` keeps at most 2000 rows, the newest first."""
    journal = [_row(1_700_000_000.0 + i, 'setting.set', {'key': f'k{i}', 'old': '', 'new': 'x'})
               for i in range(2100)]
    data, items = {}, {}
    event_page_collect(journal, data, items)
    rows = list(items['events'].values())
    assert len(rows) == EVENT_PAGE_ITEMS_CAP
    assert rows[0]['t'] == 1_700_000_000.0 + 2099
    assert rows[-1]['t'] == 1_700_000_000.0 + 100
    assert all(rows[i]['t'] > rows[i + 1]['t'] for i in range(len(rows) - 1))


def test_collect_hour_pass_uses_the_hour_bucket_key():
    """The rolling-24 h pass buckets by hour, not by day."""
    journal = [_row(1_700_000_000.0, 'setting.set', {'key': 'theme', 'old': '', 'new': 'light'})]
    data, items = {}, {}
    event_page_collect(journal, data, items, bucket_key=tool_stats_base_hour_key)
    hour = tool_stats_base_hour_key(1_700_000_000.0)
    assert list(data) == [hour]                     # the epoch's local hour bucket
    assert data[hour][TOOL_STATS_HOST_BUCKET]['events'] == 1


def test_event_page_table_has_the_old_kinds_and_event_note():
    """One table: every old page kind plus `event.note`, each a function(payload, event)."""
    assert set(EVENT_PAGE_RECORDS) == {
        'tests.home_write', 'deploy.release', 'setting.set', 'machine.oom',
        'machine.service', 'machine.disk', 'event.note'}
    assert all(callable(one) for one in EVENT_PAGE_RECORDS.values())


def test_event_note_record_takes_its_fields_and_keeps_html_as_text():
    """A note declares area, level, title, detail and project; HTML stays plain text in the row."""
    event = _row(1_700_000_000.0, 'event.note', {
        'area': 'Files', 'level': 'warn', 'title': 'disk <full>', 'detail': '<b>one line</b>',
        'project': 'clacoto', 'source': 'me'})
    rec = event_page_record(event)
    assert rec == {'t': 1_700_000_000.0, 'area': 'Files', 'level': 'warn', 'project': 'clacoto',
                   'title': 'disk <full>', 'detail': '<b>one line</b>'}
    data, items = {}, {}
    event_page_collect([event], data, items)
    item = next(iter(items['events'].values()))
    assert item['area'] == 'Files' and item['level'] == 'warn'
    assert item['title'] == 'disk <full>' and item['detail'] == '<b>one line</b>'
    assert 'area_Files' in next(iter(data.values()))['clacoto']


def test_fixed_at_closes_bad_and_warn_rows_with_a_later_closing_event():
    """A later closing event of the same subject sets fixed_at on the row; counts stay as before."""
    journal = [
        _row(100.0, 'event.note', {'area': 'Jobs', 'level': 'bad', 'title': 'job a failed',
                                   'subject': 'job:acme-addon/a'}),
        _row(110.0, 'event.note', {'area': 'Jobs', 'level': 'warn', 'title': 'job b warn',
                                   'subject': 'job:acme-addon/b'}),
        _row(120.0, 'event.note', {'area': 'Jobs', 'level': 'info', 'title': 'job a works again',
                                   'subject': 'job:acme-addon/a', 'closes': True}),
        _row(130.0, 'event.note', {'area': 'Files', 'level': 'warn', 'title': 'no subject'}),
    ]
    data, items = {}, {}
    event_page_collect(journal, data, items)
    rows = {row['title']: row for row in items['events'].values()}
    assert rows['job a failed']['fixed_at'] == 120.0
    assert 'fixed_at' not in rows['job b warn']
    assert 'fixed_at' not in rows['job a works again']
    assert 'fixed_at' not in rows['no subject']
    assert rows['job a works again']['level'] == 'info'
    bucket = next(iter(data.values()))[TOOL_STATS_HOST_BUCKET]
    assert bucket['events'] == 4 and bucket['events_bad'] == 1 and bucket['events_warn'] == 2
    # The closing row is an ordinary info item and still counts in the chart buckets.
    assert rows['job a works again']['project'] == TOOL_STATS_HOST_BUCKET


def test_fixed_at_uses_a_closing_event_outside_the_shown_rows():
    """A closing row outside the shown days still fixes the failure inside them."""
    shown = [
        _row(100.0, 'event.note', {'area': 'Jobs', 'level': 'bad', 'title': 'job a failed',
                                   'subject': 'job:acme-addon/a'}),
    ]
    closings = [_row(200.0, 'event.note', {'area': 'Jobs', 'level': 'info',
                                           'title': 'job a works again',
                                           'subject': 'job:acme-addon/a', 'closes': True})]
    data, items = {}, {}
    event_page_collect(shown, data, items, closings=closings)
    rows = list(items['events'].values())
    assert len(rows) == 1 and rows[0]['fixed_at'] == 200.0


def test_new_failure_after_closing_is_open_and_two_subjects_do_not_mix():
    """A failure after its closing stays open; another subject's closing never fixes it."""
    journal = [
        _row(100.0, 'event.note', {'area': 'Jobs', 'level': 'bad', 'title': 'a fails',
                                   'subject': 'job:acme-addon/a'}),
        _row(110.0, 'event.note', {'area': 'Jobs', 'level': 'bad', 'title': 'b fails',
                                   'subject': 'job:acme-addon/b'}),
        _row(200.0, 'event.note', {'area': 'Jobs', 'level': 'info', 'title': 'a works again',
                                   'subject': 'job:acme-addon/a', 'closes': True}),
        _row(300.0, 'event.note', {'area': 'Jobs', 'level': 'bad', 'title': 'a fails again',
                                   'subject': 'job:acme-addon/a'}),
    ]
    data, items = {}, {}
    event_page_collect(journal, data, items)
    rows = {row['title']: row for row in items['events'].values()}
    assert rows['a fails']['fixed_at'] == 200.0
    assert 'fixed_at' not in rows['b fails']
    assert 'fixed_at' not in rows['a fails again']
    assert 'fixed_at' not in rows['a works again']


def test_event_note_record_keeps_subject_and_closing_flag_conditionally():
    """The page record carries subject/closes only when the note has them; old records stay exact."""
    event = _row(1.0, 'event.note', {'area': 'Jobs', 'level': 'warn', 'title': 'job failed',
                                     'subject': 'job:acme-addon/nightly'})
    rec = event_page_record(event)
    assert rec['subject'] == 'job:acme-addon/nightly' and 'closes' not in rec
    event = _row(2.0, 'event.note', {'area': 'Jobs', 'level': 'info', 'title': 'works again',
                                     'subject': 'job:acme-addon/nightly', 'closes': True})
    rec = event_page_record(event)
    assert rec['subject'] == 'job:acme-addon/nightly' and rec['closes'] is True


def test_event_note_without_a_time_or_bad_level_is_not_an_event():
    """The page keeps only notes with a time and a level it knows."""
    assert event_page_record(_row(0, 'event.note',
                                  {'area': 'Files', 'level': 'warn', 'title': 'x'})) is None
    assert event_page_record(_row(1.0, 'event.note',
                                  {'area': 'Files', 'level': 'nope', 'title': 'x'})) is None



def test_noop_switch_is_no_page_event_and_a_release_names_its_package():
    """A switch with equal versions is not shown; a release title names the add-on package."""
    row = _row(1_700_000_700.0, 'deploy.release', {
        'repo': 'alpha-addon', 'action': 'switch', 'package': 'alpha-addon',
        'version_from': '1.0', 'version_to': '1.0', 'result': 'live'})
    assert event_page_record(row) is None
    row = _row(1_700_000_800.0, 'deploy.release', {
        'repo': 'alpha-addon', 'action': 'release', 'package': 'core',
        'version_from': '0.1.123', 'version_to': '0.1.124', 'result': 'released'})
    record = event_page_record(row)
    assert record['title'] == 'release alpha-addon 0.1.124 done'
    assert record['detail'] == '0.1.123 -> 0.1.124: released'


def test_old_release_row_and_event_note_are_one_page_item():
    """The journal row stays for statistics; the page counts the same switch once."""
    payload = {'repo': 'clacoto', 'action': 'switch', 'package': 'clacoto',
               'version_from': '1.0', 'version_to': '1.1', 'result': 'live'}
    detail = '1.0 -> 1.1: live'
    journal = [
        _row(1_700_000_100.0, 'deploy.release', payload),
        _row(1_700_000_100.0, 'event.note', {
            'area': 'Releases', 'level': 'info', 'title': 'switch to clacoto 1.1',
            'detail': detail, 'project': 'clacoto'}),
    ]
    data, items = {}, {}
    event_page_collect(journal, data, items)
    rows = list(items['events'].values())
    assert len(rows) == 1 and rows[0]['title'] == 'switch to clacoto 1.1'

def test_derived_subject_fits_the_note_limit_and_names_area_project_title():
    """The derived subject is `row:<area>/<project>/<title>`, cut to the note limit."""
    assert event_page_derived_subject('Disk', 'shop', 'disk is full') == \
        'row:Disk/shop/disk is full'
    long_subject = event_page_derived_subject('Tests', 'shop', 'x' * 300)
    assert len(long_subject) == EVENT_NOTE_SUBJECT_CHARS
    assert long_subject.startswith('row:Tests/shop/')
    assert event_page_derived_subject('', 'shop', 'title') == ''


def test_a_row_without_a_subject_is_closed_by_its_derived_subject():
    """A machine bad row with no subject is fixed by a closing event of its derived subject."""
    derived = event_page_derived_subject(
        'Services', TOOL_STATS_LAYER_BUCKET, 'unit-a.service failed')
    journal = [
        _row(100.0, 'machine.service',
             {'unit': 'unit-a.service', 'state': 'failed', 'key': 'a'},
             project=TOOL_STATS_LAYER_BUCKET),
        _row(200.0, 'event.note', {'area': 'Services', 'level': 'info',
                                   'title': 'unit-a.service works again', 'detail': 'restarted',
                                   'subject': derived, 'closes': True}),
    ]
    data, items = {}, {}
    event_page_collect(journal, data, items)
    rows = {row['title']: row for row in items['events'].values()}
    assert rows['unit-a.service failed']['fixed_at'] == 200.0
    assert rows['unit-a.service failed']['fixed_note'] == 'restarted'
    assert rows['unit-a.service failed']['fixed_by'] == 'auto'
    assert rows['unit-a.service failed']['subject'] == derived


def test_an_answer_closing_carries_fixed_by_answer_and_the_same_alert_later_is_open():
    """An `answered` closing fixes earlier rows with its detail; a later same alert stays open."""
    derived = event_page_derived_subject('Disk', TOOL_STATS_HOST_BUCKET,
                                         'the disk ran below its warning line')
    journal = [
        _row(100.0, 'machine.disk', {'free_gb': 0.5, 'need_gb': 2.0}),
        _row(200.0, 'event.note', {'area': 'Disk', 'level': 'info', 'title': 'disk dealt with',
                                   'detail': 'cleaned old logs', 'subject': derived,
                                   'closes': True, 'answered': True}),
        _row(300.0, 'machine.disk', {'free_gb': 0.4, 'need_gb': 2.0}),
    ]
    data, items = {}, {}
    event_page_collect(journal, data, items)
    rows = sorted(items['events'].values(), key=lambda row: row['t'])
    assert len(rows) == 2                       # the answer itself makes no row
    assert rows[0]['t'] == 100.0
    assert rows[0]['fixed_at'] == 200.0 and rows[0]['fixed_note'] == 'cleaned old logs'
    assert rows[0]['fixed_by'] == 'answer'
    assert rows[0]['subject'] == derived
    assert 'fixed_at' not in rows[1]            # the same alert later is a new open alert


def test_a_closing_at_the_same_time_fixes_and_an_unknown_detail_is_empty():
    """A closing at the row's own time counts (at or before); no detail means fixed_note ''."""
    journal = [
        _row(100.0, 'event.note', {'area': 'Jobs', 'level': 'bad', 'title': 'job fails',
                                   'subject': 'job:alpha-addon/job'}),
        _row(100.0, 'event.note', {'area': 'Jobs', 'level': 'info', 'title': 'job works again',
                                   'subject': 'job:alpha-addon/job', 'closes': True}),
    ]
    data, items = {}, {}
    event_page_collect(journal, data, items)
    rows = {row['title']: row for row in items['events'].values()}
    assert rows['job fails']['fixed_at'] == 100.0
    assert rows['job fails']['fixed_note'] == '' and rows['job fails']['fixed_by'] == 'auto'


def _row(t, kind, payload, cwd='', project=''):
    return {'t': t, 'kind': kind, 'payload': payload, 'cwd': cwd, 'project': project}
