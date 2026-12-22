# web_signup_flow — a wall, a registration, a letter, a login and a ledger

> The path to an account on someone else's platform is a sequence of verdicts: let in, wall, form, letter, login, publication. `web_signup_flow` is the order of calls and the meaning of each refusal.

Search: register on a site with a wall check, handle a captcha or rate limit during signup, confirm a signup letter, login after registration, keep a signup ledger

## 1. Purpose

`web_signup_flow` covers the account flow: `web_wall` classifies a wall before any attempt, `web_signup` reads a form and tries a registration, `web_login` tries a credential pair or a sweep, and `web_ledger` remembers what was done to a key. The confirmation letter is handled by `mail_box` (`mail_box.md`); the publication check uses `web_peek` and `web_shot`. The pieces are `web_signup.py`, `web_wall.py`, `web_ledger.py`, `web_login.py`, `mail_box.py`, `mail_wait.py`, `web_peek.py` and `web_shot.py`.

Use it when a platform must be checked, registered and used without pounding. The first call is a wall probe, not a form POST.

## 2. Commands

```bash
PYTHONPATH=clacoto-tools python3 -m clacoto_tools.web_.web_wall https://example.com/signup
PYTHONPATH=clacoto-tools python3 -m clacoto_tools.web_.web_signup form https://example.com/signup
PYTHONPATH=clacoto-tools python3 -m clacoto_tools.web_.web_signup try https://example.com/signup \
  --person '{"email":"user@example.com","name":"Test"}' --ledger /tmp/ledger.jsonl
PYTHONPATH=clacoto-tools python3 -m clacoto_tools.web_.web_ledger put /tmp/ledger.jsonl example.com '{"kind":"account"}'
PYTHONPATH=clacoto-tools python3 -m clacoto_tools.web_.web_ledger get /tmp/ledger.jsonl example.com
```

`web_wall` takes a URL and an optional `--proxy`; `web_signup form` takes a URL and `--proxy`; `try` takes `--person JSON`, `--password`, `--proxy` and `--ledger`; `web_ledger put` takes a file, a key and a JSON face, `get` takes a file, a key and `--all`.

```python
from clacoto_tools.web_.web_login import web_login_try, web_login_sweep

result = await web_login_try(url, user, password, user_field='username', pass_field='password',
                             fail_marker='', form_marker='', lock_marker='error_attempts', proxy='')
```

## 3. How it works

The flow is: `web_wall_probe` → `web_signup_form` → `mail_box_new` → `web_signup_try` → `mail_wait_letter` and `mail_wait_follow` → `web_login_try` → `web_peek_markers` → `web_ledger_put`. A `fields` verdict means the person data is incomplete; a `duplicate` means an account already exists and the next move is login; `busy` means the ledger already has an account for the domain; `wall` stops for a human; `mail` means follow the letter once; `done` moves to the login; `denied` is about the pair or data, and `limit` is a rate limit.

A wall has an action: `captcha`, `challenge`, `phone`, `identity` and `blocked` require a human; `limit` requires waiting out `Retry-After`; `lock` requires `change_exit`, because the pair was not checked — another IP is needed, not another password. `web_wall_scan` decides in the order limit → `cf-mitigated` header → the wall kinds → phone → status 451/403, so a 429 answers even when the dummy page is full of captcha words. A `denied` in `web_signup`/`web_login` is about a pair or data. `web_login_try` answers `success`, `miss`, `lock` or `error` (a POST of form data, checked in that order); `web_login_sweep` walks pairs in parallel through a `{'next', 'burn'}` proxy pool until the first `success`, answering `success`, `miss` or `exhausted`.

`web_signup_try(..., ledger=...)` reads the ledger with `web_ledger_get` before an attempt and returns `busy` when the domain already has a line with `kind='account'`. One platform should have one account: anonymous accounts from one fingerprint (an IP, a canvas, a page's analytics) are spotted by the whole network at once. After success the caller writes a face: `web_ledger_put(ledger, 'platform.com', {'kind': 'account', 'login': ..., 'box': ...})`. The journal is append-only: `put` merges the key's last face with the new fields and appends a row with a per-key `seq` and a UTC `at`; `get` returns the last row per key, skips torn lines, and answers empty (not an error) for a missing file. `force=True` exists for a deliberate second account (another person on the same platform), not for “the first one did not take”. A publication gets its own key `platform#case`, so the next round can tell “already hanging” from “must try”.

A confirmation link is single-use: one `mail_wait_follow`, and a repeat means “the link was not found” even when the first visit worked. A mail scanner can click the link before the script, so a letter may arrive burnt; the sign is a refusal on the first move, cured by re-issuing the letter on the platform, not by another GET. Some platforms show only a button on the link — a `button` verdict is honest, a click is needed. `links[]` from `mail_box_letters` can be empty because the intro text is not the whole body; `mail_wait_letter` reads the raw letter record.

The whole round uses one client and one exit: a CSRF token and a letter link are tied to the session and often to the IP. Use `http_pool_client(proxy=...)`; do not close it by hand after an `async with` has ended. A batch of posts goes through `function_pace_run`, which keeps a window and waits out a 429 by `Retry-After`; pounding after a limit only lengthens the window. A publication is proven by a marker visible to an anonymous visitor through `web_peek_markers(public_page, markers)` without a cookie and a `web_shot` frame, not by a 201 or `PENDING` answer; moderation status comes from a watcher later.

## 4. Known problems

- **A captcha can hide inside a 200 response.** A status code is not a verdict; scan the body and headers with `web_wall_scan`, and parse `429`/`Retry-After` before the content because a limit's dummy page can be full of captcha words.
- **A rate limit can look like a captcha page.** Check `429`/`Retry-After` before the content.
- **A Cloudflare challenge can have no challenge page.** The `cf-mitigated: challenge` header is enough.
- **A phone field is not automatically a wall.** A live shop's delivery form has an ordinary `type="tel"` field; a verdict becomes a phone only with a confirmation word nearby.
- **A filled honeypot fails silently.** Hidden `website/url/company` fields are traps; `web_signup` does not touch them, and a custom form parser must not either.
- **A duplicate after a timeout is often a success.** Go to login instead of raising a second account.
- **A form with a password wins.** `web_signup_form` picks the best-scoring form on the page (password, then email, then submit); a page with several forms may hand over the wrong one — check `action` before a POST.
- **A JS-inserted challenge is invisible to a bare GET.** Feed a browser outerHTML into `web_wall_scan`.
- **An identity wall is final.** A second account is not a way around it; it leads to a platform block.
- **A blocked account or address is handled by hand.** New attempts only worsen the block; stop and let a person sort it out.
- **A letter link may be burned by a scanner.** A refusal on the first move needs a re-issued letter, not a retry.
- **A CSRF token from a foreign visit is a refusal.** A form GET and a POST through different exits fail even with a valid token; use one `http_pool_client(proxy=...)` for the round.
- **An account needs age and reputation.** An empty post after a 200 is moderation, not a wall; check the publication before pounding.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          3e32caa2
web_ledger    d3dfa2ce
web_login     477de7f0
web_signup    cb3b60ab
web_wall      da58dec4
-->
