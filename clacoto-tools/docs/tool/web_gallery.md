# web_gallery — full-size photos from an ordinary gallery page

> A gallery page gives thumbnails in lazy attributes; the original is often the same name without a suffix. `web_gallery` collects the candidates, downloads them with a fallback to the real variant and keeps a manifest.

Search: download gallery photos from html, unwrap lazy thumbnails to originals, scrape full-size image links, gallery download manifest

## 1. Purpose

`web_gallery` works on ordinary HTML galleries (not Instagram): `web_gallery(url)` returns full-size link candidates with a `fallback` when the original was guessed, and `web_gallery_download(items, out, concurrency)` downloads them, falling back to the actual variant on a 404. A `gallery.json` manifest is appended; already downloaded files are not fetched again.

Use it for catalogs and questionnaires with lazy thumbnails. The page's HTML is enough; no browser is raised.

## 2. Commands

```bash
PYTHONPATH=clacoto-tools python3 -m clacoto_tools.web_.web_gallery https://example.com/gallery
PYTHONPATH=clacoto-tools python3 -m clacoto_tools.web_.web_gallery https://example.com/gallery --out /tmp/gallery --limit 40
```

`--out DIR` downloads; without it the command prints the list. `--limit N` caps the number of photos. From Python, `web_gallery(url)` returns the items and `web_gallery_download(items, out, concurrency)` returns the rows.

## 3. How it works

The parser collects candidates from every attribute of every image tag (`src`, `srcset`, any
`data-*`, double-quoted only) and merges them by the base name, preferring a suffix-less link
over a guessed one. Candidates without a dot (data-URI stubs) and service graphics (`.svg`,
`.ico`) are cut off. Each item carries the derived original URL and, when it was guessed by
squeezing a thumbnail suffix, the actual variant as `fallback` (empty when a suffix-less link
was present).

The downloader tries the original first and the fallback on any non-200 or error, writing the
file under the original URL's name (a name clash gets a `-N` suffix). Only successes go into
the appended `gallery.json` manifest; errors come back in the returned rows and are skipped
next run only if their file already exists.

## 4. Known problems

- **`src` is almost always a thumbnail.** Look at all candidates of a tag, not the first; `srcset` is comma-separated and an address may have no descriptor.
- **Attributes are double-quoted only.** A single-quoted `src` is invisible to the parser.
- **Thumbnail suffixes differ by site.** `-s`, `-thumb`, `-200x…` are guesses; the download fallback is why a guessed original is not a silent 404.
- **Service graphics are excluded.** A logo or a lazy placeholder is not a gallery photo; `.svg` and `.ico` are cut off.
- **A gallery may paginate.** The module reads one page; a next-page link or an API is the caller's job.
- **A protected image may need a referer or cookie.** The module's plain request is not a browser session; use `browser_file` for a login-only gallery.
- **The manifest grows.** A repeated run skips already downloaded files; check the rows for errors before assuming a complete set.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          96e35da7
web_gallery   25489fe0
-->
