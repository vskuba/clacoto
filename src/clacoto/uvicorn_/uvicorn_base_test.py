"""Tests of `uvicorn_base`: the base path for templates — a leading slash, no trailing one (offline).

The constant is computed at import from `BASE_PATH`, so each test rebuilds the module via
`importlib.reload` with a substituted environment variable and returns the import state
back — other tests see the original snapshot.
"""
import importlib

import clacoto.uvicorn_.uvicorn_base as base_mod


def _path_with(monkeypatch, value) -> str:
    """Recompute `UVICORN_BASE_PATH` under a given BASE_PATH; return the state back."""
    monkeypatch.setenv('BASE_PATH', value)
    try:
        importlib.reload(base_mod)
        return base_mod.uvicorn_base_path()
    finally:
        monkeypatch.undo()
        importlib.reload(base_mod)


def test_uvicorn_base_empty_means_root(monkeypatch):
    """An empty BASE_PATH — the panel at the domain root: an empty string, not '/'."""
    assert _path_with(monkeypatch, '') == ''


def test_uvicorn_base_adds_leading_slash(monkeypatch):
    """A bare "dating" gets a leading slash: templates write `{{ base }}/static`."""
    assert _path_with(monkeypatch, 'dating') == '/dating'


def test_uvicorn_base_keeps_explicit_slash(monkeypatch):
    """An already leading slash is not doubled."""
    assert _path_with(monkeypatch, '/dating') == '/dating'


def test_uvicorn_base_strips_trailing_slash(monkeypatch):
    """A trailing slash is cut off: `{{ base }}/static` would give `//static` — another host."""
    assert _path_with(monkeypatch, '/dating/') == '/dating'
    assert _path_with(monkeypatch, '//dating//') == '/dating'


def test_uvicorn_base_ignores_surrounding_spaces(monkeypatch):
    """Spaces around the value (traces of .env) do not get into the path."""
    assert _path_with(monkeypatch, '  /dating/  ') == '/dating'


def test_uvicorn_base_bare_slash_is_root(monkeypatch):
    """One slash after normalization — empty: the path goes to the root, not '/'+''."""
    assert _path_with(monkeypatch, '/') == ''


def test_uvicorn_base_keeps_inner_slashes(monkeypatch):
    """Inner slashes are part of the path (a multilevel prefix), do not touch them."""
    assert _path_with(monkeypatch, '/a/b') == '/a/b'


def test_uvicorn_base_accessors_agree(monkeypatch):
    """The function and the constant — one value: templates and code will not drift apart."""
    monkeypatch.setenv('BASE_PATH', '/dating/')
    importlib.reload(base_mod)
    try:
        assert base_mod.UVICORN_BASE_PATH == base_mod.uvicorn_base_path() == '/dating'
    finally:
        monkeypatch.undo()
        importlib.reload(base_mod)
