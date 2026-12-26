"""
Generated docs blocks — markdown blocks whose content is rendered from the code around them.

Search: docs blocks, generated marker, docs drift, regenerate docs, table from code
Documentation: docs_blocks

A block is a pair of HTML comments around the rendered content:

    <!-- generated:NAME -->
    ...rendered content...
    <!-- /generated:NAME -->

The engine keeps a registry of (file, name, renderer) triples. `docs_blocks_regenerate`
writes the registered blocks in place; `docs_blocks_drift` reports what a regeneration would
change — a drifted block is a doc that lies about the code it describes. Renderers walk the
tree with `ast` and `os` only and never import the code they describe, so a docs run cannot
be broken by the code it reads. A project registers its blocks by passing its own registry to
the two functions above or by appending to `DOCS_BLOCKS`; the public renderers cover the two
common tables — a tools inventory and a docs contents table.

CLI:

    python -m clacoto.docs_.docs_blocks --docs      # regenerate the registered blocks in place
    python -m clacoto.docs_.docs_blocks --check     # drift findings; exit 1 when any
    python -m clacoto.docs_.docs_blocks             # list the registry
    python -m clacoto.docs_.docs_blocks --root DIR  # the tree to work on (default: cwd)
    python -m clacoto.docs_.docs_blocks --docs --only docs/readme.md  # just these registered files
"""
import argparse
import ast
import os
import re
import sys
from collections import Counter
from pathlib import Path

from clacoto.docs_.docs_about import (DOCS_ABOUT_PAGE, _about_hook_module,
                                      docs_about_entry_points, docs_about_extensions,
                                      docs_about_glance, docs_about_hooks,
                                      docs_about_namespaces, docs_about_package_count,
                                      docs_about_packaged_sync)
from clacoto.docs_.docs_paths import (CLACOTO_DOCS_DIR, CLACOTO_TOOLS_DOCS_DIR,
                                      docs_paths_page_home)
from clacoto.docs_.docs_page import DOCS_PAGE_FOLDERS, docs_page

# ⚠ The command the findings name: a doc that drifted is fixed by running it, not by hand.
DOCS_BLOCKS_REGENERATE = 'python -m clacoto.docs_.docs_blocks --docs'

# Strictness levels of a finding — the same words the precheck uses.
DOCS_BLOCKS_LEVEL_STOP = 'stop'
DOCS_BLOCKS_LEVEL_LOOK = 'look'
# The file that marks a tree as the layer itself: only there do the registered blocks apply.
DOCS_BLOCKS_LAYER_MARK = 'src/clacoto/docs_/docs_blocks.py'

# The prose docs that state a hand-typed number the tree can answer: the package count.
# A typed figure drifts the moment a package is added; `docs_blocks_prose_numbers` checks it.
DOCS_BLOCKS_NUMBER_FILES = ('README.md', 'docs/guide/clacoto.md')
DOCS_BLOCKS_PROSE_NUMBER = re.compile(r'the (\d+) packages\b')


# --- The block contract ---

def docs_blocks_begin(name: str) -> str:
    """The opening marker line of a named block.

    Search: block start marker, generated block opening, docs block begin tag
    """
    return f'<!-- generated:{name} -->'


def docs_blocks_end(name: str) -> str:
    """The closing marker line of a named block.

    Search: block end marker, generated block closing, docs block end tag
    """
    return f'<!-- /generated:{name} -->'


def docs_blocks_block(name: str, body: str) -> str:
    """A whole block: the two markers around the body, each marker on its own line.

    Search: wrap body in markers, build a docs block, marker pair around content
    """
    return f'{docs_blocks_begin(name)}\n{body.strip(chr(10))}\n{docs_blocks_end(name)}'


def docs_blocks_replace(text: str, name: str, body: str) -> str:
    """The text with the named block's content replaced; the markers absent, the block is appended.

    Search: replace block content, insert generated block, swap docs block body

    Everything outside the two markers survives byte for byte, so a file with prose around
    the block keeps its prose. Four shapes are handled: both markers present (the first block
    of the name is replaced), a dangling opening marker (everything from it is cut, a fresh
    block appended), a dangling closing marker (the block is put in its place), no markers at
    all (the block is appended). Never raises — a missing marker is a finding, not a crash.
    """
    begin = docs_blocks_begin(name)
    end = docs_blocks_end(name)
    block = docs_blocks_block(name, body)
    if begin in text and end in text:
        start = text.index(begin)
        stop = text.index(end, start) + len(end)
        return text[:start] + block + text[stop:]
    if begin in text:
        return text[:text.index(begin)].rstrip() + '\n\n' + block + '\n'
    if end in text:
        return text[:text.index(end)] + block + '\n'
    head = text.rstrip() + '\n\n' if text.strip() else ''
    return head + block + '\n'


# --- The renderers ---

def docs_blocks_tools_table(tools_dir) -> str:
    """A package/module/first-docstring-line table over a tools directory.

    Search: tools inventory table, package module docstring table, list a tools directory

    Every subdirectory of `tools_dir` is one package; every `.py` under it is a row — test
    modules (`*_test.py`, `test_*.py`, `conftest.py`) are left out, and a package whose
    `__init__.py` carries a docstring shows that line. The directory is walked with `os`
    only; nothing is imported. A missing or empty directory renders a single note row.
    """
    tools = Path(tools_dir)
    rows = []
    if tools.is_dir():
        packages = sorted((p for p in tools.iterdir() if p.is_dir() and not p.name.startswith('.')),
                          key=lambda p: p.name)
        for package in packages:
            modules = sorted(package.rglob('*.py'), key=lambda p: p.relative_to(tools).as_posix())
            for module in modules:
                if module.stem.endswith('_test') or module.stem.startswith('test_') or module.stem == 'conftest':
                    continue
                summary = _docs_blocks_summary(module)
                if module.name == '__init__.py' and not summary:
                    continue
                rel = module.relative_to(package).with_suffix('').as_posix()
                rows.append(f'| `{package.name}` | `{rel}` | {_docs_blocks_escape(summary)} |')
    if not rows:
        return '_(no tools found)_'
    return ('| Package | Module | What it does |\n|---------|--------|-------------|\n'
            + '\n'.join(rows))


def docs_blocks_hook_table(root) -> str:
    """The blocking hook table of `src/clacoto/hook_/claude_hook/`: one row per gate module.

    Search: hook gate table, hooks from the hook registry, hook inventory with tools

    The row's About is the first line of the module docstring; the Tools column comes from the
    `CLACOTO_HOOK_CHECKS` registry of `src/clacoto/clacoto/clacoto_hook.py`, read by parsing —
    the registry is data, never imported. Whether a module is a gate is read from its own
    `HOOK` card, not from its file name: the core hooks live directly under `claude_hook/`.
    A module without a card falls back to its registry row. The module name links to its doc
    page in `docs/tool/` when that page exists. A missing hook directory renders a note row.
    """
    root = Path(root)
    hook_dir = root / 'src' / 'clacoto' / 'hook_' / 'claude_hook'
    checks = _docs_blocks_hook_checks(root)
    rows = []
    if hook_dir.is_dir():
        hooks = sorted((p for p in hook_dir.glob('*.py')
                        if p.name != '__init__.py' and not p.stem.endswith('_test')),
                       key=lambda p: p.name)
        for hook in hooks:
            row = checks.get(f'src/clacoto/hook_/claude_hook/{hook.name}', {})
            if not _docs_blocks_is_gate(hook, row):
                continue
            tools = ', '.join(f'`{t}`' for t in row.get('tools', ()))
            page = (root / CLACOTO_DOCS_DIR / 'tool' / f'{hook.stem}.md').is_file()
            label = f'[`{hook.name}`](../tool/{hook.stem}.md)' if page else f'`{hook.name}`'
            rows.append(f'| {label} | {_docs_blocks_escape(tools)} | {_docs_blocks_escape(_docs_blocks_summary(hook))} |')
    if not rows:
        return '_(no hook modules found)_'
    return '| Hook | Answers for | About |\n|------|-------------|-------|\n' + '\n'.join(rows)


def docs_blocks_docs_toc(root) -> str:
    """The contents table of a repository's `docs/`, built from page heads.

    Search: docs contents table, table of contents from headings, list docs pages

    The four folders (`guide`, `rule`, `tool`, `reference`) each get a numbered heading and
    one table when they have pages; empty folders are skipped and the numbers stay
    consecutive. A row links the page, gives the title explanation (the part after the dash)
    and the main point on one line of at most 160 characters. A page without a head falls
    back to its first heading. Nothing is imported; a tree without a page folder renders
    one note row.
    Universal tool pages live in `clacoto-tools/docs/` and use the same renderer
    (`docs_blocks_tools_docs_toc`).
    """
    return _docs_blocks_folder_toc(root, CLACOTO_DOCS_DIR)


def docs_blocks_tools_docs_toc(root) -> str:
    """The contents table of `clacoto-tools/docs/`, in the same shape as the core page.

    Search: tools docs contents table, table of contents of universal tool pages, list tools docs pages

    The same numbered folders, page-head explanation and one-line main point are used for
    the universal tool pages.
    """
    return _docs_blocks_folder_toc(root, CLACOTO_TOOLS_DOCS_DIR)


def docs_blocks_pattern_entities(root) -> str:
    """The table of the kinds that have a pattern page, built from the pages themselves.

    Search: list of pattern entities, which patterns exist, table of pattern pages

    A page `pattern_<entity>.md` with a one-word entity is a kind; `pattern_<entity>_<topic>.md` is a
    part of one and gets no row. `pattern.md` describes the pattern itself, the first kind of the
    list. The last column names the lint the page itself mentions most among `code_lint`,
    `docs_lint` and `lekalo14`.
    """
    rows = []
    rules = Path(root) / CLACOTO_DOCS_DIR / 'rule'
    own = [rules / 'pattern.md'] if (rules / 'pattern.md').is_file() else []
    for page in own + sorted(rules.glob('pattern_*.md')):
        entity = page.stem.removeprefix('pattern_')
        if '_' in entity:
            continue
        parsed = docs_page(page)
        lints = Counter(re.findall(r'\b(?:code|docs)_lint\b|\blekalo14\b',
                                  page.read_text(encoding='utf-8')))
        lint = f'`{lints.most_common(1)[0][0]}`' if lints else '—'
        rows.append(f'| `{entity}` | [{page.name}]({page.name}) | '
                    f'{_docs_blocks_escape(_docs_blocks_one_line(parsed.get("summary") or ""))} | {lint} |')
    if not rows:
        return '_(no pattern pages found)_'
    return '| Entity | Page | Main point | Held by |\n|---|---|---|---|\n' + '\n'.join(rows)


def docs_blocks_api_names(root) -> str:
    """The frozen plugin-facing surface: the API level and every name an extension may import.

    Search: api names table, frozen public surface docs, api level from code

    Read by parsing `src/clacoto/clacoto/clacoto_api.py` — the declarations are data, never
    imported. The names list and the level move together (the precheck `api` check); this
    block keeps `docs/reference/api_names.md` honest about both. A missing module renders a note.
    """
    spot = Path(root) / 'src' / 'clacoto' / 'clacoto' / 'clacoto_api.py'
    decl = _docs_blocks_api_decl(spot)
    if decl is None:
        return '_(no clacoto_api.py declarations found)_'
    rows = [f'| `{one.split(":", 1)[1]}` | `{one.split(":", 1)[0]}` |'
            for one in decl['names'] if ':' in one]
    return (f'API level: **{decl["level"]}**.\n\n'
            '| Name | Address |\n|---|---|\n' + '\n'.join(rows))


# --- The registry and its driver ---

# The clacoto layer's blocks: the hook gate table and the docs contents table. A project adds
# its own rows here or passes its own list to `docs_blocks_regenerate`/`docs_blocks_drift`.
DOCS_BLOCKS = [
    (f'{CLACOTO_DOCS_DIR}/rule/pattern.md', 'pattern-entities', docs_blocks_pattern_entities),
    (f'{CLACOTO_DOCS_DIR}/reference/claude_hooks.md', 'hook-table', docs_blocks_hook_table),
    (f'{CLACOTO_DOCS_DIR}/readme.md', 'docs-toc', docs_blocks_docs_toc),
    (f'{CLACOTO_TOOLS_DOCS_DIR}/readme.md', 'docs-toc', docs_blocks_tools_docs_toc),
    (f'{CLACOTO_DOCS_DIR}/reference/api_names.md', 'api-names', docs_blocks_api_names),
    # The About page — its fact lists render from the code, its layout is hand-written.
    (f'{CLACOTO_DOCS_DIR}/reference/clacoto_about.html', 'about-glance', docs_about_glance),
    (f'{CLACOTO_DOCS_DIR}/reference/clacoto_about.html', 'about-namespaces', docs_about_namespaces),
    (f'{CLACOTO_DOCS_DIR}/reference/clacoto_about.html', 'about-hooks', docs_about_hooks),
    (f'{CLACOTO_DOCS_DIR}/reference/clacoto_about.html', 'about-entry-points', docs_about_entry_points),
    (f'{CLACOTO_DOCS_DIR}/reference/clacoto_about.html', 'about-extensions', docs_about_extensions),
]


def docs_blocks_layer_dir(base):
    """The tree whose `docs/` holds the registered blocks: the submodule first, the checkout after.

    Search: locate the docs tree, submodule or checkout docs dir, find the registered docs root

    A consumer project has the blocks under `.clacoto/core/docs`; a layer checkout has them
    under `docs/`. Only a tree that IS the layer qualifies (it carries this engine's own source):
    an extension or a project with its own `docs/readme.md` is not held to the layer's blocks.
    Returns `None` when no such tree exists — the caller then skips with a note instead of failing.
    """
    base = Path(base)
    for candidate in (base / '.clacoto' / 'core', base):
        docs = candidate / CLACOTO_DOCS_DIR
        if (docs.is_dir() and (candidate / DOCS_BLOCKS_LAYER_MARK).is_file()
                and any((candidate / rel).is_file() for rel, _, _ in DOCS_BLOCKS)):
            return candidate
    return None


def docs_blocks_drift(root, registry=None) -> list:
    """What a regeneration would change: missing files, missing markers, drifted content.

    Search: docs drift findings, check blocks against renderers, report stale generated docs

    One dict per finding — `where` (the file), `level` (`stop` for content, markers and a
    renderer that fails loudly, `look` for a missing file), `what` (the finding, naming the
    regenerate command). A file whose block matches its renderer is not reported; the function
    never raises on a missing file or a failed renderer.
    """
    root = Path(root)
    registry = _docs_blocks_registry(root) if registry is None else registry
    findings = []
    for rel, name, render in registry:
        path = root / rel
        where = rel.replace(os.sep, '/')
        if not path.is_file():
            findings.append({'where': where, 'level': DOCS_BLOCKS_LEVEL_LOOK,
                             'what': f'{rel} is missing — create it with `{DOCS_BLOCKS_REGENERATE}`'})
            continue
        text = path.read_text(encoding='utf-8')
        begin = docs_blocks_begin(name)
        end = docs_blocks_end(name)
        if begin not in text or end not in text:
            findings.append({'where': where, 'level': DOCS_BLOCKS_LEVEL_STOP,
                             'what': f'no `{name}` block in {rel} — insert it with `{DOCS_BLOCKS_REGENERATE}`'})
            continue
        start = text.index(begin) + len(begin)
        stop = text.index(end, start)
        try:
            body = render(root)
        except Exception as exc:  # noqa: BLE001 — a missing source is a loud stop, never 0 or a crash
            findings.append({'where': where, 'level': DOCS_BLOCKS_LEVEL_STOP,
                             'what': (f'block `{name}` in {rel} cannot render: {exc} — '
                                      f'fix the source and regenerate with `{DOCS_BLOCKS_REGENERATE}`')})
            continue
        if text[start:stop].strip('\n') != body.strip('\n'):
            findings.append({'where': where, 'level': DOCS_BLOCKS_LEVEL_STOP,
                             'what': f'block `{name}` in {rel} drifted from its renderer — regenerate with `{DOCS_BLOCKS_REGENERATE}`'})
    return findings


def docs_blocks_regenerate(root, registry=None) -> list:
    """Write every registered block in place; one dict per file — `where`, `what` (what happened).

    Search: regenerate docs blocks, write blocks in place, refresh generated tables

    Missing files are created first (empty), so a renderer sees the whole final tree while the
    bodies are rendered — one pass converges. Then each block is replaced or appended; the file
    keeps its prose. The result list says what happened to each file (`created`, `updated`,
    `already current`), so a caller can assert on it; the write is the only side effect.
    """
    root = Path(root)
    registry = _docs_blocks_registry(root) if registry is None else registry
    results = []
    created = set()
    for rel, _, _ in registry:
        path = root / rel
        if not path.is_file():
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text('', encoding='utf-8')
            created.add(rel)
    bodies = [render(root) for _, _, render in registry]
    for (rel, name, _render), body in zip(registry, bodies):
        path = root / rel
        text = path.read_text(encoding='utf-8')
        new = docs_blocks_replace(text, name, body)
        if new != text:
            path.write_text(new, encoding='utf-8')
        what = 'created' if rel in created else ('updated' if new != text else 'already current')
        results.append({'where': rel.replace(os.sep, '/'), 'what': what})
    # The About page also ships inside the package (a wheel has no docs/): mirror it so the two
    # never drift. Only when the About page is among the regenerated blocks AND the tree carries
    # the package source — a bare tree has no package to ship it in, and creating src/clacoto there
    # would perturb the source-walking renderers (the glance note flips to counts).
    if (any(rel == DOCS_ABOUT_PAGE for rel, _, _ in registry)
            and (root / 'src' / 'clacoto').is_dir()):
        docs_about_packaged_sync(root)
    return results


def docs_blocks_page_home_drift(root) -> list:
    """Pages whose code lives in the other package: a cheap home-folder check.

    Search: docs page in the wrong package folder, page names a module of the other package, move the page home.

    The two docs trees mirror the split: `docs/` describes the core, `clacoto-tools/docs/`
    the universal tools. A page whose stem names a module found only on the other side is a
    stop — the reader looking in the package of the code will not find it, and the package
    that owns it has a stale index. The verdict comes from `docs_paths_page_home` (module
    stems only); a rule, a guide or a shared topic has no single module home and passes.
    """
    root = Path(root)
    findings = []
    for folder in (CLACOTO_DOCS_DIR, CLACOTO_TOOLS_DOCS_DIR):
        docs = root / folder
        if not docs.is_dir():
            continue
        for page in sorted(docs.rglob('*.md')):
            home = docs_paths_page_home(root, page.stem)
            if not home or home == folder:
                continue
            rel = page.relative_to(root).as_posix()
            findings.append({
                'where': rel, 'level': DOCS_BLOCKS_LEVEL_STOP,
                'what': (f'{rel} documents code whose module lives in the other package — '
                         f'move the page to {home}/'),
            })
    return findings


def docs_blocks_prose_numbers(root) -> list:
    """The hand-typed package counts in the prose docs: one finding per number the tree disagrees with.

    Search: check stated package count, prose number drift, docs claim the number of packages

    README.md and docs/guide/clacoto.md state the package count in prose; a typed number drifts the
    moment a package is added or removed. The count is taken from the tree itself
    (`docs_about_package_count` — the same one the About page shows), so prose and page cannot
    drift apart. Every `the N packages` mention in the registered files is compared against it —
    a mismatch is a stop finding naming the file and the line. A missing file is a look finding;
    the function never raises.
    """
    root = Path(root)
    stated = docs_about_package_count(root)
    findings = []
    for rel in DOCS_BLOCKS_NUMBER_FILES:
        path = root / rel
        if not path.is_file():
            findings.append({'where': rel, 'level': DOCS_BLOCKS_LEVEL_LOOK,
                             'what': f'{rel} is missing — the package count cannot be checked there'})
            continue
        text = path.read_text(encoding='utf-8', errors='replace')
        for count, line_no in _docs_blocks_number_lines(text):
            if count != stated:
                findings.append({'where': rel, 'level': DOCS_BLOCKS_LEVEL_STOP,
                                 'what': (f'{rel} line {line_no} says "the {count} packages", '
                                          f'the tree holds {stated}')})
    return findings


def _docs_blocks_is_layer(root) -> bool:
    """Whether the tree is the layer itself (its marker or its generated hook table is present)."""
    root = Path(root)
    if ((root / DOCS_BLOCKS_LAYER_MARK).is_file()
            or (root / 'src' / 'clacoto' / 'clacoto' / 'clacoto_hook.py').is_file()
            or (root / CLACOTO_DOCS_DIR / 'claude' / 'hook' / 'readme.md').is_file()):
        return True
    hooks = root / CLACOTO_DOCS_DIR / 'reference' / 'claude_hooks.md'
    try:
        return hooks.is_file() and docs_blocks_begin('hook-table') in hooks.read_text(encoding='utf-8')
    except OSError:
        return False


def _docs_blocks_registry(root):
    """The registry a tree gets: the layer's blocks, or one page-head index for its docs/readme."""
    root = Path(root)
    if _docs_blocks_is_layer(root):
        return DOCS_BLOCKS
    if (root / 'src' / 'clacoto').is_dir():
        return DOCS_BLOCKS                  # a layer-shaped tree before its docs exist
    if (root / CLACOTO_DOCS_DIR).is_dir():
        return [(f'{CLACOTO_DOCS_DIR}/readme.md', 'docs-toc', docs_blocks_docs_toc)]
    if not any(root.iterdir()) if root.is_dir() else True:
        return DOCS_BLOCKS                    # an empty tree still accepts the layer registry
    return []


# --- The privates ---

def _docs_blocks_api_decl(spot: Path):
    """The `{'level', 'names'}` declarations of clacoto_api.py, parsed; None when unreadable."""
    try:
        tree = ast.parse(spot.read_text(encoding='utf-8'))
    except (OSError, UnicodeDecodeError, SyntaxError, ValueError):
        return None
    level, names = None, None
    for node in tree.body:
        if not (isinstance(node, ast.Assign) and len(node.targets) == 1
                and isinstance(node.targets[0], ast.Name)):
            continue
        key = node.targets[0].id
        if key == 'CLACOTO_API_LEVEL' and isinstance(node.value, ast.Constant):
            level = node.value.value
        elif key == 'CLACOTO_API_NAMES' and isinstance(node.value, (ast.Tuple, ast.List)):
            names = tuple(one.value for one in node.value.elts if isinstance(one, ast.Constant))
    if level is None or names is None:
        return None
    return {'level': level, 'names': names}


def _docs_blocks_number_lines(text: str) -> list:
    """(count, line number) of every `the N packages` mention in a text, the lines 1-based."""
    return [(int(match.group(1)), text.count('\n', 0, match.start()) + 1)
            for match in DOCS_BLOCKS_PROSE_NUMBER.finditer(text)]


def _docs_blocks_folder_toc(root, folder: str) -> str:
    """The contents table of one docs root: numbered folders with page heads and main points."""
    docs = Path(root) / folder
    if not docs.is_dir():
        return '_(no docs found)_'
    blocks = []
    number = 0
    for name in DOCS_PAGE_FOLDERS:
        folder_dir = docs / name
        if not folder_dir.is_dir():
            continue
        pages = sorted(folder_dir.rglob('*.md'),
                       key=lambda one: one.relative_to(docs).as_posix())
        if not pages:
            continue
        number += 1
        rows = []
        for page in pages:
            rel = page.relative_to(docs).as_posix()
            try:
                parsed = docs_page(page)
            except (OSError, UnicodeDecodeError):
                parsed = {}
            title = str(parsed.get('title') or '').strip()
            about = str(parsed.get('about') or '').strip()
            if not title:
                title = _docs_blocks_first_heading(page) or page.stem
            explanation = f'{title} — {about}' if about else title
            summary = _docs_blocks_one_line(parsed.get('summary') or '')
            rows.append(f'| [`{rel}`]({rel}) | {_docs_blocks_escape(explanation)} | '
                        f'{_docs_blocks_escape(summary)} |')
        blocks.append(f'## {number}. {name.capitalize()}')
        blocks.append('| Page | What it is about | Main point |\n'
                      '|------|------------------|------------|\n' + '\n'.join(rows))
        blocks.append('')
    if not blocks:
        return '_(no docs found)_'
    return '\n'.join(blocks).rstrip()


def _docs_blocks_one_line(text, limit: int = 160) -> str:
    """A text flattened to one line and cut at a word to at most `limit` characters.

    A link becomes its text: a relative target belongs to the page it was written on, not to the
    contents page. The cut never leaves an open backtick or bold mark behind.
    """
    flat = re.sub(r'!?\[([^\]]*)\]\([^)]*\)', r'\1', ' '.join(str(text or '').split())).replace('**', '')
    if len(flat) <= limit:
        return flat
    cut = flat[:limit - 1].rsplit(' ', 1)[0]
    if cut.count('`') % 2:
        cut = cut[:cut.rindex('`')]
    return cut.rstrip(' ,;:—-(') + '…'


def _docs_blocks_summary(path: Path) -> str:
    """The first non-empty line of a module's docstring, read by parsing — never by importing."""
    try:
        tree = ast.parse(path.read_text(encoding='utf-8'))
    except (SyntaxError, ValueError, UnicodeDecodeError, OSError):
        return ''
    return _docs_blocks_first_line(ast.get_docstring(tree) or '')


def _docs_blocks_first_line(text: str) -> str:
    """The first non-empty line of a text, or an empty string."""
    for line in text.splitlines():
        stripped = line.strip()
        if stripped:
            return stripped
    return ''


def _docs_blocks_first_heading(page: Path) -> str:
    """The first `# ` heading of a markdown file within its first 40 lines, or the file stem."""
    try:
        lines = page.read_text(encoding='utf-8', errors='replace').splitlines()
    except OSError:
        return ''
    for line in lines[:40]:
        if line.startswith('# '):
            return line[2:].strip()
    return page.stem


def _docs_blocks_escape(cell: str) -> str:
    """A markdown table cell: pipes escaped, whitespace runs collapsed, empty becomes an em dash."""
    flat = ' '.join(cell.split())
    if not flat:
        return '—'
    return flat.replace('|', '\\|')


def _docs_blocks_hook_checks(root: Path) -> dict:
    """The `CLACOTO_HOOK_CHECKS` rows keyed by their file, from the loaded hook module."""
    module = _about_hook_module(root / 'src' / 'clacoto' / 'clacoto' / 'clacoto_hook.py')
    checks = getattr(module, 'CLACOTO_HOOK_CHECKS', None) if module else None
    if not isinstance(checks, dict):
        return {}
    return {row.get('file', ''): row for row in checks.values() if isinstance(row, dict)}


def _docs_blocks_is_gate(path: Path, row: dict) -> bool:
    """Whether a hook module is a gate: its own `HOOK` card says so, the registry as fallback.

    Search: hook module by card kind, hook card kind for docs table

    A card is read by `ast`, never imported. A module without a card (or a card built
    another way) is a gate when the registry row says so — `kind` or a `kind_by_event`
    value — and when the registry has no row for it, it is not a gate: the plumbing
    modules live here too, and only a registered, card-less module keeps the old row.
    """
    kind = _docs_blocks_hook_kind(path)
    if kind is not None:
        return kind == 'gate'
    if not row:
        return False
    kinds = [k for k in [row.get('kind'), *row.get('kind_by_event', {}).values()] if k]
    return 'gate' in kinds if kinds else True


def _docs_blocks_hook_kind(path: Path) -> str | None:
    """The `kind` of a hook module's `HOOK` card, from `ast`; `None` — no literal card."""
    try:
        tree = ast.parse(Path(path).read_text(encoding='utf-8'))
    except (OSError, UnicodeDecodeError, SyntaxError, ValueError):
        return None
    for node in tree.body:
        if isinstance(node, ast.Assign) and len(node.targets) == 1 \
                and isinstance(node.targets[0], ast.Name) and node.targets[0].id == 'HOOK' \
                and isinstance(node.value, ast.Dict):
            for key, value in zip(node.value.keys, node.value.values):
                if isinstance(key, ast.Constant) and key.value == 'kind' \
                        and isinstance(value, ast.Constant) and isinstance(value.value, str):
                    return value.value
    return None


def _main(argv) -> int:
    ap = argparse.ArgumentParser(prog='docs_blocks', description=__doc__.splitlines()[1])
    ap.add_argument('--root', default='.', help='the tree whose docs blocks are regenerated or checked')
    ap.add_argument('--only', nargs='+', metavar='FILE',
                    help='restrict --docs/--check to these registered files (repo-relative paths)')
    mode = ap.add_mutually_exclusive_group()
    mode.add_argument('--docs', action='store_true', help='regenerate the registered blocks in place')
    mode.add_argument('--check', action='store_true', help='report drift findings; exit 1 when any')
    args = ap.parse_args(argv)
    root = Path(args.root)
    registry = _docs_blocks_registry(root)
    if args.only:
        wanted = {one.replace(os.sep, '/') for one in args.only}
        registry = [row for row in registry if row[0] in wanted]
    if args.check:
        findings = docs_blocks_drift(root, registry)
        for one in findings:
            print(f"{one['level']}: {one['where']}: {one['what']}")
        print(f'{len(findings)} finding(s)' if findings else 'docs blocks are current')
        return 1 if findings else 0
    if args.docs:
        for one in docs_blocks_regenerate(root, registry):
            print(f"{one['where']}: {one['what']}")
        return 0
    print('Registered docs blocks:')
    for rel, name, render in registry:
        print(f'  {rel}: {docs_blocks_begin(name)} … {docs_blocks_end(name)} ({render.__name__})')
    return 0


if __name__ == '__main__':
    raise SystemExit(_main(sys.argv[1:]))
