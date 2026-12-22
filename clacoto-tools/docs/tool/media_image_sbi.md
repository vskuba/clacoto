# media_image_sbi — reverse image search without accounts

> Where else is this picture on the web? `media_image_sbi` uploads the file to an anonymous host, opens each engine's link in the browser container and returns links, a theme and an honest status.

Search: reverse image search without accounts, find where a photo appears online, bing yandex lens image lookup, upload an image to a host and search

## 1. Purpose

`media_image_sbi` answers “where else is this image” for an anonymous user. `image_sbi_host(src)` uploads a file or returns a public link; `image_sbi_search(src, engines, browser)` queries engines and returns `{engine: {status, note, links}}`. Statuses are `ok`, `nothing`, `blocked` and `error`; confusing `nothing` (the engine said empty) with `blocked` (a captcha or `/sorry` on this exit) is the expensive mistake.

Use it to find a source or a repost of a picture. It needs a browser container for the engine pages and an external image host.

## 2. Commands

```bash
PYTHONPATH=clacoto-tools python3 -m clacoto_tools.media_.image_.image_sbi face.jpg
PYTHONPATH=clacoto-tools python3 -m clacoto_tools.media_.image_.image_sbi face.jpg --host-only
PYTHONPATH=clacoto-tools python3 -m clacoto_tools.media_.image_.image_sbi https://files.catbox.moe/x.jpg --engines yandex
```

`src` is a local file or a link; `--engines` selects engines (comma-separated); `--browser` is the container address; `--host-only` only uploads to the host. `image_sbi_host` returns a link or an empty string when the host is silent.

## 3. How it works

The file is uploaded to catbox (no key, no login) and the public link is fed to the engines: bing (`iss=sbi`, the link in `q=imgurl:`), yandex (`rpt=imageview&url=`) and lens (`uploadbyurl?url=`). The engine page is opened in the browser container because the output is a rendered page, not a simple API answer. The module reads the page and returns links, a theme or first sign in `note`, and a status.

A host must serve the picture directly with an `image/*` content type, not a viewing page; yandex requires that. Bing and lens load for seconds, so the reader waits for the image sign; an impatient read gives an empty page and a false `error`.

## 4. Known problems

- **Catbox stores forever and without a key.** Do not upload a picture that must not be exposed; a private host is preferable.
- **A blocked engine is not a closed direction.** Change the exit and ask again; `nothing` is the engine's own empty answer.
- **A datacenter exit can make lens go to `/sorry`.** That is `blocked`, not a missing result.
- **A viewing page instead of a direct image breaks yandex.** Use a host that returns the image bytes with `image/*`.
- **The browser container must be reachable.** `--browser` points at it; without it the engine pages cannot be read.
- **A reverse search is a lead, not proof.** A similar face or object is not the same picture; check the links.
- **A JS dropzone upload is not supported.** The container cannot fill a dropzone without JS evaluation; this direction is not handled here.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          625021e7
image_sbi     e211f2c7
-->
