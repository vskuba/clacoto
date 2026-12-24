"""A tool page's docs_lint:synced block matches its body and its tool fingerprints.

Search: page_fresh validator, check page_fresh, page_fresh helper
"""
import ast
import hashlib
import re
from pathlib import Path

from ..helpers.code_hash import code_hash

_SYNCED = re.compile(r'\n*<!--\s*docs_lint:synced\b((?:(?!-->).)*)-->\s*\Z', re.S)
_ROW = re.compile(r'^\s*(\S+)\s+([0-9a-f]{8})(?:\s+(unverified))?\s*$')
_DOC_LINE = re.compile(r'^\s*Documentation:\s*(.*?)\s*$')
_BOOTSTRAP = frozenset({'path.py', 'api.py', '__init__.py', 'sitecustomize.py',
                        'conftest.py', 'setup.py'})
_JS_SKIP = frozenset({'vendor', 'vendors', 'node_modules', 'third_party',
                      'bower_components', 'dist', 'build', 'out', 'coverage',
                      'tests', 'test', '__tests__', 'spec', 'specs'})
_INDEXES = {}
BAD = {
    'docs/tool/sample.md': (
        '# Sample\n\nBody.\n\n'
        '<!-- docs_lint:synced — written by docs_lint, do not edit\n'
        'page          899bdd1a\n'
        'sample        00000000\n'
        '-->\n'
    ),
    'sample.py': '"""Sample.\n\nDocumentation: sample\n"""\n\ndef sample():\n    return 1\n',
}


def page_fresh(file):
    """Report a stale docs_lint:synced block; a page without one has nothing tied.
    
    Search: page_fresh validator, check page_fresh, page_fresh helper
    """
    text = file.anywhere
    found = _SYNCED.search(text)
    if found is None:
        return True
    rows = [row.strip() for row in found.group(1).splitlines()[1:] if row.strip()]
    page_digest, tools = '', []
    for row in rows:
        match = _ROW.match(row)
        if match is None:
            return f'line 1: a docs_lint:synced row, found {row!r}'
        name, digest = match.group(1), match.group(2)
        if name == 'page':
            page_digest = digest
        else:
            tools.append((name, digest))
    if not page_digest:
        return 'line 1: a page row in docs_lint:synced, found none'
    body = _SYNCED.sub('\n', text).rstrip() + '\n'
    actual = hashlib.sha256(body.encode('utf-8')).hexdigest()[:8]
    out = []
    if page_digest != actual:
        out.append(f'line 1: page fingerprint {page_digest} for the page body, '
                   f'found page body fingerprint {actual}')
    page_name = Path(file.path).stem
    index = _tool_index(file)
    for name, digest in tools:
        rel = _resolve(file, index, page_name, name)
        if rel is None:
            out.append(f'line 1: tool {name} has a source file, found no source file')
            continue
        try:
            got = code_hash(file.open(rel))
        except (OSError, ValueError) as exc:
            out.append(f'line 1: tool {name} can be fingerprinted, found error: {exc}')
            continue
        if got is None:
            out.append(f'line 1: tool {name} can be fingerprinted, found unreadable source')
            continue
        if got != digest:
            out.append(f'line 1: tool {name} fingerprint {digest}, '
                       f'found fingerprint {got} in {rel}')
    return '\n'.join(out) if out else True


def _tool_index(file):
    key = str(file.root.resolve())
    if key in _INDEXES:
        return _INDEXES[key]
    names, modules = {}, {}
    for suffix in ('.py', '.js', '.mjs', '.css'):
        for rel in file.files(f'**/*{suffix}'):
            if not _is_tool(file, rel):
                continue
            path = Path(rel)
            name = path.stem.rstrip('_') or path.stem
            names.setdefault(name, []).append(rel)
            modules[_module_path(rel)] = rel
    index = {'names': names, 'modules': modules}
    _INDEXES[key] = index
    return index


def _is_tool(file, rel):
    parts = rel.split('/')
    if any(part.startswith('.') for part in parts):
        return False
    name = parts[-1]
    suffix = Path(name).suffix.lower()
    if suffix == '.py':
        if name in ('__init__.py', 'conftest.py'):
            return False
        if len(parts) == 1 and name in _BOOTSTRAP:
            return False
        if any(part in ('tests', 'test') for part in parts[:-1]):
            return False
        if name.endswith('_test.py') or name.startswith('test_'):
            return _python_doc_line(file, rel)
        if name == 'setup.py':
            return False
        return True
    if any(part in _JS_SKIP for part in parts[:-1]):
        return False
    if name.endswith(('.min.js', '.min.mjs', '.min.css', '.bundle.js', '.bundle.mjs',
                      '.bundle.css', '.chunk.js', '.chunk.mjs', '.chunk.css',
                      '.d.ts', '.map')):
        return False
    if re.search(r'(^|[._-])(test|spec|stories)([._-]|$)', name):
        return False
    if name.startswith('test_') or name.endswith(('_test.js', '_test.mjs', '_test.css')):
        return False
    return True



def _python_doc_line(file, rel):
    try:
        text = file.open(rel).anywhere
    except (OSError, ValueError):
        return False
    if 'Documentation:' not in text:
        return False
    try:
        tree = ast.parse(text)
    except (ValueError, SyntaxError):
        return False
    doc = ast.get_docstring(tree) or ''
    return any(_DOC_LINE.match(line) for line in doc.splitlines())

def _module_path(rel):
    for prefix in ('src/', 'clacoto-tools/', '.clacoto/tools/'):
        if rel.startswith(prefix):
            rel = rel[len(prefix):]
            break
    return rel.removesuffix('.py').replace('/', '.')


def _resolve(file, index, page_name, name):
    if name in index['modules']:
        return index['modules'][name]
    candidates = index['names'].get(name, [])
    if not candidates:
        return None
    if len(candidates) == 1:
        return candidates[0]
    linked = [rel for rel in candidates if _doc_page(file, rel) == page_name]
    if len(linked) == 1:
        return linked[0]
    return candidates[0]


def _doc_page(file, rel):
    try:
        text = file.open(rel).anywhere
    except (OSError, ValueError):
        return ''
    suffix = Path(rel).suffix.lower()
    if suffix == '.py':
        try:
            doc = ast.get_docstring(ast.parse(text)) or ''
        except (ValueError, SyntaxError):
            return ''
        for line in doc.splitlines():
            match = _DOC_LINE.match(line)
            if match:
                return match.group(1).strip()
        return ''
    comment = _first_comment(text, suffix == '.css')
    if not comment:
        return ''
    for line in comment.splitlines():
        line = line.strip()
        if line.startswith('*'):
            line = line[1:].lstrip()
        line = line.rstrip('*/').rstrip()
        match = _DOC_LINE.match(line)
        if match:
            return match.group(1).strip()
    return ''


def _first_comment(source, css):
    text = source.lstrip('\ufeff')
    if css:
        match = re.search(r'/\*.*?\*/', text, re.S)
        return match.group(0)[2:-2] if match else None
    if text.startswith('#!'):
        newline = text.find('\n')
        if newline >= 0:
            text = text[newline + 1:]
    patterns = [re.compile(r'/\*.*?\*/', re.S),
                re.compile(r'(?m)^[ \t]*//.*(?:\n[ \t]*//.*)*')]
    matches = [found for pattern in patterns if (found := pattern.search(text))]
    if not matches:
        return None
    match = min(matches, key=lambda one: one.start())
    comment = match.group(0)
    if comment.startswith('//'):
        return '\n'.join(re.sub(r'^\s*// ?', '', line)
                         for line in comment.splitlines())
    return comment[2:-2]
