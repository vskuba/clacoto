# browser_login — keep a login, check it and protect the secrets

> A session dies with the container, a login should not. `browser_login` covers cookie extraction, login checks, login screenshots, profile forensics, encrypted secrets and per-site variables.

Search: save browser login state to file, check site login cookie expiry, take login screenshots with pii blur, read browser profile cookies, encrypt stored site password, manage site run variables

## 1. Purpose

`browser_login` groups the login lifecycle: `browser_cookie` turns a session's storage state into a `Cookie` header or Netscape file, `browser_login_check` reports cookie expiry and the outcome of a closed-page visit, `browser_login_shots` logs in by form and shoots pages with optional PII blur, `browser_profile` reads cookies and localStorage from a browser profile on disk, `browser_secret` encrypts values stored in the database and `browser_site_variable` manages variables used by scenario runs.

Use it when a site must stay logged in across restarts, when a login is suspected dead, or when a secret has to be stored rather than pasted into a scenario.

## 2. Commands

```bash
PYTHONPATH=clacoto-tools python3 -m clacoto_tools.browser.browser_login_check --profile /tmp/chrome-profile example.com
PYTHONPATH=clacoto-tools python3 -m clacoto_tools.browser.browser_login_shots \
  --base https://example.com --field '#email=SHOP_EMAIL' --field '#password=SHOP_PASSWORD' \
  --page /account=/tmp/account.png --out /tmp/login-shots
PYTHONPATH=clacoto-tools python3 -m clacoto_tools.browser.browser_profile --profile /tmp/chrome-profile --host example.com
```

`--force` ignores the login-check frequency lock; `--cdp` points at live Chrome; `--extract` scans the profile for raw token bytes. In `browser_login_shots`, `--field SELECTOR=KEY` reads the value from the project environment, `--page PATH=FILE.png` names the shot and `--pii NAME=REGEX` adds a scan pattern.

```python
from browser_.browser_cookie import browser_cookie_header, browser_cookie_state_save
from browser_.browser_secret import browser_secret_encrypt, browser_secret_decrypt
from browser_.browser_site_variable import browser_site_variable_list

header = browser_cookie_header(storage_state, 'https://example.com/')
browser_cookie_state_save(storage_state, 'shop')
value = browser_secret_encrypt('the-password')     # enc:v1:...
plain = browser_secret_decrypt(value)
variables = await browser_site_variable_list(site_id=7)
```

## 3. How it works

`browser_cookie_header` selects the cookies a browser would send to a URL by domain, path, the `secure` flag and expiry, so a foreign cookie does not leave with a foreign session. `browser_cookie_netscape` writes the `cookies.txt` form for requests the code does not make. `browser_cookie_expiry` reports the earliest dated cookie: the session is usually held by one cookie, and its death means logout no matter how long the rest have to live; session cookies that die with the context are counted separately and are not saved in the file.

A login state is `storage_state` — cookies and `localStorage`. The pool can return it and accept it back, and the next session opens already authorized. The session is created by the **name** of the state file, so the caller passes a name and the login itself never leaves the browser process. The state name comes with the request and directories are discarded: `../` would mean writing anywhere, while letters of any alphabet remain because a person names states in their own language. State files live under the browser data directory and survive a container restart.

`browser_login_check` visits a closed page and decides by the final URL and cookie names; the profile mode reads the cookie database without opening a browser. `browser_login_shots` fills the form, optionally clicks, shoots each named page, blurs PII regions and writes a PII report. `browser_profile` reads Firefox `moz_cookies` or Chromium `Cookies`, and localStorage from `ls/data.sqlite`; it assembles a read-only copy before opening a locked database.

`browser_secret` uses Fernet and writes the `enc:v1:` prefix; a value without the prefix is returned as is. `browser_site_variable` stores plain and secret values per site, returns secret values masked in listings, and decrypts them only for a run.

## 4. Known problems

- **A cookie is bound to its domain and sometimes to its IP.** Saving a state on one exit does not guarantee a session on another; use the same proxy for the login and the work.
- **A file with the login equals a password.** It logs in without a password and without a second factor: keep it owner-only, never give it outward by an API response or a journal, and keep the handle that returns a `Cookie` header behind a token.
- **Session cookies are not saved.** A state file keeps dated cookies; a cookie that dies with the context is counted separately and will be absent after a restart.
- **The HTTP heartbeat has its own, softer cookie selection.** `http_heartbeat` selects by second-level domain without path and expiry, because a site may set cookies on `site.com` or `www.site.com`; this is a known duplicate of the browser rules and should be merged with a live check, not alongside other work.
- **A login check can be rate-limited.** The checker has a frequency lock; `--force` bypasses it but does not make the site more forgiving.
- **A login shot writes personal data to disk.** Blur the regions or set `--pii`; the report itself names what was found.
- **The profile may be locked by a running browser.** The reader copies the database first; a copy of an inconsistent WAL can miss the newest row.
- **Encryption protects a database dump, not the application.** The key lives in the environment; anyone with the code and `.env` can decrypt.
- **Secret values are masked in lists.** Use the dedicated values call for a run; do not expect a secret in a normal listing.
- **A password is never printed by the scenario.** Journal records use the variable name, and masking covers error text.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          6a258cb7
browser_cookie 6bca8997  unverified
browser_login_check 9d1f2af0  unverified
browser_login_shots 73b287d9  unverified
browser_profile 35850387  unverified
browser_secret 9bda88a2  unverified
browser_site_variable 93dda236  unverified
-->
