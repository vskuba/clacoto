#!/usr/bin/env python3
"""Drive the browser by hand: open a page and pull whatever you need from it with one command.

Search: drive browser by hand, open page one command, read page text and selectors, browser screenshot scenario debug.
Documentation: browser_once

The container (`browser_router`) exists for **long-lived** work: sessions live
for weeks, pages are watched by observers, and logins are reused. But almost any
debugging is a one-off question: what does this page say, which selectors the form
has, how it looks, does the scenario run. Bringing up a service for that,
opening a session over HTTP and remembering to kill it — costs more than the question itself.

```bash
PYTHONPATH=. python3 -m clacoto_tools.browser.browser read https://example.com
PYTHONPATH=. python3 -m clacoto_tools.browser.browser snapshot https://example.com --selector form
PYTHONPATH=. python3 -m clacoto_tools.browser.browser shot https://example.com page.jpg --full
PYTHONPATH=. python3 -m clacoto_tools.browser.browser run scenario.json --var login=demo
```

The session here is **temporary and own**: an own Chromium starts, and dies in `finally`.
It has nothing in common with the container pool — if the container is running, this command
doesn't touch it and doesn't see its sessions.

⚠ **What to take if you just need a frame or just numbers from a page:** `web_shot` and
`web_probe` (`clacoto-tools/docs/tool/web_shot.md`). They are cheaper — headless Chrome flags, no Playwright —
and do what this one can't: serve a local directory, seed `localStorage` before
the page scripts. What stays here is what only Playwright gives: the accessibility tree
with ready selectors (`snapshot`), a crop by selector (`shot --selector`) and running
a scenario with the same engine as in the service (`run`).
"""

import argparse
import asyncio
import base64
import json
import sys
from pathlib import Path

# Running by direct path puts the file's directory on the search path, not the repository
# root — and `clacoto_tools.browser.browser_pool` isn't found. Fixing this first, before our own imports.
# As an installed package (`clacoto_tools.browser.browser`) the bootstrap is skipped: the wheel
# ships no `clacoto_tools.path`, and the imports below resolve through the package itself.
if __package__ in (None, ''):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    import clacoto_tools.path  # noqa: F401

from clacoto_tools.browser.browser_capture import browser_capture_pdf, browser_capture_shot  # noqa: E402
from clacoto_tools.browser.browser_pool import (browser_pool_session_close, browser_pool_session_get,  # noqa: E402
                                   browser_pool_session_open, browser_pool_start,
                                   browser_pool_stop)
from clacoto_tools.browser.browser_read import browser_read_page  # noqa: E402
from clacoto_tools.browser.scenario.browser_scenario import BrowserScenario  # noqa: E402
from clacoto_tools.function_.function_lazy_importer import function_lazy_importer  # noqa: E402
from clacoto_tools.cli_.cli_argparse import ToolArgumentParser

# The scenario engine and the snapshot handler build fastapi routers at import (~60 MB RSS,
# logfire and requests behind them) — at call time, not here: every pytest worker collects
# every test file. The test's monkeypatch of these names is kept: ensure never replaces a
# cached name.
__getattr__, _lazy = function_lazy_importer(globals(), {
    'browser_scenario_run': ('clacoto_tools.browser.scenario.browser_scenario_run', 'browser_scenario_run'),
    'browser_snapshot_take': ('clacoto_tools.browser.browser_snapshot', 'browser_snapshot_take'),
})

# How long we wait for a page to load. More than the container's: the command is run
# by hand, and "didn't open in half a minute" is fairer here than failing on a slow network.
BROWSER_GOTO_TIMEOUT_MS = 60000


def browser_main(argv: list[str] | None = None) -> int:
    """CLI entry point. Returns the process exit code.

    Search: browser container cli entry point, run the browser service from the command line, start the browser container as cli
    """
    parser = ToolArgumentParser(
        prog='clacoto_tools.browser.browser', description='One-off browser actions: text, shot, tree, scenario')
    commands = parser.add_subparsers(dest='command', required=True)

    read = commands.add_parser('read', help='readable page text')
    read.add_argument('url')
    read.add_argument('--selector', default='body', help='reading root')
    read.add_argument('--links', action='store_true', help='show links too')

    snapshot = commands.add_parser('snapshot', help='accessibility tree with selectors')
    snapshot.add_argument('url')
    snapshot.add_argument('--selector', default='body')
    snapshot.add_argument('--all', action='store_true',
                          help='selectors not only for clickable ones')

    shot = commands.add_parser('shot', help='page screenshot to a file')
    shot.add_argument('url')
    shot.add_argument('file')
    shot.add_argument('--selector', default='', help='crop by element')
    shot.add_argument('--full', action='store_true', help='whole page, with scrolling')

    pdf = commands.add_parser('pdf', help='page as PDF to a file')
    pdf.add_argument('url')
    pdf.add_argument('file')

    run = commands.add_parser('run', help='run a scenario from a JSON file')
    run.add_argument('file')
    run.add_argument('--var', action='append', default=[], metavar='NAME=VALUE',
                     help='substitution value; may repeat')

    args = parser.parse_args(argv)

    try:
        return asyncio.run(_run(args))
    except KeyboardInterrupt:
        return 130


async def _run(args) -> int:
    """Brings the browser up, runs the command, shuts the browser down."""
    await browser_pool_start()
    try:
        if args.command == 'run':
            return await _command_run(args)

        session = await browser_pool_session_open(name=f'cli: {args.command}')
        session_id = session['session_id']
        try:
            entry = browser_pool_session_get(session_id)
            await entry['page'].goto(args.url, wait_until='domcontentloaded',
                                     timeout=BROWSER_GOTO_TIMEOUT_MS)

            if args.command == 'read':
                return await _command_read(entry, args)
            if args.command == 'snapshot':
                return await _command_snapshot(session_id, args)
            if args.command == 'shot':
                return await _command_shot(entry, args)
            if args.command == 'pdf':
                return await _command_pdf(entry, args)
        finally:
            await browser_pool_session_close(session_id)
    finally:
        await browser_pool_stop()

    return 1


async def _command_read(entry: dict, args) -> int:
    """Page text to stdout — so it can be piped further right away."""
    result = await browser_read_page(entry['page'], selector=args.selector, links=args.links)
    if result['error']:
        print(f'failed to read: {result["error"]}', file=sys.stderr)
        return 1

    print(f'# {result["title"]}\n# {result["url"]}\n')
    print(result['text'])

    if args.links and result['links']:
        print('\n## links\n')
        for link in result['links']:
            print(f'- {link["text"] or "(no text)"} → {link["href"]}')

    return 0


async def _command_snapshot(session_id: str, args) -> int:
    """The accessibility tree and the list of elements with selectors — what steps are written against."""
    _lazy('browser_snapshot_take')
    result = await browser_snapshot_take(session_id=session_id, selector=args.selector,
                                         interactive_only=not args.all, keep_session=True)

    print(result['snapshot'])
    print(f'\n## elements ({len(result["elements"])})\n')
    for item in result['elements']:
        print(f'- {item["role"]:<12} {item["name"][:40]:<42} {item["selector"]}')

    return 0


async def _command_shot(entry: dict, args) -> int:
    """A frame to a file. The `data:` string is decoded here: the disk needs bytes."""
    result = await browser_capture_shot(entry['page'], selector=args.selector,
                                        full_page=args.full)
    if result['error'] or not result['image']:
        print(f'screenshot failed: {result["error"]}', file=sys.stderr)
        return 1

    _data_write(result['image'], args.file)
    print(f'{args.file}: {result["bytes"]} bytes')

    return 0


async def _command_pdf(entry: dict, args) -> int:
    """PDF to a file."""
    result = await browser_capture_pdf(entry['page'])
    if result['error'] or not result['pdf']:
        print(f'could not build PDF: {result["error"]}', file=sys.stderr)
        return 1

    _data_write(result['pdf'], args.file)
    print(f'{args.file}: {result["bytes"]} bytes')

    return 0


async def _command_run(args) -> int:
    """
    Run a scenario from a file: the same engine as in the container, without a session and HTTP.

    All substitution values go as `variables`, not `secrets`: the trace prints
    to the terminal, and hiding in it what the person themselves typed on the command line
    makes no sense — but silently not substituting their value would be a surprise.
    """
    scenario = BrowserScenario(**json.loads(Path(args.file).read_text(encoding='utf-8')))
    variables = dict(item.split('=', 1) for item in args.var if '=' in item)

    _lazy('browser_scenario_run')
    result = await browser_scenario_run(scenario, variables=variables)

    print(f'{result["status"]}: steps {len(result["steps"])} of {len(scenario.steps)}, '
          f'{result["duration_ms"]} ms, {result["url"]}')
    for step in result['steps']:
        mark = 'ok ' if step['ok'] else 'FAIL'
        print(f'  {step["index"]:>2} {mark} {step["action"]:<13} {step["target"][:50]:<52}'
              f' {step["ms"]:>6} ms  {step["error"] or step["value"][:60]}')

    if result['extract']:
        print('\n## collected\n')
        print(json.dumps(result['extract'], ensure_ascii=False, indent=2)[:4000])

    return 0 if result['status'] == 'ok' else 1


def _data_write(data_uri: str, path: str) -> None:
    """Writes the contents of a `data:` string to a file."""
    payload = data_uri.split(',', 1)[1] if ',' in data_uri else ''
    Path(path).write_bytes(base64.b64decode(payload))


if __name__ == '__main__':
    sys.exit(browser_main())
