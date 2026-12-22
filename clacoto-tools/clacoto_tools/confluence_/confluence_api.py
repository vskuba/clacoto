"""
Confluence Cloud (REST v2): page as text, space tree, export, CQL search.

Search: Confluence API page as text, space tree export, CQL search, read Confluence storage format.
Documentation: jira_confluence_api

It was born to traverse the whole ABC (Acme) space and reconcile local
documentation against it: 200 pages cannot be read in a browser, and the API
serves the body in storage format (XHTML with `ac:` macros), which the eye cannot
read.

## Access (verified on company.atlassian.net/wiki, 2026-11)

The same site and the same token as Jira: `JIRA_URL`, `JIRA_EMAIL`,
`JIRA_API_TOKEN` from `.env.local`, requests via `jira_api_request(...,
product='confluence')` (direct address `{JIRA_URL}/wiki/...`, on 401 the gateway
`api.atlassian.com/ex/confluence/{cloudId}`). A classic token (without scopes)
Confluence sees at once; a scoped one only with confluence-scopes.

* **The number in a link is the page id**: `/wiki/spaces/ABC/pages/1019904001/…`
  → `1019904001`; `confluence_api_page_id` pulls it out of the link.
* **The page list is `/spaces/{id}/pages`, and a space id is not the key**:
  `ABC` is translated to a numeric id by the `/spaces?keys=ABC` request.
* **Pagination — `_links.next`** (a cursor), a relative path from the site.
* **The body is `body-format=storage`**: tables, code macros (`ac:structured-macro
  ac:name="code"`), page links (`ac:link` → `ri:page`). The translation into
  markdown-like text is `confluence_api_storage_text`; attachments and pictures
  become a `[attachment: name]` marker.
* Search — v1 `rest/api/search?cql=` (v2 has no CQL).

## What is here

* `confluence_api_page_id` — an id from a link or a string.
* `confluence_api_space` — the space by key (`id`, `name`).
* `confluence_api_pages` — all current pages of a space (id, title, parentId, version).
* `confluence_api_page` / `confluence_api_page_text` — a page as raw JSON / as text.
* `confluence_api_tree` — the page tree by indentation.
* `confluence_api_export` — the whole space into a directory: `<id>.md` + `index.tsv`.
* `confluence_api_search` — CQL search.
* `confluence_api_storage_text` — storage XHTML → text.
* `confluence_api_page_create` / `confluence_api_page_update` / `confluence_api_attach` — create, update a page and attach files (publishing — only on request).
* `confluence_api_page_appearance` — page width (full properties, idempotent).
* `confluence_api_markdown_storage` / `confluence_api_markdown_title` — markdown → storage XHTML and the title from H1.
* `confluence_api_markdown_publish` — publish a .md file as a page (create or update).

CLI:

    python -m confluence_.confluence_api page https://…/wiki/spaces/ABC/pages/1019904001/…
    python -m confluence_.confluence_api tree ABC
    python -m confluence_.confluence_api export ABC /tmp/abc
    python -m confluence_.confluence_api search 'space = ABC AND text ~ "payout"'
    python -m confluence_.confluence_api publish doc.md --space ABC --parent 1019904001
    python -m confluence_.confluence_api publish doc.md --page 777 --dry

`--root` — the project directory with `.env.local` (current by default).
"""
import argparse
import html
import json
import os
import re
import sys
import urllib.parse

from bs4 import BeautifulSoup, NavigableString, Tag

from clacoto_tools.jira_.jira_api import jira_api_env, jira_api_multipart, jira_api_request
from clacoto_tools.cli_.cli_argparse import ToolArgumentParser


def confluence_api_page_id(text: str) -> str:
    """A page id from a link `…/pages/<id>/…`, `?pageId=<id>`, or a bare number.

    Search: page id from a confluence link, pageId parameter or bare number, which page is this url

    Raises:
        ValueError: the string holds no number.
    """
    match = re.search(r'/pages/(\d+)', text) or re.search(r'pageId=(\d+)', text) \
        or re.fullmatch(r'\s*(\d+)\s*', text)
    if not match:
        raise ValueError(f'"{text}" holds no Confluence page id')
    return match.group(1)


def confluence_api_space(key: str, env: dict | None = None) -> dict:
    """The space by key (`ABC`): `id`, `key`, `name`, `homepageId`.

    Search: confluence space by key, space id name and homepage, what is this space

    Raises:
        RuntimeError: no such space or no permission.
    """
    found = _confluence_get('wiki/api/v2/spaces', {'keys': key}, env).get('results', [])
    if not found:
        raise RuntimeError(f'space {key} not found or unavailable')
    return found[0]


def confluence_api_pages(space_key: str, env: dict | None = None) -> list:
    """All current pages of the space: `id`, `title`, `parentId`, `version`, `updated`.

    Search: all pages of a confluence space, page list with parents and versions, space page inventory
    """
    space = confluence_api_space(space_key, env)
    pages, path, params = [], f"wiki/api/v2/spaces/{space['id']}/pages", {'limit': 250, 'status': 'current'}
    while path:
        page = _confluence_get(path, params, env)
        for item in page.get('results', []):
            pages.append({'id': item['id'], 'title': item['title'], 'parentId': item.get('parentId'),
                          'version': item.get('version', {}).get('number'),
                          'updated': item.get('version', {}).get('createdAt', '')})
        path, params = _confluence_next(page)
    return pages


def confluence_api_page(page: str, env: dict | None = None) -> dict:
    """A page as raw JSON with the body in storage format; `page` — an id or a link.

    Search: confluence page raw json, page body in storage format, fetch a page by id or link
    """
    return _confluence_get(f'wiki/api/v2/pages/{confluence_api_page_id(page)}',
                           {'body-format': 'storage'}, env)


def confluence_api_page_text(page: dict, base_url: str = '') -> str:
    """A page as text: title, version, link, body.

    Search: confluence page as readable text, page title version and body in words, read a wiki page
    """
    head = [f"# {page['title']}",
            f"id {page['id']} · version {page.get('version', {}).get('number')} · "
            f"{page.get('version', {}).get('createdAt', '')[:10]}"]
    if base_url:
        head.append(f"{base_url}/wiki/pages/viewpage.action?pageId={page['id']}")
    body = page.get('body', {}).get('storage', {}).get('value', '')
    return '\n'.join(head) + '\n\n' + confluence_api_storage_text(body)


def confluence_api_tree(pages: list) -> str:
    """The page tree by indentation (over `parentId`); orphans hang from the root.

    Search: confluence page tree by indentation, hierarchy of space pages from parent ids, orphan pages of a space
    """
    ids = {p['id'] for p in pages}
    children: dict = {}
    for p in pages:
        parent = p['parentId'] if p['parentId'] in ids else None
        children.setdefault(parent, []).append(p)
    lines = []

    def walk(parent, depth):
        for p in sorted(children.get(parent, []), key=lambda x: x['title'].lower()):
            lines.append(f"{'  ' * depth}{p['title']}  [{p['id']}]")
            walk(p['id'], depth + 1)

    walk(None, 0)
    return '\n'.join(lines)


def confluence_api_export(space_key: str, out_dir: str, env: dict | None = None) -> list:
    """The whole space into a directory: `<id>.md` per page, `index.tsv` (id, parent, version, date, title path).

    Search: export a confluence space to markdown files, whole wiki to a directory with index, backup a space to disk

    Returns the page list (as `confluence_api_pages`) with a `path` field.
    """
    env = env or jira_api_env()
    os.makedirs(out_dir, exist_ok=True)
    pages = confluence_api_pages(space_key, env)
    by_id = {p['id']: p for p in pages}
    for p in pages:
        chain, cur = [], p
        while cur:
            chain.append(cur['title'])
            cur = by_id.get(cur['parentId'])
        p['path'] = ' / '.join(reversed(chain))
        text = confluence_api_page_text(confluence_api_page(p['id'], env), env['url'])
        with open(os.path.join(out_dir, f"{p['id']}.md"), 'w') as fh:
            fh.write(f"path: {p['path']}\n{text}\n")
    with open(os.path.join(out_dir, 'index.tsv'), 'w') as fh:
        for p in sorted(pages, key=lambda x: x['path']):
            fh.write(f"{p['id']}\t{p['parentId'] or ''}\t{p['version']}\t{p['updated'][:10]}\t{p['path']}\n")
    return pages


def confluence_api_search(cql: str, limit: int = 50, env: dict | None = None) -> list:
    """CQL search (v1 `rest/api/search`): `id`, `title`, `space`, `excerpt`, `url`.

    Search: cql search on confluence, find a page by text in the wiki, confluence search query
    """
    found = _confluence_get('wiki/rest/api/search', {'cql': cql, 'limit': limit}, env)
    out = []
    for r in found.get('results', []):
        content = r.get('content', {})
        out.append({'id': content.get('id'), 'title': content.get('title') or r.get('title'),
                    'space': r.get('resultGlobalContainer', {}).get('title', ''),
                    'excerpt': re.sub(r'@@@\w*@@@', '', r.get('excerpt', '')).strip(),
                    'url': r.get('url', '')})
    return out


def confluence_api_page_create(space_key: str, parent_id: str, title: str, storage: str,
                               env: dict | None = None, appearance: str = '') -> dict:
    """Create a page under `parent_id`; the body is storage XHTML. Returns the page JSON (`id`, `_links`).

    Search: create a confluence page under a parent, publish a page to a space, new wiki page with storage body

    ⚠ Publishing: everyone who sees the space sees the page — call only on request.
    An attached picture in the body is `<ac:image><ri:attachment ri:filename="x.png"/></ac:image>`;
    the attachment itself is placed by `confluence_api_attach` (it may go after creation —
    the link works by name).
    `appearance` (`full-width` / `fixed-width`) is the page width: not markup but the
    `content-appearance-published` and `-draft` properties; without them the page is
    narrow, centered.
    """
    env = env or jira_api_env()
    space = confluence_api_space(space_key, env)
    page = jira_api_request('POST', 'wiki/api/v2/pages', body={
        'spaceId': space['id'], 'status': 'current', 'title': title, 'parentId': str(parent_id),
        'body': {'representation': 'storage', 'value': storage}}, env=env, product='confluence')
    if appearance:
        confluence_api_page_appearance(page['id'], appearance, env)
    return page


def confluence_api_page_update(page_id: str, storage: str, title: str = '', message: str = '',
                               env: dict | None = None) -> dict:
    """Replace the page body (storage XHTML) with a new version; the title stays unless given.

    Search: replace a confluence page body, update a wiki page with a new version, edit page storage content

    ⚠ Publishing, like creation. The version number comes from the current page (+1):
    v2 answers 409 without it. Attachments are untouched — pictures by name keep working.
    """
    env = env or jira_api_env()
    current = confluence_api_page(page_id, env)
    return jira_api_request('PUT', f'wiki/api/v2/pages/{page_id}', body={
        'id': str(page_id), 'status': 'current', 'title': title or current['title'],
        'body': {'representation': 'storage', 'value': storage},
        'version': {'number': int(current['version']['number']) + 1, 'message': message}},
        env=env, product='confluence')


def confluence_api_page_appearance(page_id: str, appearance: str = 'full-width',
                                   env: dict | None = None) -> dict:
    """Set the page width (`full-width` / `fixed-width`) — idempotently, for both properties.

    Search: confluence page full width, set page width property, wide or fixed page layout

    Width is not markup but the `content-appearance-draft` and `content-appearance-published`
    properties; without them the page is narrow, centered. An existing different value gets a
    new version (PUT), a missing one — POST; a value equal to the target is not touched.

    Returns `{property key: value}` after the changes.
    """
    env = env or jira_api_env()
    props = _confluence_get(f'wiki/api/v2/pages/{page_id}/properties', None, env).get('results', [])
    for key in ('content-appearance-draft', 'content-appearance-published'):
        prop = next((p for p in props if p.get('key') == key), None)
        if prop and prop.get('value') == appearance:
            continue
        if prop:
            jira_api_request('PUT', f"wiki/api/v2/pages/{page_id}/properties/{prop['id']}", body={
                'key': key, 'value': appearance,
                'version': {'number': int(prop.get('version', {}).get('number', 0)) + 1}},
                env=env, product='confluence')
        else:
            jira_api_request('POST', f'wiki/api/v2/pages/{page_id}/properties',
                             body={'key': key, 'value': appearance}, env=env, product='confluence')
    return {key: appearance for key in ('content-appearance-draft', 'content-appearance-published')}


def confluence_api_attach(page_id: str, paths: list, env: dict | None = None) -> list:
    """Attach files to a page; returns the attachments (`id`, `title`).

    Search: attach files to a confluence page, upload attachments to a wiki page, add files to page children

    ⚠ Publishing, like the page. v2 has no upload — v1 `rest/api/content/{id}/child/attachment`
    with the same multipart as Jira (`jira_api_multipart`).
    """
    env = env or jira_api_env()
    raw, headers = jira_api_multipart(paths)
    result = jira_api_request('POST', f'wiki/rest/api/content/{page_id}/child/attachment',
                              env=env, timeout=60, raw=raw, headers=headers, product='confluence')
    return (result or {}).get('results', [])


def confluence_api_markdown_storage(md: str) -> str:
    """Markdown → Confluence storage XHTML: tables, fenced code, nested lists.

    Search: markdown to confluence storage xhtml, convert tables and code fences for confluence, markdown body for wiki publish

    The engine is python-markdown (`markdown` is imported inside the function — it is
    needed only for publishing), extensions `tables`, `fenced_code`, `sane_lists`,
    output — XHTML. Fenced blocks (```lang) become the `code` macro with a `language`
    parameter (without it code travels as plain text); `<pre><code>` without a language
    — the same macro without the parameter. Inline code stays `<code>`. The result is
    well-formed XML: broken storage Confluence rejects on save.
    """
    import markdown

    body = markdown.markdown(md, extensions=['tables', 'fenced_code', 'sane_lists'],
                             output_format='xhtml')
    return _CONFLUENCE_FENCE_RE.sub(_confluence_code_macro, body)


def confluence_api_markdown_title(md: str) -> tuple[str, str]:
    """The title from the first non-empty `# Title` line and markdown without it (left-shifted).

    Search: title from the first markdown heading, h1 line as page title, markdown without its title line

    Without a leading H1 line — `('', md)`: the title is then taken as a parameter.
    """
    lines = md.split('\n')
    for i, line in enumerate(lines):
        if not line.strip():
            continue
        match = re.fullmatch(r'#\s+(.*\S)', line.strip())
        if match:
            return match.group(1), '\n'.join(lines[i + 1:]).lstrip()
        break
    return '', md


def confluence_api_markdown_publish(source: str, space_key: str = '', parent_id: str = '',
                                    page_id: str = '', title: str = '',
                                    appearance: str = 'full-width', message: str = '',
                                    env: dict | None = None) -> dict:
    """Publish a Markdown file (or markdown itself) as a page: create or update.

    Search: publish a markdown file to confluence, markdown to wiki page create or update, push a document into the space

    ⚠ Publishing: everyone who sees the space will see the page — call only on request.
    The default width is `full-width` — narrow centered pages are not wanted;
    `appearance=''` — leave the current one.

    `source` — a path to a .md file or markdown as text (a file if `os.path.isfile`).
    Title: explicit `title`, else the H1 from the text (then it is removed from the
    body); on update without either — the old one. Exactly one addressee: `page_id`
    (id or link) — update, `space_key` + `parent_id` — create under the parent.

    Returns `{'id', 'title', 'url', 'action': 'created'|'updated'}`.

    Raises:
        ValueError: not exactly one addressee, or the new page has no title.
    """
    env = env or jira_api_env()
    if bool(page_id) == bool(space_key and parent_id):
        raise ValueError('exactly one addressee is needed: `page_id` (update) '
                         'or `space_key` with `parent_id` (create)')
    md = _confluence_md_text(source)
    md_title, body = confluence_api_markdown_title(md)
    title = title or md_title
    storage = confluence_api_markdown_storage(body)
    if page_id:
        page_id = confluence_api_page_id(page_id)
        page = confluence_api_page_update(page_id, storage, title=title, message=message, env=env)
        if appearance:
            confluence_api_page_appearance(page_id, appearance, env)
        action = 'updated'
    else:
        if not title:
            raise ValueError('no title: the text has no `# Title` H1 line, and `title` is not set')
        page = confluence_api_page_create(space_key, confluence_api_page_id(parent_id), title,
                                         storage, env=env, appearance=appearance)
        action = 'created'
    page_id = str(page.get('id') or page_id)
    url = f"{env['url']}/wiki/pages/viewpage.action?pageId={page_id}" if env.get('url') else ''
    return {'id': page_id, 'title': page.get('title') or title, 'url': url, 'action': action}


def confluence_api_storage_text(storage: str) -> str:
    """Storage XHTML of Confluence → markdown-like text.

    Search: confluence storage to markdown like text, read storage xhtml as plain text, wiki body to readable text
    """
    soup = BeautifulSoup(storage or '', 'html.parser')
    text = _confluence_node(soup)
    return re.sub(r'\n{3,}', '\n\n', text).strip()


def _confluence_get(path, params, env):
    return jira_api_request('GET', path, params=params, env=env, product='confluence')


def _confluence_next(page):
    nxt = page.get('_links', {}).get('next')
    if not nxt:
        return None, None
    parsed = urllib.parse.urlparse(nxt)
    return parsed.path.lstrip('/'), dict(urllib.parse.parse_qsl(parsed.query))


def _confluence_node(node) -> str:
    if isinstance(node, NavigableString):
        return re.sub(r'\s+', ' ', str(node))
    if not isinstance(node, Tag):
        return ''
    name = node.name
    if name == 'ac:structured-macro':
        macro = node.get('ac:name', '')
        body = node.find('ac:plain-text-body')
        if body is not None:
            lang = node.find('ac:parameter', {'ac:name': 'language'})
            return f"\n```{lang.get_text() if lang else ''}\n{body.get_text()}\n```\n"
        rich = node.find('ac:rich-text-body')
        inner = _confluence_children(rich) if rich else ''
        if macro in ('info', 'note', 'warning', 'tip', 'panel', 'expand'):
            return f'\n[{macro}] {inner.strip()}\n'
        return inner or (f'[{macro}]' if macro not in ('toc', 'children', 'anchor') else '')
    if name == 'ac:link':
        page = node.find('ri:page')
        label = node.find(['ac:plain-text-link-body', 'ac:link-body'])
        title = page.get('ri:content-title', '') if page else ''
        return f"[{(label.get_text() if label else '') or title}]"
    if name == 'ac:image':
        att = node.find('ri:attachment')
        return f"[picture: {att.get('ri:filename', '') if att else ''}]"
    if name in ('ri:attachment',):
        return f"[attachment: {node.get('ri:filename', '')}]"
    if name == 'ac:adf-extension':
        # the ADF panel: content lives in ac:adf-content, ac:adf-fallback is its HTML twin
        kind = node.find('ac:adf-attribute', {'key': 'panel-type'})
        content = node.find('ac:adf-content')
        inner = _confluence_children(content).strip() if content else ''
        return f"\n[{kind.get_text() if kind else 'panel'}] {inner}\n" if inner else ''
    if name == 'ac:task':
        body = node.find('ac:task-body')
        status = node.find('ac:task-status')
        mark = 'x' if status and status.get_text() == 'complete' else ' '
        return f"- [{mark}] {_confluence_children(body).strip() if body else ''}\n"
    if name in ('ac:parameter', 'ac:placeholder', 'ac:adf-attribute', 'ac:adf-fallback',
                'ac:task-id', 'ac:task-uuid', 'ac:task-status'):
        return ''
    if name == 'br':
        return '\n'
    if name == 'a':
        label, href = node.get_text().strip(), node.get('href', '')
        return f'{label} ({href})' if href and href != label else (label or href)
    if name == 'code':
        return f'`{node.get_text()}`'
    if name == 'pre':
        return f'\n```\n{node.get_text()}\n```\n'
    if re.fullmatch(r'h[1-6]', name):
        return '\n' + '#' * (int(name[1]) + 1) + ' ' + _confluence_children(node).strip() + '\n\n'
    if name == 'li':
        return '- ' + _confluence_children(node).strip().replace('\n', '\n  ') + '\n'
    if name in ('ul', 'ol'):
        return '\n' + _confluence_children(node) + '\n'
    if name == 'tr':
        cells = [_confluence_children(c).strip().replace('\n', ' ').replace('|', '\\|')
                 for c in node.find_all(['td', 'th'], recursive=False)]
        return '| ' + ' | '.join(cells) + ' |\n'
    if name == 'table':
        return '\n' + _confluence_children(node) + '\n'
    if name in ('p', 'div', 'blockquote'):
        return _confluence_children(node).strip() + '\n\n'
    return _confluence_children(node)


def _confluence_children(node) -> str:
    return ''.join(_confluence_node(c) for c in node.children)


_CONFLUENCE_FENCE_RE = re.compile(r'<pre><code(?: class="language-([^"\s]+)")?>(.*?)</code></pre>', re.S)


def _confluence_code_macro(match) -> str:
    """`<pre><code class="language-X">` from fenced_code → the `code` macro with CDATA."""
    lang, code = match.group(1), html.unescape(match.group(2))
    code = code.replace(']]>', ']]]]><![CDATA[>')  # `]]>` would close the CDATA too early
    param = f'<ac:parameter ac:name="language">{lang}</ac:parameter>' if lang else ''
    return (f'<ac:structured-macro ac:name="code">{param}'
            f'<ac:plain-text-body><![CDATA[{code}]]></ac:plain-text-body></ac:structured-macro>')


def _confluence_md_text(source: str) -> str:
    """Markdown from `source`: the file content if it is a path, otherwise the string itself."""
    if os.path.isfile(source):
        with open(source) as fh:
            return fh.read()
    return source


def _confluence_main():
    parser = ToolArgumentParser(description='Confluence Cloud: page, tree, export, search.')
    parser.add_argument('--root', default='.', help='the project directory with .env.local')
    sub = parser.add_subparsers(dest='cmd', required=True)
    p_page = sub.add_parser('page', help='the page as text')
    p_page.add_argument('page', help='an id or a link')
    p_page.add_argument('--json', action='store_true')
    p_tree = sub.add_parser('tree', help='the space tree')
    p_tree.add_argument('space')
    p_export = sub.add_parser('export', help='the whole space into a directory')
    p_export.add_argument('space')
    p_export.add_argument('out_dir')
    p_search = sub.add_parser('search', help='CQL search')
    p_search.add_argument('cql')
    p_search.add_argument('--limit', type=int, default=50)
    p_publish = sub.add_parser('publish', help='publish a Markdown file as a page')
    p_publish.add_argument('file', help='a .md file or markdown as text')
    p_publish.add_argument('--space', default='', help='the space key (creation)')
    p_publish.add_argument('--parent', default='', help='the parent: id or link (creation)')
    p_publish.add_argument('--page', default='', help='the page: id or link (update)')
    p_publish.add_argument('--title', default='', help='a title instead of the file H1')
    p_publish.add_argument('--width', default='full-width', choices=['full-width', 'fixed-width', 'none'],
                           help='page width; none — leave it alone')
    p_publish.add_argument('--message', default='', help='the version comment (update)')
    p_publish.add_argument('--dry', action='store_true', help='the title and storage XHTML, no API calls')
    args = parser.parse_args()

    try:
        if args.cmd == 'publish' and args.dry:
            md_title, body = confluence_api_markdown_title(_confluence_md_text(args.file))
            print(f'title: {args.title or md_title}')
            print(confluence_api_markdown_storage(body))
            return
        env = jira_api_env(args.root)
        if args.cmd == 'page':
            page = confluence_api_page(args.page, env)
            print(json.dumps(page, ensure_ascii=False, indent=2) if args.json
                  else confluence_api_page_text(page, env['url']))
        elif args.cmd == 'tree':
            print(confluence_api_tree(confluence_api_pages(args.space, env)))
        elif args.cmd == 'export':
            pages = confluence_api_export(args.space, args.out_dir, env)
            print(f'{len(pages)} pages → {args.out_dir} (index.tsv)')
        elif args.cmd == 'search':
            rows = list(confluence_api_search(args.cql, args.limit, env))
            for r in rows:
                print(f"{r['id']}\t{r['space']}\t{r['title']}\t{r['excerpt'][:120]}")
            # the summary is needed even at zero: silent empty output is indistinguishable from a hung search.
            note = f' (limit {args.limit})' if len(rows) == args.limit else ''
            print(f'total: {len(rows)} pages{note}')
        elif args.cmd == 'publish':
            result = confluence_api_markdown_publish(
                args.file, space_key=args.space, parent_id=args.parent, page_id=args.page,
                title=args.title, appearance='' if args.width == 'none' else args.width,
                message=args.message, env=env)
            print(f"{result['action']} {result['id']} {result['url']}")
    except (RuntimeError, ValueError) as err:
        sys.exit(f'confluence: {err}')


if __name__ == '__main__':
    _confluence_main()
