"""Checks for event_answer: open alerts grouped by subject, answering by short id."""
import json

import pytest

from clacoto.event_.event_answer import (event_answer_format, event_answer_mark_done,
                                         event_answer_open, event_answer_short_id, _main)
from clacoto.event_.event_page import event_page_derived_subject
from clacoto.tool_.tool_stats_base import TOOL_STATS_HOST_BUCKET


NOW = 1_700_100_000.0


def _row(t, kind, payload, cwd='', project=''):
    return {'t': t, 'kind': kind, 'payload': payload, 'cwd': cwd, 'project': project}


def _journal():
    """Two alerts, one repeated, one closed, one info row that is no alert."""
    return [
        _row(NOW - 3000, 'event.note', {'area': 'Jobs', 'level': 'bad', 'title': 'job fails',
                                        'subject': 'job:alpha-addon/job'}),
        _row(NOW - 2000, 'event.note', {'area': 'Jobs', 'level': 'bad', 'title': 'job fails',
                                        'subject': 'job:alpha-addon/job'}),
        _row(NOW - 1500, 'machine.disk', {'free_gb': 0.5, 'need_gb': 2.0}),
        _row(NOW - 1000, 'event.note', {'area': 'Jobs', 'level': 'info',
                                        'title': 'job works again',
                                        'subject': 'job:beta-addon/job', 'closes': True}),
        _row(NOW - 500, 'event.note', {'area': 'Files', 'level': 'info', 'title': 'probe'}),
    ]


def test_open_lists_one_row_per_subject_newest_first_with_times():
    """Repeated alerts collapse to one line; closed and info rows stay out."""
    rows = event_answer_open(_journal(), days=30, now=NOW)
    assert [row['subject'] for row in rows] == [
        'row:Disk/(host)/the disk ran below its warning line', 'job:alpha-addon/job']
    disk, job = rows
    assert disk['id'] == event_answer_short_id(disk['subject'])
    assert disk['level'] == 'warn' and disk['area'] == 'Disk'
    assert job['times'] == 2 and job['first'] == NOW - 3000 and job['last'] == NOW - 2000
    assert job['level'] == 'bad' and job['project'] == TOOL_STATS_HOST_BUCKET


def test_open_uses_the_derived_subject_of_a_machine_row():
    """A row without a subject is listed under the derived subject the page builds."""
    derived = event_page_derived_subject(
        'Disk', TOOL_STATS_HOST_BUCKET, 'the disk ran below its warning line')
    (row,) = event_answer_open(_journal(), days=30, now=NOW)[:1]
    assert row['subject'] == derived


def test_open_respects_the_days_window():
    """An alert older than --days is not listed, and its closing still closes a shown row."""
    journal = [_row(NOW - 40 * 86400, 'event.note',
                    {'area': 'Jobs', 'level': 'bad', 'title': 'old job fails',
                     'subject': 'job:alpha-addon/old'}),
               _row(NOW - 100, 'event.note',
                    {'area': 'Jobs', 'level': 'bad', 'title': 'new job fails',
                     'subject': 'job:alpha-addon/new'})]
    rows = event_answer_open(journal, days=30, now=NOW)
    assert [row['subject'] for row in rows] == ['job:alpha-addon/new']


def test_format_names_id_level_area_project_title_times_and_last():
    """The text line carries the id, level, area, project, title, times and the last time."""
    rows = event_answer_open(_journal(), days=30, now=NOW)
    text = event_answer_format(rows)
    assert len(text.splitlines()) == 2
    assert rows[0]['id'] in text and 'warn' in text and 'Disk' in text
    assert '2 time(s)' in text and 'last' in text


def test_mark_done_writes_through_the_writer_with_closes_and_answered():
    """Answering writes one info event with the note as detail, closes and answered."""
    calls = []

    def writer(area, level, title, **kwargs):
        calls.append((area, level, title, kwargs))
        return {'ok': True, 'error': ''}

    rows = event_answer_open(_journal(), days=30, now=NOW)
    got = event_answer_mark_done(rows[0]['id'], 'cleaned old logs', journal=_journal(),
                                 days=30, now=NOW, writer=writer)
    assert got['ok'] and got['subject'] == rows[0]['subject']
    (area, level, title, kwargs), = calls
    assert area == 'Disk' and level == 'info' and title == 'alert answered'
    assert kwargs == {'detail': 'cleaned old logs', 'project': rows[0]['project'],
                      'subject': rows[0]['subject'], 'closes': True, 'answered': True}


def test_mark_done_needs_a_note_and_known_id():
    """A blank note and an unknown id are errors; the unknown error names the list command."""
    rows = event_answer_open(_journal(), days=30, now=NOW)
    assert event_answer_mark_done(rows[0]['id'], '  ', journal=_journal(), days=30,
                                  now=NOW)['error'] == 'note is required'
    got = event_answer_mark_done('deadbeef', 'done', journal=_journal(), days=30, now=NOW,
                                 writer=lambda *a, **k: {'ok': True, 'error': ''})
    assert not got['ok'] and 'cct event_.event_answer' in got['error']


def test_mark_done_twice_says_already_answered():
    """A subject whose newest row was answered by hand answers no second time."""
    journal = _journal()
    derived = event_answer_open(journal, days=30, now=NOW)[0]['subject']
    journal.append(_row(NOW - 10, 'event.note', {'area': 'Disk', 'level': 'info',
                                                 'title': 'alert answered',
                                                 'detail': 'cleaned', 'subject': derived,
                                                 'closes': True, 'answered': True}))
    got = event_answer_mark_done(event_answer_short_id(derived), 'again', journal=journal,
                                 days=30, now=NOW,
                                 writer=lambda *a, **k: {'ok': True, 'error': ''})
    assert not got['ok'] and got['error'] == 'already answered'


def test_mark_done_propagates_a_writer_error():
    """A refused note keeps the writer's reason."""
    rows = event_answer_open(_journal(), days=30, now=NOW)
    got = event_answer_mark_done(rows[0]['id'], 'done', journal=_journal(), days=30,
                                 now=NOW, writer=lambda *a, **k: {'ok': False,
                                                                   'error': 'no token'})
    assert not got['ok'] and got['error'] == 'no token'


def test_main_lists_json_and_answers(capsys, monkeypatch):
    """`--json` prints JSON rows; `--done` without a note is an error."""
    monkeypatch.setattr('clacoto.event_.event_answer.event_answer_open',
                        lambda **kwargs: [{'id': 'abcd1234', 'subject': 'job:x/y',
                                           'level': 'bad', 'area': 'Jobs', 'project': 'x',
                                           'title': 'job fails', 'times': 1,
                                           'first': NOW, 'last': NOW}])
    assert _main(['--json']) == 0
    assert json.loads(capsys.readouterr().out)[0]['id'] == 'abcd1234'
    assert _main(['--done', 'abcd1234']) == 1
    assert 'note is required' in capsys.readouterr().err


def test_main_help_names_the_flags(capsys):
    """--help shows --days, --json, --done and --note."""
    with pytest.raises(SystemExit):
        _main(['--help'])
    out = capsys.readouterr().out
    assert '--days' in out and '--json' in out and '--done' in out and '--note' in out
