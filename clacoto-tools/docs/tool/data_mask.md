# data_mask — secrets out of the dump before the dump goes outside

> A request, log or browser-network dump before publication (a ticket, chat, LLM, report
> file) is passed through a mask: card numbers, CVV, tokens and passwords are cut by
> value, key names stay — that is how the dump is read.

Search: mask secrets in a dump, hide card numbers and tokens, redact a json dump, mask bearer tokens before sharing

## 1. Purpose

Remove secrets from a dump before it leaves for a ticket, chat, model or report.

## 2. Commands

```bash
python3 -m clacoto_tools.data_.data_mask find --path dump.json
python3 -m clacoto_tools.data_.data_mask mask --path dump.json
python3 -m clacoto_tools.data_.data_mask sweep --path artifacts/ --values secrets.txt
```

## 3. How it works

### 3.1 Calls

| Call | For what |
|-------|----------|
| `data_mask_text(text)` | text or bytes (`curl -v`, a log): PAN, CVV, Bearer/Slack/JWT tokens by pattern |
| `data_mask_json(obj)` | parsed JSON: keys from `DATA_MASK_SECRET_KEYS` → `*` × min(value length, 6), strings — via `data_mask_text` |
| `data_mask_find(text)` | what was found and where — values truncated to 10 characters, the secrets themselves do not go out |
| `data_mask_sweep_text(text, values)` | mask's backstop by VALUES: the artifact text does not contain those very values from settings |
| `data_mask_sweep(paths, values, reader=None)` | the same over files and trees; PDF text comes from the `reader` callback (the `pdf_` package passes its own `pdf_text`); None — the file is read as raw bytes; `{scanned, hits}` |
| `data_mask_values(source)` | the list of forbidden values from a file (JSON array or line by line) |

All return `(result, None)` or `(None, 'error')`; the source is unchanged.
CLI: `python3 -m clacoto_tools.data_.data_mask find --path dump.json`, `mask`, and
`sweep --path artifacts/ --values secrets.txt` — PASS/FAIL, FAIL = exit code 1.

```python
masked, err = data_mask_json(json.loads(row['answer']))
```

### 3.2 What counts as a secret in JSON

Keys `DATA_MASK_SECRET_KEYS`, **case-insensitive**: card (`cvv`, `cvc`,
`cardExpireDate`), headers (`authorization`, `x-api-key`, `x-signature`),
OAuth (`accessToken`/`access_token`, `refreshToken`/`refresh_token`, `id_token`,
`client_secret`), `password`, `secret`, and short names from environment configs
(`token`, `api_token`, `encryption_key`, `signature`). Numbers and empty strings are
not touched.

### 3.3 Masking by names is blind to the value — that is what sweep is for

The masker fixes a secret by the key NAME; a value from settings (a signature key,
`encryption_key`) enters the artifact unmarked if the artifact's author inserted
it under a different name or straight into a URL. `data_mask_sweep` looks for the values
themselves: `http_card` runs `sweep_text` over the assembled HTML before writing the PNG, `pdf_report`
— over the HTML, the PDF text and the source tree. Out of the report the values go
truncated to 10 characters — the report itself yields nothing.

## 4. Known problems

1. **a camelCase key from the list was not masked** — they compared `key.lower()` with
   the keys as-is, and `cardExpireDate` never matched. The comparison now uses
   the list lowercased; add a new key in any case.
2. **The token endpoint's response body is also a dump.** The browser network capture
   (`browser_scenario_net`) writes responses in full, and an OAuth response carries
   `accessToken`/`refreshToken` as bare hex the `data_mask_text` patterns do not
   recognize. Without the keys in the list, tokens left into the report in plain text.
3. **A key outside the list is not masked.** Your own secret key (`merchantSecret`,
   `privateKey`) — either into `DATA_MASK_SECRET_KEYS`, or mask before the call;
   inspect the result by eye before publishing.

Tests — `clacoto_tools/data_/data_mask_test.py`.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          9ba6534c
data_mask     e89bd5aa
-->
