"""Tests for `image_uri`: round trip, bare base64 without a header, a broken frame as emptiness."""
import base64

from clacoto_tools.image_.image_uri import IMAGE_URI_JPEG, image_uri_bytes, image_uri_make

RAW = bytes(range(256))


def test_make_wraps_bytes_with_jpeg_head():
    uri = image_uri_make(RAW)
    assert uri.startswith(IMAGE_URI_JPEG)
    assert uri == 'data:image/jpeg;base64,' + base64.b64encode(RAW).decode()


def test_make_custom_head():
    assert image_uri_make(b'ab', head='data:image/png;base64,') == \
        'data:image/png;base64,YWI='


def test_make_empty_bytes_gives_empty_string_not_broken_uri():
    """"no frame" must differ from a broken image: an empty string, not a header."""
    assert image_uri_make(b'') == ''


def test_roundtrip_through_data_uri():
    assert image_uri_bytes(image_uri_make(RAW)) == RAW


def test_bytes_accepts_bare_base64_without_head():
    """The container also sends a bare body — the tail after the comma equals the whole string."""
    assert image_uri_bytes(base64.b64encode(RAW).decode()) == RAW


def test_bytes_splits_on_first_comma_only():
    """A foreign header (png) still parses: what matters is the tail after the first comma."""
    uri = 'data:image/png;base64,' + base64.b64encode(RAW).decode()
    assert image_uri_bytes(uri) == RAW


def test_broken_frame_returns_empty_not_exception():
    """A frame is not worth the run: nothing recognizable — empty; None and '' — also empty."""
    assert image_uri_bytes('a') == b''         # length not a multiple of 4
    assert image_uri_bytes(None) == b''
    assert image_uri_bytes('') == b''


def test_empty_body_after_comma_decodes_to_empty():
    assert image_uri_bytes('data:image/jpeg;base64,') == b''
