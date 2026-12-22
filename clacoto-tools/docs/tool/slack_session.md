# slack_session — a Slack session from the browser profile, replayed from Python

> The browser is logged in, but a Python client gets a 403. `slack_session` takes the session tokens and cookies out of a managed browser profile and calls `api.slack.com` from an ordinary HTTP client.

Search: slack web api without browser, replay slack rpc with session token, slack cookies from browser profile, extract slack token from profile

## 1. Purpose

`slack_session` reads a Slack session from a browser profile and replays it. `slack_extract_tokens(profile_dir, host)` pulls the `xoxc` token and the `d`, `b`, `x`, `ss` cookies; `slack_extract_cookie` reads one cookie. `slack_token_save` and `slack_token_load` keep the set in a mode-600 file; `slack_api_call(method, token, params, d_cookie, b_cookie, ...)` calls a Slack method. The CLI has `extract`, `token` and `call`.

Use it when the login happened in a managed Firefox and a `fetch()` in the page is blocked by CSP. Tokens are secrets: prints and dumps show only `slack_token_prefix`.

## 2. Commands

```bash
PYTHONPATH=clacoto-tools python3 -m clacoto_tools.slack_.slack_ extract --profile /tmp/profile --host app.slack.com --dir /tmp/slack
PYTHONPATH=clacoto-tools python3 -m clacoto_tools.slack_.slack_ token --dir /tmp/slack
PYTHONPATH=clacoto-tools python3 -m clacoto_tools.slack_.slack_ call --dir /tmp/slack \
  --method conversations.history --params channel=C123 limit=20
```

`extract` reads the profile and writes the token file; `token` shows the saved keys with a prefix; `call` takes `--method` and `--params KEY=VALUE`. `--profile` defaults to the token directory's profile; `--dir` is the token box.

## 3. How it works

Firefox stores the Slack `xoxc` token in `storage/default/https+++app.slack.com/ls/data.sqlite` as a BLOB in a JSON envelope `{key, value, ms, db, dbf, pk}`. The value is raw bytes and `typeof(value)` can say text, so the extractor slices it by regex over a read-only copy, not by JSON parsing. Cookies are read from `cookies.sqlite` (or the Chromium `Network/Cookies`). The SQLite copies are made with the shared read-only helper.

`slack_api_call` puts the parameters in the query string, the token in the JSON body (and `Authorization: Bearer`), the cookies in the `Cookie` header and body names, and sets `Content-Type: application/json;charset=utf-8`. Without the charset Slack answers `invalid_json`; parameters only in the body give `missing required field`. The token file is 0600 in a 0700 directory.

## 4. Known problems

- **The token and cookies expire.** A logged-out browser leaves stale values; extract again.
- **The profile may be in use.** Read a copy; a running browser can lock the store.
- **The token file is a credential.** Do not commit it, paste it, or print full values; use the prefix.
- **A missing `Origin`/`Referer` or charset is a refusal.** The module sets them; a manual request must too.
- **The `extract` command prints only prefixes.** To use the token, load the file in code or call through the module.
- **A Cloudflare 403 can be the exit, not the token.** A valid session from another IP may still be refused.
- **The browser `fetch()` is not the path.** CSP blocks it; use the Python call.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          e9dc8179
slack         186d4599  unverified
-->
