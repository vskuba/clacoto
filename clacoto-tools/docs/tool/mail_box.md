# mail_box — a disposable mailbox, its letter and the confirmation link

> A signup needs a mailbox that lives for minutes: create it, wait for the letter, pull the link and follow it once. `mail_box` does that with a disposable mail service, without an API key.

Search: disposable mailbox for a signup, temporary email without a key, wait for confirmation letter, follow an activation link

## 1. Purpose

`mail_box_new()` creates a disposable box and returns `{ok, login, password, token}`. `mail_box_letters(box, seen)` reads letters with links and an intro; `mail_box_links(text)` extracts URLs and long tokens. `mail_wait_letter(box, contains, timeout, every, seen)` waits for a matching fresh letter and reads its full body for links; `mail_wait_follow(url, proxy, timeout)` makes one GET and returns a verdict (`done`, `button`, `wall`, `denied`). The CLI `mail_wait` has `wait` and `follow`.

Use it for a registration or password reset that ends with a letter. It is not a permanent mailbox.

## 2. Commands

```bash
PYTHONPATH=clacoto-tools python3 -m clacoto_tools.mail_.mail_wait wait LOGIN TOKEN --contains example.com --timeout 180
PYTHONPATH=clacoto-tools python3 -m clacoto_tools.mail_.mail_wait follow 'https://example.com/confirm?token=...' --proxy socks5://host:1080
```

`wait` takes the box login and token, `--contains` for a substring of from/subject/greeting and `--timeout` in seconds; `follow` takes one link and `--proxy`, the same exit as the registration. From Python:

```python
from clacoto_tools.mail_.mail_box import mail_box_new
from clacoto_tools.mail_.mail_wait import mail_wait_letter, mail_wait_follow

box = await mail_box_new()
letter = await mail_wait_letter(box, contains='example.com', timeout=180)
verdict = await mail_wait_follow(letter['links'][0], proxy=proxy)
```

## 3. How it works

`mail_box_new` picks a domain from mail.tm, creates an account and gets a bearer token; the box is `{login, password, token}`. `mail_box_letters` lists the messages and pulls links from `introText`; the intro is partial, so `mail_wait_letter` fetches the full letter record and extracts links from the whole body. `mail_box_links` returns unique URLs and long tokens, stripping markup from an HTML `href`. `mail_wait_follow` does one GET through the same proxy and scans the answer with `web_wall_scan`: a wall is a wall, a 4xx is `denied`, a page that asks for a button is `button`, otherwise `done`.

## 4. Known problems

- **A confirmation link is single-use.** Call `mail_wait_follow` once; a second GET is a refusal, not a retry. Ask the platform to reissue the letter.
- **A mail scanner can burn the link first.** A refusal on the first move means the link was already clicked; do not retry.
- **A `button` verdict needs a real browser click.** Link automation cannot confirm a page that only shows a button.
- **Use the same exit as the registration.** A token is often bound to the IP; pass `--proxy`.
- **The intro is not the whole body.** For a link only in the body, use `mail_wait_letter`, not `mail_box_letters` alone.
- **The box is disposable and public.** Do not use it for a long-lived account or a secret.
- **The service can rate-limit or change its API.** One backend (mail.tm) is supported; a failure is the service's answer.
- **There is no CLI for creating the box.** Use the Python API; the CLI covers waiting and following.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          3f06c087
mail_box      ca40ad92
mail_wait     31c622ae
-->
