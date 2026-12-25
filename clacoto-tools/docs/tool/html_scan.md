# HTML scan — classes and globals versus the template

> Reconciles the class names and ids that scripts use with the classes and ids the template and its CSS
> know about, and checks that every global a page calls is loaded by the page or one of its template
> parents. Two read-only questions, one module.

Search: js classes vs css gap, unused css selectors, missing ids in markup, template and script reconciliation, called global not loaded by page

## 1. Purpose

Panel pages live off JS markup (template literals, `classList.toggle`) and the template's styles; they
diverge silently. A class JS adds without CSS crashes nothing — it looks wrong and is found by eye later.
A shared-frame page can call a global its layout loads only on another page: every file is whole on its
own, only their set on the page fails to add up. The scanner answers both questions with counts, without
a browser.

## 2. Commands

```bash
python3 -m clacoto_tools.html_.html_scan page.html --js page.js
python3 -m clacoto_tools.html_.html_scan page.html --js static/app.js,static/chart.js
python3 -m clacoto_tools.html_.html_scan page.html --globals static,shared --templates templates,templates/shared
```

`html_scan_pairs(html_paths, js_paths=())` reconciles classes and ids inside a template ↔ script pair.
`html_scan_globals(html_paths, roots, prefix='/static/', templates=())` checks loaded script globals; it
resolves `src="/static/…"` along the serving roots, own directory first, and `{% extends %}` along the
template directories. The globals mode exits with `len(missing) + len(unresolved)`; the pairs mode prints
`js_unstyled`, `css_unused` and `ids_missing` lists.

## 3. How it works

For a pair, inline `<style>` blocks supply the CSS selector class names and the markup supplies
`class="…"` tokens and `id="…"` values. The scripts — external files plus inline `<script>` blocks —
supply classes from `classList.add/remove/toggle/replace`, `className = '…'` and `class="…"` in JS
markup, and ids from `getElementById` and `querySelector('#id')`. The result is three sorted sets:
`js_unstyled` (JS classes no CSS or markup knows), `css_unused` (CSS classes no JS or markup uses) and
`ids_missing` (ids JS expects and the markup lacks). `${…}` expressions are cut out whole before tokens
are read, so a conditional class is honestly undercounted rather than misread.

For globals, the suppliers table is built from `roots` in reverse so the first root wins, exactly like
serving: `window.X =` in any file and top-level `function X` in a plain script. An ES module's top-level
function is not a global. A page's text is joined with its `{% extends %}` parents; every `src` is
resolved along the roots and its import graph followed. A template-helper `src` such as
`{{ static_url('js/x.js') }}` or `{{ url_for('static', filename='js/x.js') }}` is resolved by its literal
path like a plain `/static/…` link. The page's own calls are compared against what
is loaded; a call whose supplier is known but not loaded becomes a `missing` row naming the curing file.
A name nobody declares is ignored — it is a browser API or a foreign library. An own `src` link with no
file on disk becomes `unresolved`; foreign URLs are ignored.

## 4. Known problems

- **Conditional classes are undercounted.** Expressions in `${…}` are cut out whole, not parsed.
- **Only inline `<style>` blocks in the passed templates count.** A class from a neighbouring shared
  sheet that is not included in one of those templates lands in `js_unstyled`; there is no separate CSS
  argument.
- **Inheritance needs template directories.** Without `--templates`, a page that relies on a parent's
  include is reported as missing that include.
- **A module function is not a global.** Counting one would produce false alarms on common names.
- **The globals check reports only names it can attribute.** An unknown browser or third-party name is
  silent by design; only a known supplier that was not loaded is a finding.
- **Serving roots matter.** A same-named own file overrides a shared one exactly as at runtime; pass
  the roots in the serving order.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          8726d58a
html_scan     34bbb99d  unverified
-->
