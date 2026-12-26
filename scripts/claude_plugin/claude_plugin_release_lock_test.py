"""`claude_plugin_release_lock_test`: one answer for a release-held data directory."""
import json

from claude_plugin import claude_plugin_release_lock


def test_release_lock_helper_sees_release_hold_in_lint_and_session(tmp_path):
    """A release lock is visible through the one helper and both wrapper callers."""
    from clacoto.release_rule_ import release_part_generation as dm
    from clacoto.deploy_ import deploy_ship_release as release
    from claude_plugin import claude_plugin_venv

    data = tmp_path / 'data'
    handle, path = release._ship_release_lock_acquire(data, 'test', {})
    try:
        assert claude_plugin_release_lock.claude_plugin_release_lock_held(data) is True
        assert dm._lint_release_lock_held(data) is True
        assert claude_plugin_venv._venv_ship_lock_held(data) is True
    finally:
        release._ship_lock_release(handle)
    assert claude_plugin_release_lock.claude_plugin_release_lock_held(data) is False
    assert dm._lint_release_lock_held(data) is False
    assert claude_plugin_venv._venv_ship_lock_held(data) is False
    assert path.is_file()


def test_release_lock_helper_ignores_a_stale_ship_lock_file(tmp_path):
    """A leftover holder file without the directory flock is not a held release lock."""
    data = tmp_path / 'data'
    data.mkdir()
    (data / 'ship.lock').write_text(json.dumps({'pid': 999999}), encoding='utf-8')
    assert claude_plugin_release_lock.claude_plugin_release_lock_held(data) is False
