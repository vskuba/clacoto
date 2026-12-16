"""The session panel started from the core: `claude_session_switch` with the `tools` column wired.

Search: session panel with tool counts, start the session switch panel, tools column panel entry,
session switch server with counts provider.

`claude_.session.claude_session_switch` is a tool and must not import the core (`tool_`): its
`tools` column takes the counts through a provider, and started standalone the column stays
empty. This core entry registers `tool_usage_session_counts` as the provider and delegates to
the switch's own main — the documented way to start the panel (the click server and the
status-line table):

    python3 -m tool_.tool_usage_session_panel serve            # the server, tools column filled
    python3 -m tool_.tool_usage_session_panel table [--rows N] # the status-line table
    python3 -m tool_.tool_usage_session_panel to <sessionId>   # one switch, as standalone

The systemd unit `claude-session-switch.service` starts the panel through this entry
(`ExecStart=/usr/bin/python3 -m tool_.tool_usage_session_panel serve` with the layer root on
`PYTHONPATH`); the status-line table builder uses the same entry with `table --rows 99`.

Usage: the argv contract is the switch's own — `serve [--port N]`, `table [--rows N]`,
`to <sessionId>`; `--help` is answered by its parser.
"""
import sys

from clacoto.claude_.session.claude_session_live import claude_session_live_counts_provider
from clacoto.claude_.session.claude_session_switch import claude_session_switch_main
from clacoto.tool_.tool_usage_session import tool_usage_session_counts


def tool_usage_session_panel(argv=None) -> int:
    """Run the session panel (`serve`/`table`/`to`) with the `tools` column wired; the exit code.

    Search: run the session panel with tool counts, session switch serve with counts provider.

    Registers `tool_usage_session_counts` as the live table's counts provider, then delegates
    to `claude_session_switch_main` — the panel's own command line, unchanged. Every later bare
    `claude_session_live_list` call in this process carries the column too.
    """
    claude_session_live_counts_provider(tool_usage_session_counts)
    return claude_session_switch_main(argv)


if __name__ == '__main__':
    sys.exit(tool_usage_session_panel())