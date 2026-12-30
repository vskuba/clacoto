"""Checks for mcp_tool: registration demands hints and a docstring, lint reports what the raw SDK let through."""
import sys
from pathlib import Path

# pytest puts this file's directory into sys.path, and `import mcp_` trips over
# the sibling `mcp_.py`; we unfold the paths the way the layer modules do.
_here = str(Path(__file__).resolve().parent)
sys.path[:] = [item for item in sys.path if item not in ('', '.', _here)]
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import clacoto_tools.path  # noqa: F401

import pytest
from typing import Any

from clacoto_tools.mcp_.mcp_server import mcp_server_new
from clacoto_tools.mcp_.mcp_tool import mcp_tool_add, mcp_tool_lint


def test_add_sets_title_hints_and_first_paragraph():
    """The annotation card is complete, the description is the docstring's first paragraph only."""
    server = mcp_server_new('demo', '1')

    def note_show(note_id: str) -> dict:
        """Show one note to the owner.

        The body comes from the storage; ids are opaque.
        """
        return {'id': note_id}

    name = mcp_tool_add(server, note_show, title='Show a note', read_only=True)

    assert name == 'note_show'
    [tool] = server._tool_manager.list_tools()
    assert tool.title == 'Show a note'
    assert tool.description == 'Show one note to the owner.'
    ann = tool.annotations
    assert ann.title == 'Show a note'
    assert (ann.read_only_hint, ann.destructive_hint) == (True, False)
    assert (ann.idempotent_hint, ann.open_world_hint) == (False, False)


def test_add_custom_name_and_write_hints():
    """`name=` renames the tool; destructive/idempotent/open_world reach their hints."""
    server = mcp_server_new('demo', '1')

    def fire(text: str) -> dict:
        """Send a message out."""
        return {'sent': text}

    mcp_tool_add(server, fire, title='Send', read_only=False, destructive=True,
                 idempotent=True, open_world=True, name='page.send')

    [tool] = server._tool_manager.list_tools()
    assert tool.name == 'page.send'
    ann = tool.annotations
    assert (ann.read_only_hint, ann.destructive_hint, ann.idempotent_hint,
            ann.open_world_hint) == (False, True, True, True)


def test_add_refuses_functions_the_directory_would_hide():
    """No docstring, no hints, no first paragraph — each refusal names what is missing."""
    server = mcp_server_new('demo', '1')

    def undocumented(x: int) -> dict:
        return {'x': x}

    def untyped(x) -> dict:
        """Says something."""
        return {'x': x}

    def untyped_return(x: int):
        """Says something."""
        return x

    def no_body(x: int) -> dict:
        """

        Search: junk line only
        """
        return {'x': x}

    with pytest.raises(ValueError, match='docstring'):
        mcp_tool_add(server, undocumented, title='t', read_only=True)
    with pytest.raises(ValueError, match='x'):
        mcp_tool_add(server, untyped, title='t', read_only=True)
    with pytest.raises(ValueError, match='return type'):
        mcp_tool_add(server, untyped_return, title='t', read_only=True)
    with pytest.raises(ValueError, match='first paragraph'):
        mcp_tool_add(server, no_body, title='t', read_only=True)

    assert server._tool_manager.list_tools() == []


def test_added_tool_runs_guarded():
    """A registered tool answers through the error wrapper: expected text, no traceback."""
    from clacoto_tools.mcp_.mcp_error import McpToolError
    from clacoto_tools.mcp_.mcp_testing import mcp_testing_call

    server = mcp_server_new('demo', '1')

    def note_drop(note_id: str) -> dict[str, Any]:
        """Delete one note forever."""
        if note_id == 'protected':
            raise McpToolError("'protected' cannot be deleted. Drop another note.")
        return {'deleted': note_id}

    mcp_tool_add(server, note_drop, title='Drop a note', read_only=False, destructive=True)

    ok = mcp_testing_call(server, 'note_drop', {'note_id': 'n-1'})
    refused = mcp_testing_call(server, 'note_drop', {'note_id': 'protected'})

    assert ok == {'is_error': False, 'text': '{"deleted":"n-1"}', 'structured': {'deleted': 'n-1'}}
    assert refused['is_error'] is True
    assert refused['text'] == "'protected' cannot be deleted. Drop another note."


def test_lint_is_empty_for_a_clean_server_and_flags_raw_registration():
    """`mcp_tool_add` passes lint; the same function registered raw (no annotations) is named."""
    server = mcp_server_new('demo', '1')

    def note_list() -> dict:
        """List the notes."""
        return {'ids': []}

    mcp_tool_add(server, note_list, title='List notes', read_only=True)
    assert mcp_tool_lint(server) == []

    @server.tool()
    def raw_tool(x: int) -> int:
        """Raw SDK registration: no title, no annotations."""
        return x

    problems = mcp_tool_lint(server)

    assert any("'raw_tool': no title" in p for p in problems)
    assert any("'raw_tool': no annotations" in p for p in problems)


def test_lint_names_a_tool_that_reads_and_writes():
    """`fetch_report_and_send`: one name promising both directions — lint says split it."""
    server = mcp_server_new('demo', '1')

    def fetch_and_send(text: str) -> dict:
        """Push the text upstream."""
        return {'ok': True}

    mcp_tool_add(server, fetch_and_send, title='Push', read_only=False, destructive=True)

    assert mcp_tool_lint(server) == ["'fetch_and_send': the name claims reading and writing "
                                     '— split it in two tools']
