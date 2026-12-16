"""
The site's sections from its navigation: a caption and an address, without a browser.

Search: sections of a site from its navigation, menu captions and links without a browser, which sections does this site have

The question "which sections does this site have" is asked constantly — a catalog walk,
building a map, a check after publishing, — and each time it is answered afresh: they download
the page, pull out the `<a>`, and separate the sections from the footer and the header by eye.
The work is the same, but everyone has their own heuristic, and each has its own holes.

The parsing works over ready HTML, not over a live page: downloading is what `web_peek`
knows how to do, and a second downloader inside has nothing to do. The line-by-line craft is
separating the navigation from everything else.

## ⚠ What counts as navigation

Links inside `<nav>`, a `<ul>` with "menu"/"nav" in the class or id, and `<header>`.
This is enough for the overwhelming majority of sites — menus have been built exactly like
this for fifteen years already. What is not in these blocks, the function will not return:
an honest shortfall is better than a list where half is links from the basement.

## ⚠⚠ The caption is what a person sees, not the `title` and not a piece of the address

The text is gathered from the whole contents of the link, together with nested tags, and is
collapsed over whitespace. Icon links (empty text) are thrown out: that is the basket and the
search, not sections. Long ones (`text_max`) — also: that is how banners inside a menu are
built, and "Laptops without an overprice Check our selection" is not a section name.

## ⚠ One section — one entry

The menu repeats itself: the desktop one and the mobile one, the header and the megamenu.
Links collapse by the caption, the first wins — it is from the main menu, it comes earlier in
the markup.
"""
import argparse
import asyncio
import html as html_mod
import json
import re
import sys
from pathlib import Path
from urllib.parse import urljoin

if __package__ in (None, ''):
    _here = str(Path(__file__).resolve().parent)
    sys.path[:] = [item for item in sys.path if item not in ('', '.', _here)]
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
    import clacoto_path  # noqa: F401,E402  — lays out hooks/, scripts/ and src/ onto the path itself

# The blocks inside which we look for links. For fifteen years menus have been built this
# way, and the list is closed on purpose: an open one ("any `ul`") drags in the basement and
# the column of products, and cleaning the result afterwards is dearer than falling short here.
_MENU_BLOCKS = (
    r'<nav\b[^>]*>(.*?)</nav>',
    r'<header\b[^>]*>(.*?)</header>',
    r'<ul\b[^>]*(?:class|id)="[^"]*(?:menu|nav)[^"]*"[^>]*>(.*?)</ul>',
    r'<div\b[^>]*(?:class|id)="[^"]*(?:menu|nav)[^"]*"[^>]*>(.*?)</div>',
)

_LINK = re.compile(r'<a\b[^>]*\bhref="([^"]*)"[^>]*>(.*?)</a>', re.S | re.I)
_TAG = re.compile(r'<[^>]+>')
_SPACE = re.compile(r'\s+')

# What sections never are. Service addresses (`mailto:`, `tel:`, `#`) and anchors —
# that is communication and toggles, not parts of the site.
_SKIP_PREFIX = ('#', 'javascript:', 'mailto:', 'tel:', 'viber:', 'data:')


def web_menu_links(html: str, base_url: str = '', text_max: int = 60) -> list:
    """The sections from the page's navigation: `[{'text': …, 'url': …}, …]`.

    Search: sections from the page navigation, menu text and url pairs, site section list from html

    Args:
        html: the page's body as is — for example, from `web_peek(...)['text']`.
        base_url: the address relative to which the links are built up. Empty —
            the addresses are returned as in the markup.
        text_max: longer than this a caption counts as a banner, not a section.

    The order — is the order in the markup: it is the order of the menu the site's
    author intended. Sorting by alphabet would mean losing this knowledge.
    """
    out, seen = [], set()

    for inner in _menu_areas(html or ''):
        for href, body in _LINK.findall(inner):
            text = _text_of(body)
            if not text or len(text) > int(text_max):
                continue
            if text.casefold() in seen:
                continue
            url = html_mod.unescape((href or '').strip())
            if not url or url.startswith(_SKIP_PREFIX):
                continue

            seen.add(text.casefold())
            out.append({'text': text,
                        'url': urljoin(base_url, url) if base_url else url})

    return out


async def web_menu_fetch(url: str, text_max: int = 60, timeout: float = 15,
                         headers: dict | None = None,
                         proxy: str = '') -> list:
    """The same, but the page it downloads itself — one line for the whole question.

    Search: download the page and list its menu, one line for the sections question, fetch and parse site menu

    Args:
        proxy: which exit to go through; empty — from the machine's address. ⚠ A request
            to someone else's site leaves our address there: whoever later comes to this
            same platform through the exit will find themselves tied to it by themselves.

    Raises:
        RuntimeError: the site answered not with a page (a code that is not 2xx or an empty body).
    """
    from clacoto.web_.web_peek import web_peek

    answer = await web_peek(url, timeout=timeout, headers=headers,
                            proxy=proxy)
    code = int(answer.get('status') or 0)
    body = answer.get('text') or ''
    if not 200 <= code < 300 or not body:
        raise RuntimeError(f'{url} answered {code or "with silence"}')

    return web_menu_links(body, url, text_max)


# ── implementation details ──────────────────────────────────────────────────

def _menu_areas(html: str) -> list:
    """The pieces of markup inside which it makes sense to look for sections.

    ⚠ Blocks can nest into each other (`nav` inside `header`), and one and the same
    link will be met twice. This is not a trouble: the collapse by the caption above will
    leave the first one, and it is from the block that stands earlier in the markup.
    """
    areas = []
    for pattern in _MENU_BLOCKS:
        areas.extend(re.findall(pattern, html, re.S | re.I))

    return areas


def _text_of(body: str) -> str:
    """The link's caption: everything visible inside it, collapsed over whitespace."""
    return _SPACE.sub(' ', html_mod.unescape(_TAG.sub(' ', body))).strip()


def _main() -> int:
    parser = argparse.ArgumentParser(
        prog='python -m web_.web_menu',
        description='Site sections from its navigation: a caption and an address.')
    parser.add_argument('url', help='the page address')
    parser.add_argument('--text-max', type=int, default=60,
                        help='longer than this a caption counts as a banner')
    parser.add_argument('--json', action='store_true', help='JSON output')
    args = parser.parse_args()

    try:
        rows = asyncio.run(web_menu_fetch(args.url, args.text_max))
    except Exception as fault:
        print(f'error: {fault}', file=sys.stderr)
        return 1

    if args.json:
        print(json.dumps(rows, ensure_ascii=False, indent=2))
    else:
        for row in rows:
            print(f'{row["text"]:40} {row["url"]}')
        print(f'— sections: {len(rows)}')

    return 0


if __name__ == '__main__':
    raise SystemExit(_main())
