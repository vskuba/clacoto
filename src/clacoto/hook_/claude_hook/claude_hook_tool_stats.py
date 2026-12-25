"""The `/tool-stats` command in Claude Code: project tool statistics — straight to the human, without tokens.

A `UserPromptSubmit` hook: a message starting with `/tool-stats` (or the phrase
"статистика инструментов", or the single word `stats`) does not go to the model — the hook itself prints
the `tool_.tool_stats` report to stderr and exits with code 2: the prompt is consumed, the model is not called,
not a single token. The hook reads only journals and the listing — it does not touch transcripts or the network.

    echo '{"prompt":"/tool-stats 30 html","cwd":"/proj"}' \\
      | python3 src/clacoto/hook_/claude_hook/claude_hook_tool_stats.py

After the command you may give the number of days (`/tool-stats 30`) and the file format (`html` or `pdf`):
the page is rendered by an installed renderer extension (the `clacoto.stats_renderer` group) and
written to `<project root>/.clacoto/report/`, the file path — as the last line. Without a renderer
the text report still shows, plus a plain hint how to get one.
Any failure inside — a silent exit 0: the hook has no right to drop the human's input.

⚠ Code 2 in Claude Code means "prompt blocked, show the human the text from stderr":
after the report the orchestrator appends the line "Original prompt: …" with the message text —
that is its part, not the hook's. The prompt itself stays in the session history files.
Search: tool stats by prompt, counts per tool report
Documentation: claude_hook_side_hooks
"""
import os
import re
import time

HOOK = {'event': 'UserPromptSubmit', 'matcher': '', 'kind': 'show',
        'budget_ms': 100}


def claude_hook_tool_stats_command(prompt: str) -> dict | None:
    """Parse the statistics command: `/tool-stats`, "статистика инструментов", or `stats` at the start
    of the message; case does not matter. Then — an optional number of days and an optional format.

    Args:
        prompt: the human's message text (from the `prompt` field of the hook input).

    Returns:
        dict `{'days': int, 'fmt': ''|'html'|'pdf'}` — the command is recognized; `None` — an ordinary
        message, the hook should exit 0 and read nothing. The number of days is limited to 1–365,
        the last number found wins; the format — the first word `html`/`pdf` found.
        Search: stats command from the prompt, stats prefix parse
    """
    match = re.match(r'^\s*(?:/tool-stats|статистика\s+инструментов|stats)\b(?P<rest>.*)$',
                     prompt or '', re.IGNORECASE | re.DOTALL)
    if not match:
        return None
    days, fmt = 7, ''
    for token in match.group('rest').split():
        if token.isdigit():
            days = max(1, min(int(token), 365))
        elif token.lower() in ('html', 'pdf') and not fmt:
            fmt = token.lower()
    return {'days': days, 'fmt': fmt}


def claude_hook_tool_stats(event: dict) -> dict:
    """The statistics command as the hook answer: the report is shown to the human, the model is not called.

    Args:
        event: the hook input — `prompt`, `cwd`. An ordinary message — an empty answer,
            the journals are not even read.

    Returns:
        dict: `{'decision': 'block', 'reason': ...}` — the report text; the plumbing carries it
        to stderr with code 2, which is exactly what the old `main()` did itself.

    Search: tool stats report to the human, prompt consumed without tokens, report saved file path
    """
    command = claude_hook_tool_stats_command(str((event or {}).get('prompt') or ''))
    if not command:
        return {}                                                 # not our command: nothing is read

    cwd = str((event or {}).get('cwd') or os.getcwd())
    from clacoto.tool_.tool_stats import tool_stats_collect    # the layer: only for our command
    stats = tool_stats_collect(days=command['days'], root=cwd)
    suffix = ''
    if command['fmt']:
        from clacoto.tool_.tool_stats import (TOOL_STATS_RENDERER_HINT,     # the layer: at call time
                                              tool_stats_render_legacy_html)
        page = tool_stats_render_legacy_html(stats)
        if page:
            path = _claude_hook_tool_stats_save(page, command['fmt'])
            if path:
                suffix = f'\nReport saved: {path}'
        else:
            suffix = '\n' + TOOL_STATS_RENDERER_HINT   # a renderer extension renders the page; say how to get one

    payload = {'stats': stats, 'suffix': suffix}
    from clacoto.clacoto.clacoto_hook_widgets import clacoto_hook_widgets_stage
    clacoto_hook_widgets_stage(__name__, payload, claude_hook_tool_stats_widget(payload).state)
    return {'decision': 'block', 'reason': claude_hook_tool_stats_format(payload)}


def claude_hook_tool_stats_widget(payload) -> 'Widget':
    """The tool stats report as a widget: the report text as Text lines, nothing else.

    Search: tool stats widget, report text parts without colour

    The report is markdown with tables — a Text line per line of the report
    (plus the suffix) is the whole of it; the widget carries no structure of
    its own. The widget modules are imported here, not at the top, so a silent
    hook imports no more than before.
    """
    from clacoto.widget_.widget import Text, Widget

    payload = payload or {}
    if payload.get('func'):
        from clacoto.clacoto.clacoto_hook_widgets import clacoto_hook_widgets_failure_format
        return Widget(state='failure', parts=[Text(text=clacoto_hook_widgets_failure_format(payload))])
    if not payload.get('stats') and not payload.get('suffix'):
        return Widget(state='silent', parts=())
    from clacoto.tool_.tool_stats import tool_stats_report    # the layer: at call time
    suffix = str(payload.get('suffix') or '')
    text = tool_stats_report(payload.get('stats') or {}) + suffix
    if 'Report saved:' in suffix:
        state = 'file'
    elif suffix:
        state = 'renderer-hint'
    else:
        state = 'text'
    return Widget(state=state, parts=[Text(text=line) for line in text.split('\n')])


def claude_hook_tool_stats_format(payload) -> str:
    """The report text for a fixed `{stats, suffix}` input (the approved look), drawn plain.

    Search: render tool stats report text, approved tool stats look
    """
    from clacoto.widget_.widget_plain import widget_plain    # the draw: at call time

    return widget_plain(claude_hook_tool_stats_widget(payload))


def _claude_hook_tool_stats_save(page: str, fmt: str) -> str:
    """Write the rendered page to `<project root>/.clacoto/report/` in the asked format; the path — the last line.

    The page comes from the renderer extension (`tool_stats_render_legacy_html`); the hook only
    lays it down as HTML or prints it to PDF (the base's `_tool_stats_pdf`). A stumble here — an
    empty line: the text report is shown without the file anyway.

    Args:
        page: the rendered HTML page (the renderer's legacy card render of the collect dict).
        fmt: `'html'` or `'pdf'`; empty — no file is needed.

    Returns:
        str: the absolute path of the written file; empty — the file was not written or the write failed
        (an unreadable home, no Chrome for PDF): the report is printed anyway.
    """
    if not fmt or not page:
        return ''
    from clacoto.tool_.tool_stats import tool_stats_reports_dir    # the layer: at call time

    try:
        target = tool_stats_reports_dir()
        os.makedirs(target, exist_ok=True)
        stamp = time.strftime('%Y%m%d-%H%M%S')
        path = os.path.join(target, f'tool-stats-{stamp}.{fmt}')
        if fmt == 'pdf':
            import tempfile
            from clacoto.tool_.tool_stats import _tool_stats_pdf

            with tempfile.NamedTemporaryFile('w', suffix='.html', delete=False, encoding='utf-8') as tmp:
                tmp.write(page)
                tmp_name = tmp.name
            try:
                _tool_stats_pdf(tmp_name, path)
            finally:
                os.unlink(tmp_name)
        else:
            with open(path, 'w', encoding='utf-8') as out:
                out.write(page)
        return path
    except Exception:
        return ''


if __name__ == '__main__':
    import sys                                                      # noqa: E402 — stdlib, and only for the shim
    from pathlib import Path                                        # noqa: E402

    import os                                                      # noqa: E402 — stdlib, and only for the shim
    if __package__ in (None, ''):         # started by its path: lay the floors of the checkout
        layer_root = str(Path(__file__).resolve().parents[4])
        sys.path.insert(0, layer_root)    # the layer root, when no launcher laid it
        sys.path.insert(0, layer_root + '/src')    # the core package floor
        sys.path.insert(0, layer_root + '/scripts')    # the plugin package floor
        os.environ.setdefault('CLACOTO_PATH_ROOT', layer_root)         # the base root around the installed tools
    import clacoto_tools.path                                             # noqa: F401,E402 — lays src/, scripts/, hooks/ out
    clacoto_tools.path.clacoto_path_demote(__file__)                      # this directory below the floors: the plumbing is a package

    from clacoto.hook_.claude_hook.claude_hook import claude_hook_cli             # noqa: E402 — the pipe in, the answer out, the code

    raise SystemExit(claude_hook_cli(claude_hook_tool_stats, HOOK))