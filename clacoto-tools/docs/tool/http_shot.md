# HTTP shot — a request and response as a PNG card

> Render a method, URL, masked authorization header, request body, response code and body as one image for a ticket or report.

Search: http request response png card, api call screenshot for ticket, mask api response secrets, render http exchange image, jira api proof

## 1. What it is for

`http_shot` renders an HTTP exchange as a card. The card shows the method, URL, authorization
scheme (masked), request body on the left, response status and body on the right, and a caption.
The HTML is rendered by headless Chromium through Playwright, with no server needed.

Keys named in `HTTP_SHOT_MASK` are masked at any depth. `--mask` adds a key, and
`--collapse KEY` folds a long array or object into `[…]` or `{…}` so the card stays readable.
The full bodies remain in the files.

## 2. Commands

```bash
PYTHONPATH=clacoto-tools python -m clacoto_tools.http_.http_shot --title 'Payout methods' --method POST \
  --url https://api.example/v1/payout/methods --request req.json --response resp.json \
  --note 'caption' --collapse methods --out shot.png
```

`--status` supplies the code when the response file is a bare body. `--auth ''` omits the
authorization line. `--mask` repeats for extra keys. `--out` is required.

## 3. Worked example

Save a request and a response, then render the card:

```bash
PYTHONPATH=clacoto-tools python -m clacoto_tools.http_.http_shot --title 'Create order' \
  --method POST --url https://api.example/v1/orders --request req.json --response resp.json \
  --note 'sandbox' --out order.png
```

For a browser redirect with no body and no authorization, use `http_shot_redirect_html` with
the chain of addresses and the final-link parameters.

## 4. Known problems

- A card number by itself is not masked. Test cards may be shown; production numbers must never
  be placed in a card.
- Long bodies are not fully visible by design. Use `--collapse` for a known noisy key and keep
  the JSON files as the source of truth.
- `http_shot_leaks` checks the raw values after masking. Run it before attaching a card that may
  contain a credential.
- The renderer needs a Playwright browser installation. A missing browser fails before any
  image is written.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          afcc18ec
http_shot     7719de97  unverified
-->
