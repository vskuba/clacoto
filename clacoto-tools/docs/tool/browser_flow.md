# browser_flow — a one-off run with redirect and network recording

> Open a page, click buttons by visible text, and leave a network log, the chain of main-frame visits and a frame after every step in one directory.

Search: record browser redirect chain, click a button by text and capture network, one-off page flow reconnaissance, see where a payment provider returns

## 1. Purpose

`browser_flow` answers “where does this provider redirect and back, and what goes out meanwhile” in one run. It is a one-off reconnaissance from the shell, not a stored scenario: no database, no session pool, no state kept after the process.

Use it for a short-lived hosted page where a scenario would be too much machinery and DevTools across two screens too slow.

## 2. Commands

```bash
PYTHONPATH=clacoto-tools python3 -m clacoto_tools.browser.browser_flow 'https://provider.example/pay/123' \
  -o /tmp/flow --click 'Cancel' --wait-url '/return' --wait-ms 3000
```

`-o DIR` is the output directory; `--click REGEX` clicks the first visible element whose text matches (case-insensitive, repeatable); `--wait-url SUBSTRING` waits for the address to contain it, up to 30 s and with no flag of its own; `--wait-ms N` pauses; `--headed` opens a window; `--timeout MS` and `--settle MS` bound navigation and a click, and the settle pause after each step.

The directory receives `network.jsonl` (method, URL, status, `Location`, referer, type, request body up to 4 KB, timestamps) and `redirects.json` (`start`, `final` and the chain of visits), plus a frame after every step named by its kind: `00-open.png`, `01-click.png`, `02-wait_url.png`. The command prints the chain as a table, then the final address and the files it wrote; the exit code is 1 when the navigation or a step failed.

## 3. How it works

Steps follow the order of the command arguments, not groups by type. A click searches visible text across iframes, because a hosted page often puts its button in a nested frame that a selector over the main document does not see. A step that stalls is not a stop: the remaining steps run, and the error text goes into the report and to stderr. The network listener records requests and responses; a visit enters the chain from a main-frame navigational request (an iframe document load is not a visit), with status and method, and a main-frame navigation event fills only an address no request answered for. Every recorded line passes `logging_secret_clean`, and a secret-named key in what is recorded (`password`, `token`, `authorization`, `cookie`, `set-cookie`, `proxy-authorization`, `www-authenticate`) is replaced by `http_shot_mask`; of the request headers only the referer is stored, a response's `Set-Cookie` is written as a mark, never as a value, and in an address the password between `:` and `@` becomes a mark while the login and the host stay.

## 4. Known problems

- **A middle 302 can have no navigation request.** The chain then keeps a row with status `?`; it is an honest hole, not an invented visit.
- **Button text changes with redesign.** Take `00-open.png` and read the page before blaming the tool.
- **A live login would leave a session key in the recording.** The cleaner masks known headers and passwords, but the safest run is a test account; review the output before sharing.
- **A wait by text matches the first visible element.** If two buttons share the word, narrow the regex or use a different word.
- **The flow is not a scenario.** It does not save steps or retry; use `browser_scenario` when the run must be repeated or stored.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          7ff86347
browser_flow  fb2244fc
-->
