"""The encyclopedia as a witness: Wikipedia where a plain request gets a 403.

Search: wikipedia when a plain request gets a 403, encyclopedia as a witness for a brand, match a signboard with the real brand owner
Documentation: osint_traces

Match a signboard with the real owner of a brand (whose "Ariete" makes
kettles, whose makes glasses), find a merger deal's date, catch trademark
homonyms — almost all of this is already written in Wikipedia, but a fetch with
a browser UA gets a 403: the foundation asks you to introduce yourself. Hence
the tool: the same request, but with an introducing UA, plus two APIs — the
REST extract and the full page text.

## What is here

* `osint_wiki_summary` — the extract (first paragraph + URL) via the REST API;
* `osint_wiki_text` — the page text (all or just the intro) via
  action API, plain text.

⚠ Redirects are follows=1: `Ariete` may land on a disambiguation page — check
`title` in the answer and follow links more precisely.
⚠ Wikipedia is a witness, not an arbiter: a fact in a report carries a link to
the article, not a paraphrase.
"""
import argparse
import urllib.parse

import httpx

# The foundation asks for a UA with contact info; a browser UA their WAF reads as a bot and 403s.
OSINT_WIKI_UA = {'User-Agent': 'research-script/1.0 (contact: intel@example.com)'}


def osint_wiki_summary(lang: str, title: str, *, timeout: float = 15.0) -> dict:
    """The article extract: title, description, first paragraph, link.

    Search: wikipedia article extract, first paragraph and description of an article, who makes this brand from wikipedia

    Args:
        lang: the language subdomain (`it`, `ru`, `en`, …).
        title: the article title (quotes and spaces are URL-encoded).
        timeout: seconds per request.

    Returns:
        {'ok': bool, 'title': '…', 'extract': '…', 'url': '…',
         'error': in words (empty on success)}
    """
    q = urllib.parse.quote(title.replace(' ', '_'), safe='()_-,')
    try:
        r = httpx.get(f'https://{lang}.wikipedia.org/api/rest_v1/page/summary/{q}',
                      headers=OSINT_WIKI_UA, follow_redirects=True,
                      timeout=timeout)
        js = r.json()
    except (httpx.HTTPError, ValueError) as e:
        return {'ok': False, 'title': title, 'extract': '', 'url': '',
                'error': f'{type(e).__name__}'}
    return {'ok': r.status_code == 200 and 'extract' in js,
            'title': js.get('title', title),
            'extract': js.get('extract', ''),
            'url': (js.get('content_urls', {}).get('desktop', {}) or {}).get('page', ''),
            'error': '' if r.status_code == 200 else f'HTTP {r.status_code}'}


def osint_wiki_text(lang: str, title: str, *, intro: bool = True,
                    timeout: float = 20.0) -> dict:
    """The article text plain: the intro (`intro`) or the whole page.

    Search: wikipedia article text plain, intro or whole page from the encyclopedia, clean wiki text without html

    Args:
        lang: the language subdomain.
        title: the article title.
        intro: True — the first paragraph only; False — the whole page.
        timeout: seconds per request.

    Returns:
        {'ok': bool, 'title': '…', 'text': '…', 'error': in words}
    """
    # exintro means "intro only"; without it the API returns the whole page.
    params = {'action': 'query', 'format': 'json', 'redirects': '1',
              'prop': 'extracts', 'explaintext': '1', 'titles': title,
              **({'exintro': '1'} if intro else {})}
    try:
        r = httpx.get(f'https://{lang}.wikipedia.org/w/api.php', params=params,
                      headers=OSINT_WIKI_UA, timeout=timeout)
        js = r.json()
    except (httpx.HTTPError, ValueError) as e:
        return {'ok': False, 'title': title, 'text': '',
                'error': f'{type(e).__name__}'}
    pages = (js.get('query', {}).get('pages') or {})
    for p in pages.values():
        if p.get('extract'):
            return {'ok': True, 'title': p.get('title', title),
                    'text': p['extract'], 'error': ''}
    return {'ok': False, 'title': title, 'text': '', 'error': 'empty extract'}


if __name__ == '__main__':
    _P = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    _P.add_argument('lang')
    _P.add_argument('title')
    _P.add_argument('--full', action='store_true', help='the full text, not the intro')
    _a = _P.parse_args()
    if _a.full:
        _res = osint_wiki_text(_a.lang, _a.title, intro=False)
        print(_res['title'], _res['error'])
        print(_res['text'])
    else:
        _res = osint_wiki_summary(_a.lang, _a.title)
        print(_res['title'], _res['url'], _res['error'])
        print(_res['extract'])
    raise SystemExit(0 if _res.get('ok') else 1)
