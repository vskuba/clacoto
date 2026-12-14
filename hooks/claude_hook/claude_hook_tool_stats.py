"""The `/tool-stats` command in Claude Code: project tool statistics — straight to the human, without tokens.

A `UserPromptSubmit` hook: a message starting with `/tool-stats` (or the phrase
"статистика инструментов", or the single word `stats`) does not go to the model — the hook itself prints
the `tool_.tool_stats` report to stderr and exits with code 2: the prompt is consumed, the model is not called,
not a single token. The hook reads only journals and the listing — it does not touch transcripts or the network.

    echo '{"prompt":"/tool-stats 30 html","cwd":"/proj"}' \\
      | python3 hooks/claude_hook/claude_hook_tool_stats.py

After the command you may give the number of days (`/tool-stats 30`) and the file format (`html` or `pdf`):
the report is also written to `<project root>/.clacoto/report/`, and the file path — as the last line.
Any failure inside — a silent exit 0: the hook has no right to drop the human's input.

⚠ Code 2 in Claude Code means "prompt blocked, show the human the text from stderr":
after the report the orchestrator appends the line "Original prompt: …" with the message text —
that is its part, not the hook's. The prompt itself stays in the session history files.
"""
import json
import os
import re
import sys
import time

# The hook lives in `hooks/claude_hook/` inside Clacoto: the layer root is three levels above the file.
sys.path.insert(0, str(__import__('pathlib').Path(__file__).resolve().parents[2]))
import clacoto_path  # noqa: F401,E402  — it lays out hooks/, scripts/ and src/ on the path itself
clacoto_path.clacoto_path_demote(__file__)  # noqa: E402 — own directory below the floors: claude_hook.py does not shadow the package

from clacoto.tool_.tool_stats import (  # noqa: E402  (the path is added above)
    tool_stats_collect, tool_stats_html, tool_stats_report, tool_stats_reports_dir)


def claude_hook_tool_stats_command(prompt: str) -> dict | None:
    """Parse the statistics command: `/tool-stats`, "статистика инструментов", or `stats` at the start
    of the message; case does not matter. Then — an optional number of days and an optional format.

    Args:
        prompt: the human's message text (from the `prompt` field of the hook input).

    Returns:
        dict `{'days': int, 'fmt': ''|'html'|'pdf'}` — the command is recognized; `None` — an ordinary
        message, the hook should exit 0 and read nothing. The number of days is limited to 1–365,
        the last number found wins; the format — the first word `html`/`pdf` found.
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


def main() -> int:
    try:
        data = json.load(sys.stdin)
        command = claude_hook_tool_stats_command(str((data or {}).get('prompt') or ''))
        if not command:
            return 0  # not our command: exit without reading journals
        cwd = str((data or {}).get('cwd') or os.getcwd())
        stats = tool_stats_collect(days=command['days'], root=cwd)
        report = tool_stats_report(stats)
        path = _claude_hook_tool_stats_save(stats, command['fmt'])
        if path:
            report += f'\nReport saved: {path}'
        sys.stderr.write(report + '\n')
        return 2  # prompt consumed: the report is shown to the human, the model is not called
    except Exception:
        return 0  # any failure — a silent exit: the human's input is not dropped


def _claude_hook_tool_stats_save(stats: dict, fmt: str) -> str:
    """Write the report to `<project root>/.clacoto/report/` in the asked format; the path — the last line.

    Args:
        stats: the `tool_stats_collect` dict — HTML and PDF are built from it.
        fmt: `'html'` or `'pdf'`; empty — no file is needed.

    Returns:
        str: the absolute path of the written file; empty — the file was not written or the write failed
        (an unreadable home, no Chrome for PDF): the report is printed anyway.
    """
    if not fmt:
        return ''
    try:
        target = tool_stats_reports_dir()
        os.makedirs(target, exist_ok=True)
        stamp = time.strftime('%Y%m%d-%H%M%S')
        path = os.path.join(target, f'tool-stats-{stamp}.{fmt}')
        if fmt == 'pdf':
            import tempfile
            from clacoto.tool_.tool_stats import _tool_stats_pdf
            with tempfile.NamedTemporaryFile('w', suffix='.html', delete=False, encoding='utf-8') as tmp:
                tmp.write(tool_stats_html(stats))
                tmp_name = tmp.name
            try:
                _tool_stats_pdf(tmp_name, path)
            finally:
                os.unlink(tmp_name)
        else:
            with open(path, 'w', encoding='utf-8') as out:
                out.write(tool_stats_html(stats))
        return path
    except Exception:
        return ''


if __name__ == '__main__':
    sys.exit(main())