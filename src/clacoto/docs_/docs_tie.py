"""Tie between a tool module and its page: Documentation lines and fingerprints.

Search: documentation tie check, tool page fingerprint, docs sync verification,
Documentation line page check.
Documentation: docs_lint

This module checks `docs/rule/pattern_docs_tie.md`: every non-test tool carries one
`Documentation:` line in its module docstring (or in the first comment of a JavaScript or
CSS source); that line names a page in the same package's `docs/tool/` folder; the page
mentions every tool that names it; and the fingerprint block written by `docs_lint --sync`
still matches both sides.

A fingerprint is the reader-visible part of a tool: its module docstring without the
`Documentation:` line, public signatures and docstrings, and argparse options. Bodies,
comments and formatting do not count. JavaScript and CSS are checked best effort from
their first comment only: their findings are `look`, never a stop, because the language
has no stable signature to hash.
"""
from __future__ import annotations

import ast
import hashlib
import json
import re
import subprocess
from pathlib import Path

from clacoto.clacoto.clacoto_journal import clacoto_journal_append
from clacoto.docs_.docs_page import docs_page_parse
from clacoto.tool_.tool_catalog import _prune_branch
from clacoto_tools.file_.file_walk import file_walk

DOCS_TIE_LINE_RE = re.compile(r'^\s*Documentation:\s*(.*?)\s*$')
DOCS_TIE_SEARCH_RE = re.compile(r'^\s*Search:\s*(.*?)\s*$')
DOCS_TIE_PAGE_NAME_RE = re.compile(r'^[a-z][a-z0-9_]*$')
DOCS_TIE_SYNCED_RE = re.compile(r'<!--\s*docs_lint:synced.*?-->', re.S)
DOCS_TIE_ROW_RE = re.compile(r'^\s*(\S+)\s+([0-9a-f]{8})(?:\s+(unverified))?\s*$')
DOCS_TIE_BOOTSTRAP = frozenset({'path.py', 'api.py', '__init__.py', 'sitecustomize.py',
                                'conftest.py', 'setup.py'})
DOCS_TIE_JS_SKIP_PARTS = frozenset({'vendor', 'vendors', 'node_modules', 'third_party',
                                    'bower_components', 'dist', 'build', 'out', 'coverage',
                                    'tests', 'test', '__tests__', 'spec', 'specs'})
DOCS_TIE_MAX_TOOLS = 15


def docs_tie_page_hash(text: str) -> str:
    """The first eight hex digits of a page's body hash (the block itself is excluded).

    Search: page fingerprint hash, docs_lint synced page hash, page tie hash.
    """
    page = docs_page_parse(text)
    return hashlib.sha256(page['body'].encode('utf-8')).hexdigest()[:8]


def docs_tie_tools(root) -> list:
    """Every non-test tool of the repository with its Documentation line and package root.

    Search: list tools for tie, Documentation line tools, tool files and pages.

    The walk is the catalog's own: Python files outside tests, `__init__.py`, conftest,
    bootstrap and project-tool floors, plus JavaScript and CSS sources minus vendored,
    minified, built and test files. The returned rows are dictionaries with `path`,
    `rel`, `kind`, `name`, `stem`, `module`, `namespace`, `docs_root`, `doc_value`,
    `doc_entries` and `problem`.
    """
    root = Path(root).resolve()
    tools = []
    seen = set()
    for walk_root in _docs_tie_walk_roots(root, ('.py',)):
        for path in file_walk(walk_root, ('.py',), prune=_prune_branch):
            if not path.is_file():
                continue
            real = path.resolve()
            if real in seen:
                continue
            rel = _docs_tie_rel(root, path)
            if not _docs_tie_python_is_tool(rel, path):
                continue
            seen.add(real)
            tool = _docs_tie_python_tool(root, path, rel, walk_root)
            if tool is not None:
                tools.append(tool)

    for walk_root in _docs_tie_walk_roots(root, ('.js', '.mjs', '.css')):
        for path in file_walk(walk_root, ('.js', '.mjs', '.css'), prune=_prune_branch):
            if not path.is_file():
                continue
            real = path.resolve()
            if real in seen:
                continue
            rel = _docs_tie_rel(root, path)
            if _docs_tie_js_skip(rel):
                continue
            seen.add(real)
            tool = _docs_tie_js_tool(root, path, rel, walk_root)
            if tool is not None:
                tools.append(tool)

    return sorted(tools, key=lambda one: one['rel'])


def docs_tie_findings(root, target_pages=None, tools=None) -> list:
    """All tie breaks for a repository, optionally focused on some page paths.

    Search: tie breaks report, missing Documentation page, fingerprint mismatch check,
    page not mentioning a tool, too many tools on a page.
    """
    root = Path(root).resolve()
    tools = docs_tie_tools(root) if tools is None else tools
    pages = _docs_tie_pages(root)
    findings = []

    page_tools = {}
    for tool in tools:
        if tool.get('syntax_error'):
            findings.append(_docs_tie_row(
                tool['path'], tool.get('doc_line', 1), 'documentation_line', 'stop',
                f"{tool['rel']}: {tool['syntax_error']} — cannot read the Documentation: line",
                'fix the syntax error so the Documentation: line can be read',
                related_page=None))
            continue
        entries = tool.get('doc_entries') or []
        search_entries = tool.get('search_entries') or []
        nonempty_search = [(line, value) for line, value in search_entries if value]
        nonempty = [(line, value) for line, value in entries if value]
        if tool['kind'] == 'py' and not nonempty_search and not nonempty:
            what = (f"{tool['rel']}: no Search: line and no Documentation: line in the "
                    f"module docstring (docs/rule/pattern_docs_tie.md)")
            findings.append(_docs_tie_row(
                tool['path'], tool.get('doc_line', 1), 'documentation_line', 'stop', what,
                'add both lines at the top of the module docstring: `Search: <phrases>` then '
                '`Documentation: <page>`', related_page=None))
            continue
        if tool['kind'] == 'py' and not nonempty_search and nonempty:
            findings.append(_docs_tie_row(
                tool['path'], nonempty[0][0], 'documentation_line', 'stop',
                f"{tool['rel']}: no Search: line before the Documentation: line in the module docstring",
                'add `Search: <phrases>` above `Documentation: <page>`', related_page=None))
            continue
        if not entries:
            level = 'look' if tool['kind'] != 'py' else 'stop'
            what = (f"{tool['rel']}: no Documentation: line in the module docstring "
                    f"(docs/rule/pattern_docs_tie.md)")
            if tool['kind'] != 'py':
                what = f"JavaScript/CSS source has no first comment with a Documentation: line: {tool['rel']}"
            findings.append(_docs_tie_row(tool['path'], tool.get('doc_line', 1),
                                          'documentation_line', level, what,
                                          'add `Documentation: <page>` to the docstring',
                                          related_page=None))
            continue
        if not nonempty:
            level = 'look' if tool['kind'] != 'py' else 'stop'
            findings.append(_docs_tie_row(tool['path'], entries[0][0],
                                          'documentation_line', level,
                                          'the Documentation: line is empty — give the page name',
                                          'Documentation: <page> without folder or extension',
                                          related_page=None))
            continue
        if len(nonempty) > 1:
            level = 'look' if tool['kind'] != 'py' else 'stop'
            findings.append(_docs_tie_row(tool['path'], nonempty[1][0],
                                          'documentation_line', level,
                                          f"Documentation: appears {len(nonempty)} times; it must appear once",
                                          'keep one Documentation: line right after Search:',
                                          related_page=None))
        line, value = nonempty[0]
        tool['doc_value'] = value
        tool['doc_line'] = line
        level = 'look' if tool['kind'] != 'py' else 'stop'
        if not DOCS_TIE_PAGE_NAME_RE.match(value):
            findings.append(_docs_tie_row(
                tool['path'], line, 'documentation_page', level,
                f"Documentation: must name a page in tool/ without folder or extension — got {value!r}",
                'write `Documentation: <page_name>` (lowercase, underscores)',
                related_page=None))
            continue
        page_path = tool['docs_root'] / 'tool' / f'{value}.md'
        if not page_path.is_file():
            findings.append(_docs_tie_row(
                tool['path'], line, 'documentation_page', level,
                f"Documentation: names page `{value}`, but {_docs_tie_display(root, page_path)} does not exist",
                f'create docs/tool/{value}.md or fix the Documentation: line',
                related_page=None))
            continue
        tool['page_path'] = page_path
        page_tools.setdefault(page_path, []).append(tool)

    for page_path, page in sorted(pages.items()):
        linked = page_tools.get(page_path, [])
        page_js_only = bool(linked) and all(one['kind'] != 'py' for one in linked)
        page_level = 'look' if page_js_only else 'stop'
        page_rel = _docs_tie_display(root, page_path)
        if not linked:
            findings.append(_docs_tie_row(page_path, 1, 'tool_page', 'stop',
                                          'no tool names this page with a Documentation: line',
                                          'delete the page or add the tool line that names it',
                                          related_page=page_path))
        elif len(linked) > DOCS_TIE_MAX_TOOLS:
            findings.append(_docs_tie_row(page_path, 1, 'many_tools', 'look',
                                          f'{len(linked)} tools name this page — more than {DOCS_TIE_MAX_TOOLS}; '
                                          'split the page or group the tools',
                                          'a page is easier to read with a handful of tools',
                                          related_page=page_path))
        if linked:
            missing = _docs_tie_page_missing(page['page']['body'], linked)
            for tool in missing:
                findings.append(_docs_tie_row(
                    page_path, 1, 'page_mentions', page_level,
                    f"the page never mentions tool `{tool['name']}`; every tool naming the page must be named",
                    'name every tool that uses this page in its text',
                    related_page=page_path))
        if not linked:
            continue
        findings.extend(_docs_tie_page_fingerprints(
            root, page_path, page, linked, page_level, page_rel))

    return _docs_tie_filter(findings, target_pages)


def docs_tie_sync(page, unchanged: str = '', verified: bool = False) -> dict:
    """Write the deterministic fingerprint block of one page and journal an unchanged tool.

    Search: sync docs fingerprint, write docs synced block, mark unverified tools,
    record unchanged reason.

    New tool pairs enter as `unverified`; existing marks are preserved unless `--verified`
    clears them. When a tool changed while the page text did not, a non-empty `unchanged`
    reason is required and appended to the journal as `docs.unchanged`.
    """
    page_path = Path(page).resolve()
    if not page_path.is_file():
        return {'ok': False, 'error': f'no such page: {page_path}'}
    root = _docs_tie_root_of_page(page_path)
    return _docs_tie_sync_one(page_path, root, docs_tie_tools(root), unchanged, verified)


def docs_tie_tree_sync(target, unchanged: str = '', verified: bool = False) -> dict:
    """Sync every tool page with at least one tool under a folder or repository root.

    Search: sync all docs fingerprints, write every tool page block, sync docs folder.

    A page whose linked tool has a syntax error is reported and skipped; other pages still
    sync. The result carries one row per page plus totals (`pages`, `written`, `unverified`,
    `skipped`); `ok` is false when any page was skipped.
    """
    target = Path(target).resolve()
    root = _docs_tie_sync_root(target)
    tools = docs_tie_tools(root)
    pages = {}
    for tool in tools:
        entries = [value for _line, value in (tool.get('doc_entries') or []) if value]
        if not entries or not DOCS_TIE_PAGE_NAME_RE.match(entries[0]):
            continue
        spot = tool['docs_root'] / 'tool' / f'{entries[0]}.md'
        if spot.is_file():
            pages.setdefault(spot.resolve(), [])
    results = []
    for page_path in sorted(pages):
        result = _docs_tie_sync_one(page_path, root, tools, unchanged, verified, allow_new=True)
        if not result.get('ok'):
            result = {'ok': False, 'path': str(page_path),
                      'rel': _docs_tie_display(root, page_path),
                      'error': result.get('error', 'sync failed')}
        results.append(result)
    written = sum(1 for one in results if one.get('ok') and one.get('written'))
    unverified = sum(int(one.get('unverified') or 0) for one in results if one.get('ok'))
    skipped = sum(1 for one in results if not one.get('ok'))
    return {'ok': skipped == 0, 'pages': results, 'total': len(results),
            'written': written, 'unverified': unverified, 'skipped': skipped}


def _docs_tie_sync_one(page_path: Path, root: Path, tools: list,
                       unchanged: str = '', verified: bool = False,
                       allow_new: bool = False) -> dict:
    """The single-page sync body with an already-loaded tool list."""
    text = page_path.read_text(encoding='utf-8')
    parsed = docs_page_parse(text)
    for tool in tools:
        entries = [value for _line, value in (tool.get('doc_entries') or []) if value]
        if not entries or not DOCS_TIE_PAGE_NAME_RE.match(entries[0]):
            continue
        spot = tool['docs_root'] / 'tool' / f'{entries[0]}.md'
        if spot.is_file():
            tool['page_path'] = spot.resolve()
    linked = [one for one in tools
              if one.get('page_path') is not None and one['page_path'] == page_path]
    _docs_tie_assign_row_names(linked)
    linked.sort(key=lambda one: one['row_name'])
    page_hash = docs_tie_page_hash(text)
    old_rows = _docs_tie_synced_rows(parsed.get('synced', []))
    old_tools = {name: (digest, unverified) for name, digest, unverified in old_rows.get('tools', [])}
    current = []
    changed = []
    new_names = []
    for tool in linked:
        label = tool['row_name']
        digest = _docs_tie_fingerprint(tool)
        if digest is None:
            detail = tool.get('syntax_error') or 'the file cannot be read or parsed'
            return {'ok': False,
                    'error': f'tool `{label}` cannot be fingerprinted: {detail}'}
        current.append((label, digest, tool))
        old = old_tools.get(label)
        if old is None:
            new_names.append(label)
            changed.append(label)
        elif old[0] != digest:
            changed.append(label)
    old_names = {name for name, _digest, _unverified in old_rows.get('tools', [])}
    for name in sorted(old_names - {one[0] for one in current}):
        changed.append(name)
    page_changed = bool(old_rows.get('page')) and old_rows['page'] != page_hash
    block_existed = bool(parsed.get('synced', []))
    tools_changed = block_existed and bool(changed)
    reason = str(unchanged or '').strip()
    changed_existing = [name for name in changed if name in old_tools]
    removed = [name for name in changed if name not in {one[0] for one in current}]
    only_new = bool(new_names) and not changed_existing and not removed
    if tools_changed and not page_changed and not reason and not (allow_new and only_new):
        return {'ok': False,
                'error': f'tool side changed while the page did not: {", ".join(sorted(set(changed)))}; '
                         'pass --unchanged "<why>"'}
    if verified:
        rows = [(name, digest, False) for name, digest, _tool in current]
    else:
        rows = []
        for name, digest, _tool in current:
            old = old_tools.get(name)
            rows.append((name, digest, True if old is None else old[1]))
    block = _docs_tie_render_block(page_hash, rows)
    body = parsed['body']
    new_text = body.rstrip('\n') + '\n\n' + block + '\n'
    if new_text != text:
        page_path.write_text(new_text, encoding='utf-8')
    journaled = False
    if tools_changed and not page_changed and reason:
        journaled = clacoto_journal_append(
            'docs.unchanged',
            {'page': _docs_tie_display(root, page_path), 'reason': reason,
             'tools': sorted(set(changed))})
    return {'ok': True, 'path': str(page_path),
            'rel': _docs_tie_display(root, page_path),
            'written': new_text != text, 'changed': sorted(set(changed)),
            'new': sorted(new_names), 'page_changed': page_changed,
            'tools_changed': tools_changed, 'verified': bool(verified),
            'reason': reason, 'journaled': journaled,
            'block': block, 'unverified': sum(1 for _n, _h, flag in rows if flag)}


def _docs_tie_sync_root(target: Path) -> Path:
    """The repository root for a folder or root passed to whole-tree sync."""
    for ancestor in (target, *target.parents):
        if ancestor.name == 'docs' and ancestor.parent.is_dir():
            parent = ancestor.parent
            return parent.parent if parent.name == 'clacoto-tools' else parent
    for ancestor in (target, *target.parents):
        if (ancestor / 'docs').is_dir() or (ancestor / 'clacoto-tools' / 'docs').is_dir():
            return ancestor
    from clacoto_tools.config_.config_root import config_root_project       # the layer: at call time
    place = config_root_project(target)
    if place['git_root'] is not None:
        return Path(place['project_root']).resolve()
    return target


def _docs_tie_row(file, line, kind, level, what, hint, related_page=None):
    return {'file': str(file), 'line': int(line or 1), 'kind': kind, 'level': level,
            'what': what, 'hint': hint, '_related_page': str(related_page) if related_page else ''}


def _docs_tie_filter(findings, target_pages):
    if target_pages is None:
        return findings
    wanted = {str(Path(one).resolve()) for one in target_pages}
    out = []
    for one in findings:
        if one['file'] in wanted or one.get('_related_page', '') in wanted:
            out.append(one)
    return out


def _docs_tie_rel(root: Path, path: Path) -> str:
    try:
        return path.relative_to(root).as_posix()
    except ValueError:
        return path.name


def _docs_tie_display(root: Path, path: Path) -> str:
    return _docs_tie_rel(root, path)


def _docs_tie_doc_roots(root: Path) -> list:
    roots = []
    for spot in (root / 'docs', root / 'clacoto-tools' / 'docs'):
        if spot.is_dir():
            roots.append(spot)
    return roots


def _docs_tie_root_of_page(page: Path) -> Path:
    for ancestor in (page.parent, *page.parents):
        if ancestor.name == 'docs' and ancestor.parent.is_dir():
            if ancestor.parent.name == 'clacoto-tools':
                return ancestor.parent.parent
            return ancestor.parent
    return page.parent


def _docs_tie_docs_root_of(page: Path) -> Path:
    for ancestor in (page.parent, *page.parents):
        if ancestor.name == 'docs' and ancestor.is_dir():
            return ancestor
    return page.parent


def _docs_tie_walk_roots(root: Path, suffixes: tuple) -> list:
    roots = []
    try:
        from clacoto.project.project import clacoto_tool_dirs
        candidates = [root, *clacoto_tool_dirs(root)]
    except Exception:  # noqa: BLE001 — project tool discovery is an addition, not a wall
        candidates = [root]
    seen = set()
    for candidate in candidates:
        path = Path(candidate).resolve()
        if not path.is_dir() or path in seen:
            continue
        seen.add(path)
        roots.append(path)
    return roots


def _docs_tie_python_test_named_tool(path: Path) -> bool:
    """A test-named module that still carries the tie line is a tool, not a test."""
    try:
        tree = ast.parse(path.read_text(encoding='utf-8'))
    except (OSError, SyntaxError, ValueError):
        return False
    doc = ast.get_docstring(tree) or ''
    return any(DOCS_TIE_LINE_RE.match(line) for line in doc.splitlines())


def _docs_tie_python_is_tool(rel: str, path: Path | None = None) -> bool:
    name = Path(rel).name
    if name in ('__init__.py', 'conftest.py'):
        return False
    if '/' not in rel and name in DOCS_TIE_BOOTSTRAP:
        return False
    if name == 'setup.py' and path is not None and (path.parent / 'pyproject.toml').is_file():
        return False                                  # the build file of a monorepo member
    if any(part in ('tests', 'test') for part in Path(rel).parts[:-1]):
        return False
    if name.endswith('_test.py') or name.startswith('test_'):
        return bool(path is not None and _docs_tie_python_test_named_tool(path))
    return True


def _docs_tie_namespace(root: Path, path: Path, walk_root: Path) -> str:
    """The namespace folder of a tool after stripping every layout prefix.

    Layout is never a namespace: `src/<package>/`, `hooks/`, `scripts/`, `etc/`,
    `.clacoto/tools/`, `hook_/` above a hook folder, a web package's `static/` and a plugin's
    `plugins/<name>/src/` are stripped from the front.
    The first remaining folder ending with `_` names the namespace, or, when there is none,
    the first remaining folder; a file standing directly in the layout has none.
    """
    rel = _docs_tie_rel(root, path)
    parts = [part for part in rel.split('/') if part]
    changed = True
    while changed and parts:
        changed = False
        if parts[0] == 'src':
            if len(parts) >= 3:
                parts = parts[2:]
            else:
                parts = parts[1:]
            changed = True
        elif parts[:2] == ['.clacoto', 'tools']:
            parts = parts[2:]
            changed = True
        elif parts[0] in ('hooks', 'scripts', 'etc'):
            parts = parts[1:]
            changed = True
        elif parts[:2] == ['clacoto-tools', 'clacoto_tools']:
            parts = parts[2:]
            changed = True
        elif parts[0] == 'hook_' and len(parts) >= 3:
            parts = parts[1:]       # the hooks beside their registration: their own folder is the topic
            changed = True
        elif parts[0] == 'static' and len(parts) >= 2:
            parts = parts[1:]       # served files of a web package: a layout folder, not a topic
            changed = True
        elif parts[0] == 'plugins' and len(parts) >= 3:
            parts = parts[2:]
            changed = True
    topics = [one for one in parts[:-1] if one.endswith('_')]
    return (topics or parts[:-1] or [''])[0]


def _docs_tie_tool_name(path: Path) -> str:
    stem = path.stem
    name = stem.rstrip('_')
    return name or stem


def _docs_tie_docs_root_for(root: Path, rel: str) -> Path:
    if rel.startswith('clacoto-tools/'):
        return root / 'clacoto-tools' / 'docs'
    return root / 'docs'


def _docs_tie_python_tool(root: Path, path: Path, rel: str, walk_root: Path):
    try:
        source = path.read_text(encoding='utf-8')
    except OSError:
        return None
    lines = source.splitlines()
    doc_node = None
    syntax_error = ''
    syntax_line = 1
    if 'Documentation:' in source or 'Search:' in source:
        try:
            tree = ast.parse(source)
        except (SyntaxError, ValueError) as exc:
            message = getattr(exc, 'msg', '') or str(exc)
            syntax_error = f'syntax error: {message}'
            syntax_line = int(getattr(exc, 'lineno', 1) or 1)
            tree = None
        if tree is not None and tree.body and isinstance(tree.body[0], ast.Expr) \
                and isinstance(tree.body[0].value, ast.Constant) \
                and isinstance(tree.body[0].value.value, str):
            doc_node = tree.body[0]
    entries = []
    search_entries = []
    if syntax_error:
        for lineno, raw in enumerate(lines, 1):
            match = DOCS_TIE_LINE_RE.match(raw)
            if match:
                entries.append((lineno, match.group(1).strip()))
            search = DOCS_TIE_SEARCH_RE.match(raw)
            if search:
                search_entries.append((lineno, search.group(1).strip()))
    if doc_node is not None:
        start = doc_node.lineno
        end = doc_node.end_lineno or start
        for lineno in range(start, end + 1):
            if lineno - 1 >= len(lines):
                break
            match = DOCS_TIE_LINE_RE.match(lines[lineno - 1])
            if match:
                entries.append((lineno, match.group(1).strip()))
            search = DOCS_TIE_SEARCH_RE.match(lines[lineno - 1])
            if search:
                search_entries.append((lineno, search.group(1).strip()))
    return {
        'path': path.resolve(), 'rel': rel, 'kind': 'py',
        'name': _docs_tie_tool_name(path), 'stem': path.stem,
        'module': path.stem, 'namespace': _docs_tie_namespace(root, path, walk_root),
        'docs_root': _docs_tie_docs_root_for(root, rel),
        'doc_entries': entries, 'search_entries': search_entries, 'doc_value': '',
        'doc_line': doc_node.lineno if doc_node else (syntax_line if syntax_error else 1),
        'page_path': None, 'problem': '', 'syntax_error': syntax_error,
        'parts': None,
    }


def _docs_tie_js_skip(rel: str) -> bool:
    parts = rel.lower().split('/')
    if any(part in DOCS_TIE_JS_SKIP_PARTS for part in parts[:-1]):
        return True
    name = parts[-1]
    if name.endswith(('.min.js', '.min.mjs', '.min.css', '.bundle.js', '.bundle.mjs',
                      '.bundle.css', '.chunk.js', '.chunk.mjs', '.chunk.css', '.d.ts', '.map')):
        return True
    if re.search(r'(^|[._-])(test|spec|stories)([._-]|$)', name):
        return True
    if name.startswith('test_') or name.endswith(('_test.js', '_test.mjs', '_test.css')):
        return True
    return False


def _docs_tie_js_tool(root: Path, path: Path, rel: str, walk_root: Path):
    try:
        source = path.read_text(encoding='utf-8', errors='replace')
    except OSError:
        return None
    lines = source.splitlines()
    if any(len(one) > 2000 for one in lines):
        return None                    # minified or generated: not a hand-written tool source
    comment, start_line = _docs_tie_first_comment(source, path.suffix.lower())
    problem = ''
    entries = []
    if comment is None:
        problem = 'no first comment'
    else:
        for offset, raw in enumerate(comment.splitlines()):
            line = raw.strip()
            if line.startswith('*'):
                line = line[1:].lstrip()
            line = line.rstrip('*/').rstrip()
            match = DOCS_TIE_LINE_RE.match(line)
            if match:
                entries.append((start_line + offset, match.group(1).strip()))
    return {
        'path': path.resolve(), 'rel': rel, 'kind': path.suffix.lower().lstrip('.'),
        'name': _docs_tie_tool_name(path), 'stem': path.stem, 'module': path.stem,
        'namespace': _docs_tie_namespace(root, path, walk_root),
        'docs_root': _docs_tie_docs_root_for(root, rel),
        'doc_entries': entries, 'doc_value': '',
        'doc_line': start_line if comment is not None else 1,
        'page_path': None, 'problem': problem, 'syntax_error': '',
        'parts': {'doc': _docs_tie_canonical_doc(comment or '')},
    }


def _docs_tie_first_comment(source: str, suffix: str):
    text = source.lstrip('\ufeff')
    offset = len(source) - len(text)
    if suffix == '.css':
        match = re.search(r'/\*.*?\*/', text, re.S)
        if match is None:
            return None, 1
        start = offset + match.start()
        return match.group(0)[2:-2], source[:start].count('\n') + 1
    if text.startswith('#!'):
        nl = text.find('\n')
        if nl >= 0:
            offset += nl + 1
            text = text[nl + 1:]
    patterns = [re.compile(r'/\*.*?\*/', re.S), re.compile(r'(?m)^[ \t]*//.*(?:\n[ \t]*//.*)*')]
    matches = [m for p in patterns if (m := p.search(text))]
    if not matches:
        return None, 1
    match = min(matches, key=lambda one: one.start())
    start = offset + match.start()
    comment = match.group(0)
    if comment.startswith('//'):
        comment = '\n'.join(re.sub(r'^\s*// ?', '', line) for line in comment.splitlines())
    else:
        comment = comment[2:-2]
    return comment, source[:start].count('\n') + 1


def _docs_tie_pages(root: Path) -> dict:
    pages = {}
    for docs_root in _docs_tie_doc_roots(root):
        tool_root = docs_root / 'tool'
        if not tool_root.is_dir():
            continue
        for path in sorted(tool_root.glob('*.md')):
            if not path.is_file():
                continue
            try:
                text = path.read_text(encoding='utf-8')
            except OSError:
                continue
            pages[path.resolve()] = {'path': path.resolve(), 'text': text,
                                     'page': docs_page_parse(text),
                                     'docs_root': docs_root}
    return pages


def _docs_tie_page_missing(text: str, linked: list) -> list:
    missing = []
    for tool in linked:
        names = {tool['name'], tool['stem'], tool['module']}
        found = False
        for name in names:
            if not name:
                continue
            pattern = r'(?<![A-Za-z0-9_])' + re.escape(name) + r'(?![A-Za-z0-9_])'
            if re.search(pattern, text, re.I):
                found = True
                break
        if not found:
            missing.append(tool)
    return missing


def _docs_tie_page_mentions(text: str, linked: list) -> bool:
    """True only when the page text names every tool tied to it."""
    return not _docs_tie_page_missing(text, linked)


def _docs_tie_module_path(tool: dict) -> str:
    rel = str(tool.get('rel') or '').replace('\\', '/')
    for prefix in ('src/', 'clacoto-tools/', '.clacoto/tools/'):
        if rel.startswith(prefix):
            rel = rel[len(prefix):]
            break
    # Only `.py` is dropped: `panel.js` and `panel.css` lie side by side and need two names.
    return rel.removesuffix('.py').replace('/', '.')


def _docs_tie_row_names(linked: list) -> dict:
    counts = {}
    for tool in linked:
        counts[tool['name']] = counts.get(tool['name'], 0) + 1
    return {tool['path']: (_docs_tie_module_path(tool) if counts[tool['name']] > 1
                           else tool['name'])
            for tool in linked}


def _docs_tie_assign_row_names(linked: list) -> None:
    names = _docs_tie_row_names(linked)
    for tool in linked:
        tool['row_name'] = names[tool['path']]


def _docs_tie_synced_rows(synced) -> dict:
    rows = {'page': '', 'tools': []}
    if not synced:
        return rows
    lines = synced if isinstance(synced, list) else synced.splitlines()
    for raw in lines:
        line = str(raw).strip()
        if not line or line.startswith('—') or line.startswith('written by docs_lint'):
            continue
        match = DOCS_TIE_ROW_RE.match(line)
        if match is None:
            continue
        name, digest, flag = match.group(1), match.group(2), bool(match.group(3))
        if name == 'page':
            rows['page'] = digest
        else:
            rows['tools'].append((name, digest, flag))
    return rows


def _docs_tie_synced_ok(synced) -> bool:
    if not synced:
        return False
    lines = synced if isinstance(synced, list) else synced.splitlines()
    lines = [str(one).strip() for one in lines if str(one).strip()]
    if not lines:
        return False
    for line in lines:
        if not DOCS_TIE_ROW_RE.match(line):
            return False
    return any(line.split()[0] == 'page' for line in lines)


def _docs_tie_sync_command(page_rel: str, unchanged: bool = False) -> str:
    command = f'cct docs_.docs_lint --sync {page_rel}'
    if unchanged:
        return command + ' --unchanged "<why>"'
    return command


def _docs_tie_unchanged_hint(page_rel: str) -> str:
    return ('when the page text needs no change, keep the comparison with '
            f'`{_docs_tie_sync_command(page_rel, unchanged=True)}`')


def _docs_tie_page_fingerprints(root: Path, page_path: Path, page: dict, linked: list,
                               level: str, page_rel: str) -> list:
    out = []
    parsed = page['page']
    synced = parsed.get('synced', [])
    command = _docs_tie_sync_command(page_rel)
    unchanged_hint = _docs_tie_unchanged_hint(page_rel)
    if not synced:
        out.append(_docs_tie_row(
            page_path, 1, 'fingerprint', level,
            f'page has no docs_lint:synced fingerprint block — run `{command}`',
            'compare the page with its tools, then run the sync command; '
            + unchanged_hint, related_page=page_path))
        return out
    if not _docs_tie_synced_ok(synced):
        out.append(_docs_tie_row(
            page_path, 1, 'fingerprint', level,
            f'the docs_lint:synced block is malformed — run `{command}`',
            'let the sync command rewrite the block; ' + unchanged_hint,
            related_page=page_path))
        return out
    rows = _docs_tie_synced_rows(synced)
    _docs_tie_assign_row_names(linked)
    current_page_hash = docs_tie_page_hash(page['text'])
    if not rows['page']:
        out.append(_docs_tie_row(
            page_path, 1, 'fingerprint', level,
            f'the synced block has no page row — run `{command}`',
            'let the sync command rewrite the block; ' + unchanged_hint,
            related_page=page_path))
    elif rows['page'] != current_page_hash:
        out.append(_docs_tie_row(
            page_path, 1, 'fingerprint', level,
            f'fingerprint mismatch: page side changed since the block was written — run `{command}`',
            'compare the page text with the tool, fix the page, then run the sync command',
            related_page=page_path))
    stored = {name: (digest, flag) for name, digest, flag in rows['tools']}
    current = {tool['row_name']: tool for tool in linked}
    for name in sorted(current):
        tool = current[name]
        digest = _docs_tie_fingerprint(tool)
        if digest is None:
            out.append(_docs_tie_row(
                page_path, 1, 'fingerprint', level,
                f"fingerprint cannot be computed: tool `{name}` cannot be read or parsed"
                + (f" ({tool['syntax_error']})" if tool.get('syntax_error') else '')
                + f' — fix the tool, then run `{command}`',
                'fix the tool source, then run the sync command; ' + unchanged_hint,
                related_page=page_path))
            continue
        if name not in stored:
            out.append(_docs_tie_row(
                page_path, 1, 'fingerprint', level,
                f"fingerprint mismatch: tool side has no row for `{name}` — run `{command}`",
                'compare the new tool with the page, then run the sync command; '
                + unchanged_hint, related_page=page_path))
        elif stored[name][0] != digest:
            detail = _docs_tie_tool_change_detail(root, page_path, tool)
            what = f"fingerprint mismatch: tool `{name}` changed"
            if detail:
                what += f" ({detail})"
            what += f' — run `{command}`'
            out.append(_docs_tie_row(
                page_path, 1, 'fingerprint', level, what,
                'review the change, then run the sync command; ' + unchanged_hint,
                related_page=page_path))
    for name in sorted(set(stored) - set(current)):
        tool = next((one for one in docs_tie_tools(root)
                     if one['name'] == name or _docs_tie_module_path(one) == name), None)
        tool_level = 'look' if tool is not None and tool['kind'] != 'py' else level
        out.append(_docs_tie_row(
            page_path, 1, 'fingerprint', tool_level,
            f"fingerprint mismatch: the block names tool `{name}`, but that tool no longer names this page — run `{command}`",
            'drop the stale row; ' + unchanged_hint, related_page=page_path))
    return out


def _docs_tie_render_block(page_hash: str, rows: list) -> str:
    lines = ['<!-- docs_lint:synced — written by docs_lint, do not edit',
             _docs_tie_row_text('page', page_hash)]
    for name, digest, unverified in sorted(rows, key=lambda one: one[0]):
        lines.append(_docs_tie_row_text(name, digest) + ('  unverified' if unverified else ''))
    lines.append('-->')
    return '\n'.join(lines)


def _docs_tie_row_text(name: str, digest: str) -> str:
    label = f'{name:<14}' if len(name) < 14 else f'{name} '
    return label + digest


def _docs_tie_canonical_doc(doc: str) -> str:
    lines = [line for line in str(doc or '').splitlines()
             if not DOCS_TIE_LINE_RE.match(line)]
    return '\n'.join(lines).strip()


def _docs_tie_arg_signature(args) -> str:
    def one_arg(node, default=None) -> str:
        text = node.arg
        if node.annotation is not None:
            text += ': ' + ast.unparse(node.annotation)
        if default is not None:
            text += '=' + ast.unparse(default)
        return text

    parts = []
    positional = list(args.posonlyargs) + list(args.args)
    defaults = [None] * (len(positional) - len(args.defaults)) + list(args.defaults)
    for index, (node, default) in enumerate(zip(positional, defaults)):
        if index == len(args.posonlyargs) and args.posonlyargs:
            parts.append('/')
        parts.append(one_arg(node, default))
    if args.vararg is not None:
        parts.append('*' + one_arg(args.vararg))
    elif args.kwonlyargs:
        parts.append('*')
    kw_defaults = dict(zip([node.arg for node in args.kwonlyargs], args.kw_defaults))
    for node in args.kwonlyargs:
        parts.append(one_arg(node, kw_defaults.get(node.arg)))
    if args.kwarg is not None:
        parts.append('**' + one_arg(args.kwarg))
    return '(' + ', '.join(parts) + ')'


def _docs_tie_python_parts(tree, source: str = '') -> dict:
    functions = []
    classes = []
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and not node.name.startswith('_'):
            functions.append({
                'name': node.name,
                'async': isinstance(node, ast.AsyncFunctionDef),
                'args': _docs_tie_arg_signature(node.args),
                'returns': ast.unparse(node.returns) if node.returns is not None else '',
                'doc': _docs_tie_canonical_doc(ast.get_docstring(node, clean=True) or ''),
            })
        elif isinstance(node, ast.ClassDef) and not node.name.startswith('_'):
            methods = []
            for member in node.body:
                if isinstance(member, (ast.FunctionDef, ast.AsyncFunctionDef)) \
                        and not member.name.startswith('_'):
                    methods.append({
                        'name': member.name,
                        'async': isinstance(member, ast.AsyncFunctionDef),
                        'args': _docs_tie_arg_signature(member.args),
                        'returns': ast.unparse(member.returns) if member.returns is not None else '',
                        'doc': _docs_tie_canonical_doc(ast.get_docstring(member, clean=True) or ''),
                    })
            classes.append({
                'name': node.name,
                'bases': [ast.unparse(one) for one in node.bases],
                'doc': _docs_tie_canonical_doc(ast.get_docstring(node, clean=True) or ''),
                'methods': sorted(methods, key=lambda one: one['name']),
            })
    functions.sort(key=lambda one: one['name'])
    classes.sort(key=lambda one: one['name'])
    options = []
    commands = []
    parser_seen = False
    add_help = True
    wants_argparse = (not source
                      or any(marker in source
                             for marker in ('ArgumentParser', 'add_argument', 'add_parser')))
    if wants_argparse:
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            func = node.func
            attr = func.attr if isinstance(func, ast.Attribute) else (
                func.id if isinstance(func, ast.Name) else '')
            if attr == 'ArgumentParser' or attr.endswith('ArgumentParser'):
                parser_seen = True
                for keyword in node.keywords:
                    if keyword.arg == 'add_help' and isinstance(keyword.value, ast.Constant) \
                            and keyword.value.value is False:
                        add_help = False
            elif attr == 'add_parser':
                if node.args and isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, str):
                    commands.append(node.args[0].value)
            elif attr == 'add_argument':
                opts = []
                for arg in node.args:
                    if isinstance(arg, ast.Constant) and isinstance(arg.value, str) \
                            and arg.value.startswith('-'):
                        opts.append(arg.value)
                settings = {}
                for keyword in node.keywords:
                    if keyword.arg in ('action', 'nargs', 'default', 'choices', 'required', 'dest'):
                        settings[keyword.arg] = ast.unparse(keyword.value)
                if opts:
                    options.append({'opts': sorted(opts), 'settings': settings})
    if parser_seen and add_help:
        options.append({'opts': ['--help'], 'settings': {'implicit': 'True'}})
    options.sort(key=lambda one: json.dumps(one, sort_keys=True))
    doc = _docs_tie_canonical_doc(ast.get_docstring(tree, clean=True) or '')
    return {'doc': doc, 'functions': functions, 'classes': classes,
            'options': options, 'commands': sorted(commands)}


def _docs_tie_fingerprint(tool: dict):
    if tool.get('fingerprint_error'):
        return None
    parts = tool.get('parts')
    if parts is None:
        try:
            source = Path(tool['path']).read_text(encoding='utf-8')
            tree = ast.parse(source)
            parts = _docs_tie_python_parts(tree, source)
            tool['parts'] = parts
        except (OSError, SyntaxError, ValueError) as exc:
            tool['fingerprint_error'] = str(exc)
            return None
    text = json.dumps(parts, sort_keys=True, ensure_ascii=False, separators=(',', ':'))
    return hashlib.sha256(text.encode('utf-8')).hexdigest()[:8]


def _docs_tie_tool_change_detail(root: Path, page_path: Path, tool: dict) -> str:
    try:
        page_rel = _docs_tie_rel(root, page_path)
        result = subprocess.run(
            ['git', '-C', str(root), 'log', '-1', '--format=%H', '--', page_rel],
            capture_output=True, text=True, timeout=5)
        commit = result.stdout.strip()
        if not commit:
            return ''
        tool_rel = tool['rel']
        shown = subprocess.run(
            ['git', '-C', str(root), 'show', f'{commit}:{tool_rel}'],
            capture_output=True, text=True, timeout=5)
        if shown.returncode != 0:
            return 'tool source is new since the block was written'
        old_tree = ast.parse(shown.stdout)
        old_parts = _docs_tie_python_parts(old_tree, shown.stdout)
    except Exception:  # noqa: BLE001 — a diff hint must never turn into a report failure
        return ''
    return _docs_tie_parts_differ(old_parts, tool.get('parts') or {})


def _docs_tie_parts_differ(old: dict, new: dict) -> str:
    changes = []
    if old.get('doc') != new.get('doc'):
        changes.append('docstring')
    old_funcs = {one['name']: one for one in old.get('functions', [])}
    new_funcs = {one['name']: one for one in new.get('functions', [])}
    for name in sorted(set(old_funcs) | set(new_funcs)):
        if name not in old_funcs:
            changes.append(f'function {name} added')
        elif name not in new_funcs:
            changes.append(f'function {name} removed')
        elif old_funcs[name] != new_funcs[name]:
            changes.append(f'function {name} changed')
    old_classes = {one['name']: one for one in old.get('classes', [])}
    new_classes = {one['name']: one for one in new.get('classes', [])}
    for name in sorted(set(old_classes) | set(new_classes)):
        if name not in old_classes:
            changes.append(f'class {name} added')
        elif name not in new_classes:
            changes.append(f'class {name} removed')
        elif old_classes[name] != new_classes[name]:
            changes.append(f'class {name} changed')
    old_opts = {tuple(one.get('opts', [])) for one in old.get('options', [])}
    new_opts = {tuple(one.get('opts', [])) for one in new.get('options', [])}
    for opts in sorted(old_opts - new_opts):
        changes.append('option ' + '/'.join(opts) + ' removed')
    for opts in sorted(new_opts - old_opts):
        changes.append('option ' + '/'.join(opts) + ' added')
    old_cmds = set(old.get('commands', []))
    new_cmds = set(new.get('commands', []))
    for name in sorted(old_cmds - new_cmds):
        changes.append(f'command {name} removed')
    for name in sorted(new_cmds - old_cmds):
        changes.append(f'command {name} added')
    if not changes:
        return ''
    shown = '; '.join(changes[:4])
    if len(changes) > 4:
        shown += f'; and {len(changes) - 4} more'
    return shown
