# Browser flow — a one-off run with redirect and network recording

> Reconnaissance of "where the provider redirects to": open a hosted page, click buttons
> by text, leave a network log in the directory, the chain of main-frame visits
> and a frame after every step. There are no secrets in the records.

## 1. Why

The question lives for minutes: a payment provider pressed "Cancel" — and along what chain
did it return us to itself? Repeat it by hand — DevTools across two screens. Here
it is one run:

```bash
PYTHONPATH=. python3 -m clacoto_tools.browser.browser_flow 'https://provider.hosted/pay/123' \
    -o /tmp/flow --click 'Cancel|Отмена' --wait-url '/return' --wait-ms 3000
```

Steps follow the order of the command's arguments, not groups by type. In `-o`:
`network.jsonl` (method, URL, status, `Location`, referer, type, request body
up to 4 KB, timestamps), `redirects.json` (the chain of main-frame visits) and
`NN-step.png` after every step; the chain is printed as a table. By default
headless, `--headed` — a window on the screen.

## 2. How it differs from the neighbors

`browser_scenario` — a long-lived scenario in the project's database; here — a one-off
recon from the shell, it remembers no state. The click takes the **first visible** element
with text matching the regex (case-insensitive), looking through iframes too: on hosted
pages the "Cancel" button lives in a nested frame, a selector over the main
document does not see it.

## Pitfalls

1. **Secrets in the recording** — every recorded text passes
   `logging_secret_clean`, `Cookie`/`Authorization`/`Set-Cookie`
   headers are overwritten by `http_shot_mask`; an address with `user:pass@` stays readable up to
   the password. A recording from a live login would otherwise leave into a ticket by the session key.
2. **Collapsed steps** — the browser sometimes does not give a separate navigation
   request for the middle of a 302 chain; such a line remains with status `?` —
   this is an honest hole, not an invented visit.
3. **Button text is not "More information"** — pages get redesigned, and in
   2026 example.com says "Learn more"; before blaming the tool it is worth
   taking `00-open.png` and reading the frame's text.