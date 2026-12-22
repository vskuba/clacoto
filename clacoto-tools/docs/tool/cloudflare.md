# Cloudflare — the Turnstile widget on a live page

> The Cloudflare call is arranged so that its failure is not visible: the page does not fall,
> the console is silent, the spinner just returns to the checkbox. Hence the whole module:
> the widget must be **found through the shadow**, pressed **for real**, and the failure
> **explained by the network**, because on the page there is no explanation.
>
> The module — `cloudflare_` (`clacoto_tools/cloudflare_`). The page, the proxy and
> the fingerprint are given by the caller: the functions take a ready `page` from `browser_`
> (a session, a scenario) or raise their own in the CLI.

## 1. The order of calls

```
watch = cloudflare_watch(page)        # before goto: the call rounds go first
... open the page, wait for the modal or the form ...
box   = await cloudflare_widget_box(page)   # is there a widget and where
await cloudflare_widget_click(page)         # mouse over the checkbox center
tok   = await cloudflare_token_wait(page)   # a non-empty answer or empty
watch['stop']()
cloudflare_challenge_diagnose(watch['events'], tok)
```

The parse's `verdict` has five: `passed` (there is a token), `pat-missing` (the browser
has nothing to pay the privacy token with), `scored` (rejected by reputation score —
the question is to the exit address), `silent` (the call to the page did not arrive at all),
`unknown` (there are rounds, there is no sign).

## 2. The rakes already stepped on

**The widget lives in a foreign iframe, often in a shadow node.**
`document.querySelectorAll('iframe')` does not find it, `.click()` on the element
stays a synthetic event, and the managed round ends with a spinner without
an answer. The search through the shadow — `CLOUDFLARE_WIDGET_JS`, the press — `mouse.click`
into the rect's center.

**Token ≠ success.** The `cf-turnstile-response` field appears on the page even before
the call passes, with an empty or yesterday's value. Only a non-empty one **after the click** is
fit — that is why `cloudflare_token_wait` waits for the length, not for the
field's existence.

**The network is more honest than the page.** A call round is `/fo/`, `/pat/`, `/i/`; not
one of them is visible on the page. A 401 on `/pat/` with no following token release — the browser has nothing to prove
privacy with (Private State Token: in Chromium without private sandboxes there is no API), and fingerprint masking here helps
**to no degree**: the same page in a branded browser without attestation
fails identically. A 204 on `/i/` is the norm, the telemetry arrived; we do not count it as a failure
rule.

**Silence is also a verdict.** Not one call answer (`silent`) means the page did not even
ask the protection: the modal did not open, the call script is
blocked by CSP — one must look before the widget, not in it.

## 3. Boundaries

State determination by text (`cloudflare_widget_state`) — a hint
to a human, not a decision: a spinner and a picture-checkmark have no text,
the final answer — the token plus the network parse. The module itself does not pass the call and
does not bypass it: it finds, presses and explains. What to do with the verdict — change
the exit address (`scored`) or a browser with attestation (`pat-missing`) — is decided
by the caller.