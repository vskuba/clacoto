# web_peek — the raw answer of a live page, without a browser

> When the question is “what did the server really send”, a browser is the wrong tool. `web_peek` returns the status, headers, body, parsed JSON and marker line numbers of one HTTP request.

Search: raw http response of a page, check what the server sent, find markers in a response, fetch json without a browser

## 1. Purpose

`web_peek` makes one request without a browser and returns the answer as is: status, headers, text, parsed JSON and optional markers with line numbers. `web_peek_markers` is the grep-like form. Use it to check that a template arrived, what a panel returns, or whether a substring is in the HTML.

Use `web_probe` when the page's scripts and layout matter, and `browser_control` when the page must stay alive. This module is the server's answer, not Chrome's rendering.

## 2. Commands

```bash
PYTHONPATH=clacoto-tools python3 -m clacoto_tools.web_.web_peek https://example.com/page
PYTHONPATH=clacoto-tools python3 -m clacoto_tools.web_.web_peek https://example.com/api --markers 'ok,error' --show
PYTHONPATH=clacoto-tools python3 -m clacoto_tools.web_.web_peek https://example.com/api \
  --method POST --body '{"a":1}' --header 'Content-Type=application/json'
```

`--markers a,b` searches for substrings and names their line; `--method` and `--body` set the request; `--show` prints the whole body (without it the body is truncated to 500 characters and the whole print to 8000); `--header NAME=value` repeats; `--timeout` bounds the request. There is no CLI flag for following redirects — that is `follow_redirects` in Python only.

## 3. How it works

The module opens one HTTP client, sends the request and returns a dict with status, headers, text, length in bytes, the final `url` and `json` when the body parses as JSON. Markers are searched line by line and return only the first matching line number (or `None`), plus the `status`. A non-JSON body gives `json=None`, not an error; the text is still available. Redirects are **not** followed by default: a 301 answer shows its code and `Location`, which is usually what is being checked; pass `follow_redirects=True` for the final page. The function does not follow a browser's JavaScript and does not hold a session.

## 4. Known problems

- **Without a cookie the page answers as an anonymous visitor.** A closed panel returns its login page; use the panel client for an authorized answer.
- **A JSON body can be `None`.** That means “not JSON”, not “no body”; read `text` when the content type is HTML.
- **A JavaScript-rendered page can be empty in the raw answer.** A template shell arrives; use a browser tool for the rendered text.
- **A marker can match the login page.** Check the status and the final URL before treating a marker as evidence.
- **A header or body may contain a secret.** Do not print a live cookie or token in a shared report.
- **The module does not retry a rate limit.** A 429 is returned as the answer; pace the caller.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          353984e9
web_peek      a5046b47
-->
