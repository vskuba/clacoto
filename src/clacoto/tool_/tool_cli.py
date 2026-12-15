"""Deprecated alias of `clacoto.cli_.cli_argparse`: the parser moved to the tool package `cli_`.

Search: tool_cli deprecated alias, ToolArgumentParser old import path, tool_cli moved to cli_.

`ToolArgumentParser` and the closest-name helper now live in
`src/clacoto/cli_/cli_argparse.py` — new code imports
`from clacoto.cli_.cli_argparse import ToolArgumentParser`. This module only re-exports
them so an old `from clacoto.tool_.tool_cli import ToolArgumentParser` keeps working
during the deprecation window; the helper's old name `tool_cli_closest` is an alias of
`cli_argparse_closest`. Details — `docs/cli_argparse.md`.
"""
from clacoto.cli_.cli_argparse import ToolArgumentParser, cli_argparse_closest

__all__ = ['ToolArgumentParser', 'tool_cli_closest']

# Deprecated alias of `cli_argparse_closest` — the object-alias pattern
# (`project_tools_find_local = project_tools_local_find` in project_tools.py): an
# assignment, not a `def`, so the old name does not re-enter the grammar gate.
tool_cli_closest = cli_argparse_closest
