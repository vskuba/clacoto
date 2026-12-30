"""Checks for mcp_testing: the in-memory client lists, calls and reports errors without a socket."""
import sys
from pathlib import Path

# pytest puts this file's directory into sys.path, and `import mcp_` trips over
# the sibling `mcp_.py`; we unfold the paths the way the layer modules do.
_here = str(Path(__file__).resolve().parent)
sys.path[:] = [item for item in sys.path if item not in ('', '.', _here)]
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import clacoto_tools.path  # noqa: F401

import asyncio
from typing import Any

from clacoto_tools.mcp_.mcp_server import mcp_server_new
from clacoto_tools.mcp_.mcp_testing import mcp_testing_call, mcp_testing_client, mcp_testing_tools
from clacoto_tools.mcp_.mcp_tool import mcp_tool_add


def test_tools_lists_registration_details():
    """The listing carries names, titles and the wire-alias hints a client would see."""
    tools = mcp_testing_tools(_server())

    assert [t['name'] for t in tools] == ['note_read', 'shout']
    assert tools[0]['title'] == 'Read a note'
    assert tools[0]['annotations']['readOnlyHint'] is True
    assert tools[0]['description'] == 'Read one note.'


def test_call_unfolds_structured_and_text_results():
    """A dict return gives both `text` and `structured`; a str tool answers in text."""
    ok = mcp_testing_call(_server(), 'note_read', {'note_id': 'n-7'})

    assert ok == {'is_error': False, 'text': '{"id":"n-7","body":"text"}',
                  'structured': {'id': 'n-7', 'body': 'text'}}
    assert mcp_testing_call(_server(), 'shout', {'text': 'go'})['text'] == 'GO'


def test_call_reports_errors_as_data():
    """An unknown tool or bad arguments come back as `is_error` with text — nothing raises."""
    got = mcp_testing_call(_server(), 'nope', {})

    assert got['is_error'] is True and got['text']


def test_client_session_reuses_one_connection():
    """The raw context: several awaits inside one session, the server task dies with it."""
    async def scenario():
        async with mcp_testing_client(_server()) as session:
            first = await session.list_tools()
            second = await session.call_tool('shout', {'text': 'twice'})
            return len(first.tools), second.content[0].text

    tools_count, text = asyncio.run(scenario())

    assert (tools_count, text) == (2, 'TWICE')


def _server():
    """A two-tool synthetic server: a typed dict return, a plain string return, no auth."""
    server = mcp_server_new('probe', '1')

    def note_read(note_id: str) -> dict[str, Any]:
        """Read one note."""
        return {'id': note_id, 'body': 'text'}

    def shout(text: str) -> str:
        """Return the text in capital letters."""
        return text.upper()

    mcp_tool_add(server, note_read, title='Read a note', read_only=True)
    mcp_tool_add(server, shout, title='Shout', read_only=True)
    return server


