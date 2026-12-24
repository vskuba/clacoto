# browser_apple_pay — press a test Apple Pay button in Chromium

> Real Apple Pay lives only in Safari with a card in Wallet. `browser_apple_pay` substitutes a stand-in `ApplePaySession` before the page scripts, so the button appears and the whole test payment path runs in Chromium.

Search: test apple pay without safari, emulate apple pay session in chromium, press an apple pay button, fake apple pay token for a test page

## 1. Purpose

`browser_apple_pay` runs a test Apple Pay payment on a page that checks `window.ApplePaySession`. `browser_apple_pay_token` invents a token with the right shape, `browser_apple_pay_script` returns the init script, `browser_apple_pay_host_check` restricts the run to named hosts, `browser_apple_pay_button` finds a visible button and `browser_apple_pay_run` walks the payment and collects frames.

Use it on a sandbox payment page, not on production. The token carries no Apple signature.

## 2. Commands

```bash
PYTHONPATH=clacoto-tools python3 -m clacoto_tools.browser.browser_apple_pay https://sandbox.example/pay \
  --host sandbox.example --no-pay
PYTHONPATH=clacoto-tools python3 -m clacoto_tools.browser.browser_apple_pay https://sandbox.example/pay \
  --host sandbox.example --out /tmp/ap
PYTHONPATH=clacoto-tools python3 -m clacoto_tools.browser.browser_apple_pay https://sandbox.example/pay \
  --host sandbox.example --finish 'Finish'
```

`--host` is repeatable and mandatory; `--no-pay` only checks that the button exists; `--out` is the frame directory, `apple_pay` under the current folder by default; `--finish` is the exact text of the back-to-store button; `--success` is a regex for “paid”, searched case-insensitively in the text of every frame. The exit code is 1 when no button is found or the payment did not go through, and 2 when the page host is not on the `--host` list.

## 3. How it works

The run checks the page host against the allowed list, installs the init script with the stand-in `ApplePaySession`, opens the page and looks for a visible Apple Pay button in any frame. The page opens in a 1200x900 viewport under a Safari user agent, because a site may draw the button only for Safari; the button is waited for up to 30 s and the paid state up to 45 s. With `--no-pay` it stops there. Otherwise it clicks the button and walks the session steps: merchant validation, “finger presented”, token delivery and `completePayment`. Frames go to the output directory as `01-page.png`, `02-paid.png` and, with `--finish`, `03-finish.png`; the JSON answer contains `button`, `paid`, `finished`, `url` without the query, `events` and the frame paths. `events` carries the session steps as logged: `new 100.00 USD`, `begin`, `merchant <host>`, `complete <status>`.

`browser_apple_pay_token` builds an invented token; `browser_apple_pay_script` is the script injected before page scripts; `browser_apple_pay_host_check` refuses a foreign host.

## 4. Known problems

- **Sandbox only.** A production provider rejects an invented token but logs the attempt; the host list is a guard, not a permission.
- **This is not an Apple check.** The merchant domain, certificate and token decryption are not verified; a sandbox accepting the token says nothing about a live phone.
- **The button can hide in an iframe.** The search walks nested frames; if a site still shows nothing, open the frame as the top window and compare.
- **The command line has no button selector.** The search covers `apple-pay-button`, `.apple-pay-btn` and `.apple-pay-button` and takes the last visible match; a site with another class needs `browser_apple_pay_run(..., selector=...)` from Python.
- **Without `--finish` the client “closed the page”.** That is the default path; `--finish` tests whether the store receives the status after returning.
- **The token is invented.** Do not use it as evidence that a real wallet payment works.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          9dda0a71
browser_apple_pay 3cc28c32
-->
