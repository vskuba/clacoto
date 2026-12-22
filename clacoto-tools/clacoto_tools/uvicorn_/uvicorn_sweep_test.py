"""Tests of `uvicorn_sweep`: the roster of a live page's findings — offline, without a browser.

The mirror and `web_drive` are substituted: what is checked is exactly the sweep's
decision — what is a "finding" and what "intact": a hung "Загрузка…", an empty tab, a JS
error, a broken resource, a fallen module (only `page-error`), an unfinished sweep — and
that a page's refusal becomes a finding, and does not fell the sweep.
"""
import contextlib
import json
import sys

import pytest

import clacoto_tools.uvicorn_.uvicorn_mirror as mirror_mod
import clacoto_tools.uvicorn_.uvicorn_sweep as sweep
import clacoto_tools.web_.web_drive as web_drive
from clacoto_tools.uvicorn_.uvicorn_sweep import (UVICORN_SWEEP_BUDGET_MS, UVICORN_SWEEP_LOADING,
                                    UVICORN_SWEEP_SKIP, uvicorn_sweep, uvicorn_sweep_page)

HEALTHY = {'value': {'tabs': [{'tab': 'list', 'chars': 400}], 'errors': [],
                    'broken': []}}


# ————— the decision "what is a finding and what is not" —————

def test_uvicorn_sweep_intact_page_gets_no_marks():
    """A tab with text, no errors and no broken resources — the page is intact."""
    assert sweep._sweep_marks(HEALTHY) == []


def test_uvicorn_sweep_stalled_tab_is_a_finding():
    """"Загрузка…" did not go away — a finding, even when the tab has enough characters."""
    got = {'value': {'tabs': [{'tab': 'stat', 'loading': True, 'chars': 500}]}}
    assert sweep._sweep_marks(got) == [f'stat: STUCK on "{UVICORN_SWEEP_LOADING}"']


def test_uvicorn_sweep_empty_tab_and_no_tabs():
    """Shorter than 20 characters — "EMPTY"; with no tabs the whole page is measured — "(single)"."""
    got = {'value': {'tabs': [{'tab': 'list', 'chars': 19}]}}
    assert sweep._sweep_marks(got) == ['list: EMPTY']
    got = {'value': {'tabs': [{'tab': '', 'chars': 5}]}}
    assert sweep._sweep_marks(got) == ['(single): EMPTY']
    # An honest "No cards" only counts as emptiness at the threshold's edge; the threshold
    # itself is 20, and that is what we check at the boundary:
    got = {'value': {'tabs': [{'tab': 'x', 'chars': 20}]}}
    assert sweep._sweep_marks(got) == []


def test_uvicorn_sweep_js_errors_and_broken_resources():
    """A JS error and a broken handler answer — findings in words, the address as is."""
    got = {'value': {'tabs': [{'tab': 'a', 'chars': 100}],
                     'errors': ['boom is not defined'],
                     'broken': ['/api/reports']}}
    assert sweep._sweep_marks(got) == ['JS: boom is not defined',
                                       'did not load: /api/reports']


def test_uvicorn_sweep_crash_only_by_page_error_level():
    """A module that fell at parsing — in the console with the `page-error` level; `error`
    means broken resources, and by it the sweep would complain on every page."""
    got = {'value': {'tabs': [{'tab': '', 'chars': 100}]},
           'console': [{'level': 'page-error',
                        'text': 'TypeError: x is undefined\n    at app.js:7'}]}
    assert sweep._sweep_marks(got) == ['MODULE DIED: TypeError: x is undefined']
    got = {'value': {'tabs': [{'tab': '', 'chars': 100}]},
           'console': [{'level': 'error', 'text': 'Failed to load resource'}]}
    assert sweep._sweep_marks(got) == []


def test_uvicorn_sweep_undeveloped_run_is_itself_a_finding():
    """`value` is not a dict — the script did not finish: silence is not "intact"."""
    assert sweep._sweep_marks({'value': None, 'where': 'wait_ms'}) == \
        ['the sweep did not finish (wait_ms)']
    assert sweep._sweep_marks({}) == ['the sweep did not finish']


def test_uvicorn_sweep_short_keeps_first_line():
    """The finding takes the first line: the stack and the address — after it, nobody reads them."""
    assert sweep._sweep_short('gist\n    at a.js:1') == 'gist'
    assert len(sweep._sweep_short('x' * 200)) == 120


# ————— one page —————

def test_uvicorn_sweep_page_drives_script_with_skips_and_budget(monkeypatch):
    """The sweep: the script with its timings, the mirror's — the copy's address, the budget — not "somehow"."""
    seen_page, seen_drive = [], []
    _mirror(monkeypatch, url='http://127.0.0.1:9/admin/x', seen=seen_page)
    _drive(monkeypatch, seen=seen_drive)
    marks = uvicorn_sweep_page('/admin/x', 'http://p:1', 'u', 'p',
                               size=(1000, 800), skip=('/node/list',))
    assert marks == []
    assert seen_page == [('/admin/x', 'http://p:1', 'u', 'p')]
    [(url, script, kw)] = seen_drive
    assert url == 'http://127.0.0.1:9/admin/x'
    assert kw == {'size': (1000, 800), 'wait_ms': UVICORN_SWEEP_BUDGET_MS}
    assert json.dumps(UVICORN_SWEEP_LOADING) in script       # the label with the ellipsis
    assert json.dumps(list(UVICORN_SWEEP_SKIP) + ['/node/list']) in script


def test_uvicorn_sweep_page_failure_becomes_a_mark(monkeypatch):
    """The mirror did not come up — the finding "did not open", not an exception: the rest
    of the sweep's pages this does not hide."""
    _mirror(monkeypatch, fault=RuntimeError('chromedriver died'), seen=[])
    assert uvicorn_sweep_page('/x') == ['did not open: chromedriver died']


def test_uvicorn_sweep_page_failure_without_message_stays_a_mark(monkeypatch):
    """A refusal without text — still a finding, not the fall of the whole sweep."""
    _mirror(monkeypatch, fault=ConnectionError(''), seen=[])
    assert uvicorn_sweep_page('/x') == ['did not open: ']


# ————— walking a list, and the CLI —————

def test_uvicorn_sweep_counts_pages_with_findings(monkeypatch):
    """The roster: each page its own list, `bad` — how many with findings."""
    calls = []
    def fake_page(page, *a):
        calls.append(page)
        return {'/a': [], '/b': ['bad'], '/c': []}[page]
    monkeypatch.setattr(sweep, 'uvicorn_sweep_page', fake_page)
    got = uvicorn_sweep(['/a', '/b', '/c'])
    assert got == {'pages': {'/a': [], '/b': ['bad'], '/c': []}, 'bad': 1}
    assert calls == ['/a', '/b', '/c']


def test_uvicorn_sweep_main_ledger_and_exit_code(monkeypatch, capsys):
    """CLI: ✓/✗ over the pages, the total "N of M", code 1 — there are findings."""
    def fake(pages, base='', size=(1700, 900), skip=()):
        return {'pages': {'/a': [], '/b': ['JS: boom']}, 'bad': 1}
    monkeypatch.setattr(sweep, 'uvicorn_sweep', fake)
    monkeypatch.setattr(sys, 'argv', ['uvicorn_sweep', '/a', '/b',
                                      '--size', '1024x768', '--skip', '/node/list'])
    assert sweep._sweep_main() == 1
    out = capsys.readouterr().out
    assert '✓ /a' in out and '✗ /b  JS: boom' in out
    assert 'pages with findings: 1 of 2' in out


def test_uvicorn_sweep_main_passes_size_and_skips(monkeypatch):
    """`--size WxH` and the repeatable `--skip` arrive as arguments, not strings."""
    seen = {}
    def fake(pages, base='', size=(1700, 900), skip=()):
        seen.update(pages=pages, size=size, skip=skip)
        return {'pages': {'/a': []}, 'bad': 0}
    monkeypatch.setattr(sweep, 'uvicorn_sweep', fake)
    monkeypatch.setattr(sys, 'argv', ['uvicorn_sweep', '/a', '--size', '1024x768',
                                      '--skip', '/node/list'])
    assert sweep._sweep_main() == 0
    assert seen == {'pages': ['/a'], 'size': (1024, 768), 'skip': ('/node/list',)}


def _mirror(monkeypatch, url='http://127.0.0.1:9/p', fault=None, seen=None):
    """The mirror substituted: yields the copy's address or refuses to open it."""
    @contextlib.contextmanager
    def fake(page, base, user, password):
        seen.append((page, base, user, password))
        if fault:
            raise fault
        yield url
    monkeypatch.setattr(mirror_mod, 'uvicorn_mirror', fake)
    return seen


def _drive(monkeypatch, got=HEALTHY, seen=None):
    """The browser substituted: answers with a roster, having recorded the address, script and arguments."""
    def fake(url, script, **kw):
        seen.append((url, script, kw))
        return got
    monkeypatch.setattr(web_drive, 'web_drive_eval', fake)
    return seen
