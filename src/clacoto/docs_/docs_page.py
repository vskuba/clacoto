"""Read a documentation page into its parts: title, main point, keywords, sections, links.

Search: parse a documentation page, read page head, markdown sections and links of a doc
Documentation: docs_lint

The shape is described in `docs/rule/pattern_docs.md`. The lint, the search and the contents
table all read a page through this module, so they cannot disagree about what a page says.
Nothing is judged here: a missing part comes back empty, and the lint decides what that means.
"""
import re
from pathlib import Path

DOCS_PAGE_FOLDERS = ('guide', 'rule', 'tool', 'reference')
DOCS_PAGE_MARK = 'docs_lint:'

_FENCE = re.compile(r'^\s*(```+|~~~+)')
_HEADING = re.compile(r'^(#{1,6})\s+(.+?)\s*$')
_NUMBER = re.compile(r'^(\d+(?:\.\d+)*)\.?\s+(.+)$')
_LINK = re.compile(r'(?<!!)\[[^\]]*\]\(([^)\s]+)\)')
_CODE = re.compile(r'`[^`]*`')
_ALLOW = re.compile(r'<!--\s*pattern_lint:\s*allow\s+(\w+)\s*(?:—|--|-)\s*(.+?)\s*-->')
_GENERATED = re.compile(r'<!--\s*docs_lint:\s*generated\s*(?:—|--|-)\s*(.+?)\s*-->')
_SYNCED = re.compile(r'\n*<!--\s*docs_lint:synced\b((?:(?!-->).)*)-->\s*\Z', re.S)


def docs_page(path) -> dict:
    """Read one page file into its parts.

    Search: read a documentation page, page title and summary, page keywords

    Args:
        path: the markdown file.

    Returns:
        dict: the parts `docs_page_parse` names, plus `path`, `name` (the stem) and `folder`
        (the name of the folder the file lies in).
    """
    path = Path(path)
    page = docs_page_parse(path.read_text(encoding='utf-8'))
    return {'path': str(path), 'name': path.stem, 'folder': path.parent.name, **page}


def docs_page_parse(text: str) -> dict:
    """Split the text of a page into its parts.

    Search: parse markdown page head, sections with numbers, links outside code

    Args:
        text: the whole markdown text.

    Returns:
        dict: `title`, `about` (the part after the dash), `summary` (the first blockquote),
        `search` (list of phrases), `sections` (`level`, `number`, `title`, `line`), `links`
        (`target`, `line`), `code` (`line`, `text` of every line inside a fence), `allows`
        (`rule`, `why`, `line`), `generated` (the render command or an empty string), `synced`
        (the raw rows of the fingerprint block; it counts only at the very end of the page), `body` (the text without that block) and
        `lines` (how many lines the body has).
    """
    found = _SYNCED.search(text)
    synced = [row.strip() for row in found.group(1).splitlines()[1:] if row.strip()] if found else []
    body = (_SYNCED.sub('\n', text).rstrip() + '\n') if found else text
    page = {'title': '', 'about': '', 'summary': '', 'search': [], 'sections': [], 'links': [],
            'code': [], 'allows': [], 'generated': '', 'synced': synced, 'body': body,
            'lines': len(body.splitlines())}
    fence, quote = '', []
    for number, line in enumerate(body.splitlines(), 1):
        mark = _FENCE.match(line)
        if fence:
            if mark and mark.group(1).startswith(fence):
                fence = ''
            else:
                page['code'].append({'line': number, 'text': line})
            continue
        if mark:
            fence = mark.group(1)
            continue
        _prose_line(page, quote, number, line)
    page['summary'] = ' '.join(part for part in quote if part)
    return page


def _prose_line(page: dict, quote: list, number: int, line: str) -> None:
    """Add what one line outside a code fence says to the page."""
    head = _HEADING.match(line)
    if head and len(head.group(1)) == 1 and not page['title']:
        page['title'], _, page['about'] = (part.strip() for part in head.group(2).partition(' — '))
    elif head:
        numbered = _NUMBER.match(head.group(2))
        page['sections'].append({'level': len(head.group(1)), 'line': number,
                                 'number': numbered.group(1) if numbered else '',
                                 'title': numbered.group(2) if numbered else head.group(2)})
    elif line.startswith('>') and not page['sections'] and not page['search']:
        quote.append(line[1:].strip())
    elif line.startswith('Search:') and not page['sections'] and not page['search']:
        page['search'] = [one.strip() for one in line[7:].split(',') if one.strip()]
    for allow in _ALLOW.finditer(_CODE.sub('', line)):
        page['allows'].append({'rule': allow.group(1), 'why': allow.group(2), 'line': number})
    made = _GENERATED.search(_CODE.sub('', line))
    if made:
        page['generated'] = made.group(1)
    for link in _LINK.finditer(_CODE.sub('', line)):
        page['links'].append({'target': link.group(1), 'line': number})
