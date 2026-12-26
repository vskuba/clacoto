# web_links — a live check of every external link

> A fact with a link is only as good as the link. `web_links` extracts every `http(s)` address from the given files, checks each unique URL and separates dead links from those that refuse a script.

Search: check external links in markdown and html, find dead links in documents, verify all urls in a batch, live link census

## 1. Purpose

`web_links_check(paths, workers, timeout)` walks all `http(s)` links in the given `.md` and `.html` files, checks each unique address once and returns `checked`, `dead` and `ask`. A `dead` link has a `where` with up to three `file:line` places. The CLI prints non-ok lines and a count; exit 0 means no dead links, exit 1 means at least one.

Use it as a docs check or before publishing a note. It does not crawl a site; it checks the links already in the files.

## 2. Commands

```bash
PYTHONPATH=clacoto-tools python3 -m clacoto_tools.web_.web_links docs/*.md
PYTHONPATH=clacoto-tools python3 -m clacoto_tools.web_.web_links --workers 4 a.md b.html
```

`--workers N` bounds parallel checks. From Python:

```python
from clacoto_tools.web_.web_links import web_links_check

r = web_links_check(['note.md', 'map.html'], workers=4)
r['checked']   # unique links
r['dead']      # [{url, status, note, where}]
r['ask']       # 401/403/405/429 and 5xx: decided by hand
```

## 3. How it works

The extractor trims trailing prose punctuation (`. , ; : ! ?`), restores Wikipedia parentheses, unescapes `&amp;`, keeps the `#fragment` as part of the address, and requires a host with a dot (so `https://www` in prose and `localhost:8080` are ignored). One URL is checked once regardless of how many files mention it; rows come back sorted by URL. A 2xx/3xx is `ok`; any other 4xx is `dead`; a connect error or timeout after four tries with a growing pause is `dead` (status 0); 401/403/405/429 and 5xx are `ask` because the server exists but refuses a script. A 429 is a rate limit, not a dead page.

The user agent is `research-script/1.0 (contact: …)`, not a browser string: Wikipedia and a registry repel a browser agent with a 403, and the check would give live links out as dead. A connect error is repeated up to four times with a growing pause, because the archive answers both in two seconds and with refusals in a row — in a parallel run that is throttling, not a snapshot's death.

## 4. Known problems

- **A login-only link is `ask`, not dead.** A script cannot open it; a person can.
- **A browser user agent can cause a false 403.** The contact user agent avoids that; do not replace it with a browser string.
- **More than four workers can be throttled.** The archive and some hosts cut simultaneous connections; part of the batch may look dead.
- **A host without a dot is not a URL.** Prose examples and relative paths are ignored.
- **A redirect chain is not shown.** The final status is the verdict; a redirect to a login page may still be `ok`.
- **A file can contain a dead link inside a code block.** The extractor reads text; review a `dead` row's `where` before editing.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          832fe812
web_links     4eabad1e
-->
