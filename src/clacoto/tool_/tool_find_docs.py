"""Search documentation pages by intent: one ranker, the pages of the project and installed packages.

Search: search documentation pages, cct find --docs, docs search by question, find a rule page by words
Documentation: tool_find

The pages are read through `docs_page` — title, explanation, main point, `Search:` phrases and
section headings (not the body). The ranking is the shared `tool_find` scorer; this module only
builds the page records and prints the page fields. Project pages come first, then the layer
(`clacoto` and `clacoto-tools`) and installed extensions. A package contributes its checkout
docs or its installed docs, whichever its running code belongs to — never both.
"""
import os
import pickle
import sys
from pathlib import Path

from clacoto.docs_.docs_page import DOCS_PAGE_FOLDERS, docs_page

TOOL_FIND_DOCS_KIND = 'find_docs'
TOOL_FIND_DOCS_LIMIT = 20
TOOL_FIND_DOCS_OLD = 'old'
TOOL_FIND_DOCS_CORE = 'clacoto'
TOOL_FIND_DOCS_TOOLS = 'clacoto-tools'
TOOL_FIND_DOCS_CACHE_VERSION = 1
TOOL_FIND_DOCS_CACHE_REL = '.cache/clacoto/tool_find_docs.pickle'


def tool_find_docs_roots(project_base=None, core_root=None, tools_root=None, extensions=None) -> list[dict]:
    """Docs roots in output order: project first, then the layer and installed extensions.

    Search: docs roots of the project, where documentation pages live, layer docs roots,
    installed extension docs roots.

    Each row is `{package, root, source, project}` where `root` is the directory holding the
    page folders (`guide`, `rule`, `tool`, `reference`) or old-location markdown files. A
    package contributes one root: the checkout docs when its code runs from a checkout, the
    package docs when it runs installed. Duplicate roots are shown once.

    Args:
        project_base: the project root; empty — the project the layer is attached to.
        core_root: the core docs directory; empty — resolved from the running core module.
        tools_root: the `clacoto-tools` docs directory; empty — resolved from its collection.
        extensions: `[(tool_root, extension_name)]`; empty — the installed extension resolver.

    Returns:
        list[dict]: existing docs roots in order, project first then installed packages.
    """
    from clacoto.project.project_files import project_files_project
    from clacoto_tools.config_.config_root import config_root_layer_checkout, config_root_project_root

    project = Path(project_base) if project_base else config_root_project_root()
    project = project.resolve()
    core_checkout = config_root_layer_checkout(__file__)
    core_docs = Path(core_root).resolve() if core_root else (
        (Path(core_checkout) / 'docs').resolve() if core_checkout else
        (Path(__file__).resolve().parents[1] / 'docs'))
    tools_docs = Path(tools_root).resolve() if tools_root else _tool_find_docs_tools_root(core_checkout)

    rows, seen = [], set()

    def add(package, root, source, is_project=False):
        if root is None:
            return
        root = Path(root).resolve()
        key = str(root)
        if key in seen or not root.is_dir():
            return
        seen.add(key)
        rows.append({'package': str(package), 'root': root, 'source': source,
                     'project': bool(is_project)})

    project_docs = project / 'docs'
    if project_docs.is_dir() and project_docs.resolve() != core_docs:
        add(project_files_project(project), project_docs, 'project', is_project=True)
    add(TOOL_FIND_DOCS_CORE, core_docs, 'core')
    add(TOOL_FIND_DOCS_TOOLS, tools_docs, 'tools')
    ext_rows = extensions
    if ext_rows is None:
        try:
            from clacoto.tool_.tool_find_roots import tool_find_roots_extension_rows_cached
            ext_rows = tool_find_roots_extension_rows_cached()
        except Exception:                           # noqa: BLE001 — broken discovery contributes nothing
            ext_rows = []
    for tool_root, name in ext_rows or ():
        docs = _tool_find_docs_extension_root(tool_root, name)
        add(name or Path(tool_root).name, docs, 'extension')
    return rows


def tool_find_docs(query: str, folder: str = '', limit: int = TOOL_FIND_DOCS_LIMIT,
                   roots=None, project_base=None, core_root=None, tools_root=None,
                   extensions=None, bases=None, sections: bool = True,
                   prepared=None) -> list[dict]:
    """Find documentation pages by the same lexical scorer as the tool search.

    Search: find a docs page by question, search documentation by words, cct find docs,
    rank documentation pages, search guide and rule pages.

    Args:
        query: the question in ordinary words.
        folder: `guide`, `rule`, `tool` or `reference`; empty — all folders and old pages.
        limit: how many page hits to return.
        roots: ready rows from `tool_find_docs_roots`; empty — discover them.
        project_base, core_root, tools_root, extensions: discovery overrides for tests.
        bases: prebuilt page-record bases from `_tool_find_docs_bases`; empty — build from roots.
        sections: attach the best matching section; false — only the ranked page rows.
        prepared: a corpus from `_tool_find_prepare` reused across queries.

    Returns:
        list[dict]: page records with `score`, `coverage`, `weight`, `confidence` and `section`
        — the best matching section of the page (`number`, `title`) or None.
    """
    if folder and folder not in DOCS_PAGE_FOLDERS:
        raise ValueError(f'unknown docs folder: {folder}')
    if bases is None:
        rows = roots if roots is not None else tool_find_docs_roots(
            project_base=project_base, core_root=core_root, tools_root=tools_root,
            extensions=extensions)
        bases = _tool_find_docs_bases(rows, folder)
    if not bases:
        return []
    from clacoto.tool_.tool_find import _tool_find_rank
    found = _tool_find_rank(query, bases, max(int(limit or 0), 1), tests=False,
                            prepared=prepared)
    if sections:
        for hit in found:
            hit['section'] = _tool_find_docs_section(query, hit.get('sections') or [])
    return found


def tool_find_docs_text(query: str, found: list[dict], verbose: bool = False) -> str:
    """The CLI text of a docs search: verdict head, weak choices, page rows and main points.

    Search: print docs search results, documentation search output, page result with section
    and confidence.

    A row reads like `clacoto  rule/deploy.md § 4 Rolling back   84 %` with the page's main
    point under it. The verdict head and the weak choices are the shared search output.
    """
    from clacoto.tool_.tool_find import tool_find_confidence, tool_find_query_groups
    from clacoto.tool_.tool_find_verdict import (tool_find_verdict_choices,
                                                 tool_find_verdict_head)
    heads = [dict(hit, name=_tool_find_docs_label(hit)) for hit in found]
    verdict, _confidence = tool_find_confidence(
        found, words=len(tool_find_query_groups(query)))
    lines = [tool_find_verdict_head(query, heads, verdict)]
    lines += tool_find_verdict_choices(query, heads, verdict)
    for hit in found:
        line = f"  {_tool_find_docs_label(hit)}"
        section = hit.get('section')
        if section:
            number = str(section.get('number') or '').strip()
            title = str(section.get('title') or '').strip()
            heading = ' '.join(part for part in (number, title) if part)
            if heading:
                line += f' § {heading}'
        confidence = hit.get('confidence')
        if confidence is not None:
            line += f'   {float(confidence):.0f} %'
        if verbose:
            line += f"   (weight {float(hit.get('weight') or 0):.1f})"
        lines.append(line)
        if hit.get('summary'):
            lines.append(f"      {hit['summary']}")
    return '\n'.join(lines)


def tool_find_docs_hint(query: str, project_base=None, core_root=None, tools_root=None,
                        extensions=None) -> str:
    """The closing line of a tool search when docs pages answer the same question strongly.

    Search: docs hint after tool search, closing line to documentation search, find docs pages
    for the same question.

    Empty when the docs search is not confident or fails. N counts the pages at or above the
    shared found floor (at least the top page when the verdict is confident).
    """
    try:
        from clacoto.tool_.tool_find import tool_find_confidence, tool_find_query_groups
        from clacoto.tool_.tool_find_score import tool_find_score_found_min_percent
        rows = tool_find_docs_roots(project_base=project_base, core_root=core_root,
                                    tools_root=tools_root, extensions=extensions)
        key = _tool_find_docs_hint_key(query, rows)
        cached = _tool_find_docs_hint_cache_get(key)
        if cached is not None:
            return cached
        found = tool_find_docs(query, limit=TOOL_FIND_DOCS_LIMIT, roots=rows)
        verdict, _confidence = tool_find_confidence(
            found, words=len(tool_find_query_groups(query)))
        if verdict != 'confident' or not found:
            value = ''
        else:
            floor = tool_find_score_found_min_percent()
            strong = [hit for hit in found if float(hit.get('confidence') or 0.0) >= floor]
            count = len(strong) or 1
            value = f'📄 Docs: {count} page{"" if count == 1 else "s"} - cct find --docs "{query}"'
        _tool_find_docs_hint_cache_put(key, value)
        return value
    except Exception:                               # noqa: BLE001 — a hint must never break a search
        return ''


def tool_find_docs_journal(query: str, found: list[dict], project: str = 'tool_find',
                           roots=None) -> None:
    """Write a docs search into the journal with its own `find_docs` kind.

    Search: journal docs search, docs query statistics, missing docs pages report.

    Separate from `find` so the tool statistics and the tool map never see docs queries; the
    missing-pages report reads this kind's queries and hits.
    """
    try:
        from clacoto.tool_.tool_usage import tool_usage_log
        from clacoto.tool_.tool_find import tool_find_confidence, tool_find_query_groups
        verdict, confidence = tool_find_confidence(
            found, words=len(tool_find_query_groups(query)))
        hits = [f"{hit.get('package', '')}:{hit.get('file') or hit.get('where', '')}"
                for hit in found]
        best = max((float(hit.get('coverage') or 0.0) for hit in found), default=0.0)
        top = float((found[0] if found else {}).get('weight') or 0.0)
        tool_usage_log(TOOL_FIND_DOCS_KIND, project, query=query, hits=hits, n=len(found),
                       best=best, weak=verdict != 'confident', verdict=verdict,
                       confidence=confidence, top_weight=top, cwd=os.getcwd(),
                       roots=[str(row.get('root')) for row in (roots or [])])
    except Exception:                               # noqa: BLE001 — the journal never breaks the search
        pass


def tool_find_docs_main(query: str, folder: str = '', limit: int = TOOL_FIND_DOCS_LIMIT,
                        verbose: bool = False, as_json: bool = False, roots=None,
                        project_base=None, core_root=None, tools_root=None,
                        extensions=None, project: str = 'tool_find') -> list[dict]:
    """Run a docs search, print the answer and journal it; returns the ranked pages.

    Search: run docs search, cct find docs output, docs query command.

    The CLI branch for `cct find --docs` and the project search share this one path.
    """
    import json
    from clacoto.tool_.tool_find import tool_find_confidence, tool_find_query_groups
    from clacoto.tool_.tool_find_verdict import tool_find_verdict_json
    if roots is None:
        roots = tool_find_docs_roots(project_base=project_base, core_root=core_root,
                                     tools_root=tools_root, extensions=extensions)
    found = tool_find_docs(query, folder=folder, limit=limit, roots=roots,
                           project_base=project_base, core_root=core_root,
                           tools_root=tools_root, extensions=extensions)
    verdict, _confidence = tool_find_confidence(
        found, words=len(tool_find_query_groups(query)))
    if as_json:
        heads = [dict(hit, name=_tool_find_docs_label(hit)) for hit in found]
        print(tool_find_verdict_json(query, heads, verdict))
    else:
        print(tool_find_docs_text(query, found, verbose=verbose))
    tool_find_docs_journal(query, found, project=project, roots=roots)
    return found


def tool_find_docs_page_line(documentation: str) -> str:
    """The docs page line of a tool module, empty when the module names no page.

    Search: page line of a tool, docs/tool link, documentation line in help and errors.
    """
    from clacoto.tool_.tool_catalog import tool_catalog_doc_line
    return tool_catalog_doc_line(documentation)


def _tool_find_docs_tools_root(core_checkout=None) -> Path | None:
    """The docs root of `clacoto-tools`, checkout member or installed collection, never both."""
    if core_checkout:
        member = Path(core_checkout).resolve() / 'clacoto-tools' / 'docs'
        if member.is_dir():
            return member
    try:
        from clacoto.tool_.tool_collections import tool_collections_by_name
        row = tool_collections_by_name(TOOL_FIND_DOCS_TOOLS)
    except Exception:                               # noqa: BLE001 — metadata failure means no collection
        row = None
    if not row:
        return None
    package_root = Path(row['root']).resolve()
    checkout_docs = package_root.parent / 'docs'
    if checkout_docs.is_dir() and (package_root.parent / 'pyproject.toml').is_file():
        return checkout_docs
    installed_docs = package_root / 'docs'
    if installed_docs.is_dir():
        return installed_docs
    return None


def _tool_find_docs_extension_root(tool_root, name) -> Path | None:
    """The docs root of one extension from the place its running code comes from."""
    root = Path(tool_root).resolve()
    inside_install = any(part in ('site-packages', 'dist-packages') for part in root.parts)
    if not inside_install:
        for base in (root, *root.parents):
            docs = base / 'docs'
            if docs.is_dir() and (base / 'pyproject.toml').is_file() or (
                    docs.is_dir() and (base / '.git').exists()):
                return docs
        if root.name == 'src' and (root.parent / 'docs').is_dir():
            return root.parent / 'docs'
        if (root / 'docs').is_dir():
            return root / 'docs'
        return None
    candidates = [root / 'docs']
    for base in (root, *root.parents):
        if base.name in ('site-packages', 'dist-packages'):
            break
        candidates.append(base / 'docs')
    if name:
        candidates.append(Path(sys.prefix) / 'share' / str(name) / 'docs')
    for docs in candidates:
        if docs.is_dir():
            return docs
    return None


def _tool_find_docs_cache_path() -> Path | None:
    """The cache file: the find cache directory overrides it, the catalog off switch disables it.

    The home is read at the call: a test run that moves the home after the import stays in its own.
    """
    if str(os.environ.get('TOOL_CATALOG_CACHE') or '').strip() in ('', '0') \
            and 'TOOL_CATALOG_CACHE' in os.environ:
        return None
    directory = str(os.environ.get('TOOL_FIND_CACHE_DIR') or '').strip()
    if directory:
        return Path(directory) / 'tool_find_docs.pickle'
    return Path.home() / TOOL_FIND_DOCS_CACHE_REL


def _tool_find_docs_cache_load() -> dict:
    path = _tool_find_docs_cache_path()
    if path is None or not path.is_file():
        return {}
    try:
        with path.open('rb') as handle:
            payload = pickle.load(handle)
    except Exception:                       # noqa: BLE001 — a broken cache is a miss
        return {}
    if not isinstance(payload, dict) or payload.get('version') != TOOL_FIND_DOCS_CACHE_VERSION:
        return {}
    roots = payload.get('roots')
    return roots if isinstance(roots, dict) else {}


def _tool_find_docs_cache_store(cache: dict) -> None:
    path = _tool_find_docs_cache_path()
    if path is None:
        return
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        temp = path.with_name(f'{path.name}.{os.getpid()}.tmp')
        with temp.open('wb') as handle:
            pickle.dump({'version': TOOL_FIND_DOCS_CACHE_VERSION, 'roots': cache},
                        handle, protocol=pickle.HIGHEST_PROTOCOL)
        os.replace(temp, path)
    except Exception:                       # noqa: BLE001 — a cache write never breaks the search
        pass


def _tool_find_docs_files(root: Path) -> list[list]:
    """The page files of one root with their mtimes and sizes — the cache signature."""
    files = []
    for path in sorted(path for path in root.rglob('*.md') if path.is_file()):
        try:
            stat = path.stat()
        except OSError:
            continue
        files.append([path.relative_to(root).as_posix(), stat.st_mtime_ns, stat.st_size])
    return files


def _tool_find_docs_bases(rows, folder: str = '') -> list:
    """Build page-record bases once for several searches over the same roots."""
    bases = []
    for row in rows:
        records = _tool_find_docs_records(row, folder)
        if not records:
            continue
        bases.append({
            'base': Path(row['root']),
            'tag': row['package'],
            'default': not row.get('project'),
            'records': records,
        })
    return bases


def _tool_find_docs_records(row: dict, folder: str = '') -> list[dict]:
    """Build the page records of one docs root, filtered by one folder when asked.

    The records are cached by the root path and the list of files with their mtimes and
    sizes: a warm search reads one pickle instead of parsing every page on every tool search.
    """
    root = Path(row['root'])
    package = row['package']
    paths = sorted(path for path in root.rglob('*.md') if path.is_file())
    files = _tool_find_docs_files(root)
    cache_key = str(root)
    cache = _tool_find_docs_cache_load()
    cached = cache.get(cache_key)
    if isinstance(cached, dict) and cached.get('files') == files \
            and isinstance(cached.get('records'), list):
        records = cached['records']
    else:
        records = []
        for path in paths:
            if path.name.lower() == 'readme.md':
                continue
            rel = path.relative_to(root).as_posix()
            top = rel.split('/', 1)[0] if '/' in rel else ''
            kind = top if top in DOCS_PAGE_FOLDERS else ''
            try:
                page = docs_page(path)
            except (OSError, UnicodeDecodeError):
                continue
            title = str(page.get('title') or '').strip() or path.stem
            about = str(page.get('about') or '').strip()
            sections = [{'level': item.get('level'), 'number': item.get('number', ''),
                         'title': item.get('title', ''), 'line': item.get('line')}
                        for item in page.get('sections') or []]
            headings = '; '.join(' '.join(part for part in (item['number'], item['title']) if part)
                                 for item in sections)
            records.append({
                'kind': kind,
                'where': rel,
                'file': rel,
                'package': package,
                'name': f'{title} {about}'.strip(),
                'title': title,
                'about': about,
                'summary': str(page.get('summary') or '').strip(),
                'text': headings,
                'search': '; '.join(str(one) for one in page.get('search') or []),
                'sections': sections,
                'docs_page': True,
                'source': row.get('source', ''),
                'project': bool(row.get('project')),
                'cli': False,
                'subs': (),
                'line': 0,
                'path': str(path),
            })
        cache[cache_key] = {'files': files, 'records': records}
        if len(cache) > 64:
            for stale in list(cache)[:-64]:
                cache.pop(stale, None)
        _tool_find_docs_cache_store(cache)
    if folder:
        records = [one for one in records if one.get('kind') == folder]
    return records


def _tool_find_docs_section(query: str, sections: list) -> dict | None:
    """The best matching heading of a page; the first heading when none matches."""
    if not sections:
        return None
    from clacoto.tool_.tool_find import _expand, _kinship
    from clacoto.tool_.tool_find_score import _stem, _tokens, tool_find_score_query_groups
    groups = tool_find_score_query_groups(query)
    best, best_score = sections[0], -1.0
    for section in sections:
        words = _tokens(' '.join(part for part in (section.get('number'), section.get('title')) if part))
        score = 0.0
        for group in groups:
            top = 0.0
            for want in group:
                for word in words:
                    kin = _kinship(want, word, _stem(word))
                    if not kin:
                        for variant in _expand(want):
                            kin = _kinship(variant, word, _stem(word))
                            if kin:
                                break
                    if kin > top:
                        top = kin
            score += top
        if score > best_score:
            best, best_score = section, score
    return {'level': best.get('level'), 'number': best.get('number', ''),
            'title': best.get('title', ''), 'line': best.get('line')}


def _tool_find_docs_label(hit: dict) -> str:
    """The display name of a page hit: package and page file."""
    return f"{hit.get('package', '')}  {hit.get('file') or hit.get('where', '')}"


def _tool_find_docs_hint_key(query: str, rows: list[dict]) -> str:
    import hashlib
    parts = [query]
    for row in rows:
        root = Path(row['root'])
        parts.append(f'{root}|{row.get("package", "")}|{_tool_find_docs_files(root)}')
    return hashlib.sha1('\n'.join(parts).encode('utf-8')).hexdigest()


def _tool_find_docs_hint_cache_get(key: str) -> str | None:
    path = _tool_find_docs_cache_path()
    if path is None:
        return None
    hint_path = path.with_name('tool_find_docs_hint.pickle')
    if not hint_path.is_file():
        return None
    try:
        with hint_path.open('rb') as handle:
            payload = pickle.load(handle)
    except Exception:                       # noqa: BLE001 — a broken cache is a miss
        return None
    if not isinstance(payload, dict) or payload.get('version') != TOOL_FIND_DOCS_CACHE_VERSION:
        return None
    hints = payload.get('hints')
    if not isinstance(hints, dict):
        return None
    value = hints.get(key)
    return value if isinstance(value, str) else None


def _tool_find_docs_hint_cache_put(key: str, value: str) -> None:
    path = _tool_find_docs_cache_path()
    if path is None:
        return
    hint_path = path.with_name('tool_find_docs_hint.pickle')
    try:
        try:
            with hint_path.open('rb') as handle:
                payload = pickle.load(handle)
        except Exception:                   # noqa: BLE001 — a new cache
            payload = {}
        if not isinstance(payload, dict) or payload.get('version') != TOOL_FIND_DOCS_CACHE_VERSION:
            payload = {'version': TOOL_FIND_DOCS_CACHE_VERSION, 'hints': {}}
        hints = payload.setdefault('hints', {})
        hints[key] = value
        if len(hints) > 256:
            for stale in list(hints)[:-256]:
                hints.pop(stale, None)
        hint_path.parent.mkdir(parents=True, exist_ok=True)
        temp = hint_path.with_name(f'{hint_path.name}.{os.getpid()}.tmp')
        with temp.open('wb') as handle:
            pickle.dump(payload, handle, protocol=pickle.HIGHEST_PROTOCOL)
        os.replace(temp, hint_path)
    except Exception:                       # noqa: BLE001 — a cache write never breaks the search
        pass
