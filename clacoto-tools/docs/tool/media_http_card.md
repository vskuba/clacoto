# media_http_card — render a request/response card with JSON-path marks

> A ticket or a report needs the exchange, not a paragraph: method, address, headers, request and response bodies in one frame, with red boxes on the fields that matter. `media_http_card` builds that card and scrubs secrets before writing the image.

Search: render an api request response card, screenshot http exchange with json path marks, mask secrets in an http report, request response image for a ticket

## 1. Purpose

`media_http_card` renders one HTTP call from a JSON spec into a PNG. `http_card_render` takes the spec and an output path and returns `{'out', 'marks'}` with a `found` flag per mark; `http_card_html(spec, mask=())` builds the HTML without a browser, and `http_card_mask(value, mask=())` blurs a data structure by the same rules. The CLI is the spec and output path.

Use it for a bug report, a stage-test report or a ticket. The marks are given by JSON path, not by coordinates, so two identical fields do not shift the arrows.

## 2. Commands

```bash
PYTHONPATH=clacoto-tools python3 -m clacoto_tools.media_.http_.http_card --spec card.json --out card.png
PYTHONPATH=clacoto-tools python3 -m clacoto_tools.media_.http_.http_card --spec card.json --out card.png \
  --mask 'x-internal-id' --forbid /tmp/secrets.txt
```

`--spec FILE` is the card JSON; `--out FILE` is the PNG; `--width N` sets the frame width; `--mask NAME` adds a key name to the mask; `--forbid FILE` is a list of values that must not survive in the HTML (a JSON array or one per line). A mark that found no line exits 2: the picture was drawn, but the named field is absent.

## 3. How it works

The spec has `title`, `method`, `url`, `request_headers`, `request_body` (a dict or text), `status`, `response_body`, `caption` and `marks` (`{"path": "$.fiat_data.amount", "label": "..."}`). A path is a JSONPath-like minimum: `$.key`, `response.$.description`, `headers.$.Authorization`, `url.$.signature`, or `items[2].id` (three steps); a bare `$.x` looks in the response first, then the request. Each pretty-JSON line carries its path steps, the mark is an anchor `data-m="N"` on that line, and the box comes from Playwright's `bounding_box`. The card can be rendered from Python with `http_card_render(spec, out, forbid=['values.txt'])`.

Secrets are erased before the render. Key names are matched case- and layout-insensitively (`API_KEY` equals `api-key`) at any depth and replaced by `••••••`: `authorization`, `x-api-key`, `api_key`, `api_token`, `apikey`, `secret`, `encryption_key`, `password`, `token`, `signature`, `cvv`/`cvc`, the `HTTP_SHOT_MASK` and `DATA_MASK_SECRET_KEYS` lists plus a few short names from stage-circuit configs. Query parameters such as `signature=` are blurred in the address line and inside a `continue_request.uri`, because a signed callback URL in a frame is a ready notification forgery. A card number keeps only its last four: `••••••••••••4242`. `--forbid` is a separate value guard: if any forbidden value survives in the assembled HTML, the PNG is not written.

## 4. Known problems

- **A `found: false` mark is not silence.** Fix the path or the side; the frame would otherwise show a named mark with no box.
- **The mask looks at names; `--forbid` looks at values.** Use both when a secret may not match a known name.
- **A path is not full JSONPath.** Filters and `..` are not promised; use a concrete key or index.
- **Two marks on neighbouring lines need their own plates.** The arrow layout is right-first to keep both at their line height; a mark must stay on its own line.
- **The spec body can be text or JSON.** For a text body `$.key` catches the line with `key=`; a structured body needs a real path.
- **The card is an image, not a redaction proof.** Review the rendered frame before posting it; `--forbid` protects known values only.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          9232c3be
http_card     69235ea1  unverified
-->
