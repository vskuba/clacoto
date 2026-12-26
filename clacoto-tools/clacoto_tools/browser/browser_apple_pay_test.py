"""Tests for the Apple Pay emulation: the host check, the stand-in script, the button search across frames."""
import json

import pytest

import clacoto_tools.browser.browser_apple_pay as ap


@pytest.mark.parametrize('url', ['https://pay.example.com/x', 'https://sandbox.example.com.evil.io/',
                                 'about:blank', ''])
def test_host_check_refuses_unnamed(url):
    with pytest.raises(ValueError):
        ap.browser_apple_pay_host_check(url, ['sandbox.example.com'])


def test_host_check_accepts_named():
    assert ap.browser_apple_pay_host_check('https://Sandbox.example.com/?t=1',
                                           ['sandbox.example.com']) == 'sandbox.example.com'


def test_run_refuses_before_browser(tmp_path):
    with pytest.raises(ValueError):
        ap.browser_apple_pay_run('https://pay.example.com/', ['sandbox.example.com'],
                                 str(tmp_path / 'out'))
    assert not (tmp_path / 'out').exists()


def test_script_carries_token_and_no_placeholders():
    script = ap.browser_apple_pay_script({'a': 'b'})
    assert json.dumps({'a': 'b'}) in script and ap.BROWSER_APPLE_PAY_MARK in script
    assert '__TOKEN__' not in script and '__MARK__' not in script


def test_button_is_searched_in_nested_frames():
    page = type('P', (), {'frames': [_Frame(None), _Frame(0), _Frame(2)]})()
    assert ap.browser_apple_pay_button(page) == 'button-2'
    assert ap.browser_apple_pay_button(type('P', (), {'frames': [_Frame(0)]})()) is None


class _Found:
    def __init__(self, n): self.n, self.last = n, f'button-{n}'
    def filter(self, visible): return self
    def count(self): return self.n


class _Frame:
    def __init__(self, n): self.n = n
    def locator(self, selector):
        if self.n is None:
            raise RuntimeError('frame detached')
        return _Found(self.n)
