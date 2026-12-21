"""Tests of `web_menu`: cutting the navigation out of the markup — offline, HTML as a fixture.

The downloader is substituted: the links are cut by the markup's rules, not by a live page.
"""
import asyncio

import pytest

import clacoto_tools.web_.web_peek as peek_mod
from clacoto_tools.web_.web_menu import _text_of, web_menu_fetch, web_menu_links

# The menu is built standard: `header`>`nav`>`ul.menu`, plus the mobile `ul#mobile-nav`
# with the same captions. In `main` and `footer` — links-that-are-not-sections.
PAGE = """
<html><body>
<header id="top">
  <nav><ul class="main-menu">
    <li><a href="/catalog"> Catalog&amp;&nbsp;more </a></li>
    <li><a href="/sale?utm=1&amp;lang=ru">Sale</a></li>
    <li><a href="#"><svg viewBox="0 0 1 1"></svg></a></li>
    <li><a href="mailto:hi@site.test">hi@site.test</a></li>
    <li><a href="/promo"><b>Laptops</b> without an overprice — check the selection and save daily, this is a long banner in the menu</a></li>
  </ul></nav>
</header>
<main>
  <a href="/product/1">Product 1</a>
  <a href="#reviews">Reviews</a>
</main>
<footer><a href="/about">About</a></footer>
<ul id="mobile-nav"><li><a href="/catalog-dup">Catalog&nbsp;MORE</a></li></ul>
</body></html>
"""


# ————— parsing the markup —————

def test_only_navigation_blocks_are_read():
    """Sections — only from nav/ul.menu/header; products and the basement — past them."""
    texts = [row['text'] for row in web_menu_links(PAGE)]
    assert 'Product 1' not in texts and 'About' not in texts
    assert texts[0] == 'Catalog& more'


def test_text_collapses_and_unescapes():
    """The caption is the visible text: nested tags eaten, entities parsed, spaces collapsed."""
    assert _text_of(' <b>Home</b>\n page &amp;\u00a0go ') == 'Home page & go'


def test_href_entities_resolved():
    """`&amp;` in href is parsed before urljoin, otherwise an entity-address leads nowhere."""
    rows = {r['text']: r['url'] for r in web_menu_links(PAGE)}
    assert rows['Sale'] == '/sale?utm=1&lang=ru'


def test_empty_and_service_links_skipped():
    """An icon without text, `#`, `mailto:` — not sections."""
    urls = [r['url'] for r in web_menu_links(PAGE)]
    assert '' not in urls and not any(u.startswith(('mailto:', '#')) for u in urls)
    assert all(r['text'] for r in web_menu_links(PAGE))


def test_long_label_is_a_banner_not_a_section():
    """A caption longer than text_max is a banner inside the menu, we throw it out."""
    texts = [r['text'] for r in web_menu_links(PAGE)]
    assert not any('Laptops' in t for t in texts)
    # with the same text, but a grown limit, the banner comes back
    assert any('Laptops' in r['text'] for r in web_menu_links(PAGE, text_max=120))


def test_dedup_by_label_first_wins():
    """The mobile menu repeats the desktop one (case does not matter) — one entry, the first by the markup."""
    rows = [r for r in web_menu_links(PAGE) if r['text'].casefold() == 'catalog& more']
    assert len(rows) == 1 and rows[0]['url'] == '/catalog'


def test_order_follows_markup():
    """The order of the menu is the order in the markup, there is no alphabet here."""
    assert [r['text'] for r in web_menu_links(PAGE)][:2] == ['Catalog& more', 'Sale']


def test_relative_urls_resolved_with_base_and_without():
    """With base — absolute addresses, without it — as in the markup."""
    with_base = web_menu_links('<nav><a href="/catalog">C</a></nav>',
                               'https://shop.test/deep/page')
    assert with_base[0]['url'] == 'https://shop.test/catalog'
    assert web_menu_links('<nav><a href="/catalog">C</a></nav>')[0]['url'] == '/catalog'


def test_empty_html_gives_nothing():
    assert web_menu_links('') == [] and web_menu_links(None) == []


# ————— the downloader (substituted) —————

def test_fetch_parses_page_under_the_base_url(monkeypatch):
    """One call: the page is downloaded, the addresses built up from its own URL."""
    async def fake_peek(url, timeout=15, headers=None, proxy=''):
        return {'status': 200, 'text': PAGE}
    monkeypatch.setattr(peek_mod, 'web_peek', fake_peek)

    rows = asyncio.run(web_menu_fetch('https://shop.test/'))
    assert rows[0]['url'] == 'https://shop.test/catalog'


def test_fetch_refuses_bad_answer(monkeypatch):
    """Non-2xx or an empty body — a RuntimeError, not an empty list of "there are no sections"."""
    async def fake_peek(url, timeout=15, headers=None, proxy=''):
        return {'status': code, 'text': body}

    for code, body in ((404, ''), (200, '')):
        monkeypatch.setattr(peek_mod, 'web_peek', fake_peek)
        with pytest.raises(RuntimeError, match='answered'):
            asyncio.run(web_menu_fetch('https://shop.test/'))
