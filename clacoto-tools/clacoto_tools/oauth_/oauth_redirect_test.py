"""Checks for oauth_redirect: the one scheme rule shared by DCR and CIMD — no network."""
import sys
from pathlib import Path

_here = str(Path(__file__).resolve().parent)
sys.path[:] = [item for item in sys.path if item not in ('', '.', _here)]
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import clacoto_tools.path  # noqa: F401

from clacoto_tools.oauth_.oauth_redirect import oauth_redirect_uri_valid


def test_redirect_uri_valid_schemes():
    for good in ('https://example.test/cb', 'http://127.0.0.1:8000/cb', 'http://[::1]:8000/cb',
                 'http://localhost:8000/cb', 'cursor://app/cb', 'com.example.app:/cb'):
        assert oauth_redirect_uri_valid(good) is True, good
    for bad in ('javascript:alert(1)', 'data:text/plain,x', 'file:///etc/passwd', 'vbscript:x',
                'blob:https://x.test/1', 'http://example.test/cb', 'https://example.test/cb#frag',
                'https://user@example.test/cb', 'not-a-url', 'https://', 'http://127.0.0.1.evil.test/cb'):
        assert oauth_redirect_uri_valid(bad) is False, bad
