"""Tests for slack_ response-body decoding (no network)."""
import gzip

from clacoto_tools.slack_.slack_ import _slack_decode_body


def test_slack_decode_body_gzip_by_header_and_magic():
    """The headers ask for gzip, urllib does not unpack — the body unpacks on its own."""
    raw = gzip.compress(b'{"ok": true}')
    assert _slack_decode_body(raw, 'gzip') == '{"ok": true}'
    assert _slack_decode_body(raw, '') == '{"ok": true}'


def test_slack_decode_body_plain_untouched():
    """An uncompressed body — as is."""
    assert _slack_decode_body(b'{"ok": false}', '') == '{"ok": false}'
