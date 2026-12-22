# web_links — a census of external links: a live fact is obliged to have a live link

> An intel note lives by links; links die silently — an article is taken down, a registry
> moves, an archive loses a snapshot. "All facts with links" without a fresh check
> is a memory, not a check. Here — an honest walk of all `http(s)` in `.md`/`.html`
> in a batch, with a repeat where a host throttles, and a separate stack of what
> cannot be called dead.

## 1. How

```python
from web_.web_links import web_links_check

r = web_links_check(['shop_fingerprint.md', 'shop_network_map.html'])
r['checked']                 # unique links
r['dead']                    # [{url, status, note, where}] — a sentence
r['ask']                     # 401/403/405/429 and 5xx — to be decided by hand
```

One address — one check, wherever it occurs; a `where` — up to three places
`file:line`.

## 2. The verdict

| answer | verdict | why |
|-------|---------|--------|
| 2xx/3xx | `ok` | alive |
| 404/410 | `dead` | there is exactly no page |
| a connect/timeout after 4 tries | `dead` | a host does not answer |
| 401/403/405/429 | `ask` | it closes itself to a script, not "went dead"; wikis, VK — like this |
| 5xx | `ask` | there is a server, but it glitches (a crt.sh under load) |

A connect error we repeat up to 4 times with a growing pause: web.archive.org
answers both in 2 seconds and with refusals in a row — in a parallel run that is
throttling, not a snapshot's death.

## 3. In a batch from under the CLI

```bash
PYTHONPATH=. python3 -m clacoto_tools.web_.web_links docs/*.md        # non-ok lines + a count
PYTHONPATH=. python3 -m clacoto_tools.web_.web_links --workers 4 a.md b.html   # gently to the archive
```

exit 0 — there are no dead ones; exit 1 — there are `dead` ones (put as a docs gate).

## Pitfalls

⚠⚠ **A UA with a contact, not a browser one**: a `research-script/1.0 (contact: …)` —
Wikipedia and a registry repel a browser UA with a 403, and the check would give out live
links as dead.
⚠ A "https://www" and fragments with a `…` from prose are not addresses: a host without a dot
is cut off, Wikipedia's parentheses (`Ariete_(azienda)`) are built back.
⚠ A link behind a login will not open by anything — that is an `ask` stack, not a bug.
⚠ An `--workers` above 4 is bad for the web of the archive: the archive cuts simultaneous connections,
part of the snapshots will stand falsely dead.
