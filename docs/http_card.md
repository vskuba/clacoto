# http_card — a "request → response" card as an image, with marks by JSON path

> HTTP request response card for a ticket or a report: method, address, headers,
> request and response bodies in one frame, in the margins — red boxes with captions. The frame
> is assembled by headless Chromium (`http_shot` layout), secrets are scrubbed before
> writing the file, marks are sought by JSON path, not "third line from the left".

## 1. Calls

| Call | For what |
|-------|----------|
| `http_card_render(spec, out, ...)` | a whole spec file → PNG; returns `{'out', 'marks'}` with a `found` flag per mark |
| `http_card_html(spec, mask=())` | the card's HTML only — without a browser, the one printing will see; the tests are built on it |
| `http_card_mask(value, mask=())` | blur a data structure by the same rules without assembling a card |

```python
http_card_render(json.load(open('card.json')), 'card.png', forbid=['values.txt'])
```

CLI — `python3 -m clacoto_tools.media_.http_.http_card --spec card.json --out card.png [--forbid secrets.txt]`;
a mark that found no addressee — exit code 2: the picture drew, but there is nothing
to lie about in it, a box to stand on is absent.

## 2. What gets masked

The card lands in a public ticket, therefore a secret is erased everywhere it
can lie, not only in the body:

- **key names** — `authorization`, `x-api-key`, `api_key`, `api_token`,
  `apikey`, `secret`, `encryption_key`, `password`, `token`, `signature`,
  `cvv`/`cvc` — case- and layout-insensitive (`API_KEY` = `api-key`), at any
  depth → `••••••`; the list = `HTTP_SHOT_MASK` + `DATA_MASK_SECRET_KEYS` + a couple
  of short names from stage-circuit configs;
- **query and whole URLs** — `?signature=…` in the address line and `signature=`
  inside the `continue_request.uri` string are blurred by parameter name:
  a signed callback url in a frame — that is a ready notification forgery;
- **card number** — `••••••••••••4242`: everything but last4 is masked;
- **`--forbid`** — the latest values from the settings: if even one remains in the
  assembled HTML, the PNG is not written at all.

## 3. Marks are sought by path, not by order

`{"path": "$.fiat_data.amount"}` or `{"path": "response.$.description"}`.
The path breaks into steps (`items[2].id` — three steps), each pretty-JSON line
remembers its own tuple of steps, the anchor `data-m="N"` is put on the owning line —
after which `bounding_box()` from Playwright gives the box coordinates. DOM order
participates exactly as traversal order: the past implementation stitched marks to
lines by index, and the first pair of identical fields (`amount` in the request and in
the response) shifted all boxes on the card. Hence also sides: `request.` /
`response.` specify the side, a bare `$.x` is sought in the response first.

## 4. Rakes

- ⚠ `found: false` on a mark — not silence: fix the path or the side, otherwise the frame
  misleads (the mark is named, the box is absent).
- ⚠ The mask looks at names, `--forbid` — at values; these are two independent
  guards, `forbid` substitutes for a needed name missing from the list.
- ⚠ The path's braces — a JSONPath-like minimum (`step`, `[index]`),
  filters and `..` are not promised.
- ⚠ Two marks on neighboring lines of a long body: `image_arrow` looks for the plate
  to the right at the line's height (right-first), otherwise scoring would lead both down the frame
  and the arrows would cross the whole JSON — a mark must stay at its own
  line.