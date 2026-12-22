# web_insta — list and download Instagram media without a browser

> Instagram gives an anonymous crawler a rendered polaris JSON with post candidates. `web_insta` extracts the media list and downloads the files, without a browser and without a login.

Search: download instagram photos without login, instagram post media urls, list instagram profile media, save instagram carousel images

## 1. Purpose

`web_insta` reads an Instagram profile or post URL, extracts the media candidates from the page dump and downloads the chosen images. `web_insta_posts` returns the list (`pk`, `taken_at`, `url`, `w`, `h`); `web_insta_download` downloads the rows into a directory and returns a manifest.

Use it for a public profile or a post when no login is available. A private profile or a login-only post is not reachable this way.

## 2. Commands

```bash
PYTHONPATH=clacoto-tools python3 -m clacoto_tools.web_.web_insta https://www.instagram.com/example/ --out /tmp/insta
PYTHONPATH=clacoto-tools python3 -m clacoto_tools.web_.web_insta https://www.instagram.com/p/ABC123/
```

`--out DIR` downloads the media; without it the command prints the list. `web_insta_posts(url)`
also takes a bare username (no `http`), which becomes `https://www.instagram.com/<user>/`.
Both functions take `proxy=''` for an exit. `web_insta_download(posts, out, concurrency)` takes the rows from `web_insta_posts` and returns
`{'file', 'pk', 'taken_at'}` rows (an error is `{'err', 'pk'}`); `concurrency` (default 6) is a
Python-only argument.

## 3. How it works

The page is requested with a search-engine user agent, because an ordinary browser agent gets a login stub without media. The parser scans the dump for `"image_versions2":{"candidates":` blocks, takes the largest candidate by pixels and associates it with the last `pk` (and `taken_at`) in the 3000 characters before the block. Carousel elements each have their own candidates; deduplication is by that `pk`. URL ampersands in the dump are restored before download; the CDN signature is bound to IP and user agent and expires.

`web_insta_download` fetches the signed URL directly, not through a browser, and names the file by the first 32 hex of the content's sha256 (always `.jpg`); a hash already in `posts.json` is not fetched again. The registry is appended, and a failed download is reported as an error row.

## 4. Known problems

- **A private profile or a login-only post returns no media.** The crawler UA sees only what Instagram exposes anonymously.
- **A signed URL expires and is bound to the request.** Download promptly; reusing a URL later gives a 403.
- **The user agent matters.** A normal browser agent gets a login stub; use the module's request, not a manual `curl`.
- **Carousel deduplication depends on the `pk` association.** A changed dump format may duplicate or miss items; inspect the list before downloading. The `pk` is the last one in the 3000 characters before the block — a block with no `pk` of its own inherits the previous one and may be deduplicated away.
- **The list can be long.** Pass a concurrency (Python only) and check the manifest for errors; the module does not retry a failed CDN fetch.
- **The page is not rendered by a browser.** A post whose media is created only by JavaScript after login is not in the dump.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          592bb3f3
web_insta     bf371292
-->
