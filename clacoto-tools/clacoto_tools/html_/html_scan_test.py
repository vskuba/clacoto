"""`html_scan` tests: JS↔CSS and globals reconciliation — offline, all on tmp_path.

Both functions read files and match them with regexes; no live system is needed.
Fake files are written to tmp_path: templates, scripts, static-serving
directories. The CLI smoke is one: `--help` does not crash (`%%` in help),
output and return code.
"""
import subprocess
import os
import sys
from pathlib import Path

from clacoto_tools.html_.html_scan import html_scan_globals, html_scan_pairs

REPO = Path(__file__).resolve().parents[3]


# ————— html_scan_pairs: classes and ids —————

def _write(path: Path, text: str) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding='utf-8')
    return str(path)


def test_pairs_flags_js_class_without_css(tmp_path):
    """A JS class described neither in CSS nor in markup — a find; a known one — not."""
    tpl = _write(tmp_path / 'page.html',
                 '<style>.card{color:red}</style><div class="row">hi</div>')
    js = _write(tmp_path / 'app.js',
                "el.classList.toggle('panel-open');"
                "el.classList.toggle('card'); el.classList.toggle('row');")
    assert html_scan_pairs([tpl], [js]) == {
        'js_unstyled': ['panel-open'],   # CSS knows 'card', markup knows 'row'
        'css_unused': [], 'ids_missing': []}


def test_pairs_css_unused_lists_silent_selectors(tmp_path):
    """A CSS selector neither JS nor markup knows about — dead weight."""
    tpl = _write(tmp_path / 'page.html',
                 '<style>.ghost,.old .stale{color:blue}.used{}</style>'
                 '<div class="used"></div>')
    res = html_scan_pairs([tpl])
    assert res['css_unused'] == ['ghost', 'old', 'stale'] and not res['js_unstyled']


def test_pairs_selectors_of_complex_rule_are_all_seen(tmp_path):
    """An enumeration and descendants in one selector — every class counts to the CSS."""
    tpl = _write(tmp_path / 'page.html',
                 '<style>.a, .b > .c { color:red }\n.d .e{}</style>'
                 '<div class="b c"></div><div class="d"><span class="e"></span></div>'
                 "<script>el.classList.toggle('a');</script>")
    res = html_scan_pairs([tpl])
    assert not res['css_unused'] and not res['js_unstyled']


def test_pairs_conditional_class_in_expression_not_extracted(tmp_path):
    """`${...}` expressions are cut out: a conditional class does not count — an honest undercount."""
    js = _write(tmp_path / 'app.js',
                "el.className = 'card ' + (x ? 'done' : '');"
                "el.classList.add(`row ${ok ? 'shown' : ''}`);")
    res = html_scan_pairs([], [js])
    assert res['js_unstyled'] == ['card']      # 'done'/'shown' — from expressions
    # "shown" never became a token and "`" scraps do not count as classes
    assert all('?' not in c and '$' not in c and '`' not in c
               for c in res['js_unstyled'])


def test_pairs_inline_script_counts_when_no_js_paths(tmp_path):
    """Without js_paths the template's inline scripts count; tags — any case."""
    tpl = _write(tmp_path / 'page.html',
                 '<STYLE>.x{}</STYLE><SCRIPT>el.classList.add("y");'
                 "el.className = 'x z';</SCRIPT>")
    res = html_scan_pairs([tpl])
    assert res['js_unstyled'] == ['y', 'z'] and not res['css_unused']


def test_pairs_several_files_union(tmp_path):
    """Several templates and scripts — the sets add up."""
    a = _write(tmp_path / 'a.html', '<style>.keep{}</style>')
    b = _write(tmp_path / 'b.html', '<div id="one"></div>')
    js1 = _write(tmp_path / 'one.js', "el.classList.add(['m', 'n']);")
    js2 = _write(tmp_path / 'two.js', "document.getElementById('two');"
                                      "document.querySelectorAll('#one');")
    res = html_scan_pairs([a, b], [js1, js2])
    assert res['js_unstyled'] == ['m', 'n'] and res['ids_missing'] == ['two']


def test_pairs_clean_page_is_empty_everywhere(tmp_path):
    """A page where JS, CSS and markup agree — three empty lists."""
    tpl = _write(tmp_path / 'page.html',
                 '<style>.tab.on{}</style><div id="box" class="tab"></div>'
                 "<script>document.getElementById('box').classList.toggle('on');"
                 "</script>")
    assert html_scan_pairs([tpl]) == {'js_unstyled': [], 'css_unused': [],
                                      'ids_missing': []}


# ————— html_scan_globals: calling what we never loaded —————

def _static(root: Path, name: str, text: str) -> str:
    return _write(root / name, text)


def test_globals_flags_call_from_not_loaded_file(tmp_path):
    """The page calls loadTz but does not load tz.js (its declarer) — a find."""
    root = tmp_path / 'static'
    _static(root, 'tz.js', 'function loadTz() { return 1; }')
    page = _write(tmp_path / 'page.html',
                  '<script>loadTz();</script>')
    res = html_scan_globals([page], [root])
    assert res['unresolved'] == []
    assert [one['name'] for one in res['missing']] == ['loadTz']
    assert res['missing'][0]['gives'] == 'tz.js'


def test_globals_clean_when_provider_loaded(tmp_path):
    """The same file loaded by a src line — no find."""
    root = tmp_path / 'static'
    _static(root, 'tz.js', 'window.loadTz = function () {};')
    page = _write(tmp_path / 'page.html',
                  '<script src="/static/tz.js"></script><script>loadTz();</script>')
    assert html_scan_globals([page], [root]) == {'missing': [], 'unresolved': []}


def test_globals_shadow_root_wins_for_supplier(tmp_path):
    """One name declared by files from two directories — the first directory's file cures."""
    own, common = tmp_path / 'own', tmp_path / 'common'
    _static(own, 'tz.js', 'function loadTz() {}')          # own, overrides
    _static(common, 'tz_extra.js', 'function loadTz() {}')
    page = _write(tmp_path / 'page.html', '<script>loadTz();</script>')
    res = html_scan_globals([page], [own, common])
    assert res['missing'][0]['gives'] == 'tz.js'


def test_globals_es_module_top_level_function_is_not_global(tmp_path):
    """An ES module's top function does not stick out — calling it a global is not on."""
    root = tmp_path / 'static'
    _static(root, 'journal.js', 'function load() { return 1; }\nexport { load };')
    page = _write(tmp_path / 'page.html',
                  '<script>if (1) { function load() {} } load();</script>')
    assert html_scan_globals([page], [root])['missing'] == []


def test_globals_window_assignment_counts_even_in_module(tmp_path):
    """`window.X =` — a global even in a module; not loading it — a find."""
    root = tmp_path / 'static'
    _static(root, 'lib.js', "import './other.js';\nwindow.helperA = () => {};")
    page = _write(tmp_path / 'page.html', '<script>helperA();</script>')
    res = html_scan_globals([page], [root])
    assert res['missing'][0]['gives'] == 'lib.js'


def test_globals_own_definition_is_not_a_find(tmp_path):
    """A global declared on the page itself (nestedly) — not a "forgotten include"."""
    root = tmp_path / 'static'
    _static(root, 'tz.js', 'function loadTz() {}')
    page = _write(tmp_path / 'page.html',
                  '<script>\nif (ready) {\n  async function loadTz() {}\n}\n'
                  'loadTz();</script>')
    assert html_scan_globals([page], [root])['missing'] == []


def test_globals_unknown_name_stays_quiet(tmp_path):
    """A name no file gives — a browser API; making noise is not on."""
    page = _write(tmp_path / 'page.html', '<script>alert(1); setTimeout(f, 9);</script>')
    assert html_scan_globals([page], [tmp_path / 'nothing']) == \
        {'missing': [], 'unresolved': []}


def test_globals_missing_file_is_unresolved_cdn_is_quiet(tmp_path):
    """Our src without a file — unresolved; a foreign one (CDN) — silence."""
    root = tmp_path / 'static'
    page = _write(tmp_path / 'page.html',
                  '<script src="/static/js/gone.js?v=2"></script>'
                  '<script src="https://cdn.example/x.js"></script>'
                  '<script src="{{ base_url }}/app.js"></script>')
    res = html_scan_globals([page], [root])
    assert res['unresolved'] == ['/static/js/gone.js?v=2', '{{ base_url }}/app.js']
    assert res['missing'] == []


def test_globals_src_with_query_and_helper_resolves(tmp_path):
    """A `?v=` version and the `static_url`/`url_for` template helpers — the path is found."""
    root = tmp_path / 'static'
    _static(root, 'js/app.js', 'window.bootApp = function () {};')
    page = _write(tmp_path / 'page.html',
                  '<script src="/static/js/app.js?v=3"></script>'
                  "<script src=\"{{ url_for('static', filename='js/app.js') }}\">"
                  '</script><script src="{{ static_url(\'js/app.js\') }}"></script>'
                  '<script>bootApp();</script>')
    assert html_scan_globals([page], [root]) == {'missing': [], 'unresolved': []}


def test_globals_import_graph_is_followed(tmp_path):
    """A global from a module pulled in by a loaded file's import — not a find;
    a cycle in the import graph terminates."""
    root = tmp_path / 'static'
    _static(root, 'app.js', "import '/static/tz.js';\nimport '/static/cycle.js';")
    _static(root, 'tz.js', 'function loadTz() {}')
    _static(root, 'cycle.js', "import '/static/app.js';")   # a cycle
    page = _write(tmp_path / 'page.html',
                  '<script src="/static/app.js"></script><script>loadTz();</script>')
    assert html_scan_globals([page], [root])['missing'] == []


def test_globals_extends_parent_loads_provider(tmp_path):
    """The `{% extends %}` parent loads the file — the page is legitimately silent;
    without template directories the same page cries by mistake."""
    root = tmp_path / 'static'
    _static(root, 'tz.js', 'function loadTz() {}')
    tpls = tmp_path / 'templates'
    _write(tpls / 'base.html', '<script src="/static/tz.js"></script>')
    page = _write(tpls / 'page.html',
                  '{% extends "base.html" %}<script>loadTz();</script>')
    assert html_scan_globals([page], [root], templates=[tpls])['missing'] == []
    assert html_scan_globals([page], [root])['missing'][0]['gives'] == 'tz.js'


def test_globals_extends_cycle_terminates(tmp_path):
    """Mutual extends — not infinite recursion."""
    tpls = tmp_path / 'templates'
    a = _write(tpls / 'a.html', '{% extends "b.html" %}')
    _write(tpls / 'b.html', '{% extends "a.html" %}')
    res = html_scan_globals([a], [tmp_path / 'nothing'], templates=[tpls])
    assert res == {'missing': [], 'unresolved': []}


def test_globals_several_pages_sorted(tmp_path):
    """Finds across several pages — sorted by page and name."""
    root = tmp_path / 'static'
    _static(root, 'z.js', 'function zed() {}\nwindow.alpha = () => {};')
    p1 = _write(tmp_path / 'z_page.html', '<script>alpha(); zed();</script>')
    p2 = _write(tmp_path / 'a_page.html', '<script>zed();</script>')
    res = html_scan_globals([p1, p2], [root])
    assert [(one['page'], one['name']) for one in res['missing']] == \
        [(str(p2), 'zed'), (str(p1), 'alpha'), (str(p1), 'zed')]


# ————— CLI —————

def _cli(*args):
    # The child needs both packages importable: the tools floor and the base's
    # (wherever `clacoto` itself was imported from — an install or a checkout floor).
    import clacoto
    base_floor = str(Path(clacoto.__file__).resolve().parent.parent)
    env = {**os.environ, 'PYTHONPATH': os.pathsep.join([str(REPO / 'clacoto-tools'), base_floor])}
    return subprocess.run([sys.executable, '-m', 'clacoto_tools.html_.html_scan', *args],
                          cwd=REPO, env=env, capture_output=True, text=True,
                          encoding='utf-8', timeout=30)


def test_cli_help_survives_percent_in_usage():
    """`%%` in help: argparse runs the text through %-formatting, a live % used to crash --help."""
    proc = _cli('--help')
    assert proc.returncode == 0 and '--globals' in proc.stdout


def test_cli_globals_exit_code_counts_finds(tmp_path):
    """--globals: each find is a line, the return code equals their number."""
    root = tmp_path / 'static'
    _static(root, 'tz.js', 'function loadTz() {}')
    page = _write(tmp_path / 'page.html',
                  '<script src="/static/gone.js"></script><script>loadTz();</script>')
    proc = _cli(str(page), '--globals', str(root))
    assert proc.returncode == 2
    assert 'calls loadTz() but does not load tz.js' in proc.stdout
    assert '/static/gone.js' in proc.stdout


def test_cli_pairs_prints_three_lists(tmp_path):
    """Without --globals — three lines with counts: dead CSS and a JS class — in place."""
    tpl = _write(tmp_path / 'page.html',
                 '<style>.a{}</style><script>el.classList.add("b");</script>')
    proc = _cli(str(tpl))
    assert proc.returncode == 0
    assert 'js_unstyled (1): b' in proc.stdout
    assert 'css_unused (1): a' in proc.stdout and 'ids_missing (0): —' in proc.stdout
