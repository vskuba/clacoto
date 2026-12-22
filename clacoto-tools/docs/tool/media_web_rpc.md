# media_web_rpc — read a browser's secrets and replay the site's RPC

> A login lives in the browser, but a Python client has no cookie. `media_web_rpc` scans the profile's stores for the token and cookies, then calls the site's private API from an ordinary HTTP client.

Search: extract token from a browser profile, replay a site private api with cookies, read leveldb localstorage secret, call the rpc outside the browser

## 1. Purpose

`media_web_rpc` takes a site's session out of a managed browser profile and replays its RPC from Python. `web_rpc_extract_secret` scans a profile or LevelDB path for a token by pattern; `web_rpc_extract_localstorage` reads the origin's stored values and `web_rpc_extract_cookies` reads the selected cookie names; `web_rpc_call` sends the RPC with the parameters, token and cookies. The CLI has `scan`, `localstorage` and `cookies`.

Use it when a `fetch()` inside the page is blocked by CSP and a plain Python request gets a 403. It reads the profile, not a live browser tab.

## 2. Commands

```bash
PYTHONPATH=clacoto-tools python3 -m clacoto_tools.media_.web_.web_rpc scan --path /path/to/Default --origin app.slack.com
PYTHONPATH=clacoto-tools python3 -m clacoto_tools.media_.web_.web_rpc localstorage --path /path/to/Default --origin app.slack.com
PYTHONPATH=clacoto-tools python3 -m clacoto_tools.media_.web_.web_rpc cookies --path /path/to/Default --origin app.slack.com
```

`--path` is a profile, LevelDB or `data.sqlite`; `--origin` is the site host (used by `localstorage`). From Python:

```python
from clacoto_tools.media_.web_.web_rpc import web_rpc_call

parsed, error = web_rpc_call(
    'https://app.example/api/conversations.history',
    token='xoxc-...',
    cookies={'d': '...', 'b': '...'},
    params={'channel': 'C123', 'limit': '20'},
    token_in_body_key='token',
    origin='https://app.example',
    referer='https://app.example/',
)
```

`token_in_body_key=''` puts the token in `Authorization: Bearer`. `params` go in the query string and, on POST without `json_body`, are copied into the JSON body; the token and cookies go into the body (on POST); `json_body` replaces the assembled base body.

## 3. How it works

The scan is bytewise, not JSON parsing: a token can live in a LevelDB `.log`, in a profile store or in a Blob's raw bytes where `typeof(value)` says text. `web_rpc_extract_secret` matches patterns over the raw bytes; `web_rpc_extract_localstorage` and `web_rpc_extract_cookies` read entries from the profile's databases (localStorage by origin; cookies by name). `web_rpc_call` builds the request: parameters in the query string (POST without `json_body` also copies them into the body), on POST the token in the body key or the `Authorization` header, cookies in the `Cookie` header and (on POST) the body names, and the site's `Origin`/`Referer`; on GET the token goes into the query string. It sets `Content-Type: application/json;charset=utf-8` on POST; without the charset the site answers `invalid_json`. A site's `ok=false` is returned as an error string with the answer.

## 4. Known problems

- **The token expires.** A browser session that logged out or rotated the token leaves a stale value; extract again.
- **A token in a Blob is not JSON.** A JSON parser reads nothing; the scan is bytewise for that reason.
- **The profile may be locked.** A running browser can hold the database; copy the profile or read a snapshot.
- **The site demands its origin.** A missing or wrong `Origin`/`Referer` is a refusal even with a valid token.
- **Parameters belong in the query string.** Putting them only in the body gives `missing required field: channel`; the module already splits them.
- **A secret is a live credential.** Do not print a token, cookie or signed URL in a report; keep it in the environment.
- **The scan finds candidates, not a verdict.** A pattern may match an old token; call the RPC to verify.
- **This is a private API.** It can change without notice and may violate the site's terms; use it only where you are authorized.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          e88504db
web_rpc       80b4e1a1
-->
