"""JS of a page as code: does it parse the way the browser parses it (ESM), and where does it break.

Search: does the javascript parse like the browser parses it, esm syntax check of page scripts, broken js in a page before opening it
Documentation: js_check

The closest neighbor is `file_check`, but that one is about bytes (empty stub, stub
tail, header), while this module is about the browser runtime. The point of a separate
tool is that `node --check` on a `.js` stays silent where the browser has already died:
`.js` is parsed by the CommonJS parser and never reaches the multiline string that came
from the template — the page dies with "Invalid or unexpected token", and the stack is
empty because the module never executed. Here the code is parsed exactly as the browser
parses it, and what comes out is the address of the breakage (with a piece of source)
and the import graph — who pulls in whom.

A template's inline script is the same code as an external `.js`, so it is parsed here
too: `<script>` blocks are lifted out of HTML with their own line numbers, and each is
parsed with its own parser — a module as a module, a classic script as a script.
"""
import argparse
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

# The ceiling of one parse, seconds: a hung node must not hold the caller.
JS_CHECK_TIMEOUT = 10.0

# A `<script>` block: attributes apart, body apart. An external one (with `src=`) is
# not here — check the file itself; blocks with a foreign `type=` (json, importmap)
# are not JS, the browser does not parse them and we do not pretend.
JS_CHECK_BLOCK = re.compile(r'<script([^>]*)>(.*?)</script>', re.I | re.S)
JS_CHECK_SRC = re.compile(r'\bsrc\s*=', re.I)
# a `type` value in HTML is legal both quoted and bare (`type=module`) —
# the browser sees a module in both spellings, and so do we
JS_CHECK_TYPE = re.compile(r'\btype\s*=\s*(?:"\s*(.*?)\s*"|\'\s*(.*?)\s*\'|([^\s"\'>]+))',
                           re.I)
# Import: with "from" and without (a side-effect import is a graph edge too). Outer
# quotes are cut, inner ones are not: in templates the path lives inside `{{ static_url('…') }}`.
# The part before `from` binds a single statement only (no `;`, no quotes):
# otherwise a lazy capture steps into the next import and eats its edge.
JS_CHECK_IMPORT = re.compile(
    r'import\s+(?:[^"\'`;]*?\sfrom\s*)?(["\'])((?:(?!\1)[\s\S])+?)\1')

# node stderr: `<file>:<number>` — the line itself — caret — `SyntaxError: <what>`.
JS_CHECK_AT = re.compile(r'^(\S+):(\d+)$', re.M)
JS_CHECK_ERR = re.compile(r'^(SyntaxError|TypeError|ReferenceError): (.*)$', re.M)


def js_check(path) -> dict:
    """Does the JS parse the way the browser parses it; where the breakage is and who imports whom.

    Search: parse a js file the way the browser does, where the page script breaks and who imports whom, syntax check of scripts inside html

    `.js`/`.mjs` are parsed whole; from `.html`/`.htm` all body-bearing `<script>`
    blocks (without `src`) are lifted and parsed by their kind's parser: a
    `type=module` module — as ESM, a classic one — as a script (the browser kills an
    import in a classic block — we kill it too). Only modules enter the import graph:
    a classic block imports nothing statically.

    Args:
        path: a path to `.js`/`.mjs` or to a `.html`/`.htm` page.

    Returns:
        {'intact': bool, 'what': 'SyntaxError: …' or '', 'where': 'file:line',
         'chunk': the source line at the breakage, 'imported_by': [addresses],
         'blocks': {'module': n, 'classic': n}}: in a whole file `what`/`where`/
         `chunk` are empty; `imported_by` is the static graph (where this file's
         imports point), empty for a page without a module.

    ⚠ node is a system dependency (like ffmpeg in `adb_rec`): no binary — a separate
    `FileNotFoundError`, not a silent skip.
    """
    path = Path(path)
    code = path.read_text(encoding='utf-8', errors='replace')
    counted = {'module': 0, 'classic': 0}
    if path.suffix.lower() in ('.html', '.htm'):
        blocks = []
        for m in JS_CHECK_BLOCK.finditer(code):
            kind = _block_kind(m.group(1))
            if kind is None or not m.group(2).strip():
                continue
            counted['module' if kind else 'classic'] += 1
            blocks.append((1 + code.count('\n', 0, m.start(2)), m.group(2), kind))
    elif path.suffix.lower() in ('.js', '.mjs'):
        blocks = [(1, code, True)]
        counted = {'module': 1, 'classic': 0}
    else:
        raise ValueError(f'not code: {path.name} (expected .js/.mjs or .html)')

    edges, found = [], []
    for line0, body, is_module in blocks:
        if is_module:
            edges += [m.group(2) for m in JS_CHECK_IMPORT.finditer(body)]
        bad = _check(body, line0, str(path), is_module)
        if bad:
            found.append(bad)
    return {'intact': not found,
            'what': found[0]['what'] if found else '',
            'where': found[0]['where'] if found else '',
            'chunk': found[0]['chunk'] if found else '',
            'imported_by': sorted(set(edges)), 'blocks': counted}


# ── implementation details ──

def _block_kind(attrs: str):
    """The kind of an inline block: True module, False classic, None not JS at all."""
    if JS_CHECK_SRC.search(attrs):
        return None
    m = JS_CHECK_TYPE.search(attrs)
    # there may be no quotes — take the first alternative group that matched
    kind = next((g for g in (m.groups() if m else ()) if g is not None), '').lower()
    if kind == 'module':
        return True
    if kind == '' or 'javascript' in kind:
        return False
    return None  # application/json, importmap and the rest — not executable JS


def _check(body: str, line0: int, where: str, module: bool = True) -> dict:
    """One block of code through node: {} when intact, else a finding.

    The block's kind picks the parser, as in the browser. A module — `node --check`
    on a `.mjs` (the ESM parser). A classic script — compiling `vm.Script`: `--check`
    on a `.js` in node 24 decides the module target itself and an `import` in a script
    passes silently, while the browser dies on it — `vm.Script` follows the browser up
    to "Cannot use import statement outside a module" and the line number.

    The body is written to a temp file with a padding of lines up to `line0` — so the
    number in node's stderr is native to the template, with no in-place recount: the
    chunk is taken from the original file by that same number.
    """
    node = shutil.which('node')
    if not node:
        raise FileNotFoundError('node not found in PATH — nothing to check code '
                                'integrity with (a system dependency, like ffmpeg in adb_rec)')
    with tempfile.NamedTemporaryFile('w', suffix='.mjs' if module else '.js',
                                     delete=False, encoding='utf-8') as fh:
        fh.write('\n' * (line0 - 1) + body)
        tmp = fh.name
    argv = ([node, '--check', tmp] if module else
            [node, '-e', 'new (require("vm").Script)'
             '(require("fs").readFileSync(process.argv[1],"utf8"),'
             '{filename: process.argv[1]})', tmp])
    try:
        done = subprocess.run(argv, capture_output=True,
                              text=True, timeout=JS_CHECK_TIMEOUT)
    except subprocess.TimeoutExpired:
        raise RuntimeError(f'node did not finish within {JS_CHECK_TIMEOUT:g} s: {where}')
    finally:
        Path(tmp).unlink(missing_ok=True)
    if done.returncode == 0:
        return {}
    err = done.stderr
    at, errm = JS_CHECK_AT.search(err), JS_CHECK_ERR.search(err)
    number = int(at.group(2)) if at else 0
    lines = body.splitlines()
    i = number - line0  # the temp file was padded with lines up to line0, the body line is shifted
    return {'what': errm.group(0) if errm else err.strip()[:200],
            'where': (f'{where}:{number}' if at else where),
            'chunk': lines[i].strip() if 0 <= i < len(lines) else ''}


if __name__ == '__main__':
    ap = argparse.ArgumentParser(
        description='is JS intact as a browser module (ESM): node parsing, the breakage '
                    'address with a source chunk, the import graph.')
    ap.add_argument('files', nargs='+', help='.js/.mjs/.html files')
    ns = ap.parse_args()
    broken = 0
    for f in ns.files:
        try:
            r = js_check(f)
        except (ValueError, FileNotFoundError, RuntimeError) as err:
            raise SystemExit(f'error: {err}')
        broken += not r['intact']
        if r['intact']:
            kinds = r['blocks']
            print(f"intact {f} · blocks {kinds['module']} module + {kinds['classic']} script"
                  f" · imported by: {', '.join(r['imported_by']) or '—'}")
        else:
            print(f"BROKEN {r['where']}: {r['what']}\n    {r['chunk'][:160]}")
    raise SystemExit(1 if broken else 0)
