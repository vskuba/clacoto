"""`PostToolUse` hook on Bash: tool launches from the agent's command — into the statistics journal.

Without it the `tool_usage` journal saw only `cct` and search: a shared-layer module via
`python -m`, an import in a script, and a console script from venv did not make it into the statistics.
Command parsing and recording — `tool_/tool_usage_bash.py`; the hook never holds the turn: a recording
failure stays silent, statistics are a hint, not a gate.

    echo '{"session_id":"s","cwd":".","tool_name":"Bash","tool_input":{"command":"python3 -m code_.code_import a.py"}}' \\
        | python3 hooks/claude_hook/claude_hook_tool_usage.py
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
import clacoto_path  # noqa: F401,E402  — it lays out hooks/, scripts/ and src/ on the path itself
clacoto_path.clacoto_path_demote(__file__)  # noqa: E402 — own directory below the floors: claude_hook.py does not shadow the package

from claude_hook.claude_hook import claude_hook_run  # noqa: E402
from clacoto.tool_.tool_usage_bash import tool_usage_bash_log  # noqa: E402


def claude_hook_tool_usage_check(data: dict) -> str:
    """Record the launches from the command; no remarks ever — an empty string lets the call through."""
    tool_usage_bash_log(data)
    return ''


if __name__ == '__main__':
    sys.exit(claude_hook_run(('Bash', 'bash'), claude_hook_tool_usage_check))
