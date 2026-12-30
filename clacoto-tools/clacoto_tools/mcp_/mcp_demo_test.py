"""Checks for mcp_demo: the template server — two tools, key required only when a key exists."""
import sys
from pathlib import Path

# pytest puts this file's directory into sys.path, and `import mcp_` trips over
# the sibling `mcp_.py`; we unfold the paths the way the layer modules do.
_here = str(Path(__file__).resolve().parent)
sys.path[:] = [item for item in sys.path if item not in ('', '.', _here)]
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import clacoto_tools.path  # noqa: F401

import clacoto_tools.mcp_.mcp_demo as mod
from clacoto_tools.mcp_.mcp_demo import (MCP_DEMO_ENV_KEY, mcp_demo_oauth_app_new,
                                         mcp_demo_server_new)
from clacoto_tools.mcp_.mcp_testing import mcp_testing_call, mcp_testing_tools


def test_anonymous_demo_lists_two_tools(monkeypatch):
    """No key in sight: the demo runs open, listing exactly its two tools, lint-clean."""
    monkeypatch.delenv(MCP_DEMO_ENV_KEY, raising=False)

    tools = mcp_testing_tools(mcp_demo_server_new())

    assert [t['name'] for t in tools] == ['demo_note_list', 'demo_note_delete']
    assert tools[0]['annotations']['readOnlyHint'] is True


def test_explicit_key_refuses_the_rest_of_the_world():
    """With `key=` given, the stdio verifier exists and only that key resolves."""
    server = mcp_demo_server_new(hosts=['127.0.0.1'], key='k-top')

    from clacoto_tools.mcp_.mcp_server import MCP_SERVER_OPTIONS  # the server keeps its verifier there
    own = MCP_SERVER_OPTIONS[server]['verifier']
    assert own.env_name == MCP_DEMO_ENV_KEY
    assert own.caller('k-top') == {'id': 'demo'}
    assert own.caller('k-wrong') is None and own.caller('') is None


def test_delete_answers_the_note_body_and_unknown_ids_get_a_hint():
    """The destructive tool deletes for good; an unknown id learns what exists."""
    server = mcp_demo_server_new()
    mod.MCP_DEMO_NOTES.update({'n-1': 'buy milk'})

    gone = mcp_testing_call(server, 'demo_note_delete', {'note_id': 'n-1'})
    again = mcp_testing_call(server, 'demo_note_delete', {'note_id': 'n-1'})
    listed = mcp_testing_call(server, 'demo_note_list', {})

    assert gone['is_error'] is False
    assert listed['structured']['notes'] == {'n-2': 'call the bank'}
    assert again['is_error'] is True and 'demo_note_list' in again['text']


def test_oauth_demo_refuses_non_loopback_bind():
    """The test login auto-logs-in, so it is loopback-only — never a silent wide-open demo."""
    import pytest
    with pytest.raises(ValueError, match='loopback-only'):
        mcp_demo_oauth_app_new(8899, host='0.0.0.0')
    with pytest.raises(ValueError, match='loopback-only'):
        mcp_demo_oauth_app_new(8899, host='mcp.example.test')


def test_oauth_demo_app_answers_401_and_metadata():
    """The OAuth demo app: no token -> 401 pointing at the protected-resource metadata."""
    from starlette.testclient import TestClient
    with TestClient(mcp_demo_oauth_app_new(8899)) as client:
        response = client.get('/mcp')
        assert response.status_code == 401
        assert 'resource_metadata=' in response.headers['www-authenticate']
        assert client.get('/.well-known/oauth-authorization-server').status_code == 200
