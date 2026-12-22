# Cloudflare — the Turnstile widget on a live page

> Find the Turnstile widget through its shadow node, press the real checkbox, and explain a silent failure from the network rounds.

Search: cloudflare turnstile widget find, click turnstile checkbox, turnstile token wait, diagnose cloudflare challenge, pat missing scored silent

<!-- pattern_lint: allow name — the cloudflare page is an established short name; renaming it would break links in the other card readme index -->

## 1. What it is for

The Cloudflare call is arranged so that its failure is not visible: the page does not fall, the
console is silent, the spinner just returns to the checkbox. The module finds the widget through
the shadow, presses it for real, and explains a failure from the network. The page, proxy, and
fingerprint come from the caller: the functions take a ready `page` from `browser_` (a session
or scenario), or the CLI raises its own.

## 2. Commands

```bash
PYTHONPATH=clacoto-tools python -m clacoto_tools.cloudflare_.cloudflare https://example.test/login --proxy http://198.51.100.4:8080 --timeout 30
```

The CLI opens the URL, runs the watch and widget sequence, and prints the verdict. `--proxy`
sets the exit, `--timeout` waits for the token after the click.

## 3. The order of calls

```python
watch = cloudflare_watch(page)        # before goto: the call rounds go first
# open the page, wait for the modal or the form
box = await cloudflare_widget_box(page)
await cloudflare_widget_click(page)
tok = await cloudflare_token_wait(page)
watch['stop']()
cloudflare_challenge_diagnose(watch['events'], tok)
```

The parse's `verdict` has five values: `passed` (there is a token), `pat-missing` (the browser has
nothing to pay the privacy token with), `scored` (rejected by reputation score; the question is
the exit address), `silent` (the call to the page did not arrive at all), and `unknown` (there
are rounds, no sign).

## 4. The rakes already stepped on

The widget lives in a foreign iframe, often in a shadow node. `document.querySelectorAll('iframe')`
does not find it, `.click()` stays a synthetic event, and the managed round ends with a spinner
without an answer. The search through the shadow is `CLOUDFLARE_WIDGET_JS`; the press is
`mouse.click` into the rect's center.

A token is not success. The `cf-turnstile-response` field appears even before the call passes,
with an empty or yesterday's value. Only a non-empty value after the click is fit; that is why
`cloudflare_token_wait` waits for length, not for the field's existence.

The network is more honest than the page. A call round is `/fo/`, `/pat/`, `/i/`; none is
visible on the page. A 401 on `/pat/` with no following token release means the browser has
nothing to prove privacy with (Private State Token: in Chromium without private sandboxes there
is no API), and fingerprint masking helps to no degree. A 204 on `/i/` is the norm: telemetry
arrived, not a failure.

Silence is also a verdict. No call answer (`silent`) means the page did not even ask the
protection: the modal did not open, or the call script is blocked by CSP. Look before the widget,
not in it.

## 5. Boundaries

State determination by text (`cloudflare_widget_state`) is a hint to a human, not a decision: a
spinner and a picture-checkmark have no text. The final answer is the token plus the network
parse. The module does not pass the call or bypass it: it finds, presses, and explains. What to
do with the verdict, change the exit address for `scored` or a browser with attestation for
`pat-missing`, is the caller's decision.

## 6. Worked example

Watch the page, click the widget, wait for a token, and diagnose:

```python
from clacoto_tools.cloudflare_.cloudflare import (
    cloudflare_challenge_diagnose, cloudflare_token_wait, cloudflare_watch,
    cloudflare_widget_box, cloudflare_widget_click,
)

watch = cloudflare_watch(page)
await page.goto('https://example.test/login')
box = await cloudflare_widget_box(page)
if box:
    await cloudflare_widget_click(page)
token = await cloudflare_token_wait(page)
watch['stop']()
print(cloudflare_challenge_diagnose(watch['events'], token))
```

The verdict names whether the token arrived or the network rounds say why it did not.

## 7. Pitfalls

- A widget in a shadow node is not found by a plain iframe query. Use the module's search.
- A `cf-turnstile-response` field can exist with an empty value. Wait for a non-empty token after
  the click.
- A 401 on `/pat/` is not fixed by a better fingerprint. It means the browser lacks a privacy
  token.
- A silent page means the challenge was never requested. Check the CSP and the modal before the
  widget.
- The module does not bypass the challenge. It only finds, presses, and explains.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          504370c7
cloudflare    8a111e18  unverified
-->
