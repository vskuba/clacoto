"""Tests for the stub bad sample."""

import calc
from unittest import mock


def test_extra(monkeypatch):
    """The stub accepts a call the real signature refuses. no-assert"""
    monkeypatch.setattr(calc, 'calc_add', lambda a, b=1, c=2: None)


def test_missing(monkeypatch):
    """The stub refuses a call like the real one. no-assert"""
    monkeypatch.setattr(calc, 'calc_run', lambda: None)


def test_default(monkeypatch):
    """The stub changes a default, which is no lie. no-assert"""
    monkeypatch.setattr(calc, 'calc_add', lambda a, b=2: None)


def test_async(monkeypatch):
    """A normal stub replaces an async function. no-assert"""
    monkeypatch.setattr(calc, 'calc_fetch', lambda x: None)


def test_async_reverse(monkeypatch):
    """An async stub replaces a normal function. no-assert"""
    monkeypatch.setattr(calc, 'calc_run', _async_stub)


def test_missing_target(monkeypatch):
    """The target does not exist in the real module. no-assert"""
    monkeypatch.setattr(calc, 'missing', lambda: None)


def test_varargs(monkeypatch):
    """A varargs stub accepts a call the real signature refuses. no-assert"""
    monkeypatch.setattr(calc, 'calc_add', lambda *args, **kwargs: None)


def test_patch_side_effect():
    """A side_effect stub accepts a call the real signature refuses. no-assert"""
    with mock.patch('calc.calc_run', side_effect=lambda y, z: None):
        pass


async def _async_stub(x):
    """An async stub for a normal function."""
    return x
