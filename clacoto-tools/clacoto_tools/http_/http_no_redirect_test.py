"""Tests for http_no_redirect: a private opener that stops at the 302."""
import sys
import threading
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

_here = str(Path(__file__).resolve().parent)
sys.path[:] = [item for item in sys.path if item not in ('', '.', _here)]
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import clacoto_tools.path  # noqa: F401

from clacoto_tools.http_.http_no_redirect import http_no_redirect_opener


class _Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path == '/a':
            self.send_response(302)
            self.send_header('Location', '/b')
            self.end_headers()
        else:
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b'ok')

    def log_message(self, *args):
        pass


def _serve():
    server = ThreadingHTTPServer(('127.0.0.1', 0), _Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, f'http://127.0.0.1:{server.server_address[1]}'


def test_private_opener_stops_at_302_and_default_follows():
    """The private opener hands the 302 back; plain urlopen still follows it."""
    server, base = _serve()
    try:
        req = urllib.request.Request(base + '/a')
        try:
            http_no_redirect_opener().open(req, timeout=5)
            raise AssertionError('the private opener followed the redirect')
        except urllib.error.HTTPError as resp:
            assert resp.code == 302 and resp.headers['Location'] == '/b'
        with urllib.request.urlopen(base + '/a', timeout=5) as resp:
            assert resp.read() == b'ok'  # the default opener followed to /b
    finally:
        server.shutdown()


def test_each_call_builds_a_fresh_opener():
    """Two calls give two openers — one module's opener is never another's."""
    assert http_no_redirect_opener() is not http_no_redirect_opener()
