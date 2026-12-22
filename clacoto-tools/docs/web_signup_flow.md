# Someone else's platform: a wall, a registration, a confirmation, a login — the flow and the pitfalls

> A whole path to someone else's comment/account, parsed by steps: the scouting of
> a page → a verdict about a wall → a registration form → a confirmation letter → a login
> → a check of a publication → a ledger. The tools: `web_signup.py`, `web_wall.py`,
> `web_ledger.py` (a new one), `web_login.py`, `mail_box.py`, `mail_wait.py`
> (a new one), `web_peek.py`, `web_shot.py`. The document is about **the order and the refusals**,
> the contracts of the functions — in the docstrings.

## 1. A map: what is called from where

| A step | With what | A verdict/an output |
|-----|-----|---------------|
| The scouting of an address | `web_wall_probe`, `web_signup_form` | lets in / a wall / a form |
| A wall | `web_wall_scan` (classes and actions — §3) | `human` / `wait` / `change_exit` |
| A registration | `web_signup_try` | `done`/`mail`/`wall`/`duplicate`/`denied`/`limit`/`fields`/`busy` |
| A letter | `mail_box_new`, `mail_wait_letter`, `mail_wait_follow` | a link was carried through / `button` / a wall |
| A login | `web_login_try`, `web_login_sweep` | `success` / `miss` / `lock` |
| A check of a publication | `web_peek_markers` (without a cookie), a `web_shot` (a frame) | a line is visible to an anonymous / is not |
| A memory | `web_ledger_put` / `web_ledger_get` | a key's face in a jsonl |
| A batch's tempo | `function_pace_run` | a checkpoint + waiting out a 429 |

## 2. The flow whole

```
web_wall_probe(page)                ← do they let in? otherwise §3 and a stop
web_signup_form(registration)       ← fields, csrf, honeypot; is there a form at all?
mail_box_new()                      ← a box under a registration
web_signup_try(url, person, ledger=ledger)
   'fields'    → the person's data are not enough — complete the person, do not pound
   'duplicate' → there is already an account — further by §5, do not raise a second one
   'busy'      → the domain is in the ledger — one account per platform (§4)
   'wall'      → §3, a stop until a human
   'mail'      → mail_wait_letter → mail_wait_follow (one attempt!)
   'done'      → to the check
web_login_try(...)                  ← a session; a 'lock' — change the exit, not the password
web_peek_markers(public page, markers)  ← published ≠ created (§6)
web_ledger_put(ledger, domain, {...})   ← an account's/a publication's face
```

## 3. A wall: a class, an action, what to do

| `wall` | `action` | what it is and what to do |
|--------|----------|----------------------|
| `captcha` | `human` | a recaptcha/hCaptcha/Turnstile — there is no automatism, a human is needed; solvers are not in the project's rules |
| `challenge` | `human` | a Cloudflare JS-challenge — a bare HTTP will not pass, the solution is for a live environment |
| `phone` | `human` | a verification by a number — a SIM is not our resource |
| `identity` | `human` | a passport/РНОКПП (Uzbek tax ID)/Diia — for an account this is the **final** wall, a new anonymous will not get around it |
| `blocked` | `human` | a ban of an account/address — to be sorted out by hand, new attempts only worsen |
| `limit` | `wait` | a 429/Retry-After — a window waits it out by `function_pace_run`, not a repeat out of spite |
| `lock` | `change_exit` | an anti-brute-force's lock: the pair was NOT checked, another IP is needed, not another password |

Never confuse them: a `lock` is about an exit, a `wall` is about a platform's rules,
a `denied` (see `web_signup`/`web_login`) is about a pair/data.

## 4. One platform — one account

Anonymous accounts from one fingerprint (an IP, a canvas, a page's analytics) are spotted by
the whole network of accounts at once — the platforms compare exactly this. Which is why:

* a `web_signup_try(..., ledger=...)` reads a ledger **before** an attempt and returns
  a `busy` if a domain already has a line `kind='account'` set;
* after a success (`done`/`mail`) the caller writes a face:
  `web_ledger_put(ledger, 'platform.com', {'kind':'account','login':...,'box':...})`;
* a `force=True` exists for a deliberate second account (another person behind
  the same platform) — not for "the first one somehow did not take".

## 5. A letter and a magic link

* A confirmation link is **single-use**: one `mail_wait_follow`, a repeat
  means "the link was not found", although the first time everything passed. A second visit — through
  "send the letter once more" on the platform, not a repeated GET.
* Mail scanners click links themselves, before us: a letter in a box may arrive already
  burnt. The sign — a refusal on the very first move; it is cured by a re-issue.
* "Verify in original tab": part of the platforms by a link only show a button —
  a `button` verdict is honest, a confirmation cannot be taken by a link, a click is needed.
* The `links[]` from `mail_box_letters` are sometimes empty (an introText is not the whole body) — for
  a full body a `mail_wait_letter` goes into a letter's raw record itself.

## 6. A publication's check: "published ≠ created"

A 201/PENDING answer means only "accepted". The fact is — a line visible to
**an anonymous one**: a `web_peek_markers(public_page, markers)` without a cookie + a frame
`web_shot` as evidence; a moderation's status — by a watcher later. Each
publication — by its own line in a `web_ledger` (a key `platform#case`), otherwise
the next round will not tell "already hangs" from "must try".

## 7. An exit and a tempo

* The whole round — **by one client on one exit**: a GET of a form and a POST, a link
  of a letter — the same proxy; csrf pre-sessions and tokens tie to an IP.
  An `http_pool_client(proxy=...)` — a common transport; not to close such a client
  by hand after an `async with` is already done.
* A batch of posts — through a `function_pace_run`: a window and a 429 it waits out by
  a Retry-After; to pound by hand after a limit is impossible — a window only lengthens.

## Pitfalls

1. **A CSRF from a foreign visit.** A form's token lives in a session on an IP: a GET of a form and a
   POST by different exits — a refusal with a valid token. The whole round — one
   `http_pool_client(proxy=...)`.
2. **A captcha inside a 200 OK.** A status says nothing — a verdict only by a
   body (`web_wall_scan`), and the reverse: a limit's dummy-page is full of words about
   a captcha, which is why a 429/Retry-After are parsed **before** the content.
3. **A Cloudflare without a challenge-page.** There is an empty answer with a
   `cf-mitigated: challenge` header — a `web_wall_scan` looks at headers too.
4. **A `type="tel"` is not yet a wall.** In a form of a delivery of a live shop a phone is an
   ordinary field; a verdict becomes by a phone only in a pair with the word
   of a confirmation nearby.
5. **A honeypot.** A hidden field `website/url/company` is a trap: a filled
   honeypot marks a bot without a refusal on the screen; a `web_signup` does not touch them,
   your own parse of forms is obliged to also.
6. **A duplicate is not a refusal and not a success.** "Such an email already exists" after a timeout of a
   former attempt means that that attempt **succeeded**; one must go into a login,
   not raise a second account.
7. **A challenge that is not visible in a curl.** A captcha/challenge, inserted by JS after
   a load, will not show itself to a bare GET at all; for JS-rendered platforms
   an outerHTML from a browser is fed into a `web_wall_scan`.
8. **An account's age and reputation.** The platforms hide the thresholds (an account is
   N days old, K edits before a publication); a verdict "an empty post" at a 200 — that is
   a moderation/a threshold, not a wall: see §6, do not pound with a form.
9. **The single-useness of a letter's link.** A repeated GET = a refusal; a re-issue — by
   a request on the platform. A mail scanner could burn the link before us (§5).
10. **A verification of an identity is final.** An `identity` wall for a raised
    account is not got around by a second account: it is spotted by a fingerprint, and leads
    the whole platform into a `blocked` (§4).
