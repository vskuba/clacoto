# A copy of the panel's page as a full-fledged origin: the body is its own, everything else is a proxy

> `uvicorn_mirror('/admin/photo/girls')` — a contextmanager: it takes the page fresh,
> serves it by its own path from its own ephemeral port, and proxies `/static/` and `/api/`
> to the panel with a logged-in client. The copy's URL is shoved into `web_probe`/`web_shot`/
> `web_drive` like an ordinary page. The tool is `clacoto_tools/uvicorn_/uvicorn_mirror.py`,
> the CLI: `python3 -m clacoto_tools.uvicorn_.uvicorn_mirror PAGE [--probe 'JS with a return']`.

## 1. Why not a `capture` + hands

`uvicorn_page_capture` rewrites root links to the panel's address and puts the HTML into a temp:
it is fine for measuring one piece's geometry, but a page on such a copy
lives incompletely — its own `fetch`es leave into a foreign origin and choke without a cookie.
Here it is the reverse: the body is served by **its own** path, the copy is ruled by the proxy itself —
`{{ base }}` and the relative links inside the copy keep pointing where
they used to point, and neither `static` symlinks nor pathname seds are needed by hand.

## ⚠⚠ A frame of a page behind a login — in one command

```bash
python3 -m clacoto_tools.uvicorn_.uvicorn_mirror /admin/orders --shot /tmp/frame.png \
    --js 'document.querySelector("[data-tab=\"work\"]").click();'
```

Otherwise a frame cannot be taken: a `web_shot` by the panel's address will get a login wall, and
a script in python hides the work itself — by its command you cannot see whether a frame was taken
or not. This matters both to a human and to the layout gate
(`claude_hook_gate_design_review_live`) which holds the course until it sees a frame.

⚠ `--js` is mandatory for pages with tabs: a tab is taken from
`localStorage`, and a fresh Chrome's one is empty — the frame will come with the default tab, not
with the one you edited. Caught live: edited "Orders", shot "Settings".

⚠ The script starts on load, and the panel's JS draws content in afterward
its own `fetch`es: without a retention `querySelectorAll` will return emptiness, and a click on `[2]`
will throw a `TypeError` — and instead of an action you will get the `web_drive` wrapper's timeout.
By default the page has a second to finish talking (`--settle MS`, `0` — right away);
a body without a `return` and without a `done(...)` is completed with a `return 1` — otherwise the run silently
waits out the wrapper's ceiling, even when everything is done.

⚠ The `--js` answer is printed next to the frame's path: its `return` is the numbers from the
DOM, for which the probe was written in the first place. Without this, a frame has to be taken twice:
once for the picture, the other for the numbers.

⚠ Console errors are printed in the same place. A frame shows what a human
saw; the console — what broke silently meanwhile. Half of a page's breakages give
neither one nor the other separately.

## 2. The order

A snapshot of the body and the login cookie — in one visit (`uvicorn_panel_client`); the server is a
`ThreadingTCPServer` on an ephemeral port in a daemon thread; leaving the context
manager extinguishes it and closes the client. The body lives in memory and is taken
fresh on each entry: a copy from a /tmp that outlived a template edit lies unnoticed.

## Pitfalls

- **the panel answers with its own page only to a logged-in one**: a query without a cookie would see
  a login wall — which is why the proxy carries the panel's cookie, and does not invent a login.
- **it proxies all methods**: a page does not only read, uploading materials is by a POST;
  a page without a POST lies about half of the buttons.
