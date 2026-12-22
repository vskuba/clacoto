"""Tests of `web_unit`: running a page's inline script on node with DOM stubs.

The program's structure is checked without launching node (with a substituted run);
the stubs' behavior — with a real node on a tmp page: no network, a tmp file.
"""
import os
import shutil
import subprocess

import pytest

import clacoto_tools.web_.web_unit as unit
from clacoto_tools.web_.web_unit import WEB_UNIT_TIMEOUT, web_unit_run

_HAS_NODE = shutil.which('node') is not None

PAGE = """<!doctype html><html><body>
<input id="qty" type="number">
<div id="total"></div>
<input type="file" id="scan">
<script src="vendor.js"></script>
<script>var EARLY = 'not this block';</script>
<script>
function recalc() {
  var v = Number(document.getElementById('qty').value);
  document.getElementById('total').textContent = String(Math.round(v * 1.2));
}
document.getElementById('qty').addEventListener('change', recalc);
</script>
</body></html>"""


# ————— assembling the program (without node) —————

def test_last_inline_script_is_the_page(tmp_path, monkeypatch):
    """The LAST inline `<script>` is taken: from src blocks and early blocks — silence."""
    seen = {}

    def fake_run(args, **kw):
        with open(args[1], encoding='utf-8') as fh:
            seen['program'] = fh.read()
        return subprocess.CompletedProcess(args, 0,
            stdout='__WEB_UNIT_JSON__{"results": []}__END__', stderr='')
    monkeypatch.setattr(unit.subprocess, 'run', fake_run)

    web_unit_run(_page(tmp_path), 't("empty", true);')
    program = seen['program']
    assert 'addEventListener' in program and 'EARLY' not in program
    assert 'vendor.js' not in program
    assert '__PAGE__' not in program and '__TESTS__' not in program
    assert '["scan"]' in program                     # the file input is known to the stub
    assert "'use strict'" in program                 # the skeleton is strict, like a browser module


def test_summary_parsed_from_stdout_mark(tmp_path, monkeypatch):
    """The result is sought between markers in stdout; the summary — passed/failed numbers + the node log."""
    monkeypatch.setattr(unit.subprocess, 'run', lambda args, **kw: subprocess.CompletedProcess(
        args, 1,
        stdout='log noise\n__WEB_UNIT_JSON__{"results": [{"name": "a", "ok": true},'
               ' {"name": "b", "ok": false}]}__END__', stderr='compiler nonsense'))
    res = web_unit_run(_page(tmp_path), 't("x", true);')
    assert res['passed'] == 1 and res['failed'] == 1
    assert res['results'][1] == {'name': 'b', 'ok': False}
    assert res['log'] == 'compiler nonsense'


def test_missing_mark_is_error_with_tail(tmp_path, monkeypatch):
    """Node fell before the result — a RuntimeError with the code and the stderr tail, not an empty summary."""
    monkeypatch.setattr(unit.subprocess, 'run', lambda args, **kw: subprocess.CompletedProcess(
        args, 2, stdout='', stderr='SyntaxError:unexpected'))
    with pytest.raises(RuntimeError, match='the summary was not written.*SyntaxError'):
        web_unit_run(_page(tmp_path), 'x(')


def test_hung_tests_raise_words(tmp_path, monkeypatch):
    """A hung await — a RuntimeError with a word about the timeout; the temp file is cleaned up behind."""
    def hang(args, **kw):
        raise subprocess.TimeoutExpired(args, WEB_UNIT_TIMEOUT)
    monkeypatch.setattr(unit.subprocess, 'run', hang)
    with pytest.raises(RuntimeError, match='hung await'):
        web_unit_run(_page(tmp_path), 'await new Promise(function () {});')


def test_page_absent_and_node_absent(tmp_path, monkeypatch):
    """No page / no node — FileNotFoundError, each one telling about itself in words."""
    with pytest.raises(FileNotFoundError, match='the page was not found'):
        web_unit_run('/no/such/p.html', 't("x", true);')
    monkeypatch.setattr(unit.shutil, 'which', lambda name: None)
    with pytest.raises(FileNotFoundError, match='node was not found'):
        web_unit_run(_page(tmp_path), 't("x", true);')


def test_html_without_inline_script_refuses(tmp_path):
    """There is nothing to run in the page — a RuntimeError before the launch, not an empty run."""
    with pytest.raises(RuntimeError, match='nothing to test'):
        web_unit_run(_page(tmp_path, '<html><script src="only.js"></script></html>'),
                     't("x", true);')


# ————— the stubs' behavior (a real node, tmp files) —————

@pytest.mark.skipif(not _HAS_NODE, reason='node is not installed — the stubs cannot be checked')
def test_dom_stub_runs_the_page_script(tmp_path):
    """The page script lives: a handler on fire, the el registry is one over two entrances."""
    res = web_unit_run(_page(tmp_path), """
        var q = el('qty'); q.value = '10'; fire(q, 'change');
        t('page script ran', el('total').textContent === '12');
        t('registry shared', el('qty') === document.getElementById('qty'));
        t('file input typed from html', el('scan').type === 'file');
    """)
    assert res['failed'] == 0 and res['passed'] == 3


@pytest.mark.skipif(not _HAS_NODE, reason='node is not installed — the stubs cannot be checked')
def test_filereader_callback_is_async(tmp_path):
    """FileReader fires its callback asynchronously (like in a browser), `await tick()` waits it out."""
    res = web_unit_run(_page(tmp_path), """
        var fr = new FileReader();
        var sync = true;
        fr.onload = function () { sync = false; };
        fr.readAsDataURL(new File(['hi'], 'a.txt', {type: 'text/plain'}));
        t('callback not synchronous', sync === true);
        await tick();
        t('data url arrived', typeof fr.result === 'string'
            && fr.result.indexOf('data:text/plain;base64,') === 0);
    """)
    assert res['failed'] == 0 and res['passed'] == 2


@pytest.mark.skipif(not _HAS_NODE, reason='node is not installed — the stubs cannot be checked')
def test_failing_assertion_counts_not_crashes(tmp_path):
    """A fallen check — a results line with ok:false and code 1 for node; the summary is still full."""
    res = web_unit_run(_page(tmp_path), "t('deliberate fail', 1 === 2);")
    assert res['failed'] == 1 and res['passed'] == 0
    assert res['results'] == [{'name': 'deliberate fail', 'ok': False}]


@pytest.mark.skipif(not _HAS_NODE, reason='node is not installed — the stubs cannot be checked')
def test_file_input_type_from_either_attr_order(tmp_path):
    """The order of attributes in HTML is free — the file input is recognized in any of them."""
    page = _page(tmp_path, '<html><body><input id="scan" type="file">'
                     '<script>var x = 1;</script></body></html>')
    res = web_unit_run(page, "t('typed file', el('scan').type === 'file');")
    assert res['failed'] == 0


@pytest.mark.skipif(not _HAS_NODE, reason='node is not installed — the stubs cannot be checked')
def test_js_file_source_taken_whole(tmp_path):
    """A js file instead of a page — taken whole, and the `storage` stub works."""
    res = web_unit_run(_page(tmp_path, 'localStorage.setItem("k", "v");', name='s.js'),
                       "await tick(); t('storage kept', storage('k') === 'v');")
    assert res['passed'] == 1 and res['failed'] == 0


def _page(tmp_path, html=PAGE, name='p.html'):
    f = tmp_path / name
    f.write_text(html, encoding='utf-8')
    return str(f)
