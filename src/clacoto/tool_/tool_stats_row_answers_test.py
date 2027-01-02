"""The overview answers of `meta.row_answers`: newest per subject, kept 90 days."""
from clacoto.tool_.tool_stats_row_answers import TOOL_STATS_ROW_ANSWERS_KEEP_DAYS, tool_stats_row_answers

NOW = 1_800_000_000.0
DAY = 86400


def test_only_answered_overview_notes_count_and_the_newest_wins():
    """An answered `overview:` note is kept once, newest first; the rest is left out."""
    journal = [
        _note(NOW - DAY, 'overview:hooks/slow:x', detail='old note'),
        _note(NOW - 3600, 'overview:hooks/slow:x', detail='new note'),
        _note(NOW - 3600, 'overview:hooks/slow:y', closes=True, answered=False),
        _note(NOW - 3600, 'overview:hooks/slow:z', closes=False, answered=True),
        _note(NOW - 3600, 'row:Tests/shop/run', detail='an alert answer'),
        _note(NOW - 3600, 'overview:deploy/a|b|1.0', detail='no flags', kind='deploy.integrate'),
    ]
    assert tool_stats_row_answers(journal, NOW) == {
        'overview:hooks/slow:x': {'t': NOW - 3600, 'note': 'new note'}}


def test_answers_older_than_ninety_days_leave():
    """The 90-day cut keeps a fresh answer and drops one just past it."""
    journal = [
        _note(NOW - (TOOL_STATS_ROW_ANSWERS_KEEP_DAYS - 1) * DAY, 'overview:dsh/card-1',
              detail='still kept'),
        _note(NOW - (TOOL_STATS_ROW_ANSWERS_KEEP_DAYS + 1) * DAY, 'overview:dsh/card-2',
              detail='gone'),
    ]
    assert tool_stats_row_answers(journal, NOW) == {
        'overview:dsh/card-1': {'t': NOW - (TOOL_STATS_ROW_ANSWERS_KEEP_DAYS - 1) * DAY,
                                'note': 'still kept'}}


def _note(t, subject, detail='done', closes=True, answered=True, kind='event.note'):
    """One journal answer row; the flags name what it carries."""
    return {'t': t, 'kind': kind, 'payload': {'subject': subject, 'detail': detail,
                                               'closes': closes, 'answered': answered}}


