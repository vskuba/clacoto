"""Tests of the maintainer-mode module: checkout validation, the mode state, the active flag.

Search: universal maintainer mode tests, universal checkout validation tests, universal mode tests.
"""
import json

from clacoto_tools.config_.config_setting import config_setting_set
from clacoto.tool_ import tool_loop_universal as U


def test_checkout_error_empty_path_is_no_error():
    """An empty path is the ordinary default, not an error."""
    assert U.tool_loop_universal_checkout_error('') == ''
    assert U.tool_loop_universal_checkout_error(None) == ''


def test_checkout_error_rejects_a_path_that_is_not_a_directory(tmp_path):
    """A path that is not a directory is refused, with the reason named."""
    missing = tmp_path / 'nope'
    assert U.tool_loop_universal_checkout_error(str(missing)) == 'not a directory'


def test_checkout_error_rejects_a_plain_directory(tmp_path):
    """A directory without `.git`, then without the marker, is refused with the reason."""
    plain = tmp_path / 'plain'
    plain.mkdir()
    assert U.tool_loop_universal_checkout_error(str(plain)) == 'not a git checkout (no .git)'
    (plain / '.git').mkdir()
    assert U.tool_loop_universal_checkout_error(str(plain)) == (
        'no universal_tools.json marker at the repo root')


def test_checkout_error_rejects_a_bad_marker(tmp_path):
    """A marker that is not valid JSON, or has no truthy `marker` key, is refused."""
    checkout = _checkout(tmp_path)
    marker = checkout / U.UNIVERSAL_TOOLS_MARKER
    marker.write_text('not json', encoding='utf-8')
    assert U.tool_loop_universal_checkout_error(str(checkout)) == (
        'universal_tools.json is not valid JSON')
    marker.write_text(json.dumps({'marker': False}), encoding='utf-8')
    assert U.tool_loop_universal_checkout_error(str(checkout)) == (
        'universal_tools.json has no truthy marker key')


def test_checkout_error_accepts_a_valid_checkout(tmp_path):
    """A git directory carrying a truthy marker is a valid universal-tools checkout."""
    assert U.tool_loop_universal_checkout_error(str(_checkout(tmp_path))) == ''


def test_mode_off_without_a_setting():
    """With no setting, maintainer mode is off and no universal candidate is offered."""
    assert config_setting_set({'loop.universal_checkout': ''})['ok']
    assert U.tool_loop_universal_mode() == {'enabled': False, 'checkout': '', 'valid': False,
                                            'warning': ''}
    assert U.tool_loop_universal_active() is False


def test_mode_on_with_a_valid_checkout(tmp_path):
    """A valid checkout turns maintainer mode on and offers universal candidates."""
    checkout = _checkout(tmp_path)
    assert config_setting_set({'loop.universal_checkout': str(checkout)})['ok']
    mode = U.tool_loop_universal_mode()
    assert mode['enabled'] and mode['valid'] and mode['checkout'] == str(checkout)
    assert mode['warning'] == ''
    assert U.tool_loop_universal_active() is True


def test_mode_warns_and_stays_project_only_on_a_bad_checkout(tmp_path):
    """An invalid checkout warns once (in the mode) and keeps the mode project-only."""
    plain = tmp_path / 'plain'
    plain.mkdir()
    assert config_setting_set({'loop.universal_checkout': str(plain)})['ok']
    mode = U.tool_loop_universal_mode()
    assert mode['enabled'] and not mode['valid']
    assert 'not a git checkout' in mode['warning']
    assert 'staying project-only' in mode['warning']
    assert U.tool_loop_universal_active() is False


def test_mode_off_without_error_on_an_absent_checkout(tmp_path):
    """A deleted checkout path (the live case of 2026-12-21) is maintainer mode OFF, not a raise.

    The setting pointed at a removed card worktree: the mode must read as off (no universal
    candidates anywhere), name the absent path in its warning, and never throw through a hook.
    """
    absent = tmp_path / 'deleted-worktree'
    U._WARNED_ABSENT.discard(str(absent))
    assert config_setting_set({'loop.universal_checkout': str(absent)})['ok']

    mode = U.tool_loop_universal_mode()

    assert mode['enabled'] is False                     # treated as maintainer mode off
    assert mode['checkout'] == str(absent) and mode['valid'] is False
    assert 'does not exist' in mode['warning'] and 'off' in mode['warning']
    assert U.tool_loop_universal_active() is False


def test_mode_absent_checkout_warns_once_per_process(tmp_path, capsys):
    """One stderr warning for an absent checkout, however many times the hook reads the mode."""
    absent = tmp_path / 'gone'
    U._WARNED_ABSENT.discard(str(absent))
    assert config_setting_set({'loop.universal_checkout': str(absent)})['ok']

    U.tool_loop_universal_mode()
    U.tool_loop_universal_mode()
    U.tool_loop_universal_active()

    err = capsys.readouterr().err
    assert err.count('does not exist') == 1
    assert str(absent) in err


def test_mode_never_raises_on_an_unusable_path(tmp_path):
    """A path the filesystem refuses to answer for is still a mode read, never a raised hook."""
    too_long = str(tmp_path / ('x' * 400))              # a name over the per-component limit
    U._WARNED_ABSENT.discard(too_long)
    assert config_setting_set({'loop.universal_checkout': too_long})['ok']

    mode = U.tool_loop_universal_mode()                 # must not raise

    assert mode['enabled'] is False or mode['warning']  # off, or a named refusal — never silence


def _checkout(tmp_path):
    """A minimal valid universal-tools checkout: a git dir with a truthy marker."""
    checkout = tmp_path / 'universal'
    (checkout / '.git').mkdir(parents=True)
    (checkout / U.UNIVERSAL_TOOLS_MARKER).write_text(
        json.dumps({'marker': True}), encoding='utf-8')
    return checkout