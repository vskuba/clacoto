"""Tests of the settings guard: the real file is refused under pytest/sandbox/CLACOTO_TEST.

Search: settings guard tests, real settings file refused under pytest, CLACOTO_TEST guard test.
"""
from clacoto.clacoto import clacoto_settings_guard as guard
from clacoto_tools.config_.config_setting import config_setting_set


def test_guard_markers_cover_pytest_sandbox_and_explicit_test_switch():
    """Each non-production marker turns the guard on; a plain production env leaves it off."""
    assert guard.clacoto_settings_guard_active({'CLACOTO_TEST': '1'}, {})
    assert guard.clacoto_settings_guard_active({'PYTEST_CURRENT_TEST': 'x'}, {})
    assert guard.clacoto_settings_guard_active({'CLACOTO_TESTS_SANDBOX': 'bwrap'}, {})
    assert guard.clacoto_settings_guard_active(
        {'CLACOTO_TESTS_SANDBOX_REAL_HOME': '/home/x'}, {})
    assert guard.clacoto_settings_guard_active({}, {'pytest': object()})
    assert not guard.clacoto_settings_guard_active({}, {})


def test_guard_refuses_the_real_settings_file_and_keeps_the_scratch_file(tmp_path, monkeypatch):
    """The real target is refused with an error; a scratch target under the same process works."""
    real_home = tmp_path / 'real-home'
    real_file = real_home / '.config' / 'clacoto' / 'settings.json'
    scratch = tmp_path / 'scratch' / 'settings.json'
    monkeypatch.setenv('CLACOTO_TESTS_SANDBOX_REAL_HOME', str(real_home))
    monkeypatch.setenv('CLACOTO_SETTINGS_FILE', str(real_file))
    assert guard.clacoto_settings_guard_install()
    refused = config_setting_set({'loop.quiet_hours': ''})
    assert refused['ok'] is False
    assert 'refusing to write the real settings file' in refused['errors']['_file']
    assert not real_file.exists()

    monkeypatch.setenv('CLACOTO_SETTINGS_FILE', str(scratch))
    saved = config_setting_set({'loop.quiet_hours': ''})
    assert saved['ok'] is True
    assert scratch.is_file()


def test_guard_uses_the_passwd_home_when_the_sandbox_marker_is_absent(tmp_path, monkeypatch):
    """Without the sandbox marker the real home still comes from the owner's passwd entry."""
    monkeypatch.delenv('CLACOTO_TESTS_SANDBOX_REAL_HOME', raising=False)
    monkeypatch.setattr(guard, 'clacoto_settings_real_home',
                        lambda env=None: tmp_path / 'owner-home')
    assert guard.clacoto_settings_real_file() == (
        tmp_path / 'owner-home' / '.config' / 'clacoto' / 'settings.json')
    monkeypatch.setenv('CLACOTO_SETTINGS_FILE', str(tmp_path / 'owner-home' / '.config' /
                                                     'clacoto' / 'settings.json'))
    refused = config_setting_set({'loop.quiet_hours': ''})
    assert refused['ok'] is False
    assert 'refusing to write the real settings file' in refused['errors']['_file']
