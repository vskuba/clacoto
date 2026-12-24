# browser_once — drive a browser by hand with one command

> Open a page and pull what you need with one command: visible text, an accessibility tree with selectors, a frame, a PDF, or a scenario from a JSON file. The Chromium is temporary and dies with the command.

Search: one-off browser read page text, browser snapshot selectors command, screenshot a page with playwright, run a scenario json from the shell

## 1. Purpose

`browser_once` is the `browser` CLI for one-off work. It starts its own Chromium, does the job and closes it in `finally`; it does not touch the long-lived container and sees none of its sessions.

Use it when you need Playwright specifically: the accessibility tree with ready selectors, a crop by selector, or the same scenario engine as the service. For a plain frame or numbers from a URL, `web_shot` and `web_probe` are cheaper.

## 2. Commands

```bash
PYTHONPATH=clacoto-tools python3 -m clacoto_tools.browser.browser read https://example.com
PYTHONPATH=clacoto-tools python3 -m clacoto_tools.browser.browser read https://example.com --selector main --links
PYTHONPATH=clacoto-tools python3 -m clacoto_tools.browser.browser snapshot https://example.com --selector form --all
PYTHONPATH=clacoto-tools python3 -m clacoto_tools.browser.browser shot https://example.com /tmp/page.jpg --full
PYTHONPATH=clacoto-tools python3 -m clacoto_tools.browser.browser pdf https://example.com /tmp/page.pdf
PYTHONPATH=clacoto-tools python3 -m clacoto_tools.browser.browser run scenario.json --var login=demo
```

`read` takes `--selector` (`body` by default) and `--links`; `snapshot` takes `--selector` and `--all`, which lists selectors for every element rather than the clickable ones; `shot` takes `--selector` and `--full`; `run` takes repeatable `--var NAME=VALUE`. The page gets 60 s to open — twice the service's default, because the command is typed by hand against a slow network. The exit code is 0 on success, 1 when a read, a frame or a scenario step failed, 130 on Ctrl+C.

## 3. How it works

The command parses a subcommand, starts the browser pool in its own process, opens the URL in a session named `cli: <command>`, calls the matching module, and closes the session and the pool in `finally`. `read` uses the visible-text walk and prints the title and the address above the text; `snapshot` returns the accessibility tree with computed selectors and then the element list; `shot` writes a frame (a selector crop or the whole page) as JPEG; `pdf` writes a PDF; `run` executes a JSON scenario with the same engine as `browser_scenario`, printing each step and the collected values.

Because the browser is temporary, no login survives and no session is visible to the container. The scenario file is the same JSON shape used by the store, and every `--var` arrives as a plain variable, not a secret: the values show in the printed trace, since a person typed them into the shell themselves.

## 4. Known problems

- **A temporary Chromium costs more than headless flags.** For one frame or one rect, use `web_shot` or `web_probe`.
- **No session is reused.** A login or an open tab in the container is not visible here; use `browser_control` for that.
- **`run` is not the stored runner.** It executes a local JSON file without the project database or journal; use `browser_scenario` for a stored scenario.
- **A selector crop waits for the element.** A wrong selector is a timeout, not an empty image.
- **A page that keeps drawing may delay `snapshot`.** The accessibility tree is taken after load; a later modal needs `browser_probe` with preparation steps.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          e0062247
browser       1b698880
-->
