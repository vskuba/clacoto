# HTTP shot — a request and response as a PNG card

> Render a method, URL, masked authorization header, request body, response code and body as one image for a ticket or report.

Search: http request response png card, api call screenshot for ticket, mask api response secrets, render http exchange image, jira api proof

## 1. What it is for

`http_shot` renders an HTTP exchange as a card. The card shows the method, URL, authorization
scheme (masked), request body on the left, response status and body on the right, and a caption.
The HTML is rendered by headless Chromium through Playwright, with no server needed.

Keys named in `HTTP_SHOT_MASK` are masked at any depth. Names are compared without regard to case
on both sides, so a passed `merchantId` covers `MerchantID` in the body; a key holding nothing but
an empty string or a missing value is left as it stands. `--mask` adds a key, and
`--collapse KEY` folds a long array or object into `[…]` or `{…}` so the card stays readable — a
scalar under a collapsed key is left alone. `HTTP_SHOT_PII` is a second preset with the client's
personal data (name, phone, address, card number); pass it next to the secret keys when the card is
for a person outside the team. The full bodies remain in the files.

## 2. Commands

```bash
PYTHONPATH=clacoto-tools python -m clacoto_tools.http_.http_shot --title 'Payout methods' --method POST \
  --url https://api.example/v1/payout/methods --request req.json --response resp.json \
  --note 'caption' --collapse methods --out shot.png
```

`--title`, `--url`, `--response` and `--out` are required; `--request` is optional and a missing
body renders as a dash. A response file is unwrapped from `{"status": …, "body": …}` only when it
holds exactly those two keys; a file whose own `status` field sits next to other fields is the body
itself, and the code is then taken from `--status` or, when neither was given, from a standing
default of 200. `--auth ''` omits the authorization line. `--mask` repeats for extra keys. The path
of the written PNG is printed on the standard output.

## 3. Worked example

Save a request and a response, then render the card:

```bash
PYTHONPATH=clacoto-tools python -m clacoto_tools.http_.http_shot --title 'Create order' \
  --method POST --url https://api.example/v1/orders --request req.json --response resp.json \
  --note 'sandbox' --out order.png
```

The picture is `HTTP_SHOT_WIDTH` (1548 px) wide and as tall as the card needs, and an answer that is
not a 2xx is painted in red.

For a browser redirect with no body and no authorization, use `http_shot_redirect_html` with
the chain of addresses and the final-link parameters. The previous hops come out in order, each
labeled `Step 1`, `Step 2` unless a label was given, with the code the browser left it by; the final
link is split into a table of parameters, the names from `highlight` lit up. The values of keys from
the mask set are hidden in every address of the chain, not only in the last one.

## 4. Known problems

- A card number by itself is not masked. Test cards may be shown; production numbers must never
  be placed in a card.
- Long bodies are not fully visible by design. Use `--collapse` for a known noisy key and keep
  the JSON files as the source of truth.
- A secret sitting under a name the preset does not list stays visible. `http_shot_leaks` takes the
  raw values and names those that survived the mask; run it before attaching a card that may carry a
  credential.
- The renderer needs a Playwright browser installation. A missing browser fails before any
  image is written.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          ad90d09e
http_shot     7719de97
-->
