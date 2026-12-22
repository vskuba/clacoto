# web_grab — download a batch of links as honest files

> A file with a `.jpg` extension can be a Cloudflare page. `web_grab` checks the magic head of every download, uses a browser user agent and refuses a page instead of saving it as an image.

Search: download a batch of image links, check downloaded file type, download links from a json api, refuse an html page saved as image

## 1. Purpose

`web_grab` downloads a list of addresses into a directory and checks each answer by its bytes, not by its extension. `web_grab(urls, to, ua, path)` returns rows with the file, type and a `why` for a refusal. A JSON API can be unfolded by a dotted `path` (`*` walks lists and dictionary values).

Use it for a batch of originals, a JSON API with links, or any download where an HTML error page must not masquerade as a file.

## 2. Commands

```bash
PYTHONPATH=clacoto-tools python3 -m clacoto_tools.web_.web_grab https://example.com/a.jpg https://example.com/b.png --to /tmp/grab
PYTHONPATH=clacoto-tools python3 -m clacoto_tools.web_.web_grab https://api.example/items --path 'data.items.*.image' --to /tmp/grab
PYTHONPATH=clacoto-tools python3 -m clacoto_tools.web_.web_grab https://example.com/a.jpg --to /tmp/grab --ua 'Mozilla/5.0'
```

`--to DIR` is the destination; `--ua` overrides the browser user agent; `--path` is the dotted path to the links in a JSON answer.

## 3. How it works

Each address is requested with a browser user agent. The response body is checked by its magic head; the file type is decided by the bytes, not the URL extension. The HTTP status is not inspected at all — only the head: a 404 that serves a real file saves, a 200 that serves a page is refused. A page instead of a file is refused with a reason in `why` and is not written under an image extension. For a JSON API, the dotted path selects the links (only when `--path` is given and the answer starts with `{` or `[`; without a path a JSON answer downloads as a file); `*` expands lists and dictionary values, so a page map under `pages` yields all URLs (with MediaWiki the `pages` keys are page ids). A name without a suffix gets the sniffed extension appended; a file that fails the `file_check` against its extension is deleted and reported in `why`.

## 4. Known problems

- **An `is_file()` check is not enough.** A saved HTML stump has the extension and a true existence; this module checks the bytes.
- **A CDN may serve a placeholder to a curl-like agent.** The default is a browser user agent; change `--ua` only deliberately.
- **A URL extension can lie.** The head decides the type; do not trust `.jpg` in a report.
- **A JSON API may paginate.** `--path` expands one answer; a next-page token is the caller's job.
- **A login-only file will not download.** A cookie or a session belongs to another client; use the browser tools.
- **A batch can be rate-limited.** The module reports each address; a 429 is a refusal, not a retry loop.
- **The same name twice overwrites.** Files are written under the URL's basename, so two addresses with the same last segment share one file.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          0bf567fb
web_grab      f246dc0b
-->
