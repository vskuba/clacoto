# A copy of the panel's page as a full-fledged origin: the body is its own, everything else is a proxy — serve one page from an ephemeral port with a logged-in client

> Serve one panel page from its own path and ephemeral port, proxying `/static/` and `/api/` with a logged-in client, so a browser tool can inspect it.

Search: mirror a panel page, page behind login for web_shot, proxy api and static for a page, copy page with own origin, click a tab then take a frame

## 1. What it is for

`uvicorn_mirror('/admin/orders')` is a context manager. It takes the page fresh, serves it by its
own path from its own ephemeral port, and proxies every other path to the panel with a
logged-in client. The copy's URL is handed to `web_probe`, `web_shot`, or `web_drive` like an
ordinary page. `uvicorn_page` captures the full HTML or checks whether a marker reached what is
served. From Python the login can be pinned with `user`/`password`; by default it is the
`ADMIN_*` account from `.env`.

## 2. Commands

```bash
PYTHONPATH=clacoto-tools python -m clacoto_tools.uvicorn_.uvicorn_mirror /admin/orders --shot /tmp/frame.png --js 'document.querySelector("[data-tab=\"work\"]").click();'
PYTHONPATH=clacoto-tools python -m clacoto_tools.uvicorn_.uvicorn_page capture /admin/orders --out /tmp/page.html
PYTHONPATH=clacoto-tools python -m clacoto_tools.uvicorn_.uvicorn_page serves marker --path /admin/orders
```

`--probe` takes an async probe body with a return; empty prints the copy URL and waits for Enter.
`--js` runs before the frame. `--settle` is the milliseconds the page has to finish talking
(1000 by default; `0` runs immediately). `--size` is the viewport, `WxH` (default `1700x900`).
`--base` sets the panel address.

## 3. Why not a capture plus hands

`uvicorn_page_capture` rewrites root links to the panel's address and puts the HTML into a temp
file. It is fine for measuring one piece's geometry, but a page on such a copy lives incompletely:
its own `fetch` calls leave for a foreign origin and fail without a cookie. Here the body is
served by its own path, and the proxy rules the copy: `{{ base }}` and relative links keep
pointing where they used to, with no `static` symlinks or pathname seds. `uvicorn_page_capture`
takes a method and a body too (a dict or list goes as JSON) and refuses a non-2xx answer; without
`out` it writes into a fresh `uvicorn_page_` temp directory, named after the path.

## 4. A frame of a page behind a login — in one command

Otherwise a frame cannot be taken: `web_shot` by the panel's address gets a login wall, and a
script in Python hides the work itself; its command does not show whether a frame was taken. The
layout gate (`claude_hook_gate_design_review_live`) holds the course until it sees a frame. The
`--shot` option takes the frame after `--js`.

`--js` is mandatory for pages with tabs. A tab is taken from `localStorage`, and a fresh Chrome's
storage is empty, so the frame shows the default tab. The script starts on load, and the panel's
JS draws content in afterward through its own `fetch` calls; without a settle,
`querySelectorAll` returns emptiness and a click on `[2]` throws `TypeError`; instead of an
action you get the `web_drive` wrapper's timeout. By default the page has a second to finish
talking.

A body without a `return` and without a `done(...)` is completed with `return 1`; otherwise the
run waits out the wrapper's ceiling even when everything is done. The `--js` answer prints next
to the frame path, and console errors print in the same place. Without this, a frame has to be
taken twice: once for the picture, the other for the numbers. A frame shows what a human saw;
the console shows what broke silently; half of a page's breakages give neither one nor the other
separately.

## 5. The order

A snapshot of the body and the login cookie happens in one visit (`uvicorn_panel_client`). The
server is a `ThreadingTCPServer` on an ephemeral port in a daemon thread. Leaving the context
manager stops it and closes the client. The body lives in memory and is taken fresh on each
entry; a copy from a temp file that outlived a template edit lies unnoticed. The yielded URL
keeps the query of the page asked for, and the body is fetched with it — a page reading its own
address (`?workflow_id=5`) opens the one that was asked for, not the default state.

## 6. Worked example

Take a frame of an orders page with a tab selected and read the numbers from the same run:

```bash
PYTHONPATH=clacoto-tools python -m clacoto_tools.uvicorn_.uvicorn_mirror /admin/orders \
  --shot /tmp/orders.png \
  --js 'document.querySelector("[data-tab=\"work\"]").click(); return document.querySelectorAll(".row").length;'
```

The output names the frame and prints the returned count. If the count is zero, inspect the
console errors printed next to it before changing the page.

## 7. Pitfalls

- The panel answers with its own page only to a logged-in client. A query without a cookie sees a
  login wall; the proxy carries the panel's cookie and does not invent a login.
- The proxy forwards all methods. A page does not only read: uploading is a POST, and a proxy
  that drops it lies about half the buttons. It forwards `GET`, `POST`, `PUT` and `DELETE` —
  anything else answers `501`, and the request never reaches the panel.
- The copied body is served as `200` whatever the panel answered: a dead handler shows its
  error text in place of a page, so a broken copy reads as a broken page, not as a hole.
- A dead panel answers `502` for the proxied paths, with the error kind in the body.
- A fresh Chrome has empty `localStorage`, so a tab selection is not remembered. Pass `--js`.
- `--js` that runs before the page's fetches finish returns empty content. Use `--settle` or a
  wait in the script.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          d49e8f04
uvicorn_mirror c61ff780
uvicorn_page  584736ba
-->
