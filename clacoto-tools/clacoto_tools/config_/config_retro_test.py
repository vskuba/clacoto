"""Tests of the retro-channel and creation-loop settings shapes, readers and validation.

Search: retro channel setting tests, quiet hours tests, creation maturity threshold tests.
"""
import time

from clacoto_tools.config_ import config_retro as C
from clacoto_tools.config_.config_setting import config_setting_set




def test_default_channels_are_the_native_agent_only():
    """A fresh store watches the native Agent tool and names no other system."""
    rows = C.config_retro_channels_get()
    assert rows == [{'name': 'native', 'tool': 'Agent', 'out': '', 'in': '', 'out_field': 'prompt'}]


def test_channel_validation_refuses_bad_shapes_and_regexes():
    """The setting check reports a non-array, a missing tool, a bad regex and a duplicate name."""
    assert C.config_retro_channels_error('[{"tool": "Agent"}]') == ''
    assert 'JSON' in C.config_retro_channels_error('{')
    assert 'array' in C.config_retro_channels_error('{}')
    assert 'tool is required' in C.config_retro_channels_error('[{"out": "x"}]')
    assert 'not a valid regular expression' in C.config_retro_channels_error(
        '[{"tool": "Bash", "out": "("}]')
    assert 'duplicate name' in C.config_retro_channels_error(
        '[{"name": "a", "tool": "Bash"}, {"name": "a", "tool": "Read"}]')
    assert 'out_field' in C.config_retro_channels_error(
        '[{"tool": "Agent", "out_field": " "}]')


def test_channel_match_uses_tool_and_direction_patterns():
    """OUT and IN patterns are independent; an empty pattern matches every call of that tool."""
    channel = {'name': 'toy', 'tool': 'Bash', 'out': '^toytask (new|ask)',
               'in': '^toytask (wait|answer)'}
    assert C.config_retro_channel_match(channel, 'out', 'bash', 'toytask new x')
    assert C.config_retro_channel_match(channel, 'in', 'Bash', 'toytask wait c1')
    assert not C.config_retro_channel_match(channel, 'in', 'Bash', 'toytask new x')
    assert not C.config_retro_channel_match(channel, 'out', 'Read', 'toytask new x')
    assert C.config_retro_channel_match({'tool': 'Agent'}, 'in', 'Agent', '')


def test_command_match_accepts_either_direction_and_skips_other_tools():
    """A shell command belongs to a channel when its OUT or IN pattern matches."""
    _channels([{'name': 'toy', 'tool': 'Bash', 'out': '^toytask (new|ask)',
                'in': '^toytask (wait|answer)'}])
    assert C.config_retro_channel_command_match('toytask new x')
    assert C.config_retro_channel_command_match('toytask wait c1')
    assert not C.config_retro_channel_command_match('git status')
    assert not C.config_retro_channel_command_match('toytask new x', tool='Read')


def test_quiet_hours_validation_bounds_and_overnight():
    """Quiet hours are empty or one non-empty HH:MM-HH:MM interval, including across midnight."""
    assert C.config_retro_quiet_error('') == ''
    assert C.config_retro_quiet_error('22:00-07:00') == ''
    assert C.config_retro_quiet_error('22:00-22:00')
    assert C.config_retro_quiet_error('7:00-8:00')
    assert C.config_retro_quiet_bounds('22:30-07:15') == (1350, 435)
    assert C.config_retro_quiet_bounds('bad') == (0, 0)
    noon = time.mktime((2026, 1, 1, 12, 0, 0, 0, 0, -1))
    night = time.mktime((2026, 1, 1, 23, 0, 0, 0, 0, -1))
    assert not C.config_retro_quiet_now(noon)


def test_quiet_now_honours_the_setting_and_crosses_midnight():
    """A configured overnight window covers late evening and early morning, not noon."""
    assert config_setting_set({'loop.quiet_hours': '22:00-07:00'})['ok']
    night = time.mktime((2026, 1, 1, 23, 0, 0, 0, 0, -1))
    morning = time.mktime((2026, 1, 2, 3, 0, 0, 0, 0, -1))
    noon = time.mktime((2026, 1, 1, 12, 0, 0, 0, 0, -1))
    assert C.config_retro_quiet_now(night)
    assert C.config_retro_quiet_now(morning)
    assert not C.config_retro_quiet_now(noon)


def test_quiet_now_honours_same_day_window():
    """A same-day quiet interval covers only its own hours."""
    assert config_setting_set({'loop.quiet_hours': '09:00-17:00'})['ok']
    noon = time.mktime((2026, 1, 1, 12, 0, 0, 0, 0, -1))
    evening = time.mktime((2026, 1, 1, 20, 0, 0, 0, 0, -1))
    assert C.config_retro_quiet_now(noon)
    assert not C.config_retro_quiet_now(evening)


def test_create_maturity_needs_occurrences_and_sessions_or_days():
    """Three occurrences across two sessions — or two days — mature; one session is not enough."""
    assert not C.config_retro_matured_create({'occurrences': 2, 'sessions': 2, 'days': 2})
    assert C.config_retro_matured_create({'occurrences': 3, 'sessions': 2, 'days': 1})
    assert C.config_retro_matured_create({'occurrences': 3, 'sessions': 1, 'days': 2})
    assert not C.config_retro_matured_create({'occurrences': 3, 'sessions': 1, 'days': 1})


def test_create_maturity_honours_the_threshold_settings():
    """Thresholds are settings: raising occurrences makes the same decision immature."""
    assert config_setting_set({'loop.create_min_occurrences': 5})['ok']
    assert not C.config_retro_matured_create({'occurrences': 3, 'sessions': 3, 'days': 3})
    assert C.config_retro_matured_create({'occurrences': 5, 'sessions': 2, 'days': 1})


def test_improve_maturity_needs_three_shows_and_honours_the_setting():
    """A shown-not-run improve matures at three occurrences; the setting raises the bar."""
    assert not C.config_retro_matured_improve({'occurrences': 2})
    assert C.config_retro_matured_improve({'occurrences': 3})
    assert config_setting_set({'loop.improve_min_occurrences': 5})['ok']
    assert not C.config_retro_matured_improve({'occurrences': 4})
    assert C.config_retro_matured_improve({'occurrences': 5})


def test_archive_days_defaults_to_thirty_and_honours_the_setting():
    """The archive window is the 30-day default and follows its setting."""
    assert C.config_retro_archive_days() == 30
    assert config_setting_set({'loop.archive_days': 45})['ok']
    assert C.config_retro_archive_days() == 45



def _channels(value):
    assert config_setting_set({'retro.channels': value})['ok']
