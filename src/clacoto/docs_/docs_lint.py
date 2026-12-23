"""Documentation linter: page pattern, exceptions, uniqueness and tool tie checks.

Search: docs lint, check documentation pages, documentation pattern linter,
docs duplicate Search phrases, docs lint new page template, docs lint sync.
Documentation: docs_lint

The linter checks a page or a whole repository against `docs/rule/pattern_docs.md`
sections 3-11 and `docs/rule/pattern_docs_tie.md`: folder and name shape, the head (title with
an em-dash explanation, main point, 3-8 Search phrases), numbered sections in order,
required parts per folder, length limits, links, anchors, section references, English
text in Clacoto packages, history traces, exceptions, runnable commands and uniqueness
across every page of the repository. The tie with tool modules lives in `docs_tie` and
is called from here.

The repository switch is not a setting: `docs_lint_switch(repo)` is true only when every
docs root (`docs/` and, when present, `clacoto-tools/docs/`) holds nothing but `readme.md`
and the four folders `guide`, `rule`, `tool`, `reference`. The lint is checked by the tests and by the deploy precheck's `docs_lint` check, not by a
hook: while the switch is off it reports the counts and never stops; when the switch is on
the test run and the precheck check the whole tree and stop on `stop` findings.

Page exceptions are `<!-- pattern_lint: allow <rule> — <why> -->` markers (the older
`docs_lint:` spelling is accepted too). A marker with no
reason, or one that silences no finding on its page, is itself a stop.
"""
from __future__ import annotations

import argparse
import ast
import json
import os
import re
import shlex
import sys
import tomllib
from pathlib import Path
from urllib.parse import unquote

from clacoto.code_.code_cyrillic import CODE_CYRILLIC_RE
from clacoto.docs_.docs_page import docs_page_parse
from clacoto.docs_.docs_tie import (docs_tie_findings, docs_tie_sync, docs_tie_tree_sync,
                                   docs_tie_tools)
from clacoto.tool_.tool_catalog import (_prune_branch, TOOL_CATALOG_ROOT,
                                        tool_catalog_namespace)
from clacoto_tools.file_.file_walk import file_walk
from clacoto_tools.git_.git_command import git_command_run

DOCS_LINT_FOLDERS = ('guide', 'rule', 'tool', 'reference')
DOCS_LINT_ROOT_ENTRIES = frozenset(('readme.md',) + DOCS_LINT_FOLDERS)
DOCS_LINT_STOP = 'stop'
DOCS_LINT_LOOK = 'look'
DOCS_LINT_NAME_RE = re.compile(r'^[a-z][a-z0-9]*(?:_[a-z0-9]+)*\.md$')
DOCS_LINT_FENCE_RE = re.compile(r'^\s*(`{3,}|~{3,})\s*(\S*)')
DOCS_LINT_HEADING_RE = re.compile(r'^(#{1,6})\s+(.+?)\s*#*\s*$')
DOCS_LINT_NUMBERED_RE = re.compile(r'^\s*\d+[.)]\s+')
DOCS_LINT_INLINE_RE = re.compile(r'`([^`]*)`')
DOCS_LINT_ALLOW_ANY_RE = re.compile(r'<!--\s*(?:docs_lint|pattern_lint):\s*allow\b(.*?)-->')
DOCS_LINT_ALLOW_CONTENT_RE = re.compile(r'^\s*(\w+)\s*(?:—|--|-)\s*(.*?)\s*$')
DOCS_LINT_HISTORY_RE = re.compile(
    r'\b(previously|formerly|no longer|used to|was moved|were moved|old name|will be renamed)\b',
    re.I)
DOCS_LINT_SEARCH_NORMAL_RE = re.compile(r'\s+')
DOCS_LINT_WORD_RE = re.compile(r"[A-Za-z0-9]+(?:'[A-Za-z0-9]+)?")
DOCS_LINT_RARE_RE = re.compile(r'[A-Za-z][A-Za-z0-9_]{3,}')
DOCS_LINT_LONG_OPTION_RE = re.compile(r'^--[A-Za-z][A-Za-z0-9_-]*$')
DOCS_LINT_SIBLING_PATH_RE = re.compile(
    r'(?<![\w/.-])((?:[A-Za-z0-9_.-]+/)?docs/(?:guide|rule|tool|reference)/[A-Za-z0-9_.-]+\.md)')
DOCS_LINT_SIBLING_URL_RE = re.compile(
    r'https?://github\.com/([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+)/(?:blob|tree)/'
    r'[^\s)#?]+?/((?:[A-Za-z0-9_.-]+/)*docs/(?:guide|rule|tool|reference)/'
    r'[A-Za-z0-9_.-]+\.md)')
DOCS_LINT_SIBLING_SECTION_RE = re.compile(
    r'§\s*(\d+(?:\.\d+)*)(?:\s*[–—-]\s*(\d+))?')
DOCS_LINT_FILE_SECTION_RE = re.compile(
    r'([A-Za-z0-9_./-]+\.md)(?:`|\)|\]|,|;|:)*\s*§\s*(\d+(?:\.\d+)*)'
    r'((?:\s*,\s*§\s*\d+(?:\.\d+)*)*)')
DOCS_LINT_BARE_SECTION_RE = re.compile(r'§\s*(\d+(?:\.\d+)*)')
DOCS_LINT_CCT_BUILTINS = frozenset(('find', 'list', 'usage', 'stats', 'status', 'settings',
                                   'init', 'setup', 'migrate', 'help'))
DOCS_LINT_GENERATED_BLOCK_RE = re.compile(
    r'<!--\s*generated:[^>]*-->.*?<!--\s*/generated:[^>]*-->', re.S)
DOCS_LINT_TABLE_SEP_RE = re.compile(
    r'^\s*\|?\s*:?-{3,}:?\s*(?:\|\s*:?-{3,}:?\s*)+\|?\s*$')
DOCS_LINT_JS_KINDS = frozenset(('js', 'css'))
DOCS_LINT_OUTSIDE_SKIP_PARTS = frozenset(('node_modules', 'vendor', 'vendors',
                                           'third_party', 'third-party', 'bower_components'))
DOCS_LINT_OUTSIDE_NAMES = frozenset(('CLAUDE.MD', 'README.MD', 'SKILL.MD',
                                      'CHANGELOG.MD', 'VENDORED.MD'))
DOCS_LINT_LICENCE_RE = re.compile(
    r'^(?:(?:UN)?LICEN[CS]E|COPYING|COPYRIGHT|NOTICE)(?:\.[A-Z0-9]+)?$', re.I)
DOCS_LINT_HINTS = {
    'folder': 'a page lives only in guide/, rule/, tool/ or reference/',
    'name': 'page names are lowercase Latin snake_case and do not repeat the folder word',
    'nesting': 'no subfolders below the four folders',
    'root_page': 'the docs root holds only readme.md',
    'title': 'title is `# Name — explanation` on one line',
    'main_point': 'a blockquote before the first section states the main point',
    'search': 'Search: lists 3 to 8 phrases',
    'search_duplicate': 'one Search phrase belongs to one page only',
    'sections': 'sections are numbered 1, 2, 3 and subsections 1.1, 1.2',
    'required': 'the page carries every part its folder requires, in order',
    'length': 'a page body stays within 200 lines (300 is the hard stop)',
    'link': 'relative links point to existing files',
    'anchor': 'an anchor names a heading that exists',
    'section_ref': 'a § reference names a section that exists',
    'sibling_link': 'a sibling page link names a page that exists in its local checkout',
    'sibling_anchor': 'a sibling anchor or § reference names a heading that exists',
    'sibling_unchecked': 'a sibling link without a local checkout is reported as not checked',
    'cyrillic': 'Clacoto pages are English only',
    'history': 'history lives in git, not in the page',
    'allow': 'an exception names a rule and a non-empty reason, and silences a finding',
    'command': 'a command names an existing module and a known long option',
    'duplicate_text': 'a 12-word run belongs to one page; link from the other',
    'rare_words': 'two pages sharing many rare words are probably copies',
    'outside_docs': 'tracked markdown lives only in docs/; move it into a docs folder',
    'contents': 'docs/readme.md carries a current docs-toc block',
    'search_rank': 'the page is among the first three docs search results for every Search phrase',
}

# Page-allow rule aliases: an author may name a family rather than a micro-kind.
DOCS_LINT_ALLOW_ALIASES = {
    'search': ('search', 'search_duplicate'),
    'duplicates': ('duplicate_text', 'rare_words'),
    'duplication': ('duplicate_text', 'rare_words'),
    'links': ('link', 'anchor', 'section_ref', 'sibling_link', 'sibling_anchor',
              'sibling_unchecked'),
    'commands': ('command',),
    'sections': ('sections', 'required'),
    'length': ('length',),
}


def docs_lint(path) -> list:
    """Every finding of one page, folder or repository (stops and looks together).

    Search: run documentation linter, lint documentation page, check docs folder.
    """
    return docs_lint_report(path)['findings']


def docs_lint_report(path) -> dict:
    """Lint a page, folder or repository and return findings plus run counts.

    Search: documentation lint report, docs lint counts, how many exceptions docs.
    """
    spot = Path(path)
    if not spot.exists():
        raise RuntimeError(f'no such path: {path}')
    resolved = spot.resolve()
    repo_root = _docs_lint_find_repo_root(resolved)
    docs_roots = _docs_lint_docs_roots(repo_root)
    sibling_entries, sibling_errors = _docs_lint_sibling_entries(repo_root)
    if not docs_roots:
        if resolved.is_file():
            docs_roots = [resolved.parent]
            repo_root = _docs_lint_find_repo_root(resolved.parent)
        elif any(resolved.rglob('*.md')):
            docs_roots = [resolved]
            repo_root = resolved.parent if resolved.name == 'docs' else resolved
    all_records = []
    for docs_root in docs_roots:
        for page_path in sorted(docs_root.rglob('*.md')):
            if not page_path.is_file():
                continue
            try:
                text = page_path.read_text(encoding='utf-8')
            except OSError:
                continue
            page_path = page_path.resolve()
            docs_root = docs_root.resolve()
            try:
                rel = page_path.relative_to(docs_root).as_posix()
            except ValueError:
                rel = page_path.name
            all_records.append({
                'path': page_path, 'docs_root': docs_root, 'rel': rel,
                'text': text, 'page': docs_page_parse(text),
            })
    if not all_records:
        outside = _docs_lint_outside_for_target(repo_root, resolved)
        errors = [_docs_lint_row(repo_root / 'pyproject.toml', 1, 'sibling_unchecked',
                                 DOCS_LINT_LOOK, one,
                                 'fix the sibling configuration in pyproject.toml')
                  for one in sibling_errors]
        return {'findings': outside + errors, 'pages': 0, 'exceptions': 0, 'unverified': 0,
                'unchecked': len(errors)}
    all_paths = {record['path'] for record in all_records}
    if resolved.is_file():
        target_paths = {resolved} if resolved in all_paths else set()
    else:
        target_paths = {record['path'] for record in all_records
                        if resolved == record['path'] or resolved in record['path'].parents}
    if not target_paths and resolved.is_dir():
        target_paths = set(all_paths)
    target_records = [record for record in all_records if record['path'] in target_paths]
    target_files = {str(record['path']) for record in target_records}

    has_tool_target = any(record['rel'].split('/', 1)[0] == 'tool'
                          for record in target_records)
    if has_tool_target:
        tools = docs_tie_tools(repo_root)
        tie_target = None if target_paths == all_paths else target_paths
        tie_rows = docs_tie_findings(repo_root, target_pages=tie_target, tools=tools)
    elif target_paths == all_paths:
        tools = docs_tie_tools(repo_root)
        tie_rows = docs_tie_findings(repo_root, target_pages=None, tools=tools)
    else:
        tools = []
        tie_rows = []

    command_index = None
    if any(_docs_lint_command_candidates(record) for record in target_records):
        command_index = _docs_lint_module_index(repo_root)

    all_section_numbers = set()
    for record in all_records:
        all_section_numbers.update(one['number'] for one in record['page']['sections']
                                   if one['number'])
    page_rows = []
    anchors_cache = {}
    sibling_caches = {}
    for record in target_records:
        page_rows.extend(_docs_lint_page_findings(record, repo_root, tools, command_index,
                                                  all_section_numbers, anchors_cache,
                                                  sibling_entries, sibling_caches))
    for one in sibling_errors:
        page_rows.append(_docs_lint_row(
            repo_root / 'pyproject.toml', 1, 'sibling_unchecked', DOCS_LINT_LOOK, one,
            'fix the sibling configuration in pyproject.toml'))
    page_rows.extend(_docs_lint_search_rank_rows(target_records, repo_root))

    global_rows = []
    global_rows.extend(_docs_lint_duplicate_search_rows(all_records))
    tokenized = _docs_lint_prose_tokens(all_records)
    global_rows.extend(_docs_lint_duplicate_text_rows(all_records, tokenized))
    global_rows.extend(_docs_lint_rare_word_rows(all_records, tokenized))
    global_rows = [row for row in global_rows if row['file'] in target_files]

    contents_rows = []
    if _docs_lint_target_wants_contents(resolved, repo_root, docs_roots):
        contents_rows = _docs_lint_contents_rows(repo_root)
    outside_rows = _docs_lint_outside_for_target(repo_root, resolved)
    rows = page_rows + global_rows + tie_rows + contents_rows + outside_rows
    rows, exceptions = _docs_lint_apply_allows(rows, target_records)

    unverified = 0
    for record in target_records:
        for row in record['page'].get('synced', []):
            if 'unverified' in str(row).split()[2:]:
                unverified += 1

    for row in rows:
        row.pop('_related_page', None)
    rows.sort(key=lambda one: (one['file'], one['line'], one['kind'], one['what']))
    unchecked = sum(1 for one in rows if one['kind'] == 'sibling_unchecked')
    return {'findings': rows, 'pages': len(target_records),
            'exceptions': exceptions, 'unverified': unverified, 'unchecked': unchecked}


def docs_lint_format(found: list, full: bool = False, meta: dict = None) -> str:
    """Render findings as text, with the exception and unverified counts.

    Search: format documentation lint output, docs lint text report.
    """
    shown = found if full else [one for one in found if one['level'] == DOCS_LINT_STOP]
    lines = []
    for one in shown:
        lines.append(f"{one['file']}:{one['line']}: {one['level']} {one['kind']}: {one['what']}")
        if one.get('hint'):
            lines.append(f"    {one['hint']}")
    if meta is not None:
        lines.append(f"pages: {meta['pages']}, exceptions: {meta['exceptions']}, "
                     f"unverified: {meta['unverified']}, unchecked: {meta.get('unchecked', 0)}")
    stops = sum(1 for one in found if one['level'] == DOCS_LINT_STOP)
    looks = sum(1 for one in found if one['level'] == DOCS_LINT_LOOK)
    if not shown:
        if looks:
            lines.append(f'{looks} look findings (use --full to show them)')
        else:
            lines.append('documentation pattern is correct')
    elif stops:
        lines.append(f'{stops} stop findings, {looks} look findings')
    else:
        lines.append(f'{looks} look findings, no stops')
    return '\n'.join(lines)


def docs_lint_switch(root) -> bool:
    """True when every docs root has only readme.md and the four folders (the repo moved).

    Search: docs lint switch, is documentation moved, docs repository on.
    """
    root = Path(root)
    roots = _docs_lint_docs_roots(root)
    if not roots:
        return False
    for docs_root in roots:
        try:
            entries = {entry.name for entry in docs_root.iterdir()}
        except OSError:
            return False
        if not entries <= DOCS_LINT_ROOT_ENTRIES:
            return False
        if 'readme.md' not in entries or not (docs_root / 'readme.md').is_file():
            return False
        if any(name in entries and not (docs_root / name).is_dir()
               for name in DOCS_LINT_FOLDERS):
            return False
    return True


def docs_lint_new(folder: str, name: str, root='.') -> str:
    """Create a new page from the folder template and return its path.

    Search: new documentation page, docs lint new template, create docs page.
    """
    if folder not in DOCS_LINT_FOLDERS:
        raise ValueError(f'unknown docs folder: {folder!r}; use one of {", ".join(DOCS_LINT_FOLDERS)}')
    name = str(name)
    if name.endswith('.md'):
        name = name[:-3]
    if not re.match(r'^[a-z][a-z0-9]*(?:_[a-z0-9]+)*$', name):
        raise ValueError(f'page name must be lowercase Latin snake_case: {name!r}')
    base = Path(root).resolve()
    if not base.exists():
        raise ValueError(f'no such folder: {root}')
    docs_root = None
    for ancestor in (base, *base.parents):
        if ancestor.name == 'docs' and ancestor.is_dir():
            docs_root = ancestor
            break
    if docs_root is None:
        docs_root = base / 'docs'
    spot = docs_root / folder / f'{name}.md'
    if spot.exists():
        raise ValueError(f'page already exists: {spot}')
    spot.parent.mkdir(parents=True, exist_ok=True)
    spot.write_text(_docs_lint_template(folder, name), encoding='utf-8')
    _docs_lint_ensure_readme(docs_root)
    return str(spot)


def docs_lint_sync(page, unchanged: str = '', verified: bool = False) -> dict:
    """Resolve a page path or name, then let docs_tie write its synced block.

    Search: sync documentation fingerprints, docs lint sync page, mark docs verified.

    A folder or repository root syncs every tool page with at least one tool.
    """
    spot = Path(page)
    if spot.is_dir():
        return docs_tie_tree_sync(spot, unchanged=unchanged, verified=verified)
    if not spot.is_file():
        base = Path.cwd()
        candidates = []
        if spot.suffix == '.md':
            candidates.append(base / spot)
        candidates.extend([
            base / 'docs' / 'tool' / f'{page}.md',
            base / 'clacoto-tools' / 'docs' / 'tool' / f'{page}.md',
        ])
        found = next((one for one in candidates if one.is_file()), None)
        if found is None:
            return {'ok': False, 'error': f'no such page: {page}'}
        spot = found
    return docs_tie_sync(spot, unchanged=unchanged, verified=verified)


def _docs_lint_template(folder: str, name: str) -> str:
    head = (f'# <Title for {name}> — <what {name} is about>\n\n'
            f'> <The main point of {name} in one or two sentences.>\n\n'
            f'Search: <task phrase for {name}>, <symptom phrase for {name}>, '
            f'<another phrase for {name}>\n\n')
    if folder == 'guide':
        body = f'''## 1. Before you start

<What must be true before the first step.>

## 2. Steps

1. <First step; replace this command with the real one.>

    ```bash
    <the command>
    ```

2. <Second step.>

## 3. Check the result

<How to see that the job is done.>

## 4. If it fails

<What to do when a step fails.>
'''
    elif folder == 'rule':
        body = f'''## 1. The rule

<The rule in one paragraph.>

## 2. Why

<The reason for the rule.>

## 3. Example

❌ <A wrong example.>

✅ <The right example.>
'''
    elif folder == 'tool':
        body = f'''## 1. Purpose

<What {name} is for.>

## 2. Commands

<How to run it.>

```bash
<the command>
```

## 3. How it works

<The order of calls and what it returns.>

## 4. Known problems

<Limits and traps.>
'''
    else:
        body = f'''## 1. How to read the table

<One line on how to read the table.>

## 2. The table

| Name | Meaning |
|------|---------|
| <name> | <meaning> |
'''
    return head + body


def _docs_lint_ensure_readme(docs_root: Path) -> None:
    """Create a missing docs/readme.md with its generated docs-toc block."""
    readme = docs_root / 'readme.md'
    if readme.is_file():
        return
    from clacoto.docs_.docs_blocks import (docs_blocks_block, docs_blocks_docs_toc,
                                           docs_blocks_tools_docs_toc)
    root = docs_root.parent
    if root.name == 'clacoto-tools':
        root = root.parent
    render = (docs_blocks_tools_docs_toc(root) if docs_root.parent.name == 'clacoto-tools'
              else docs_blocks_docs_toc(root))
    text = ('# Documentation — pages of this repository\n\n'
            '> The documentation pages of this repository.\n\n'
            'Search: repository documentation, docs index, find a documentation page\n\n'
            + docs_blocks_block('docs-toc', render) + '\n')
    readme.parent.mkdir(parents=True, exist_ok=True)
    readme.write_text(text, encoding='utf-8')


def _docs_lint_target_wants_contents(resolved: Path, repo_root: Path, docs_roots: list) -> bool:
    """Whether the lint target covers the repository's docs contents page."""
    if resolved == repo_root:
        return True
    return any(resolved == root or resolved == root / 'readme.md' for root in docs_roots)


def _docs_lint_contents_rows(repo_root: Path) -> list:
    """The contents rule: each docs root's readme exists, has a docs-toc block and is current."""
    from clacoto.docs_.docs_blocks import (docs_blocks_docs_toc, docs_blocks_drift,
                                           docs_blocks_tools_docs_toc)
    rows = []
    command = f'python -m clacoto.docs_.docs_blocks --docs --root {repo_root}'
    for docs_root in _docs_lint_docs_roots(repo_root):
        readme = docs_root / 'readme.md'
        rel = readme.relative_to(repo_root).as_posix()
        render = (docs_blocks_tools_docs_toc if docs_root.parent.name == 'clacoto-tools'
                  else docs_blocks_docs_toc)
        if not readme.is_file():
            rows.append(_docs_lint_row(
                readme, 1, 'contents', DOCS_LINT_STOP,
                f'{rel} is missing — run `{command}`', f'run `{command}`'))
            continue
        numbers = [int(one) for one in re.findall(r'^## (\d+)\. ', readme.read_text(encoding='utf-8'), re.M)]
        if numbers != list(range(1, len(numbers) + 1)):
            rows.append(_docs_lint_row(
                readme, 1, 'contents', DOCS_LINT_STOP,
                f'{rel}: section numbers, expected {list(range(1, len(numbers) + 1))}, found {numbers}',
                'keep one contents table, the generated one, and number your own sections after it'))
        found = docs_blocks_drift(repo_root, [(rel, 'docs-toc', render)])
        if found:
            rows.append(_docs_lint_row(
                readme, 1, 'contents', DOCS_LINT_STOP,
                f'{rel} does not carry a current docs-toc block — run `{command}`',
                f'run `{command}`'))
    return rows


def _docs_lint_find_repo_root(path: Path) -> Path:
    start = path if path.is_dir() else path.parent
    for ancestor in (start, *start.parents):
        if ancestor.name == 'docs' and ancestor.is_dir():
            parent = ancestor.parent
            return parent.parent if parent.name == 'clacoto-tools' else parent
        if (ancestor / '.git').exists():
            return ancestor
    for ancestor in (start, *start.parents):
        if (ancestor / 'docs').is_dir():
            return ancestor
    return start if start.is_dir() else start.parent


def _docs_lint_docs_roots(root: Path) -> list:
    root = Path(root)
    roots = []
    for spot in (root / 'docs', root / 'clacoto-tools' / 'docs'):
        if spot.is_dir():
            roots.append(spot)
    return roots


def _docs_lint_outside_exempt(root: Path, rel: str) -> bool:
    parts = rel.split('/')
    if not parts:
        return True
    name = parts[-1].upper()
    if name in DOCS_LINT_OUTSIDE_NAMES or DOCS_LINT_LICENCE_RE.match(name):
        return True
    if any(part in DOCS_LINT_OUTSIDE_SKIP_PARTS for part in parts[:-1]):
        return True
    if 'plans' in parts[:-1]:
        return True
    if parts[0] == 'docs':
        return True
    for index, part in enumerate(parts[:-1]):
        if part == 'docs':
            package = root.joinpath(*parts[:index])
            return (package / 'pyproject.toml').is_file()
    return False


def _docs_lint_outside_findings(root: Path) -> list:
    root = Path(root).resolve()
    try:
        code, output, _error = git_command_run(root, 'ls-files', '-z', timeout=10)
    except RuntimeError:
        return []
    if code != 0:
        return []
    out = []
    for rel in output.split('\0'):
        if not rel or not rel.lower().endswith('.md'):
            continue
        if _docs_lint_outside_exempt(root, rel):
            continue
        out.append(_docs_lint_row(
            root / rel, 1, 'outside_docs', DOCS_LINT_STOP,
            f'tracked markdown outside docs/: {rel} — move it into docs/<folder>/',
            'move it into docs/<folder>/'))
    out.sort(key=lambda one: one['file'])
    return out


def _docs_lint_outside_for_target(root: Path, resolved: Path) -> list:
    root = Path(root).resolve()
    rows = _docs_lint_outside_findings(root)
    if resolved == root:
        return rows
    if resolved.is_file():
        return [row for row in rows if Path(row['file']).resolve() == resolved]
    if resolved.is_dir():
        return [row for row in rows if resolved in Path(row['file']).resolve().parents]
    return []


def _docs_lint_generated_page(page: dict) -> bool:
    """A generated page: the current marker or the older generated-page preamble."""
    if page.get('generated'):
        return True
    head = '\n'.join(page.get('body', '').splitlines()[:8])
    return bool(re.search(r'^\s*>\s*Generated from .*do not edit by hand', head, re.M))


def _docs_lint_row(file, line, kind, level, what, hint=None) -> dict:
    return {'file': str(file), 'line': int(line or 1), 'kind': kind, 'level': level,
            'what': what, 'hint': hint if hint is not None else DOCS_LINT_HINTS.get(kind, '')}


def _docs_lint_prose_lines(text: str) -> list:
    out = []
    fence = ''
    for number, line in enumerate(text.splitlines(), 1):
        mark = DOCS_LINT_FENCE_RE.match(line)
        if fence:
            if mark and mark.group(1).startswith(fence):
                fence = ''
            continue
        if mark:
            fence = mark.group(1)
            continue
        out.append((number, line))
    return out


def _docs_lint_no_code(line: str) -> str:
    return DOCS_LINT_INLINE_RE.sub('', line)


def _docs_lint_search_line(record: dict) -> int:
    for number, line in _docs_lint_prose_lines(record['page']['body']):
        if line.startswith('Search:'):
            return number
    return 1


def _docs_lint_page_findings(record: dict, repo_root: Path, tools: list,
                             command_index, all_section_numbers=None,
                             anchors_cache=None, siblings=None,
                             sibling_caches=None) -> list:
    out = []
    page = record['page']
    path = record['path']
    rel = record['rel']
    parts = rel.split('/')
    folder = ''
    if rel == 'readme.md':
        pass
    elif len(parts) == 1:
        out.append(_docs_lint_row(path, 1, 'root_page', DOCS_LINT_STOP,
                                  'only readme.md may live in the docs root',
                                  'move the page into guide/, rule/, tool/ or reference/'))
    else:
        folder = parts[0]
        if len(parts) > 2:
            out.append(_docs_lint_row(path, 1, 'nesting', DOCS_LINT_STOP,
                                      'the page is nested below a subfolder',
                                      'keep pages directly in one of the four folders'))
        elif folder not in DOCS_LINT_FOLDERS:
            out.append(_docs_lint_row(path, 1, 'folder', DOCS_LINT_STOP,
                                      f'page folder {folder!r} is not one of the four docs folders',
                                      'use guide/, rule/, tool/ or reference/'))
        elif not DOCS_LINT_NAME_RE.match(parts[1]):
            out.append(_docs_lint_row(path, 1, 'name', DOCS_LINT_STOP,
                                      f'page name {parts[1]!r} is not lowercase Latin snake_case',
                                      'rename the page to lowercase words joined by underscores'))
        if len(parts) == 2 and folder in DOCS_LINT_FOLDERS:
            stem = path.stem
            linked = [one for one in tools
                      if one.get('page_path') is not None
                      and Path(one['page_path']).resolve() == path]
            from_tool = False
            if folder == 'tool':
                for one in linked:
                    names = {one.get('name'), one.get('stem'), one.get('module')}
                    namespace = str(one.get('namespace') or '')
                    if stem in names or (namespace and (
                            stem == namespace or stem.startswith(
                                namespace if namespace.endswith('_') else namespace + '_'))):
                        from_tool = True
                        break
                if not from_tool:
                    for one in tools:
                        names = {one.get('name'), one.get('stem'), one.get('module')}
                        namespace = str(one.get('namespace') or '')
                        if stem in names or (namespace and (
                                stem == namespace or stem.startswith(
                                    namespace if namespace.endswith('_') else namespace + '_'))):
                            from_tool = True
                            break
            tokens = stem.split('_')
            if (folder in tokens or f'{folder}s' in tokens) and not from_tool:
                out.append(_docs_lint_row(path, 1, 'name', DOCS_LINT_STOP,
                                          f'page name repeats the folder word {folder!r}',
                                          'drop the folder word from the file name'))
            if folder == 'tool' and linked:
                prefixes = []
                for one in linked:
                    namespace = str(one.get('namespace') or '')
                    if not namespace:
                        continue
                    prefixes.append(namespace if namespace.endswith('_') else namespace + '_')
                if prefixes and not any(f'{stem}_'.startswith(one) for one in prefixes):
                    out.append(_docs_lint_row(
                        path, 1, 'name', DOCS_LINT_STOP,
                        f'tool page name {stem!r} does not start with its namespace '
                        f'({", ".join(sorted(set(prefixes)))})',
                        'start the page name with one of its tool namespaces'))
    out.extend(_docs_lint_head_findings(record))
    if rel != 'readme.md':
        out.extend(_docs_lint_section_findings(record))
    if folder in DOCS_LINT_FOLDERS and len(parts) == 2:
        out.extend(_docs_lint_required_findings(record, folder))
    page_lines = page['lines']
    if not _docs_lint_generated_page(page):
        if page_lines > 300:
            out.append(_docs_lint_row(path, 1, 'length', DOCS_LINT_STOP,
                                      f'page is {page_lines} lines; the hard limit is 300',
                                      'split the page or move detail into a linked page'))
        elif page_lines > 200:
            out.append(_docs_lint_row(path, 1, 'length', DOCS_LINT_LOOK,
                                      f'page is {page_lines} lines; the soft limit is 200',
                                      'consider splitting the page'))
    out.extend(_docs_lint_link_findings(record, all_section_numbers, anchors_cache))
    if siblings:
        out.extend(_docs_lint_sibling_findings(
            record, repo_root, siblings, sibling_caches if sibling_caches is not None else {}))
    if _docs_lint_is_clacoto_package(repo_root):
        out.extend(_docs_lint_cyrillic_findings(record))
    out.extend(_docs_lint_history_findings(record))
    if command_index is not None:
        out.extend(_docs_lint_command_findings(record, repo_root, command_index))
    return out


def _docs_lint_head_findings(record: dict) -> list:
    page = record['page']
    path = record['path']
    out = []
    if not page['title']:
        out.append(_docs_lint_row(path, 1, 'title', DOCS_LINT_STOP,
                                  'page has no H1 title', 'write `# Name — what the page is about`'))
    elif not page['about']:
        out.append(_docs_lint_row(path, 1, 'title', DOCS_LINT_STOP,
                                  'the title has no em-dash explanation',
                                  'write `# Name — what the page is about` on one line'))
    for section in page['sections']:
        if section['level'] == 1:
            out.append(_docs_lint_row(path, section['line'], 'title', DOCS_LINT_STOP,
                                      'page has more than one H1 heading',
                                      'use one title; sections start at H2'))
    summary = page['summary']
    if not summary:
        out.append(_docs_lint_row(path, 1, 'main_point', DOCS_LINT_STOP,
                                  'page has no main point blockquote before the first section',
                                  'add `> the main point` before the first section'))
    elif re.match(r'^this page (describes|explains|covers|says)\b', summary, re.I):
        out.append(_docs_lint_row(path, 1, 'main_point', DOCS_LINT_STOP,
                                  'the main point says "this page describes" instead of the point',
                                  'state the reader-facing point itself'))
    count = len(page['search'])
    if count < 3 or count > 8:
        out.append(_docs_lint_row(path, _docs_lint_search_line(record), 'search', DOCS_LINT_STOP,
                                  f'Search: lists {count} phrases; the limit is 3 to 8',
                                  'write 3 to 8 task and symptom phrases separated by commas'))
    return out


def _docs_lint_section_findings(record: dict) -> list:
    page = record['page']
    path = record['path']
    sections = [one for one in page['sections'] if one['level'] >= 2]
    out = []
    if not sections:
        out.append(_docs_lint_row(path, 1, 'sections', DOCS_LINT_STOP,
                                  'page has no numbered sections',
                                  'start sections at `## 1. Name`'))
        return out
    last_top = 0
    stack = []
    child_last = {}
    for section in sections:
        number = section['number']
        line = section['line']
        if not number:
            out.append(_docs_lint_row(path, line, 'sections', DOCS_LINT_STOP,
                                      f"section {section['title']!r} is not numbered",
                                      'number sections 1, 2, 3 and subsections 1.1, 1.2'))
            continue
        if section['level'] == 2:
            if not re.fullmatch(r'\d+', number):
                out.append(_docs_lint_row(path, line, 'sections', DOCS_LINT_STOP,
                                          f'top-level section number {number!r} is not an integer',
                                          'number top-level sections 1, 2, 3 in order'))
                continue
            value = int(number)
            expected = last_top + 1
            if value != expected:
                out.append(_docs_lint_row(
                    path, line, 'sections', DOCS_LINT_STOP,
                    f'section is numbered {number}, expected {expected}',
                    'number top-level sections 1, 2, 3 in order'))
            last_top = value
            stack = [(2, number)]
            continue
        parent = None
        for level, parent_number in reversed(stack):
            if level < section['level']:
                parent = parent_number
                break
        if parent is None:
            out.append(_docs_lint_row(path, line, 'sections', DOCS_LINT_STOP,
                                      f'subsection {number!r} has no parent section',
                                      'put the subsection under a numbered parent section'))
            continue
        prefix = parent + '.'
        if not number.startswith(prefix):
            out.append(_docs_lint_row(
                path, line, 'sections', DOCS_LINT_STOP,
                f'subsection {number!r} must start with {prefix!r}',
                'number subsections under their parent, for example 1.1, 1.2'))
            continue
        rest = number[len(prefix):]
        if not re.fullmatch(r'\d+', rest):
            out.append(_docs_lint_row(
                path, line, 'sections', DOCS_LINT_STOP,
                f'subsection {number!r} is not a dotted sequence',
                'number subsections under their parent, for example 1.1, 1.2'))
            continue
        key = (parent, section['level'])
        expected = child_last.get(key, 0) + 1
        if int(rest) != expected:
            out.append(_docs_lint_row(
                path, line, 'sections', DOCS_LINT_STOP,
                f'subsection is numbered {number}, expected {prefix}{expected}',
                'number subsections in order within their parent'))
        child_last[key] = int(rest)
        stack = [(level, num) for level, num in stack if level < section['level']]
        stack.append((section['level'], number))
    return out


def _docs_lint_first_match(sections: list, pattern: str, exclude=()) -> int:
    regex = re.compile(pattern, re.I)
    for index, section in enumerate(sections):
        if index in exclude:
            continue
        if regex.search(section['title']):
            return index
    return -1


def _docs_lint_required_findings(record: dict, folder: str) -> list:
    page = record['page']
    path = record['path']
    sections = [one for one in page['sections'] if one['level'] >= 2]
    out = []
    if folder == 'guide':
        before = _docs_lint_first_match(sections, r'\b(before|prereq|requirement|prepare)\b')
        steps = _docs_lint_first_match(
            sections, r'\b(step|steps|run|install|usage|how to|procedure|walkthrough|command|commands|do|create|build|setup|set up)\b',
            exclude=(before,))
        check = _docs_lint_first_match(
            sections, r'\b(check|verify|result|confirm|validate|test|done)\b')
        fail = _docs_lint_first_match(
            sections, r'\b(fail|fails|failure|problem|trouble|error|trap|recover|diagnos|known issue|when it)\b')
        has_code = any(str(one.get('text', '')).strip() for one in page['code'])
        numbered = any(DOCS_LINT_NUMBERED_RE.match(line)
                       for _number, line in _docs_lint_prose_lines(page['body']))
        if steps < 0 or not has_code or not numbered:
            out.append(_docs_lint_row(
                path, sections[0]['line'] if sections else 1, 'required', DOCS_LINT_STOP,
                'guide needs numbered steps with commands',
                'add numbered steps and a code block with the command'))
        if check < 0:
            out.append(_docs_lint_row(path, 1, 'required', DOCS_LINT_STOP,
                                      'guide needs a section on how to check the result',
                                      'add a check section with the expected outcome'))
        if fail < 0:
            out.append(_docs_lint_row(path, 1, 'required', DOCS_LINT_STOP,
                                      'guide needs what to do when a step fails',
                                      'add a failure section with the recovery step'))
        if before >= 0 and steps >= 0 and before > steps:
            out.append(_docs_lint_row(path, sections[before]['line'], 'required', DOCS_LINT_STOP,
                                      'the before-you-start section comes after the steps',
                                      'put before-you-start before the first step'))
        if steps >= 0 and check >= 0 and steps > check:
            out.append(_docs_lint_row(path, sections[check]['line'], 'required', DOCS_LINT_STOP,
                                      'the check section comes before the steps',
                                      'order the page: before, steps, check, failure'))
        if check >= 0 and fail >= 0 and check > fail:
            out.append(_docs_lint_row(path, sections[fail]['line'], 'required', DOCS_LINT_STOP,
                                      'the failure section comes before the check',
                                      'order the page: before, steps, check, failure'))
    elif folder == 'rule':
        pattern_page = path.stem.startswith('pattern')
        reason = _docs_lint_first_match(sections, r'\b(reason|why|rationale)\b')
        example = _docs_lint_first_match(sections, r'\b(example|sample|pattern|illustration)\b')
        rule = _docs_lint_first_match(sections, r'\b(rule|policy|contract|what to do|do this)\b')
        if not sections:
            out.append(_docs_lint_row(path, 1, 'required', DOCS_LINT_STOP,
                                      'rule page needs the rule',
                                      'state the rule in the first section'))
        if not pattern_page:
            if reason < 0:
                out.append(_docs_lint_row(path, 1, 'required', DOCS_LINT_STOP,
                                          'rule page needs a reason for the rule',
                                          'add a Why section'))
            if example < 0:
                out.append(_docs_lint_row(path, 1, 'required', DOCS_LINT_STOP,
                                          'rule page needs an example',
                                          'add an Example section'))
            if rule >= 0 and reason >= 0 and rule > reason:
                out.append(_docs_lint_row(path, sections[rule]['line'], 'required', DOCS_LINT_STOP,
                                          'the rule comes after its reason',
                                          'order the page: rule, reason, example'))
            if reason >= 0 and example >= 0 and reason > example:
                out.append(_docs_lint_row(path, sections[example]['line'], 'required', DOCS_LINT_STOP,
                                          'the example comes before the reason',
                                          'order the page: rule, reason, example'))
        text = page['body']
        if ('❌' in text) != ('✅' in text):
            out.append(_docs_lint_row(path, 1, 'required', DOCS_LINT_STOP,
                                      'rule example needs both a wrong and a right example',
                                      'put ❌ and ✅ side by side'))
    elif folder == 'tool':
        purpose = _docs_lint_first_match(
            sections, r'\b(purpose|why|what|overview|about|goal|description|the tool|what it does)\b')
        commands = _docs_lint_first_match(
            sections, r'\b(command|commands|run|usage|install|cli|invoke|how to)\b')
        how = _docs_lint_first_match(
            sections, r'\b(how it works|works|design|mechanism|internals|behavio|details)\b',
            exclude=(commands,))
        known = _docs_lint_first_match(
            sections, r'\b(known problems?|known issues?|problems?|traps?|limits?|caveats?|troubles?|gotchas?|pitfalls?|issues?)\b')
        has_code = any(str(one.get('text', '')).strip() for one in page['code'])
        if purpose < 0:
            out.append(_docs_lint_row(path, 1, 'required', DOCS_LINT_STOP,
                                      'tool page needs its purpose',
                                      'add a Purpose section'))
        if commands < 0 or not has_code:
            out.append(_docs_lint_row(path, 1, 'required', DOCS_LINT_STOP,
                                      'tool page needs how to run it in a code block',
                                      'add a Commands section with a command'))
        if known < 0:
            out.append(_docs_lint_row(path, 1, 'required', DOCS_LINT_STOP,
                                      'tool page needs its known problems',
                                      'add a Known problems section'))
        if purpose >= 0 and commands >= 0 and purpose > commands:
            out.append(_docs_lint_row(path, sections[commands]['line'], 'required', DOCS_LINT_STOP,
                                      'commands come before the purpose',
                                      'order the page: purpose, commands, how it works, known problems'))
        if commands >= 0 and how >= 0 and commands > how:
            out.append(_docs_lint_row(path, sections[how]['line'], 'required', DOCS_LINT_STOP,
                                      'how-it-works comes before commands',
                                      'order the page: purpose, commands, how it works, known problems'))
        if how >= 0 and known >= 0 and how > known:
            out.append(_docs_lint_row(path, sections[known]['line'], 'required', DOCS_LINT_STOP,
                                      'known problems come before how it works',
                                      'order the page: purpose, commands, how it works, known problems'))
        if commands >= 0 and known >= 0 and commands > known:
            out.append(_docs_lint_row(path, sections[known]['line'], 'required', DOCS_LINT_STOP,
                                      'known problems come before commands',
                                      'order the page: purpose, commands, how it works, known problems'))
    elif folder == 'reference':
        table_line = None
        for number, line in _docs_lint_prose_lines(page['body']):
            if DOCS_LINT_TABLE_SEP_RE.match(line):
                table_line = number
                break
        if table_line is None:
            out.append(_docs_lint_row(path, 1, 'required', DOCS_LINT_STOP,
                                      'reference page needs a table',
                                      'add a Markdown table'))
        else:
            note_line = None
            for number, line in _docs_lint_prose_lines(page['body']):
                if number >= table_line:
                    break
                if number <= 1 or not line.strip():
                    continue
                if line.lstrip().startswith(('#', '>', 'Search:', '|')):
                    continue
                if len(line.strip()) >= 3:
                    note_line = number
            if note_line is None:
                out.append(_docs_lint_row(path, table_line, 'required', DOCS_LINT_STOP,
                                          'reference page needs one line on how to read the table',
                                          'add a short note before the table'))
    return out


def _docs_lint_is_clacoto_package(repo_root: Path) -> bool:
    checks = (
        repo_root / 'src' / 'clacoto',
        repo_root / 'clacoto-tools' / 'clacoto_tools',
        repo_root / '.clacoto' / 'core' / 'src' / 'clacoto',
    )
    return any(spot.is_dir() for spot in checks)


def _docs_lint_cyrillic_findings(record: dict) -> list:
    out = []
    for number, line in _docs_lint_prose_lines(record['page']['body']):
        if CODE_CYRILLIC_RE.search(_docs_lint_no_code(line)):
            out.append(_docs_lint_row(record['path'], number, 'cyrillic', DOCS_LINT_STOP,
                                      'Cyrillic text in a Clacoto page — English only',
                                      'write the page in English'))
    return out


def _docs_lint_history_findings(record: dict) -> list:
    out = []
    for number, line in _docs_lint_prose_lines(record['page']['body']):
        match = DOCS_LINT_HISTORY_RE.search(_docs_lint_no_code(line))
        if match:
            out.append(_docs_lint_row(
                record['path'], number, 'history', DOCS_LINT_LOOK,
                f"history trace {match.group(1)!r}: history belongs in git, not in the page",
                'say the current rule; a reader who needs history can read git'))
    return out


def _docs_lint_slug(text: str) -> str:
    text = re.sub(r'`([^`]*)`', r'\1', text)
    text = re.sub(r'\[([^\]]*)\]\([^)]*\)', r'\1', text)
    text = text.strip().lower()
    text = re.sub(r'[^\w\s-]', '', text)
    return re.sub(r'\s', '-', text)


def _docs_lint_anchors(text: str) -> set:
    anchors = set()
    for _number, line in _docs_lint_prose_lines(text):
        match = DOCS_LINT_HEADING_RE.match(line)
        if not match:
            continue
        raw = match.group(2)
        slug = _docs_lint_slug(raw)
        anchors.add(slug)
        anchors.add(re.sub(r'-+', '-', slug))
    return anchors


def _docs_lint_link_findings(record: dict, all_section_numbers=None, anchors_cache=None) -> list:
    out = []
    page = record['page']
    if anchors_cache is None:
        anchors_cache = {}
    self_anchors = anchors_cache.get(record['path'])
    if self_anchors is None:
        self_anchors = _docs_lint_anchors(record['text'])
        anchors_cache[record['path']] = self_anchors
    for link in page['links']:
        target = str(link['target']).strip()
        line = link['line']
        if not target:
            continue
        if target.startswith('#'):
            anchor = unquote(target[1:])
            if anchor and anchor not in self_anchors:
                out.append(_docs_lint_row(
                    record['path'], line, 'anchor', DOCS_LINT_STOP,
                    f'anchor `#{anchor}` is not a heading on this page',
                    'link an existing heading or fix the anchor'))
            continue
        if (re.match(r'^[A-Za-z][A-Za-z0-9+.-]*:', target)
                or target.startswith(('//', '/', '~'))):
            continue
        path_part, _, anchor = target.partition('#')
        path_part = path_part.split('?', 1)[0]
        if not path_part:
            anchor = unquote(anchor)
            if anchor and anchor not in self_anchors:
                out.append(_docs_lint_row(
                    record['path'], line, 'anchor', DOCS_LINT_STOP,
                    f'anchor `#{anchor}` is not a heading on this page',
                    'link an existing heading or fix the anchor'))
            continue
        spot = (record['path'].parent / unquote(path_part)).resolve()
        if not spot.exists():
            out.append(_docs_lint_row(
                record['path'], line, 'link', DOCS_LINT_STOP,
                f'broken relative link `{target}` — no such file',
                'fix the path or remove the link'))
            continue
        if anchor and spot.is_file() and spot.suffix.lower() == '.md':
            anchor = unquote(anchor)
            target_anchors = anchors_cache.get(spot)
            if target_anchors is None:
                try:
                    target_text = spot.read_text(encoding='utf-8')
                except OSError:
                    target_text = ''
                target_anchors = _docs_lint_anchors(target_text)
                anchors_cache[spot] = target_anchors
            if anchor and anchor not in target_anchors:
                out.append(_docs_lint_row(
                    record['path'], line, 'anchor', DOCS_LINT_STOP,
                    f'anchor `#{anchor}` is not a heading in {path_part}',
                    'link an existing heading or fix the anchor'))
    out.extend(_docs_lint_section_ref_findings(record, all_section_numbers))
    return out


def _docs_lint_section_ref_findings(record: dict, all_section_numbers=None) -> list:
    out = []
    page = record['page']
    if '§' not in page['body']:
        return out
    current_numbers = {one['number'] for one in page['sections'] if one['number']}
    lines = _docs_lint_prose_lines(page['body'])
    paragraphs = []
    block = []
    for number, line in lines:
        if line.strip():
            block.append((number, re.sub(r'^\s*>\s?', '', line)))
        elif block:
            paragraphs.append(block)
            block = []
    if block:
        paragraphs.append(block)
    for block in paragraphs:
        starts = []
        chunks = []
        total = 0
        for number, text in block:
            starts.append((total, number))
            chunks.append(text)
            total += len(text) + 1
        combined = ' '.join(chunks)

        def line_at(offset: int) -> int:
            found = block[0][0]
            for start, number in starts:
                if start > offset:
                    break
                found = number
            return found

        unresolved_file_ref = False
        for match in DOCS_LINT_FILE_SECTION_RE.finditer(combined):
            file_part, section = match.group(1), match.group(2)
            spots = [(record['path'].parent / file_part).resolve()]
            docs_root = record['docs_root']
            repo_root = docs_root.parent.parent if docs_root.name == 'clacoto-tools' else docs_root.parent
            spots.append((repo_root / file_part).resolve())
            spot = next((one for one in spots if one.is_file()), None)
            if spot is None:
                unresolved_file_ref = True
                continue
            try:
                target = docs_page_parse(spot.read_text(encoding='utf-8'))
            except OSError:
                continue
            numbers = {one['number'] for one in target['sections'] if one['number']}
            wanted = [section] + [one for one in re.findall(
                r'§\s*(\d+(?:\.\d+)*)', match.group(3)) if one]
            for one_section in wanted:
                if one_section not in numbers:
                    out.append(_docs_lint_row(
                        record['path'], line_at(match.start()), 'section_ref', DOCS_LINT_STOP,
                        f'section § {one_section} does not exist in {file_part}',
                        'point at a section number that exists in the target page'))
        remaining = DOCS_LINT_FILE_SECTION_RE.sub(lambda one: ' ' * len(one.group(0)), combined)
        for match in DOCS_LINT_BARE_SECTION_RE.finditer(remaining):
            section = match.group(1)
            before = remaining[:match.start()]
            if unresolved_file_ref or 'http://' in combined or 'https://' in combined:
                continue
            if re.search(r'\b\d{1,2}\.\d{1,2}\s*$', before) \
                    or re.search(r'\b(?:design|ecosystem)\s*$', before, re.I):
                continue
            if section not in current_numbers and section not in (all_section_numbers or set()):
                out.append(_docs_lint_row(
                    record['path'], line_at(match.start()), 'section_ref', DOCS_LINT_STOP,
                    f'section § {section} does not exist on this page',
                    'point at a section number on this page or name the target file'))
    return out



def _docs_lint_sibling_entries(repo_root: Path) -> tuple:
    """Configured sibling repositories and their local checkouts, read from pyproject.toml.

    Search: sibling repository configuration, docs links between repositories, local sibling
    checkout configuration.
    """
    config = Path(repo_root) / 'pyproject.toml'
    if not config.is_file():
        return [], []
    try:
        data = tomllib.loads(config.read_text(encoding='utf-8'))
    except (OSError, tomllib.TOMLDecodeError, UnicodeDecodeError) as err:
        return [], [f'cannot read sibling configuration in pyproject.toml: {err}']
    raw = data.get('tool', {}).get('clacoto', {}).get('docs', {}).get('siblings', [])
    if raw in (None, []):
        return [], []
    if not isinstance(raw, list):
        return [], ['tool.clacoto.docs.siblings must be a list of tables']
    entries = []
    errors = []
    for index, item in enumerate(raw, 1):
        if not isinstance(item, dict):
            errors.append(f'sibling entry {index} must be a table')
            continue
        name = str(item.get('name') or '').strip()
        if not name or '/' in name or name.startswith('.'):
            errors.append(f'sibling entry {index} has no valid name')
            continue
        path_value = str(item.get('path') or '').strip()
        checkout = None
        checkout_path = ''
        if path_value:
            candidate = Path(path_value).expanduser()
            if not candidate.is_absolute():
                candidate = Path(repo_root) / candidate
            checkout_path = str(candidate.resolve())
            if candidate.is_dir():
                checkout = candidate.resolve()
        raw_prefixes = item.get('prefixes') or [name]
        if isinstance(raw_prefixes, str):
            raw_prefixes = [raw_prefixes]
        if not isinstance(raw_prefixes, list) or not all(
                isinstance(one, str) and one.strip() for one in raw_prefixes):
            errors.append(f'sibling entry {index} has invalid prefixes')
            continue
        prefixes = tuple(dict.fromkeys(one.strip() for one in raw_prefixes))
        url_value = str(item.get('url') or '').strip()
        github = None
        if url_value:
            cleaned = url_value.rstrip('/')
            if cleaned.endswith('.git'):
                cleaned = cleaned[:-4]
            found = re.match(r'^https?://github\.com/([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+)$',
                             cleaned)
            if found:
                github = (found.group(1), found.group(2))
            else:
                errors.append(f'sibling entry {index} has invalid url')
                continue
        entries.append({
            'name': name, 'path': checkout_path, 'checkout': checkout,
            'prefixes': prefixes, 'github': github, 'url_given': bool(url_value),
        })
    return entries, errors


def _docs_lint_sibling_match_url(entries: list, owner: str, repo: str) -> list:
    """Sibling entries whose configured name or GitHub URL names this repository."""
    out = []
    for entry in entries:
        if entry['url_given']:
            if entry['github'] and tuple(one.lower() for one in entry['github']) == (
                    owner.lower(), repo.lower()):
                out.append(entry)
        elif entry['name'].lower() == repo.lower():
            out.append(entry)
    return out


def _docs_lint_sibling_match_prefix(entries: list, prefix: str) -> list:
    """Sibling entries that declare this path prefix."""
    return [entry for entry in entries
            if prefix == entry['name'] or prefix in entry['prefixes']]


def _docs_lint_sibling_target(entry: dict, prefix: str, ref: str) -> str:
    """The checkout-relative page path for an explicit repository-prefixed reference."""
    if prefix and prefix == entry['name'] and ref.startswith(prefix + '/'):
        return ref[len(prefix) + 1:]
    return ref


def _docs_lint_sibling_anchor_from(tail: str) -> str:
    """The anchor in the text directly after a sibling page reference, empty when absent."""
    text = tail.lstrip('`)]>,;: ')
    if text.startswith('#'):
        found = re.match(r'#([A-Za-z0-9_-]+)', text)
        return found.group(1) if found else ''
    if text.startswith('?'):
        query = text.split(')', 1)[0].split(']', 1)[0]
        if '#' in query:
            found = re.match(r'#([A-Za-z0-9_-]+)', query.split('#', 1)[1])
            return found.group(1) if found else ''
    return ''


def _docs_lint_sibling_sections(tail: str) -> list:
    """The § section numbers in the text after a sibling page reference, range expanded."""
    out = []
    for found in DOCS_LINT_SIBLING_SECTION_RE.finditer(tail):
        first = found.group(1)
        out.append(first)
        last = found.group(2)
        if last and '.' not in first and last.isdigit():
            low, high = int(first), int(last)
            if 0 < low < high and high - low <= 50:
                out.extend(str(number) for number in range(low + 1, high + 1))
    return out


def _docs_lint_sibling_findings(record: dict, repo_root: Path, siblings: list,
                                caches: dict) -> list:
    """Check page links into configured sibling repositories against their local checkouts."""
    out = []
    path = record['path']
    entries = [entry for entry in siblings
               if not (entry['checkout']
                       and entry['checkout'].resolve() == repo_root.resolve())]
    if not entries:
        return out
    anchors_cache = caches.setdefault('anchors', {})
    sections_cache = caches.setdefault('sections', {})
    for number, line in _docs_lint_prose_lines(record['page']['body']):
        refs = []
        for found in DOCS_LINT_SIBLING_URL_RE.finditer(line):
            refs.append({
                'start': found.start(), 'end': found.end(), 'type': 'url',
                'owner': found.group(1), 'repo': found.group(2), 'rel': found.group(3),
                'token': found.group(0),
            })
        masked = DOCS_LINT_SIBLING_URL_RE.sub(
            lambda one: ' ' * len(one.group(0)), line)
        for found in DOCS_LINT_SIBLING_PATH_RE.finditer(masked):
            ref = found.group(1)
            prefix = ''
            if not ref.startswith('docs/'):
                prefix = ref.split('/', 1)[0]
                if not _docs_lint_sibling_match_prefix(entries, prefix):
                    continue
            elif (repo_root / ref).is_file():
                continue
            refs.append({
                'start': found.start(), 'end': found.end(), 'type': 'path',
                'ref': ref, 'prefix': prefix, 'rel': ref, 'token': ref,
            })
        refs.sort(key=lambda one: one['start'])
        for index, ref in enumerate(refs):
            limit = refs[index + 1]['start'] if index + 1 < len(refs) else len(line)
            tail = line[ref['end']:limit]
            anchor = _docs_lint_sibling_anchor_from(tail)
            sections = _docs_lint_sibling_sections(tail)
            if ref['type'] == 'url':
                matches = _docs_lint_sibling_match_url(entries, ref['owner'], ref['repo'])
                if not matches:
                    continue
                prefix = ''
            elif ref['prefix']:
                matches = _docs_lint_sibling_match_prefix(entries, ref['prefix'])
                if not matches:
                    continue
                prefix = ref['prefix']
            else:
                matches = [entry for entry in entries
                           if entry['checkout'] and (entry['checkout'] / ref['rel']).is_file()]
                if len(matches) > 1:
                    out.append(_docs_lint_row(
                        path, number, 'sibling_unchecked', DOCS_LINT_LOOK,
                        f'not checked: page `{ref["rel"]}` exists in more than one '
                        f'configured sibling checkout',
                        'use a repository prefix for this link or configure one owner'))
                    continue
                if not matches:
                    missing = [entry for entry in entries if not entry['checkout']]
                    for entry in missing:
                        out.append(_docs_lint_row(
                            path, number, 'sibling_unchecked', DOCS_LINT_LOOK,
                            f'not checked: no local checkout of `{entry["name"]}` '
                            f'for `{ref["rel"]}`',
                            'configure `path` under [[tool.clacoto.docs.siblings]] in '
                            'pyproject.toml; the check never uses the network'))
                    if not missing:
                        out.append(_docs_lint_row(
                            path, number, 'sibling_unchecked', DOCS_LINT_LOOK,
                            f'not checked: bare page `{ref["rel"]}` is neither local nor '
                            f'in a configured sibling checkout',
                            'use a repository prefix or fix the local page path'))
                    continue
                prefix = ''
            if len(matches) > 1:
                out.append(_docs_lint_row(
                    path, number, 'sibling_unchecked', DOCS_LINT_LOOK,
                    f'not checked: `{ref["token"]}` matches more than one configured '
                    f'sibling repository',
                    'name one repository with its unique prefix or URL'))
                continue
            entry = matches[0]
            if entry['checkout'] is None:
                where = f' at {entry["path"]}' if entry['path'] else ''
                out.append(_docs_lint_row(
                    path, number, 'sibling_unchecked', DOCS_LINT_LOOK,
                    f'not checked: no local checkout of `{entry["name"]}`{where} '
                    f'for `{ref["token"]}`',
                    'configure `path` under [[tool.clacoto.docs.siblings]] in '
                    'pyproject.toml; the check never uses the network'))
                continue
            target_rel = ref['rel'] if ref['type'] == 'url' else _docs_lint_sibling_target(
                entry, prefix, ref['rel'])
            target = entry['checkout'] / target_rel
            if not target.is_file():
                out.append(_docs_lint_row(
                    path, number, 'sibling_link', DOCS_LINT_STOP,
                    f'sibling page `{target_rel}` does not exist in the '
                    f'`{entry["name"]}` checkout ({entry["path"]})',
                    'fix the link or the sibling checkout configuration in pyproject.toml'))
                continue
            target_anchors = anchors_cache.get(target)
            target_sections = sections_cache.get(target)
            if target_anchors is None or target_sections is None:
                try:
                    target_text = target.read_text(encoding='utf-8')
                except OSError as err:
                    out.append(_docs_lint_row(
                        path, number, 'sibling_link', DOCS_LINT_STOP,
                        f'cannot read sibling page `{target_rel}`: {err}',
                        'fix the permissions or the sibling checkout configuration'))
                    continue
                target_anchors = _docs_lint_anchors(target_text)
                target_sections = {one['number'] for one in docs_page_parse(
                    target_text)['sections'] if one['number']}
                anchors_cache[target] = target_anchors
                sections_cache[target] = target_sections
            if anchor and anchor not in target_anchors:
                out.append(_docs_lint_row(
                    path, number, 'sibling_anchor', DOCS_LINT_STOP,
                    f'anchor `#{anchor}` is not a heading in sibling page `{target_rel}`',
                    'point the anchor at a heading that exists in the sibling page'))
            for section in sections:
                if section not in target_sections:
                    out.append(_docs_lint_row(
                        path, number, 'sibling_anchor', DOCS_LINT_STOP,
                        f'section § {section} does not exist in sibling page `{target_rel}`',
                        'point the § reference at a section that exists in the sibling page'))
    return out


def _docs_lint_command_candidates(record: dict) -> list:
    out = []
    for code in record['page']['code']:
        out.append((code['line'], str(code['text'])))
    for number, line in _docs_lint_prose_lines(record['page']['body']):
        for span in DOCS_LINT_INLINE_RE.findall(line):
            out.append((number, span))
    return out


def _docs_lint_commands_in_text(text: str) -> list:
    out = []
    for raw in re.split(r'\s*(?:&&|\|\||;|\|)\s*', str(text)):
        part = raw.strip()
        if part.startswith('#') or not part:
            continue
        if ' #' in part:
            part = part.split(' #', 1)[0].strip()
        if part.startswith('$ '):
            part = part[2:].strip()
        try:
            tokens = shlex.split(part, posix=True)
        except ValueError:
            tokens = part.split()
        index = 0
        while index < len(tokens) and re.match(r'^[A-Za-z_][A-Za-z0-9_]*=', tokens[index]):
            index += 1
        if index < len(tokens) and tokens[index] == 'env':
            index += 1
            while index < len(tokens) and re.match(r'^[A-Za-z_][A-Za-z0-9_]*=', tokens[index]):
                index += 1
        if index >= len(tokens):
            continue
        head = tokens[index]
        base = os.path.basename(head)
        if base == 'cct':
            if index + 1 >= len(tokens):
                continue
            module = tokens[index + 1]
            if module.startswith('-') or module in DOCS_LINT_CCT_BUILTINS:
                continue
            out.append(('cct', module, tokens[index + 2:]))
        elif base.startswith('python') or base in ('$P', '$PY', '$PYTHON'):
            try:
                dash_m = tokens.index('-m', index + 1)
            except ValueError:
                continue
            if dash_m + 1 >= len(tokens):
                continue
            out.append(('python', tokens[dash_m + 1], tokens[dash_m + 2:]))
    return out


def _docs_lint_command_findings(record: dict, repo_root: Path, index: dict) -> list:
    out = []
    for number, text in _docs_lint_command_candidates(record):
        for kind, module, options in _docs_lint_commands_in_text(text):
            if not _docs_lint_command_module_ok(module):
                continue
            found = _docs_lint_module_lookup(module, kind, index)
            if kind == 'python' and not found and not _docs_lint_python_must_exist(module, index):
                continue
            if not found:
                out.append(_docs_lint_row(
                    record['path'], number, 'command', DOCS_LINT_STOP,
                    f'module `{module}` does not exist in the project, layer, clacoto_tools '
                    'or installed extensions',
                    'fix the command or add the module'))
                continue
            wanted = []
            for token in options:
                if token == '--':
                    break
                if not token.startswith('--'):
                    continue
                option = token.split('=', 1)[0]
                if DOCS_LINT_LONG_OPTION_RE.match(option):
                    wanted.append(option)
            if not wanted:
                continue
            known = []
            readable = True
            for path in found:
                got = _docs_lint_module_options(path, index['options'])
                if got is None:
                    readable = False
                    break
                known.extend(got)
            if not readable:
                continue
            known_set = set(known)
            for option in wanted:
                if option not in known_set:
                    out.append(_docs_lint_row(
                        record['path'], number, 'command', DOCS_LINT_STOP,
                        f'option `{option}` is not known to module `{module}`',
                        'use an option declared by the module argparse'))
    return out


def _docs_lint_module_names(rel: str) -> list:
    rel = rel.replace('\\', '/')
    if rel.endswith('.py'):
        rel = rel[:-3]
    if rel.startswith('src/'):
        rel = rel[4:]
    if rel.startswith('clacoto-tools/'):
        rel = rel[len('clacoto-tools/'):]
    if rel.endswith('/__init__'):
        rel = rel[:-len('/__init__')]
    if not rel or rel == '__init__':
        return []
    return [rel.replace('/', '.')]


def _docs_lint_project_tool_aliases(repo_root: Path) -> dict:
    """The project's static old-name table: `.clacoto/.../clacoto_resolve.py`."""
    aliases = {}
    try:
        from clacoto.project.project_files import (PROJECT_TOOLS_RESOLVE_FILE,
                                                   project_files_declaration)
        path = project_files_declaration(repo_root, PROJECT_TOOLS_RESOLVE_FILE)
        source = path.read_text(encoding='utf-8')
    except Exception:  # noqa: BLE001 — no project resolver means no project aliases
        return aliases
    try:
        tree = ast.parse(source)
    except (SyntaxError, ValueError):
        return aliases
    for node in tree.body:
        if not isinstance(node, ast.Assign) or not isinstance(node.value, ast.Dict):
            continue
        names = [one.id for one in node.targets if isinstance(one, ast.Name)]
        if not any('RENAMED' in name or 'ALIAS' in name for name in names):
            continue
        for key, value in zip(node.value.keys, node.value.values):
            if isinstance(key, ast.Constant) and isinstance(key.value, str) \
                    and isinstance(value, ast.Constant) and isinstance(value.value, str):
                aliases[key.value.replace('-', '_')] = value.value.replace('-', '_')
    return aliases


def _docs_lint_module_index(repo_root: Path) -> dict:
    exact = {}
    cct_names = {}
    short = {}
    tops = set()
    roots = []
    try:
        from clacoto.project.project import clacoto_tool_dirs
        roots.extend((Path(one), Path(one)) for one in clacoto_tool_dirs(repo_root))
    except Exception:  # noqa: BLE001 — project tool discovery is an enhancement
        pass
    roots.append((repo_root, repo_root))
    layer_root = Path(TOOL_CATALOG_ROOT).resolve()
    if layer_root.is_dir():
        roots.append((layer_root, layer_root))
    try:
        from clacoto.tool_.tool_find_roots import tool_find_roots_extension_rows
        for base, _name in tool_find_roots_extension_rows():
            spot = Path(base)
            if spot.is_dir():
                roots.append((spot, spot))
    except Exception:  # noqa: BLE001 — extension discovery is failure-soft
        pass
    seen = set()
    for _base, walk_root in roots:
        if not walk_root or not walk_root.is_dir():
            continue
        try:
            files = file_walk(walk_root, ('.py',), prune=_prune_branch)
        except Exception:  # noqa: BLE001 — unreadable root is skipped, not a crash
            continue
        for path in files:
            if not path.is_file():
                continue
            real = path.resolve()
            try:
                rel = path.relative_to(walk_root).as_posix()
            except ValueError:
                continue
            for module in _docs_lint_module_names(rel):
                key = (module, str(real), str(walk_root))
                if key in seen:
                    continue
                seen.add(key)
                exact.setdefault(module, set()).add(real)
                cct_names.setdefault(module, set()).add(real)
                if module.startswith('clacoto.'):
                    cct_names.setdefault(module[len('clacoto.'):], set()).add(real)
                if module.startswith('clacoto_tools.'):
                    cct_names.setdefault(module[len('clacoto_tools.'):], set()).add(real)
                last = module.rsplit('.', 1)[-1]
                short.setdefault(last, set()).add(real)
                if last.endswith('_'):
                    short.setdefault(last.rstrip('_'), set()).add(real)
                tops.add(module.split('.', 1)[0])
    return {'exact': exact, 'cct': cct_names, 'short': short, 'tops': tops, 'options': {},
            'aliases': _docs_lint_project_tool_aliases(repo_root)}


def _docs_lint_command_module_ok(module: str) -> bool:
    text = str(module)
    if not text or any(char in text for char in '<>{}[]\u2026'):
        return False
    if text.startswith('.') or text.endswith('.'):
        return False
    return bool(re.match(r'^[A-Za-z_][A-Za-z0-9_.-]*$', text))


def _docs_lint_module_alias(module: str) -> str:
    try:
        from clacoto.clacoto.clacoto_alias_path import clacoto_alias_path_target
        return clacoto_alias_path_target(module) or ''
    except Exception:  # noqa: BLE001 — alias resolution is an enhancement, not a wall
        return ''


def _docs_lint_module_lookup(module: str, kind: str, index: dict) -> list:
    module = str(module)
    found = []
    if kind == 'python':
        found = sorted(index['exact'].get(module, set()))
    else:
        flat = module.replace('-', '_')
        found = sorted(index['cct'].get(module, set()))
        if not found:
            found = sorted(index['short'].get(flat, set()))
        if not found:
            alias = index.get('aliases', {}).get(flat, '')
            if alias:
                found = sorted(index['cct'].get(alias, set()))
                if not found:
                    found = sorted(index['short'].get(alias.replace('-', '_'), set()))
    if found:
        return found
    target = _docs_lint_module_alias(module)
    if target:
        if kind == 'python':
            return sorted(index['exact'].get(target, set()))
        found = sorted(index['cct'].get(target, set()))
        if found:
            return found
        return sorted(index['short'].get(target.rsplit('.', 1)[-1], set()))
    return []


def _docs_lint_python_must_exist(module: str, index: dict) -> bool:
    if module in index['exact']:
        return True
    if module.startswith(('clacoto.', 'clacoto_tools.')):
        return True
    top = module.split('.', 1)[0]
    return top in index['tops']


def _docs_lint_module_options(path: Path, cache: dict = None):
    key = str(path)
    if cache is not None and key in cache:
        return cache[key]
    try:
        source = Path(path).read_text(encoding='utf-8')
    except OSError:
        if cache is not None:
            cache[key] = None
        return None
    if not any(marker in source for marker in ('ArgumentParser', 'add_argument', 'add_parser')):
        if cache is not None:
            cache[key] = None
        return None
    try:
        tree = ast.parse(source)
    except (SyntaxError, ValueError):
        if cache is not None:
            cache[key] = None
        return None
    options = set()
    parser_seen = False
    add_help = True
    add_argument_seen = False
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
        elif attr == 'add_argument':
            add_argument_seen = True
            for arg in node.args:
                if isinstance(arg, ast.Constant) and isinstance(arg.value, str) \
                        and arg.value.startswith('-'):
                    options.add(arg.value)
    if not parser_seen and not add_argument_seen:
        if cache is not None:
            cache[key] = None
        return None
    if parser_seen and add_help:
        options.add('--help')
    if cache is not None:
        cache[key] = options
    return options


def _docs_lint_normal_search(phrase: str) -> str:
    text = DOCS_LINT_SEARCH_NORMAL_RE.sub(' ', str(phrase).strip().lower())
    return text.strip('.,;:')


def _docs_lint_duplicate_search_rows(records: list) -> list:
    owners = {}
    for record in records:
        for phrase in record['page']['search']:
            key = _docs_lint_normal_search(phrase)
            if key:
                owners.setdefault(key, []).append((record, phrase))
    out = []
    for key, rows in sorted(owners.items()):
        pages = []
        for record, phrase in rows:
            if record['path'] not in pages:
                pages.append(record['path'])
        if len(pages) < 2:
            continue
        for record, phrase in rows:
            others = [one for one in pages if one != record['path']]
            if not others:
                continue
            other_names = ', '.join(one.relative_to(record['docs_root']).as_posix()
                                    if one.is_relative_to(record['docs_root']) else one.name
                                    for one in others)
            out.append(_docs_lint_row(
                record['path'], _docs_lint_search_line(record), 'search_duplicate',
                DOCS_LINT_STOP,
                f"Search phrase {phrase!r} is also on {other_names}",
                'keep a Search phrase on one page; link from the other'))
    return out


def _docs_lint_search_rank_rows(target_records: list, repo_root: Path) -> list:
    """The search_rank rule: every page is in the first three docs results for each phrase."""
    from clacoto.tool_.tool_find import _tool_find_prepare
    from clacoto.tool_.tool_find_docs import _tool_find_docs_bases, tool_find_docs
    docs_roots = _docs_lint_docs_roots(repo_root)
    if not docs_roots:
        return []
    rows = []
    for root in docs_roots:
        if root.parent.name == 'clacoto-tools':
            package = 'clacoto-tools'
        elif (root.parent / 'src' / 'clacoto').is_dir():
            package = 'clacoto'
        else:
            package = repo_root.name
        rows.append({'package': package, 'root': root, 'source': 'project', 'project': True})
    bases = _tool_find_docs_bases(rows)
    prepared = _tool_find_prepare(bases, tests=False)
    out = []
    for record in target_records:
        if record['rel'] == 'readme.md':
            continue
        phrases = record['page']['search']
        if not phrases:
            continue
        own = str(record['path'].resolve())
        for phrase in phrases:
            found = tool_find_docs(phrase, limit=3, roots=rows, bases=bases,
                                   sections=False, prepared=prepared)
            if any(str(Path(hit.get('path') or '').resolve()) == own for hit in found):
                continue
            out.append(_docs_lint_row(
                record['path'], _docs_lint_search_line(record), 'search_rank',
                DOCS_LINT_STOP,
                f"Search phrase {phrase!r} is not in the first three docs search results for this page",
                'use a phrase that matches this page title, explanation, headings or Search line'))
    return out


def _docs_lint_prose_tokens(records: list) -> dict:
    result = {}
    for record in records:
        if _docs_lint_generated_page(record['page']):
            continue
        words = []
        lines = []
        body = DOCS_LINT_GENERATED_BLOCK_RE.sub(
            lambda one: '\n' * one.group(0).count('\n'), record['page']['body'])
        for number, line in _docs_lint_prose_lines(body):
            text = _docs_lint_no_code(line)
            text = re.sub(r'\]\([^)]*\)', ']', text)
            stripped = text.strip()
            apart = stripped.startswith(('|', '#'))
            pieces = stripped.strip('|').split('|') if stripped.startswith('|') else [text]
            for piece in pieces:
                for match in DOCS_LINT_WORD_RE.finditer(piece):
                    words.append(match.group(0).lower())
                    lines.append(number)
                if apart:           # a heading or a table cell ends here: a copied run never crosses it
                    words.append(f'|{record["rel"]}:{len(words)}')
                    lines.append(number)
        result[record['path']] = (record, words, lines)
    return result


def _docs_lint_duplicate_text_rows(records: list, tokenized: dict = None) -> list:
    if tokenized is None:
        tokenized = _docs_lint_prose_tokens(records)
    seen = {}
    pair_matches = {}
    for path in sorted(tokenized, key=str):
        record, words, lines = tokenized[path]
        for start in range(len(words) - 11):
            window = tuple(words[start:start + 12])
            previous = seen.get(window)
            if previous:
                for other_path, (other_start, other_line) in previous.items():
                    if other_path == path:
                        continue
                    key = (path, other_path)
                    pair_matches.setdefault(key, []).append(
                        (start, other_start, lines[start], other_line, window))
            previous = seen.setdefault(window, {})
            previous.setdefault(path, (start, lines[start]))
    by_path = {record['path']: record for record, _w, _l in tokenized.values()}
    out = []
    for (current_path, other_path), matches in sorted(pair_matches.items(), key=lambda kv: (str(kv[0][0]), str(kv[0][1]))):
        current = by_path[current_path]
        other = by_path[other_path]
        matches.sort(key=lambda one: one[0])
        runs = []
        run = None
        for match in matches:
            start, other_start, line, other_line, window = match
            if run is not None and start == run['end'] + 1 and other_start == run['other_end'] + 1:
                run['end'] = start
                run['other_end'] = other_start
            else:
                run = {'start': start, 'end': start, 'other_start': other_start,
                       'other_end': other_start, 'line': line, 'other_line': other_line,
                       'window': window}
                runs.append(run)
        for run in runs:
            snippet = ' '.join(run['window'])
            current_rel = current['rel']
            other_rel = other['rel']
            out.append(_docs_lint_row(
                current_path, run['line'], 'duplicate_text', DOCS_LINT_STOP,
                f'12-word run copied from {other_rel}:{run["other_line"]}: "{snippet}"',
                'keep the text on one page and link from the other'))
            out.append(_docs_lint_row(
                other_path, run['other_line'], 'duplicate_text', DOCS_LINT_STOP,
                f'12-word run copied on {current_rel}:{run["line"]}: "{snippet}"',
                'keep the text on one page and link from the other'))
    return out


def _docs_lint_rare_word_rows(records: list, tokenized: dict = None) -> list:
    if tokenized is None:
        tokenized = _docs_lint_prose_tokens(records)
    pages = []
    for path in sorted(tokenized, key=str):
        record, words, _lines = tokenized[path]
        pages.append((record, set(one for one in words if DOCS_LINT_RARE_RE.fullmatch(one))))
    count = len(pages)
    if count < 2:
        return []
    frequency = {}
    for _record, words in pages:
        for word in words:
            frequency[word] = frequency.get(word, 0) + 1
    limit = max(2, min(5, count // 20))
    rare = {word for word, df in frequency.items() if df <= limit}
    inverted = {}
    for index, (_record, words) in enumerate(pages):
        for word in words & rare:
            inverted.setdefault(word, []).append(index)
    pairs = {}
    for word, indexes in inverted.items():
        if len(indexes) < 2:
            continue
        weight = 1.0 / len(indexes)
        for left in range(len(indexes)):
            for right in range(left + 1, len(indexes)):
                key = (indexes[left], indexes[right])
                entry = pairs.setdefault(key, {'count': 0, 'weight': 0.0, 'words': []})
                entry['count'] += 1
                entry['weight'] += weight
                entry['words'].append((word, weight))
    out = []
    for (left, right), entry in sorted(pairs.items()):
        if entry['count'] < 8 or entry['weight'] < 3.0:
            continue
        left_record = pages[left][0]
        right_record = pages[right][0]
        words = ', '.join(word for word, _weight in sorted(
            entry['words'], key=lambda one: (-one[1], one[0]))[:6])
        out.append(_docs_lint_row(
            left_record['path'], 1, 'rare_words', DOCS_LINT_LOOK,
            f'many shared rare words with {right_record["rel"]}: {words}',
            'two pages with the same rare vocabulary are probably copies; link one from the other'))
        out.append(_docs_lint_row(
            right_record['path'], 1, 'rare_words', DOCS_LINT_LOOK,
            f'many shared rare words with {left_record["rel"]}: {words}',
            'two pages with the same rare vocabulary are probably copies; link one from the other'))
    return out


def _docs_lint_raw_allows(record: dict) -> list:
    out = []
    for number, line in _docs_lint_prose_lines(record['page']['body']):
        text = _docs_lint_no_code(line)
        for match in DOCS_LINT_ALLOW_ANY_RE.finditer(text):
            content = match.group(1).strip()
            parsed = DOCS_LINT_ALLOW_CONTENT_RE.match(content)
            if parsed and parsed.group(2).strip():
                out.append((number, parsed.group(1), parsed.group(2).strip(), True))
            else:
                out.append((number, '', '', False))
    return out


def _docs_lint_rule_matches(rule: str, kind: str) -> bool:
    return kind in DOCS_LINT_ALLOW_ALIASES.get(rule, (rule,))


def _docs_lint_apply_allows(rows: list, target_records: list) -> tuple:
    exceptions = 0
    keep = []
    by_file = {}
    for row in rows:
        by_file.setdefault(row['file'], []).append(row)
    handled = set()
    for record in target_records:
        path_text = str(record['path'])
        if path_text in handled:
            continue
        handled.add(path_text)
        page_rows = by_file.get(path_text, [])
        out_page = []
        markers = _docs_lint_raw_allows(record)
        for number, rule, why, valid in markers:
            if not valid:
                out_page.append(_docs_lint_row(
                    record['path'], number, 'allow', DOCS_LINT_STOP,
                    'exception has no rule or no reason',
                    'write `<!-- docs_lint: allow <rule> - <why> -->`'))
                continue
            exceptions += 1
            matching = [row for row in page_rows
                        if _docs_lint_rule_matches(rule, row['kind'])]
            if matching:
                page_rows = [row for row in page_rows if row not in matching]
            else:
                out_page.append(_docs_lint_row(
                    record['path'], number, 'allow', DOCS_LINT_STOP,
                    f'exception for rule `{rule}` silences nothing on this page',
                    'remove the stale exception or fix the finding it was meant for'))
        keep.extend(page_rows)
        keep.extend(out_page)
    keep.extend([row for row in rows if row['file'] not in handled])
    return keep, exceptions


def _docs_lint_main(argv: list) -> int:
    parser = argparse.ArgumentParser(
        description='Check documentation pages against docs/rule/pattern_docs.md and '
                    'docs/rule/pattern_docs_tie.md.')
    parser.add_argument('root', nargs='?', help='file, folder or repository root')
    parser.add_argument('--new', nargs=2, metavar=('FOLDER', 'NAME'),
                        help='create a page template with every required part of the folder')
    parser.add_argument('--sync', metavar='PAGE', help='write the fingerprint block of a tool page')
    parser.add_argument('--unchanged', default='', metavar='WHY',
                        help='reason a tool changed while its page did not')
    parser.add_argument('--verified', action='store_true',
                        help='clear the unverified mark from the page tool rows')
    parser.add_argument('--full', action='store_true',
                        help='list look findings too, not only stops')
    parser.add_argument('--json', action='store_true')
    args = parser.parse_args(argv)
    if args.new:
        try:
            spot = docs_lint_new(args.new[0], args.new[1], args.root or '.')
        except ValueError as err:
            print(f'error: {err}', file=sys.stderr)
            return 2
        print(spot)
        return 0
    if args.sync:
        result = docs_lint_sync(args.sync, unchanged=args.unchanged, verified=args.verified)
        if 'pages' in result:
            for one in result['pages']:
                if one.get('ok'):
                    print(f"synced {one['rel']}: {one['unverified']} unverified pairs"
                          + (' (journaled)' if one.get('journaled') else ''))
                else:
                    print(f"skipped {one['rel']}: {one.get('error', 'sync failed')}")
            print(f"pages: {result['total']}, written: {result['written']}, "
                  f"unverified: {result['unverified']}, skipped: {result['skipped']}")
            if args.json:
                print(json.dumps(result, ensure_ascii=False, indent=2))
            return 0 if result.get('ok') else 1
        if not result.get('ok'):
            print(f"error: {result.get('error', 'sync failed')}", file=sys.stderr)
            return 2 if 'no such page' in str(result.get('error', '')) else 1
        if args.json:
            print(json.dumps(result, ensure_ascii=False, indent=2))
        else:
            print(f"synced {result['rel']}: {result['unverified']} unverified pairs"
                  + (' (journaled)' if result.get('journaled') else ''))
        return 0
    if not args.root:
        parser.error('root is required unless --new or --sync is used')
    try:
        report = docs_lint_report(args.root)
    except RuntimeError as err:
        print(f'error: {err}', file=sys.stderr)
        return 2
    found = report['findings']
    got = [one for one in found if args.full or one['level'] == DOCS_LINT_STOP]
    if args.json:
        print(json.dumps(got, ensure_ascii=False, indent=2))
    else:
        print(docs_lint_format(found, args.full, report))
    return 1 if any(one['level'] == DOCS_LINT_STOP for one in found) else 0


if __name__ == '__main__':
    raise SystemExit(_docs_lint_main(sys.argv[1:]))
