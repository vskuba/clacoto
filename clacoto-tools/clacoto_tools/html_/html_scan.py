"""
Classes JS slaps on vs the CSS that knows about them: the gap shows as numbers.

Search: js classes vs css gap, unused css selectors, missing ids in markup, template and script reconciliation
Documentation: html_scan

Panel pages live off JS markup (template literals, `classList.toggle`) and the
template's styles; they diverge silently — a "js class without css" crashes
nothing, it just looks wrong and gets caught by eye later. The function unpacks
a template ↔ scripts pair and answers with counts on each side: what JS slaps
on and CSS never described; what CSS knows and nobody needs; which ids from JS
never landed in the markup.

Reconciliation pitfalls: markup in template literals is full of `${...}` —
expressions are cut out whole and conditional classes are not extracted from
them (an undercount beats `${x ? 'done' : ''}` counting as a class); pairs are
fed as served — a class from a neighboring shared css file not passed as an
argument will honestly land in `js_unstyled`.
"""
import argparse
import re
from pathlib import Path

_STYLE = re.compile(r'<style[^>]*>(.*?)</style>', re.S | re.I)
_SCRIPT = re.compile(r'<script[^>]*>(.*?)</script>', re.S | re.I)
_CLASS_SEL = re.compile(r'\.([A-Za-z][\w-]*)')
_ATTR_CLASS = re.compile(r'class="([^"]*)"')
_ATTR_ID = re.compile(r'id="([\w-]+)"')
_JS_LIST = re.compile(r"classList\.\w+\(\s*(\[[^\]]*\]|['\"][^'\"]+['\"])")
_JS_ON = re.compile(r"className\s*=\s*['\"]([^'\"]+)['\"]")
_JS_ID = re.compile(r"getElementById\(['\"]([\w-]+)|querySelector(?:All)?\("
                    r"['\"]#([\w-]+)")
_SRC = re.compile(r'<script[^>]*\ssrc="([^"]+)"', re.I)
_IMPORT = re.compile(r"""\bimport\b[^;'"]*['"]([^'"]+)['"]""")
_GIVES = re.compile(r'\bwindow\.([A-Za-z_]\w*)\s*=')
# A top-level function — exactly from column zero. One nested in an IIFE does
# not stick out, and counting it as a global means promising what isn't there.
_DECLARES = re.compile(r'^(?:async\s+)?function\s+([A-Za-z_]\w*)', re.M)
# The page's own name — with any indent and in any form. Stricter is impossible:
# `load` is declared inside a block on nearly every other page, and a strict
# anchor passed a foreign `function load` off as a missing global.
_OWN = re.compile(r'^\s*(?:(?:async\s+)?function\s+|(?:const|let|var)\s+)'
                  r'([A-Za-z_]\w*)', re.M)
_MODULE = re.compile(r'^\s*(?:import\b[^;]*?[\'"]|export\b)', re.M)
_EXTENDS = re.compile(r'{%-?\s*extends\s+[\'"]([^\'"]+)[\'"]')
_CALLS = re.compile(r'(?<![.\w$])([A-Za-z_]\w*)\s*\(')


def html_scan_pairs(html_paths, js_paths=()) -> dict:
    """A template ↔ scripts pair: how classes and ids drifted apart.

    Search: classes js sets without css, selectors css knows and nobody uses, ids a script expects in markup

    Args:
        html_paths: templates (with inline `<style>` and markup).
        js_paths: scripts; empty — only the templates' inline scripts.

    Returns:
        {'js_unstyled': JS classes without CSS, 'css_unused': CSS selectors
         neither JS nor markup knows about, 'ids_missing': ids from JS that are
         absent from the markup}.
    """
    html_text = '\n'.join(Path(p).read_text(encoding='utf-8')
                          for p in map(str, html_paths))
    js_text = '\n'.join(Path(p).read_text(encoding='utf-8')
                       for p in map(str, js_paths)) + '\n' + \
        '\n'.join(_SCRIPT.findall(html_text))

    css = set()
    for block in _STYLE.findall(html_text):
        for sel in (chunk.rsplit('}', 1)[-1] for chunk in block.split('{')):
            css.update(_CLASS_SEL.findall(sel))
    markup_cls = set()
    for val in _ATTR_CLASS.findall(html_text):
        markup_cls |= _tokens(val)
    markup_id = set(_ATTR_ID.findall(html_text))

    js_cls = set()
    for blob in (_JS_LIST.findall(js_text) + _JS_ON.findall(js_text)
                 + _ATTR_CLASS.findall(js_text)):
        js_cls |= _tokens(blob)
    js_id = {g for tup in _JS_ID.findall(js_text) for g in tup if g}

    return {'js_unstyled': sorted(js_cls - css - markup_cls),
            'css_unused': sorted(css - js_cls - markup_cls),
            'ids_missing': sorted(js_id - markup_id)}


def html_scan_globals(html_paths, roots, prefix: str = '/static/',
                      templates=()) -> dict:
    """Globals a page calls but never loads: who is called and what cures it.

    Search: globals a page calls but never loads, missing script include, which file declares a global

    Args:
        html_paths: the page templates.
        roots: static-serving directories, in lookup order (own first, then
            shared) — `src="/static/js/x.js"` resolves along them.
        prefix: the path the serving is mounted under.
        templates: template directories, in the same order — `{% extends %}`
            resolves along them. ⚠⚠ Without them the check lies on every page
            that lives off inheritance: the script is loaded by the **parent**
            (`base.html` pulls `tz.js` in for everyone at once), and a page
            legitimately relying on that would be declared to have forgotten
            the include.

    Returns:
        {'missing': [{'name': the global that was called, 'gives': the file
         declaring it, 'page': the template}], 'unresolved': `src` links absent
         from every directory}.

    Why separate from `html_scan_pairs`: that one reconciles names **inside** a
    pair; here the question is different — whether the page has enough of what
    it loads.

    ⚠⚠ Catches a breakage **nothing else can see**. A shared-frame page called
    `loadTz()`, and `tz.js` declared it, loaded in `base.html` of one project
    only. Next door the page did not work at all: the layout drew, both columns
    stayed in "Loading…" forever, the journal was clean, the console held one
    `ReferenceError`. No frame, no suite, no `js_check` catches it: every file
    is whole on its own, only their set on the page fails to add up.

    ⚠ Answers not with "unknown name" but with **the curing file's name**: the
    supplier list is built from `window.X =` and top-level `function X` across
    all files of the directories. A name nobody gives is not a find — that is a
    browser API or a foreign library, and making noise about them is not on.

    ⚠ The calling side is the template itself, its inline scripts, and all
    loaded files together with their `import` graph: a global is usually called
    from a module and loaded by a line in the template — and it is exactly these
    two places that drift apart.
    """
    roots = [Path(str(r)) for r in roots]
    tpl_roots = [Path(str(t)) for t in templates]
    gives = _html_scan_suppliers(roots)

    out, unresolved = [], []
    for page in map(str, html_paths):
        text = _html_scan_inherit(Path(page), tpl_roots)

        loaded, code = set(), [text]
        for src in _SRC.findall(text):
            found = _html_scan_resolve(src, roots, prefix)
            if found is None:
                # Our link, no file on disk — a find. A foreign one (CDN,
                # external address) — silence: we are not answerable for foreign
                # disks.
                if src.startswith(prefix) or '{{' in src:
                    unresolved.append(src)
                continue
            _html_scan_follow(found, roots, prefix, loaded, code)

        body = '\n'.join(code)
        # A global declared on the page itself does not count: the question is
        # what the page lacks, not what it defines of its own.
        own = set(_OWN.findall(body)) | set(_GIVES.findall(body))
        for name in set(_CALLS.findall(body)) - own:
            supplier = gives.get(name)
            if supplier and supplier not in loaded:
                out.append({'name': name, 'gives': supplier, 'page': page})

    return {'missing': sorted(out, key=lambda one: (one['page'], one['name'])),
            'unresolved': sorted(set(unresolved))}


def _tokens(blob: str) -> set:
    """Class names from a piece of markup: `${...}` expressions are cut out whole
    (conditional classes are not extracted from them — an honest loss, not litter);
    only meaningful names count, no code scraps."""
    clean = re.sub(r'\$\{[^{}]*\}', ' ', blob)
    return {t for t in re.split(r"[\s'\"]+", clean)
            if re.fullmatch(r'[A-Za-z][\w-]*', t)}


def _html_scan_suppliers(roots) -> dict:
    """A global's name → the file declaring it.

    A global is `window.X =` in any file, and a top-level `function X` — **only
    in a plain script**.

    ⚠⚠ An ES module's top-level function never sticks out: it has its own scope.
    Counting it as a global leads straight to false alarms on common names:
    `journal.js` declares `function load`, and a page with its own `load` would
    be declared to have "forgotten to load journal.js".

    ⚠ Directories are scanned in reverse so the first in the list overrides the
    rest: serving looks for a file in the project first, and a same-named own
    file must override the shared one here exactly as there.
    """
    gives = {}
    for root in reversed(list(roots)):
        for path in sorted(root.rglob('*.js')):
            try:
                text = path.read_text(encoding='utf-8')
            except OSError:
                continue

            names = set(_GIVES.findall(text))
            if not _MODULE.search(text):
                names |= set(_DECLARES.findall(text))
            for name in names:
                gives[name] = path.name
    return gives


def _html_scan_inherit(page, tpl_roots, seen=None) -> str:
    """A page's text together with its `{% extends %}` parents.

    The parent is glued in whole, not parsed block by block: the question here
    is what is **loaded and called** on the page, not which block overrode which.

    ⚠ No template directories given — the page is returned as is. Silently, no
    refusal: checking a single file makes sense too, just on a smaller scale.
    """
    text = page.read_text(encoding='utf-8')
    if not tpl_roots:
        return text

    seen = seen or {page.resolve()}
    for ref in _EXTENDS.findall(text):
        for root in tpl_roots:
            parent = root / ref
            if not parent.is_file() or parent.resolve() in seen:
                continue
            seen.add(parent.resolve())
            return text + '\n' + _html_scan_inherit(parent, tpl_roots, seen)
    return text


def _html_scan_resolve(src: str, roots, prefix: str):
    """A `src` link → a file on disk; `None` — not found or leading outward.

    ⚠⚠ Understands template helpers too: `{{ static_url('js/x.js') }}`,
    `{{ url_for('static', filename='js/x.js') }}`. Statics are loaded by
    literal path far from everywhere, and a parser that knows only `/static/…`
    would declare "not loaded" on a page where it is loaded via a helper —
    which is exactly where everything is fine.
    """
    tail = ''
    if '{{' in src:
        # From the expression take the first argument that looks like a file:
        # `static_url` has just one, in `url_for('static', filename=…)` the
        # serving name comes first, and taking "the first quoted" would be wrong.
        for token in re.findall(r"['\"]([^'\"]+)['\"]", src):
            if re.search(r'\.\w+$', token):
                tail = token.lstrip('/')
                break
    elif src.startswith(prefix):
        tail = src[len(prefix):]

    tail = tail.split('?', 1)[0]
    if not tail:
        return None

    for root in roots:
        found = root / tail
        if found.is_file():
            return found
    return None


def _html_scan_follow(path, roots, prefix: str, loaded: set, code: list) -> None:
    """Add a file and everything it imports to the page's set.

    ⚠ The walk is guarded against repeats: modules reference each other in
    cycles, and without `loaded` the first such cycle would run off forever.
    """
    if path.name in loaded:
        return
    loaded.add(path.name)
    try:
        text = path.read_text(encoding='utf-8')
    except OSError:
        return

    code.append(text)
    for ref in _IMPORT.findall(text):
        found = _html_scan_resolve(ref, roots, prefix)
        if found is not None:
            _html_scan_follow(found, roots, prefix, loaded, code)


if __name__ == '__main__':
    ap = argparse.ArgumentParser(
        description='Classes/ids from JS vs the template: how they drifted apart.')
    ap.add_argument('html', nargs='+', help='template(s)')
    ap.add_argument('--js', default='', help='scripts, comma-separated')
    ap.add_argument('--globals', default='',
                    help='serving directories, comma-separated (own first, then '
                         'shared): check the page loads the globals it calls')
    # ⚠ `%%`, not `%`: argparse runs help through %-formatting, and a live
    # percent in the text crashes even `--help`, not just this branch.
    ap.add_argument('--templates', default='',
                    help='template directories, comma-separated — resolves '
                         '{%% extends %%}; without them pages with inheritance lie')
    ns = ap.parse_args()
    try:
        if ns.globals:
            res = html_scan_globals(
                ns.html, ns.globals.split(','),
                templates=ns.templates.split(',') if ns.templates else ())
            for one in res['missing']:
                print(f"🔴 {one['page']}: calls {one['name']}() "
                      f"but does not load {one['gives']}")
            for src in res['unresolved']:
                print(f'⚠ {src}: no file in any directory')
            raise SystemExit(len(res['missing']) + len(res['unresolved']))

        res = html_scan_pairs(ns.html, ns.js.split(',') if ns.js else ())
        for key in ('js_unstyled', 'css_unused', 'ids_missing'):
            print(f'{key} ({len(res[key])}): {", ".join(res[key]) or "—"}')
    except (RuntimeError, ValueError, OSError) as err:
        raise SystemExit(f'error: {err}')
