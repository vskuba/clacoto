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

The parser collects candidates from every lazy attribute (`src`, `data-src`, `srcset`) of every image, merges them by the base name and derives a guessed original by dropping the thumbnail suffix. Service graphics (`.svg`, `.ico`) and placeholders are cut off. Each item carries the guessed URL and the actual variant as a fallback.

The downloader tries the guessed original, falls back to the actual variant on a 404 and writes the file with the name from the dump. A manifest row records the file and URL; the manifest is appended, and an already present file is skipped.

## 4. Known problems

- **`src` is almost always a thumbnail.** Look at all candidates of a tag, not the first; `srcset` is comma-separated and an address may have no descriptor.
- **Thumbnail suffixes differ by site.** `-s`, `-thumb`, `-200x…` are guesses; the download fallback is why a guessed original is not a silent 404.
- **Service graphics are excluded.** A logo or a lazy placeholder is not a gallery photo; `.svg` and `.ico` are cut off.
- **A gallery may paginate.** The module reads one page; a next-page link or an API is the caller's job.
- **A protected image may need a referer or cookie.** The module's plain request is not a browser session; use `browser_file` for a login-only gallery.
- **The manifest grows.** A repeated run skips already downloaded files; check the rows for errors before assuming a complete set.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          e52f16f3
web_gallery   25489fe0  unverified
-->
