"""Tests for the stub good sample."""

import calc
from unittest import mock


def test_matching_stubs(monkeypatch):
    """Matching stubs keep the real signatures. no-assert"""
    monkeypatch.setattr(calc, 'calc_add', _same)
    monkeypatch.setattr(calc, 'calc_run', lambda x: x)
    monkeypatch.setattr(calc, 'calc_fetch', _fetch)


def test_matching_patch():
    """A matching patch stub. no-assert"""
    with mock.patch('calc.calc_run', new=lambda x: x):
        pass


def test_matching_assignment():
    """A matching module attribute assignment. no-assert"""
    calc.calc_add = lambda a, b=1: None


def _same(a, b=1):
    """A matching normal stub."""
    return a + b


async def _fetch(x):
    """A matching async stub."""
    return x
