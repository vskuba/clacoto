# auth_signed — HMAC-signed, expiring links for downloads

> A link that carries its own permission: `?exp=…&sig=…` opens the file until the hour it
> was given for, and never again. No session, no store, revocation by expiry.

Search: signed url expiring download link, hmac query signature for file download, verify signed url tampered expired

## 1. Purpose

Give an agent or a user a way to fetch a file without handing them a token: `auth_signed_sign`
returns a URL whose signature covers the path and every query parameter, `auth_signed_verify`
answers `ok` / `expired` / `invalid` / `missing`, and `auth_signed_guard` turns a FastAPI
request into the served file — 403 on a forged link, 410 on an aged one.

## 2. Run it

```python
from clacoto_tools.auth_.auth_signed import auth_signed_guard, auth_signed_sign, auth_signed_verify

link = auth_signed_sign('https://host/files/report.pdf', SECRET, ttl_seconds=3600)
assert auth_signed_verify(link, SECRET)['status'] == 'ok'

@app.get('/files/{name}')                    # FastAPI route:
def fetch(name: str, request: Request):
    return FileResponse(auth_signed_guard(request, SECRET, root=DOWNLOADS))
```

## 3. How it works

The canonical string is the path plus all query pairs (minus `sig`) sorted and
query-encoded; the signature is HMAC-SHA256 of it under the deployment secret. Verification
recomputes and compares with `hmac.compare_digest` — constant time, so a wrong guess leaks
nothing about how close it was — and only then looks at `exp`. With `root`, the guard
resolves the path inside that directory and refuses a `..` walk with 403, signature or not:
the URL path doubles as the storage-relative location under `root`.

## 4. Known problems

- **The secret is the whole system.** Rotating it invalidates every link ever issued — that
  is also the only instant revocation there is.
- **Short TTLs for private data.** The link is a bearer credential: anyone who reads it can
  fetch the file until `exp`.
- **Query equality is exact.** Reordering parameters is fine (they are sorted), changing any
  value breaks the signature — add cache busters before signing, not after.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          0517dce6
auth_signed   c86591a4  unverified
-->
