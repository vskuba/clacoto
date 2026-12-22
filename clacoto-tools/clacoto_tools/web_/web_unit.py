"""
The page as a unit: the HTML page's inline script runs on node with stubs for
DOM/FileReader/Image, and the tests check the handlers without a browser.

Search: inline page script as a node unit test, test page handlers without a browser, dom stubs for page js
Documentation: web_unit

It happens that the handler's logic (defaults, normalization, percentages, the
`window.X_SET` bridges) needs checking, not the rendering: `web_drive` is too heavy and slow
for that, and prying the script out of the page into a separate js file is a rod that bends
at the first edit of the page. Here the page is read as it is: its inline script (the last,
the template one) is appended with tests and runs with stubs of exactly the volume by which
the handlers live.

The rakes, re-checked on the QR upload handler:

- `FileReader` and `Image` are obliged to fire their callbacks asynchronously
  (`setTimeout`), otherwise the tests pass on a synchrony the browser does not know, and
  they fall on the real edits; after an event the test does `await tick()`.
- `form.elements` must be one registry with `getElementById`: two entrances to one field
  drift apart, and the test checks not the page but the stub.
- nodes are created on demand: the page pulls `getElementById('anything')`, the stub does
  not whine but hands over a node — like a living document for a script without a typo.

node — a system dependency (like ffmpeg in `adb_rec`): its absence is a separate error,
not a silent skip.
"""
import argparse
import json
import os
import re
import shutil
import subprocess
import tempfile

# The ceiling of the test run, seconds: a hung await in the tests must not hold the
# caller for longer than a minute.
WEB_UNIT_TIMEOUT = 60.0

# Markers between which node prints the result; everything before them is the tests' log.
_WEB_UNIT_MARK = '__WEB_UNIT_JSON__'

# The skeleton of the run: stubs, then the page's script, then the tests. The tokens
# are substituted by replace (JS has its own {} and %, formatting is dangerous).
_WEB_UNIT_STUB = r"""
'use strict';
// Registry nodes: the page pulls getElementById of anything — the node is found,
// as in a living document for a script without a typo.
const __els = new Map();
function mkEl(id, type) {
  const cls = new Set();
  return {
    id: id, value: '', textContent: '', checked: false, hidden: false,
    type: type || 'text', files: undefined,
    style: { setProperty(k, v) { this[k] = v; } },
    classList: { add: c => cls.add(c), remove: c => cls.delete(c),
                 contains: c => cls.has(c),
                 toggle: (c, on) => { on === undefined ? (cls.has(c) ? cls.delete(c) : cls.add(c))
                                : (on ? cls.add(c) : cls.delete(c)); return cls.has(c); } },
    _cls: cls, _ev: {},
    addEventListener(name, fn) { (this._ev[name] = this._ev[name] || []).push(fn); },
    setAttribute(k, v) { this[k] = v; }, getAttribute(k) { return this[k] === undefined ? null : this[k]; },
    removeAttribute(k) { delete this[k]; },
    appendChild() {}, removeChild() {}, focus() {}, blur() {}, reset() {},
    querySelector() { return null; }, querySelectorAll() { return []; },
    // form.elements — the same registry as getElementById: the field is one over two entrances.
    get elements() {
      return new Proxy({}, { get: (t, k) => {
        if (typeof k !== 'string') { return undefined; }
        if (!(k in t)) { t[k] = el(k); }
        return t[k];
      } });
    },
  };
}
function el(id) {
  const key = String(id);
  if (!__els.has(key)) __els.set(key, mkEl(key));
  return __els.get(key);
}
// The file input's type is known from HTML — substituted into __FILE_IDS__.
for (const fid of __FILE_IDS__) { el(fid).type = 'file'; }
global.document = {
  getElementById: el,
  addEventListener() {}, querySelector() { return null; }, querySelectorAll() { return []; },
  createElement: (tag) => mkEl('__created__' + tag, tag),
  body: mkEl('__body__'),
};
const __store = new Map();
global.localStorage = {
  getItem: (k) => (__store.has(String(k)) ? __store.get(String(k)) : null),
  setItem: (k, v) => __store.set(String(k), String(v)),
  removeItem: (k) => __store.delete(String(k)),
};
class File {
  // Browser signature — (parts, name, opts); the two-argument variant
  // (parts, {name,type}) is also accepted so that the tests do not stumble.
  constructor(parts, name, opts) {
    if (name && typeof name === 'object' && opts === undefined) { opts = name; name = undefined; }
    this._parts = [].concat(parts || []);
    this.name = name || (opts && opts.name) || 'file';
    this.type = (opts && opts.type) || '';
  }
  get __bytes() {
    return Buffer.concat(this._parts.map(p => Buffer.isBuffer(p) ? p
      : (p instanceof ArrayBuffer ? Buffer.from(p) : Buffer.from(String(p)))));
  }
}
global.File = File;
class FileReader {
  readAsDataURL(f) {
    // Asynchronously, like in the browser: synchrony lets through tests the browser does not know.
    setTimeout(() => {
      this.result = 'data:' + (f.type || 'application/octet-stream') + ';base64,' + f.__bytes.toString('base64');
      if (this.onload) this.onload();
    }, 0);
  }
  readAsText(f) {
    setTimeout(() => { this.result = f.__bytes.toString('utf-8'); if (this.onload) this.onload(); }, 0);
  }
}
global.FileReader = FileReader;
class Image {
  constructor() { this._src = ''; }
  set src(v) {
    this._src = v;
    setTimeout(() => {
      const size = global.__image_size ? global.__image_size(v) : [706, 706];
      if (size === null) { if (this.onerror) this.onerror(); }
      else {
        this.naturalWidth = size[0]; this.naturalHeight = size[1];
        if (this.onload) this.onload();
      }
    }, 0);
  }
  get src() { return this._src; }
}
global.Image = Image;
global.window = global;
// node ≥ 21 gives navigator only by a getter — do not reassign it, but allow the
// native one; the handler pages read from it rarely and only its existence.
if (typeof global.navigator === 'undefined') { global.navigator = {}; }
global.location = { href: 'file://unit', reload() {} };
global.alert = () => {};
// --- the tests' helpers ---
const __results = [];
function t(name, cond) { __results.push({ name: name, ok: !!cond }); }
function fire(nodeOrId, type) {
  const n = typeof nodeOrId === 'string' ? el(nodeOrId) : nodeOrId;
  for (const fn of (n._ev[type] || [])) fn({ target: n, currentTarget: n, preventDefault() {} });
}
const tick = (ms = 5) => new Promise(r => setTimeout(r, ms));
function storage(key) { return global.localStorage.getItem(key); }
// --- the page's script ---
__PAGE__
// --- tests ---
(async () => { __TESTS__ })().then(() => {
  console.log('__MARK__' + JSON.stringify({ results: __results }) + '__END__');
  const bad = __results.filter(r => !r.ok).length;
  process.exit(bad ? 1 : 0);
}).catch((e) => {
  console.error('tests exception: ' + (e && e.stack || e));
  process.exit(2);
});
"""

# The page's script: the last inline `<script>` block without src (usually the template one).
_SCRIPT_RE = re.compile(r'<script(?P<open>[^>]*)>(?P<body>.*?)</script>',
                        re.IGNORECASE | re.DOTALL)


def web_unit_run(page: str, tests: str, timeout: float = WEB_UNIT_TIMEOUT) -> dict:
    """
    Run the tests over the page's inline script; return a summary.

    Search: run tests over the inline script, node test of page scripts with dom stubs, check page handlers headless free

    Args:
        page: a path to an HTML page (the last inline `<script>` is taken) or
            to a js file (taken whole).
        tests: JS — the body of an async function. Helpers: `t('name', cond)` — a check;
            `el(id)` — a node; `fire(id, 'change')` — call the handlers;
            `await tick()` — wait out the stubs' asynchronous callbacks;
            `storage(key)` — localStorage; `global.__image_size = url => [w,h]|null`
            — sizes for `Image` (null — the picture is broken, fires onerror).

    Returns:
        {'passed', 'failed', 'results': [{'name','ok'}], 'log': node's stderr}.

    Raises:
        FileNotFoundError: the page is absent, node is not installed.
        RuntimeError: the tests fell before the summary or did not fit into `timeout`
            (node's text is in the message).
    """
    node = shutil.which('node')
    if not node:
        raise FileNotFoundError('node was not found in PATH — the page units do not run without it')
    if not os.path.isfile(page):
        raise FileNotFoundError(f'the page was not found: {page}')

    with open(page, encoding='utf-8', errors='replace') as fh:
        raw = fh.read()
    if page.lower().endswith('.js'):
        script = raw
        file_ids = []
    else:
        blocks = [m for m in _SCRIPT_RE.finditer(raw) if 'src' not in m.group('open').lower()]
        if not blocks:
            raise RuntimeError(f'{page} has no inline <script> — there is nothing to test')
        script = blocks[-1].group('body')
        # the order of attributes in HTML is free: we look for the id inside an input tag
        # with type="file", not for a line with a fixed adjacency of `type` before `id`
        file_ids = [fid for tag in re.findall(r'<input\b[^>]*>', raw, re.I)
                    if 'type="file"' in tag.lower()
                    for fid in re.findall(r'\bid="([^"]+)"', tag, re.I)]

    # The order of substitutions: the substituted thing is sought earlier than the ready
    # one — so that `__MARK__` is not eaten by a marker accidentally surfacing in the text
    # of the page or the tests.
    program = (_WEB_UNIT_STUB
               .replace('__FILE_IDS__', json.dumps(file_ids))
               .replace('__PAGE__', script)
               .replace('__TESTS__', tests)
               .replace('__MARK__', _WEB_UNIT_MARK))
    with tempfile.NamedTemporaryFile('w', suffix='.js', encoding='utf-8',
                                     delete=False) as fh:
        fh.write(program)
        path = fh.name
    try:
        try:
            done = subprocess.run([node, path], capture_output=True, text=True,
                                  timeout=timeout)
        except subprocess.TimeoutExpired:
            raise RuntimeError(f'the tests did not finish within {timeout:g} s (a hung await?)')
    finally:
        os.unlink(path)

    match = re.search(re.escape(_WEB_UNIT_MARK) + r'(.*)__END__', done.stdout)
    if not match:
        tail = (done.stderr or done.stdout).strip()[-400:]
        raise RuntimeError(f'the summary was not written (code {done.returncode}): {tail}')
    results = json.loads(match.group(1))['results']
    return {'passed': sum(1 for r in results if r['ok']),
            'failed': sum(1 for r in results if not r['ok']),
            'results': results, 'log': done.stderr}


if __name__ == '__main__':
    ap = argparse.ArgumentParser(
        description='Unit run of the page inline script on node with DOM stubs.')
    ap.add_argument('page', help='an HTML page or a js file')
    ap.add_argument('tests', help='a js file with the tests (t/fire/tick/storage)')
    ap.add_argument('--json', action='store_true', help='answer with one JSON')
    ns = ap.parse_args()
    try:
        with open(ns.tests, encoding='utf-8') as fh:
            tests = fh.read()
        res = web_unit_run(ns.page, tests)
    except (RuntimeError, FileNotFoundError, ValueError) as err:
        raise SystemExit(f'error: {err}')
    if ns.json:
        print(json.dumps(res, ensure_ascii=False))
    else:
        for line in (res['log'] or '').splitlines():
            print('  |', line)
        for r in res['results']:
            print(('ok   ' if r['ok'] else 'FAIL ') + r['name'])
        print(f"passed {res['passed']}, failed {res['failed']}")
    raise SystemExit(1 if res['failed'] else 0)
