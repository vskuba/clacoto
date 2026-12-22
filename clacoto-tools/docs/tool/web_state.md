# web_state — ask a live panel for one field of its answer

> A panel's handle answers with a JSON envelope. `web_state` logs in from the project environment, calls the handle and returns one field by a dotted path, without a browser and without a `curl` pipeline.

Search: read a panel api field, ask an app endpoint for a value, fetch json from a live panel, panel state at a point

## 1. Purpose

`web_state` calls a panel's API handle and returns a field from the answer. It handles the login from the project `.env`, the `result` envelope, query parameters, a JSON body and a dotted field path. It is the middle layer between DOM state (`web_drive_page`) and the database (`state_watch`).

Use it when the fact is already exposed by an API handle: a plan, a counter, a list of steps. Do not scrape the page for a value the endpoint returns.

## 2. Commands

```bash
PYTHONPATH=clacoto-tools python3 -m clacoto_tools.web_.web_state https://panel.example/api/state --field plan.params.steps
PYTHONPATH=clacoto-tools python3 -m clacoto_tools.web_.web_state https://panel.example/api/orders \
  --params page=2 --method GET --field items
PYTHONPATH=clacoto-tools python3 -m clacoto_tools.web_.web_state https://panel.example/api/save \
  --method POST --body '{"draft":true}' --field ok
```

`--params NAME=value` repeats; `--method` sets the HTTP method; `--body` is JSON text, parsed by the CLI and sent as one encoded object (invalid JSON is a usage error, exit 2); `--field` is a dotted path inside the answer. Without `--field` the whole unwrapped answer is returned.

## 3. How it works

The module reads the project's panel account from `.env`, opens a client with the same login, sends the request and parses the JSON. The `result` envelope is removed silently (when the answer is a dict with that key); a field path walks dictionaries and lists by key or numeric index, and `*` walks a whole list collecting the rest of the path. A non-2xx answer is a `RuntimeError` with the code and the first 300 characters; a missing segment is a `KeyError` naming it. From Python, `login=False` skips the login and `login={'username', 'password'}` overrides `.env`. The account and token stay in the environment; they are not printed in the answer.

## 4. Known problems

- **The project must provide the login.** A missing `.env` entry or an expired session produces the panel's refusal, not a magic default.
- **The endpoint must return JSON.** An HTML login page is a parse error; check the status and content type before blaming the field path.
- **The envelope is assumed.** A panel that returns its data without `result` may need a different path; inspect the whole answer without `--field` first.
- **A write handle changes state.** `--method POST` and `--body` are real calls; do not use them for reconnaissance.
- **A field path is not a query language.** It walks dictionaries and lists by key or index; a filter or a sum belongs in the caller.
- **The request uses the panel's login.** A cookie or token from another environment will not work; use the project's account.
- **The CLI has no `--login` flag.** It always logs in from `.env`; from Python use `login=False` to skip it.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          7703a448
web_state     6ac834cc
-->
