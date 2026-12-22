# Apple Pay emulation — `clacoto_tools/browser/browser_apple_pay.py`

Running a test Apple Pay payment in Chromium, without Safari and a phone: before the page scripts
a stand-in `window.ApplePaySession` with a made-up token is substituted.

```bash
PYTHONPATH=. python3 -m clacoto_tools.browser.browser_apple_pay URL --host sandbox.example.com --no-pay        # whether the button exists
PYTHONPATH=. python3 -m clacoto_tools.browser.browser_apple_pay URL --host sandbox.example.com --out /tmp/ap   # pay and close the page
PYTHONPATH=. python3 -m clacoto_tools.browser.browser_apple_pay URL --host sandbox.example.com --finish Finish # …and return to the store
```

The answer is JSON: `button` (the button exists), `paid`, `finished`, `events` (session steps), frames. Exit
code 1 — no button or the payment did not go through, 2 — no host named.

## Pitfalls

1. **Sandbox only.** The host is named explicitly (`--host`), otherwise the run does not start.
2. **This is not an Apple check.** The merchant domain, the certificate and the token decryption are not checked:
   before release you still need a live phone.
3. **No button in a nested frame.** Some pages hide Apple Pay in an iframe — compare with
   the same page opened in the top window.
4. **Without `--finish` the client "closed the page".** This is how one checks whether the status arrives without returning.