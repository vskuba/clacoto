# A raw answer of a live page without a browser: status, body, markers

> When you need the fact "what the server really sent", not what a Chrome drew:
> whether the template arrived, what JSON, under what header a cookie, whether there is
> a piece of it in the page. A `web_peek(url)` — one query without a browser: a status, headers, a body,
> a parsed JSON; a `web_peek_markers(url, [...])` — the same grep over an answer, with
> line numbers. Chrome probes (a `web_probe`) are heavy for this. The tool is
> `clacoto_tools/web_/web_peek.py`, the CLI: `python3 -m clacoto_tools.web_.web_peek URL --markers a,b`.

## 1. The boundary with the `web_` family

Here **there is no browser at all**: a raw HTTP answer, as a `curl -i` would see it.
The geometry and the state of a drawn page are counted by numbers by a `web_probe` and
company (see `tool/web_shot.md`) — there a Chrome is raised, renders, and goes out.
A page that lives longer than a query (a login by a form, a DOM observer, a scenario by
steps) — `browser_`. Between them — this module: to check that the server answered,
before arguing how it drew itself.

## 2. A body as is and a parsed JSON too

An answer is given out both as text and as an object (if it is a JSON): a panel's doors answer
with a JSON, checking a field of a field is cheaper than searching it by a substring. Markers
are searched line by line and name a line's number — "a piece of the template is visible on such-and-such
line", in the same language in which a human would do a `grep -n`.

## Pitfalls

- **without a cookie a page answers what an unauthorized one sees**: the markers of
  an admin panel over a closed door will give an empty search; for an authorized answer
  there is a `uvicorn_panel_client` (see `tool/uvicorn_panel.md`), not this module.
- **a `json` is a `None` when the body is not a JSON**, not an error: the text under the same
  key `'text'` lives whole, the decision about parsing is not here.
