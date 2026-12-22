# web_menu — the site's sections from its navigation

> Which sections does this site have? `web_menu` parses the navigation blocks of a page and returns captions and addresses, without a browser and without a per-site heuristic.

Search: list site sections from navigation, extract menu links without a browser, site map captions and urls, which sections does a site have

## 1. Purpose

`web_menu` returns the sections a site advertises in its navigation: a caption and an address. `web_menu_links` parses ready HTML; `web_menu_fetch` downloads the page and returns the same list. It reads `<nav>`, `<header>`, and a `<ul>` or `<div>` with a menu/nav class or id; links outside those blocks are not returned.

Use it for a catalog walk, a site map or a check after publishing. It does not crawl the whole page and does not guess a section from a footer link.

## 2. Commands

```bash
PYTHONPATH=clacoto-tools python3 -m clacoto_tools.web_.web_menu https://example.com --text-max 40
PYTHONPATH=clacoto-tools python3 -m clacoto_tools.web_.web_menu https://example.com --json
```

`--text-max N` treats a longer caption as a banner and drops it; `--json` prints one JSON list. From Python, `web_menu_links(html, base_url, text_max)` works on a saved HTML string; `web_menu_fetch(url, text_max, timeout, headers, proxy)` downloads and parses.

## 3. How it works

The parser finds navigation blocks, walks their links (double-quoted `href` only), collects the visible text including nested tags, collapses whitespace and drops icon links with empty text. Captions starting with `#`, `javascript:`, `mailto:`, `tel:`, `viber:` or `data:` are service addresses, not sections. A caption longer than `text_max` is treated as a banner inside a menu, not a section name. Duplicate captions (matched case-insensitively) collapse to the first block found — blocks are tried in the order `<nav>`, `<header>`, `<ul>`, `<div>`, not in document order.

The module works on ready HTML; downloading is `web_peek`'s job, and `web_menu_fetch` is a convenience over it. `web_menu_fetch` raises `RuntimeError` when the page answers non-2xx or with an empty body. It raises no browser and runs no page scripts, so a menu rendered only by JavaScript is not visible.

## 4. Known problems

- **A JS-rendered menu is invisible.** The parser sees the HTML that was served; use a browser tool for a client-rendered navigation.
- **A link outside the recognized blocks is omitted.** That is an honest shortfall; a footer or a basement link is not a section.
- **A long caption is dropped as a banner.** Raise `--text-max` if a legitimate section name is long.
- **An icon link is skipped.** A basket or a search icon is not a section; a section with only an icon needs a different source.
- **Duplicate captions keep the first block type.** A `<nav>` copy beats a `<header>` copy even when the header stands earlier in the markup.
- **The page may redirect or require a login.** `web_menu_fetch` takes headers and a proxy, but a session-only menu is not a public navigation.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          7af54c10
web_menu      c30067c2
-->
