"""Tests for the pool's launch mode — offline, Chromium is not started."""
import pytest

import clacoto_tools.browser.browser_pool as pool


def test_headless_by_default(monkeypatch):
    """No variable at all — headless: current callers don't notice the edit."""
    monkeypatch.delenv('BROWSER_POOL_HEADLESS', raising=False)
    assert pool._pool_headless() is True


def test_headless_on_one(monkeypatch):
    monkeypatch.setenv('BROWSER_POOL_HEADLESS', '1')
    assert pool._pool_headless() is True


def test_headful_on_zero(monkeypatch):
    monkeypatch.setenv('BROWSER_POOL_HEADLESS', '0')
    assert pool._pool_headless() is False


@pytest.mark.parametrize('raw', [' false ', 'NO', 'Off'])
def test_headful_other_spellings(monkeypatch, raw):
    """Case and blanks don't matter, an off switch is an off switch."""
    monkeypatch.setenv('BROWSER_POOL_HEADLESS', raw)
    assert pool._pool_headless() is False


def test_mush_stays_headless(monkeypatch):
    """A typo in the setting must not raise a window onto an X display that isn't there."""
    monkeypatch.setenv('BROWSER_POOL_HEADLESS', 'nope')
    assert pool._pool_headless() is True


def test_headful_args_size_window_and_fake_media():
    """Windowed-mode args — window to the viewport and fake media without a permission prompt."""
    assert f'--window-size={pool.BROWSER_POOL_VIEWPORT_WIDTH},{pool.BROWSER_POOL_VIEWPORT_HEIGHT}' \
        in pool.BROWSER_POOL_HEADFUL_ARGS
    assert '--use-fake-device-for-media-stream' in pool.BROWSER_POOL_HEADFUL_ARGS
    assert '--use-fake-ui-for-media-stream' in pool.BROWSER_POOL_HEADFUL_ARGS


def test_headless_launch_args_untouched():
    """The base set is unchanged: headless launch of past callers — verbatim the same."""
    assert '--no-sandbox' in pool.BROWSER_POOL_LAUNCH_ARGS
    assert not any('window-size' in arg for arg in pool.BROWSER_POOL_LAUNCH_ARGS)
    assert not any('fake' in arg for arg in pool.BROWSER_POOL_LAUNCH_ARGS)
