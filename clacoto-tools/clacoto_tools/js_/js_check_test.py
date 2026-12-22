"""Tests of `js_check`: a page's blocks, the import graph, the breakage address — offline.

node is the module's system dependency: most tests replace `subprocess.run` and
`shutil.which` (a node emulator with scripted stderr); the temp files of `_check` in
any test are redirected into tmp_path. Some tests run the real node on clean syntax
(no network, no foreign directories) and are skipped when the binary is missing.
"""
import runpy
import shutil
import subprocess
import sys
import tempfile
import warnings
from pathlib import Path

import pytest

import clacoto_tools.js_.js_check as jc
from clacoto_tools.js_.js_check import JS_CHECK_IMPORT, _block_kind, js_check

NO_NODE = not shutil.which('node')


# ── node emulator: replaces which + run; _check's temp files — into tmp_path ──

@pytest.fixture
def temp_in_tmp(monkeypatch, tmp_path):
    """node's stopwatch is written to tmp_path, not to the system /tmp."""
    real_ntf = tempfile.NamedTemporaryFile
    monkeypatch.setattr(jc.tempfile, 'NamedTemporaryFile',
                        lambda *a, suffix='', delete=True, **kw:
                        real_ntf(*a, suffix=suffix, delete=delete, dir=str(tmp_path), **kw))


@pytest.fixture
def node_stub(temp_in_tmp, monkeypatch):
    return _Stub(monkeypatch)


# ————— the kind of an inline block —————

def test_block_kind_covers_module_classic_and_non_js():
    """The kind by attributes, like the browser's: module / script / non-JS."""
    assert _block_kind(' type="module" defer') is True
    assert _block_kind('') is False                          # no type — a classic script
    assert _block_kind(" type='text/javascript'") is False
    assert _block_kind(' src="/static/js/app.js"') is None  # external — not here
    assert _block_kind(' type="application/json"') is None  # JSON, importmap — the browser does not parse
    assert _block_kind(' type="importmap"') is None
    assert _block_kind(' TYPE="MODULE"') is True            # case does not matter


def test_block_kind_unquoted_type_module_is_module():
    assert _block_kind(' type=module') is True


# ————— splitting a page into blocks (the parser is replaced) —————

def test_html_page_blocks_kinds_counts_and_line_offsets(monkeypatch, tmp_path):
    """Blocks reach the parser in their own order with their own line numbers; junk is not blocks."""
    page = tmp_path / 'page.html'
    page.write_text(
        '<!doctype html>\n'                                  # 1
        '<script src="/x.js">ignored</script>\n'             # 2 — external, not here
        '<script type="application/json">{"a":1}</script>\n'  # 3 — not JS
        '<script>\n   \n</script>\n'                         # 4-6 — empty body
        '<script type="module">\n'                           # 7
        "import '/static/js/a.js';\n"                        # 8
        '</script>\n'                                        # 9
        '<script>\n'                                         # 10
        "import nope from 'never.js';\n"                     # 11 — in a classic block an import is not an edge
        '</script>\n')                                       # 12
    seen = []
    monkeypatch.setattr(jc, '_check',
                        lambda body, line0, where, module: (seen.append((line0, module, body)) or {}))

    r = js_check(page)

    assert [(line0, module) for line0, module, _ in seen] == [(7, True), (10, False)]
    assert r['blocks'] == {'module': 1, 'classic': 1}
    assert r['intact'] and r['what'] == '' and r['where'] == ''
    assert r['imported_by'] == ['/static/js/a.js']           # a classic block is outside the graph


def test_module_file_counted_and_graph_sorted_deduped(monkeypatch, tmp_path):
    """.js — one module block; graph edges — a sorted set without repeats."""
    js = tmp_path / 'app.js'
    js.write_text("import {b} from '/static/js/b.js';\nimport '/static/js/a.js';\n"
                  "import {a} from '/static/js/a.js';\n")
    monkeypatch.setattr(jc, '_check', lambda *a: {})

    r = js_check(js)
    assert r['intact'] and r['blocks'] == {'module': 1, 'classic': 0}
    assert r['imported_by'] == ['/static/js/a.js', '/static/js/b.js']


def test_first_broken_block_wins_reporting(monkeypatch, tmp_path):
    """Several broken blocks — what comes out is the first in the file, not the last."""
    page = tmp_path / 'two.html'
    page.write_text('<script type="module">const first = ;</script>\n'
                    '<script>const second = ;</script>\n')

    def fake_check(body, line0, where, module):
        return ({} if 'first' not in body else
                {'what': 'SyntaxError: FIRST', 'where': f'{where}:{line0}', 'chunk': body.strip()})
    monkeypatch.setattr(jc, '_check', fake_check)

    r = js_check(page)
    assert not r['intact'] and r['what'] == 'SyntaxError: FIRST' and 'SECOND' not in r['what']
    assert r['where'] == f'{page}:1' and r['blocks'] == {'module': 1, 'classic': 1}


# ————— the import graph: string parser (pure logic) —————

def test_import_graph_parses_bare_from_and_template_paths():
    """Edges — `from`, bare imports (after), and template paths with nested quotes."""
    body = ('import {x} from "/static/js/dep.js";\n'
            "import '/static/js/side.js';\n"
            "import '{{ static_url(\"js/tpl.js\") }}';\n"
            'import.meta.url;                        // not an import\n'
            "const s = 'import fake';                // not an import\n")
    assert _edges(body) == ['/static/js/dep.js', '/static/js/side.js',
                            '{{ static_url("js/tpl.js") }}']


def test_bare_import_before_from_import_keeps_both_edges():
    body = "import '/static/js/a.js';\nimport x from '/static/js/b.js';"
    assert set(_edges(body)) == {'/static/js/a.js', '/static/js/b.js'}


# ————— _check: node arguments, temp-file layout, stderr parsing —————

def test_check_module_uses_node_check_on_mjs(node_stub, tmp_path):
    """A module — `node --check` on .mjs; the body padded with empty lines to its native number."""
    node_stub.outcome = _err_at(8)  # 'bad();' — the body's second line, padded to line 8

    r = jc._check('ok = 1;\nbad();\n', line0=7, where='page.html', module=True)

    argv = node_stub.calls[0]['argv']
    assert argv[1] == '--check' and argv[2].endswith('.mjs')
    assert node_stub.calls[0]['body'].startswith('\n' * 6)       # padding up to line 7
    assert r['what'] == "SyntaxError: Unexpected token ';'"
    assert r['where'] == 'page.html:8' and r['chunk'] == 'bad();'  # the number is native to the file


def test_check_classic_uses_vm_script_like_browser(node_stub):
    """A classic block — vm.Script compilation on .js, not `--check`."""
    r = jc._check('const a = 1;\n', line0=1, where='p.html', module=False)
    assert r == {}
    argv = node_stub.calls[0]['argv']
    assert argv[1] == '-e' and 'vm' in argv[2] and 'Script' in argv[2]
    assert argv[3].endswith('.js') and argv[-1] == argv[3]


def test_check_without_node_raises_file_not_found(node_stub, monkeypatch):
    """No binary — a separate FileNotFoundError, not a quiet skip and not a run."""
    monkeypatch.setattr(jc.shutil, 'which', lambda name: None)
    with pytest.raises(FileNotFoundError, match='node not found'):
        jc._check('const a = 1;', line0=1, where='p.html')
    assert node_stub.calls == []                                   # node was never called


def test_check_timeout_becomes_runtime_error(node_stub, monkeypatch):
    """A hung node does not hold the caller: TimeoutExpired → RuntimeError."""
    def boom(argv, **kw):
        raise subprocess.TimeoutExpired(argv, timeout=kw.get('timeout'))
    monkeypatch.setattr(jc.subprocess, 'run', boom)
    with pytest.raises(RuntimeError, match='node did not finish'):
        jc._check('const a = 1;', line0=1, where='p.html')


def test_check_unknown_error_reports_raw_stderr_prefix(node_stub):
    """stderr without a known class — the first 200 characters come out as they are."""
    node_stub.outcome = (1, 'x' * 400)
    r = jc._check('whatever;\n', line0=1, where='p.html')
    assert r['what'] == 'x' * 200 and r['where'] == 'p.html'       # no `file:line` — no number
    assert r['chunk'] == ''


# ————— js_check whole, on a replaced node —————

def test_js_check_rejects_non_code_suffix(tmp_path):
    (tmp_path / 'notes.txt').write_text('hello')
    with pytest.raises(ValueError, match='not code'):
        js_check(tmp_path / 'notes.txt')


def test_js_check_reports_first_syntax_error_of_module_file(node_stub, tmp_path):
    js = tmp_path / 'broken.mjs'
    js.write_text('const a = 1;\nlet q = (;\n')
    node_stub.outcome = _err_at(2)
    r = js_check(js)
    assert not r['intact'] and r['where'] == f'{js}:2' and r['chunk'] == 'let q = (;'
    assert r['what'].startswith('SyntaxError') and r['imported_by'] == []


# ————— CLI —————

@pytest.mark.skipif(NO_NODE, reason='the CLI calls the real node')
def test_cli_exit_zero_on_intact_and_one_on_broken(temp_in_tmp, tmp_path, monkeypatch, capsys):
    good, bad = tmp_path / 'good.js', tmp_path / 'bad.js'
    good.write_text('const a = 1;\n')
    bad.write_text('let q = (;\n')

    def run(argv, **kw):
        broken = 'q = (' in Path(argv[-1]).read_text(encoding='utf-8')
        err = f"{argv[-1]}:2\n?\n  ^\n\nSyntaxError: Unexpected token ';'\n" if broken else ''
        return subprocess.CompletedProcess(argv, 1 if broken else 0, stdout='', stderr=err)
    monkeypatch.setattr(jc.subprocess, 'run', run)

    monkeypatch.setattr(sys, 'argv', ['js_check', str(good)])
    with pytest.raises(SystemExit) as ok:
        _run_cli()
    assert ok.value.code == 0
    out = capsys.readouterr().out
    assert 'intact' in out and 'good.js' in out

    monkeypatch.setattr(sys, 'argv', ['js_check', str(good), str(bad)])
    with pytest.raises(SystemExit) as broken:
        _run_cli()
    assert broken.value.code == 1
    assert 'BROKEN' in capsys.readouterr().out


def test_cli_wrong_suffix_exits_with_message(tmp_path, monkeypatch):
    (tmp_path / 'x.txt').write_text('hello')
    monkeypatch.setattr(sys, 'argv', ['js_check', str(tmp_path / 'x.txt')])
    with pytest.raises(SystemExit) as err:
        _run_cli()
    assert 'error' in str(err.value) and 'not code' in str(err.value)


# ————— real node: like a browser, but without network (skipped without the binary) —————

@pytest.mark.skipif(NO_NODE, reason='node is a system dependency, like ffmpeg in adb_rec')
def test_real_node_page_maps_break_to_native_file_line(temp_in_tmp, tmp_path):
    """The main promised function: a broken block is named by an address in the file itself, not in a temp."""
    page = tmp_path / 'page.html'
    page.write_text('<!doctype html>\n<html>\n<script type="module">\n'
                    "import '/static/js/notification.js';\nconst ok = 1;\n</script>\n"
                    '<script>\nbad syntax here(\n</script>\n</html>\n')
    r = js_check(page)
    assert not r['intact']
    assert r['where'] == f'{page}:8' and r['chunk'] == 'bad syntax here('
    assert r['what'].startswith('SyntaxError')
    assert r['blocks'] == {'module': 1, 'classic': 1}
    assert r['imported_by'] == ['/static/js/notification.js']


@pytest.mark.skipif(NO_NODE, reason='node is needed')
def test_real_node_classic_import_fails_like_browser(temp_in_tmp, tmp_path):
    """The browser kills an `import` in a classic script — we kill it too, even though --check is silent."""
    page = tmp_path / 'imp.html'
    page.write_text('<script>\nconst a = 1;\nimport x from "/static/js/y.js";\n</script>\n')
    r = js_check(page)
    assert not r['intact'] and 'Cannot use import statement outside a module' in r['what']
    assert r['where'] == f'{page}:3' and r['chunk'].startswith('import x from')


@pytest.mark.skipif(NO_NODE, reason='node is needed')
def test_real_node_intact_module_parses_clean(temp_in_tmp, tmp_path):
    """An intact ESM (parsing, not import resolution) — intact and an empty what."""
    js = tmp_path / 'ok.mjs'
    js.write_text("import {x} from '/static/js/x.js';\nexport const y = x + `\\n`;\n")
    r = js_check(js)
    assert r == {'intact': True, 'what': '', 'where': '', 'chunk': '',
                 'imported_by': ['/static/js/x.js'], 'blocks': {'module': 1, 'classic': 0}}


@pytest.mark.skipif(NO_NODE, reason='node is needed')
def test_real_node_unquoted_module_type_stays_module(temp_in_tmp, tmp_path):
    page = tmp_path / 'uq.html'
    page.write_text('<script type=module>\nimport {x} from "/a.js";\nexport {};\n</script>\n')
    r = js_check(page)
    assert r['intact'] and r['blocks'] == {'module': 1, 'classic': 0}


def _edges(body: str):
    return [m.group(2) for m in JS_CHECK_IMPORT.finditer(body)]


class _Stub:
    """A node run — a spy: remembers calls with the temp file's body, answers as scripted."""

    def __init__(self, monkeypatch, which='/usr/bin/node'):
        self.calls = []
        self.outcome = (0, '')
        monkeypatch.setattr(jc.shutil, 'which', lambda name: which)
        monkeypatch.setattr(jc.subprocess, 'run', self._run)

    def _run(self, argv, **kw):
        call = {'argv': argv, 'body': Path(argv[-1]).read_text(encoding='utf-8'), 'kw': kw}
        self.calls.append(call)
        code, err = (self.outcome(call) if callable(self.outcome) else self.outcome)
        return subprocess.CompletedProcess(argv, code, stdout='', stderr=err)


def _err_at(line, msg="SyntaxError: Unexpected token ';'"):
    """node 24 stderr: `<file>:<line>`, the line, a caret, the error class."""
    def make(call):
        return 1, (f"{call['argv'][-1]}:{line}\n?\n   ^\n\n{msg}\n"
                   "    at checkSyntax (node:internal/main/check_syntax:72:5)\n")
    return make


def _run_cli():
    """Run the module as a script without catching the re-import warning."""
    with warnings.catch_warnings():
        warnings.simplefilter('ignore', RuntimeWarning)
        return runpy.run_module('clacoto_tools.js_.js_check', run_name='__main__')
