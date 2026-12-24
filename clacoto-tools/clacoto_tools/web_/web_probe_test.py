"""Tests of `web_probe`: the probe wrapper, lifting JSON from the dump, command assembly — offline.

Chrome is not called: `_dump_dom` and `_served_page` are substituted; what is checked is
the dump parsing (Chrome's entities!), the refusal to shove a probe into someone else's
address, and the launch argv.
"""
import contextlib
import subprocess

import pytest

import clacoto_tools.web_.web_probe as probe_mod
from clacoto_tools.web_.web_probe import WEB_PROBE_NODE, _probe_script, web_probe, web_probe_rects


# ————— the probe's wrapper —————

def test_probe_script_wraps_await_and_catch():
    """The probe's body lives in an async-IIFE: `await` inside, an error — into `__probe_error__`."""
    js = _probe_script('return await page();')
    assert 'async function' in js and 'await' in js and '__probe_error__' in js
    assert 'return await page();' in js and WEB_PROBE_NODE in js


def test_url_source_refused_before_anything():
    """A network address — a ValueError with words about substitution, not "the page did not write the probe"."""
    with pytest.raises(ValueError, match='cannot be substituted'):
        web_probe('https://site.test/', 'return 1;', chrome='/opt/chrome')


# ————— lifting the value from the dump —————

def test_payload_unescapes_before_json(monkeypatch):
    """Chrome escapes the dump's quotes: without `html.unescape` `json.loads` would fall."""
    _page(monkeypatch, '<html><pre id="__probe__">{&quot;cards&quot;: 3}</pre></html>')
    assert web_probe('page.html', 'return 1;', chrome='/opt/chrome') == {'cards': 3}


def test_probe_error_payload_becomes_runtime_error(monkeypatch):
    """A probe that fell inside the page arrives as a RuntimeError with the error's own text."""
    _page(monkeypatch, f'<pre id="{WEB_PROBE_NODE}">'
          f'{{&quot;__probe_error__&quot;: &quot;boom: x is undefined&quot;}}</pre>')
    with pytest.raises(RuntimeError, match='the probe fell.*x is undefined'):
        web_probe('page.html', 'return boom;', chrome='/opt/chrome')


def test_missing_probe_node_names_the_real_fault(monkeypatch):
    """No node — the page did not reach the end of `<body>`: that is a RuntimeError, not a KeyError."""
    _page(monkeypatch, '<html><body><p>the page died early</p></body></html>')
    with pytest.raises(RuntimeError, match='did not write the probe'):
        web_probe('page.html', 'return 1;', chrome='/opt/chrome')


def test_seed_and_probe_travel_apart(monkeypatch):
    """The seed travels as a separate argument (after `<head>`), the probe — to the end; they do not mix."""
    seen = _page(monkeypatch, '<pre id="__probe__">null</pre>')
    web_probe('page.html', 'return 2;', seed_js='localStorage.k=1', chrome='/c')
    assert 'localStorage.k=1' in seen['seed_js']
    assert 'return 2;' in seen['probe_js'] and 'localStorage' not in seen['probe_js']


def test_rects_build_selector_survey_js(monkeypatch):
    """`web_probe_rects` — the same probe: selectors into a JSON array, the answer — as it came."""
    seen = {}

    def fake_probe(src, probe_js, **kw):
        seen['js'] = probe_js
        return {'#hero': {'x': 0.0, 'y': 88.5}}
    monkeypatch.setattr(probe_mod, 'web_probe', fake_probe)

    out = web_probe_rects('page.html', ['#hero', '.btn'], budget=999)
    assert out == {'#hero': {'x': 0.0, 'y': 88.5}}
    assert '["#hero", ".btn"]' in seen['js'] and 'getBoundingClientRect' in seen['js']
    assert 'null' in seen['js']                        # not found — null, not a fall


# ————— launching Chrome (argv and return codes) —————

def test_dump_dom_argv(monkeypatch):
    """The command: `web_shot`'s flags, the virtual-time budget, `--dump-dom`, the address last."""
    seen = {}

    def fake_run(args, **kw):
        seen['args'] = args
        seen['encoding'] = kw.get('encoding')
        return subprocess.CompletedProcess(args, 0, stdout='<html></html>', stderr='')
    monkeypatch.setattr(probe_mod, 'web_headless_run', fake_run)

    assert probe_mod._dump_dom('/opt/chrome', 'http://h/p', (800, 600), 2000) == '<html></html>'
    assert seen['args'][0] == '/opt/chrome' and seen['args'][-1] == 'http://h/p'
    assert '--dump-dom' in seen['args'] and '--virtual-time-budget=2000' in seen['args']
    assert '--window-size=800,600' in seen['args']
    assert seen['encoding'] == 'utf-8'                 # the probe's values do not depend on the locale


def test_dump_dom_failures_are_named(monkeypatch):
    """Nonzero — the code and the stderr tail; hung — the timeout in words. An empty answer never happens."""
    monkeypatch.setattr(probe_mod, 'web_headless_run',
                        lambda args, **kw: subprocess.CompletedProcess(
                            args, 3, stdout='', stderr='oops ' * 400))
    with pytest.raises(RuntimeError, match='code 3'):
        probe_mod._dump_dom('/c', 'http://h', (1, 1), 0)

    def hang(args, **kw):
        raise subprocess.TimeoutExpired(args, 90)
    monkeypatch.setattr(probe_mod, 'web_headless_run', hang)
    with pytest.raises(RuntimeError, match='did not finish'):
        probe_mod._dump_dom('/c', 'http://h', (1, 1), 0)


def _page(monkeypatch, dom):
    """A fake page: no DOM dump — we return the prepared text, argv is untouched."""
    seen = {}

    @contextlib.contextmanager
    def served(src, probe_js, seed_js=''):
        seen['probe_js'] = probe_js
        seen['seed_js'] = seed_js
        yield 'http://127.0.0.1:9/page.html'
    monkeypatch.setattr(probe_mod, '_served_page', served)
    monkeypatch.setattr(probe_mod, '_dump_dom',
                        lambda browser, url, size, budget: dom)
    return seen
