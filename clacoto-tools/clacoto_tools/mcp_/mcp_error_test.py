"""Checks for mcp_error: expected messages pass through, crashes shrink to one scrubbed line."""
import sys
from pathlib import Path

# pytest puts this file's directory into sys.path, and `import mcp_` trips over
# the sibling `mcp_.py`; we unfold the paths the way the layer modules do.
_here = str(Path(__file__).resolve().parent)
sys.path[:] = [item for item in sys.path if item not in ('', '.', _here)]
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import clacoto_tools.path  # noqa: F401

import asyncio
import inspect
import logging

import pytest

import clacoto_tools.mcp_.mcp_error as mod
from clacoto_tools.logging_.logging_secret import LOGGING_SECRET_MARK
from clacoto_tools.mcp_.mcp_error import (MCP_ERROR_MAX_CHARS, McpToolError,
                                          mcp_error_sentence, mcp_error_wrap)
from mcp.shared.exceptions import MCPError


def test_expected_error_reaches_the_agent_verbatim():
    """A raised `McpToolError` becomes `is_error` content with exactly its text, no class name."""
    def tool() -> str:
        """Say nothing useful."""
        raise McpToolError('No note n-9. Call note_list first.')

    result = asyncio.run(_call(tool))

    assert result.is_error is True
    assert result.content[0].text == 'No note n-9. Call note_list first.'


def test_unexpected_error_becomes_one_scrubbed_line():
    """A crash: class name plus the first line, secrets cut by `logging_secret_clean`, no traceback."""
    def tool() -> str:
        """Boom."""
        raise RuntimeError('connection refused for {"api_key": "sUper-secret"}\n' + 'x' * 500)

    result = asyncio.run(_call(tool))

    assert result.is_error is True
    text = result.content[0].text
    assert text.splitlines()[0] == text, 'the agent must see one line'
    assert text.startswith('RuntimeError: connection refused')
    assert 'sUper-secret' not in text and LOGGING_SECRET_MARK in text


def test_crash_logs_the_traceback_expected_does_not(monkeypatch):
    """`logger_exception` writes the whole exception on a crash and stays silent on an expected refusal."""
    logged = []
    monkeypatch.setattr(mod, 'logger_exception',
                        lambda msg, exc=None, **kw: logged.append((msg, exc)))

    def boom() -> str:
        """Boom."""
        raise ValueError('bad')

    def refuse() -> str:
        """Refuse."""
        raise McpToolError('no')

    asyncio.run(_call(boom))
    asyncio.run(_call(refuse))

    assert len(logged) == 1 and isinstance(logged[0][1], ValueError)


def test_mcp_error_keeps_the_protocol_channel():
    """`MCPError` is not a tool failure — the wrapper re-raises it so the transport stays in charge."""
    def tool() -> str:
        """Protocol."""
        raise MCPError(-32601, 'Method not found')

    with pytest.raises(MCPError):
        asyncio.run(_call(tool))


def test_sentence_is_short_and_single_line():
    """`mcp_error_sentence`: first line only, capped at the limit with an ellipsis."""
    text = mcp_error_sentence(RuntimeError('first line ' + 'y' * 1000 + '\nsecond line'))

    assert text.splitlines() == [text.rstrip()]
    assert len(text) <= MCP_ERROR_MAX_CHARS and text.endswith('…')
    assert mcp_error_sentence(ValueError('')) == 'ValueError'


def test_wrap_preserves_kind_and_metadata():
    """A sync function stays sync, an async one stays async; name, doc and hints survive wrapping."""
    def plain(x: int) -> str:
        """Doc here."""
        return str(x)

    async def coroutine(x: int) -> str:
        """Async doc."""
        return str(x)

    wrapped_plain, wrapped_async = mcp_error_wrap(plain), mcp_error_wrap(coroutine)

    assert not inspect.iscoroutinefunction(wrapped_plain)
    assert inspect.iscoroutinefunction(wrapped_async)
    for original, wrapped in ((plain, wrapped_plain), (coroutine, wrapped_async)):
        assert wrapped.__name__ == original.__name__ and wrapped.__doc__ == original.__doc__
        assert list(inspect.signature(wrapped).parameters) == ['x']
        assert inspect.signature(wrapped).return_annotation is str


# ── implementation details ──

async def _call(fn):
    """Run the guarded version of `fn` the way the SDK would: awaited, no arguments kept."""
    wrapped = mcp_error_wrap(fn)
    return await wrapped() if inspect.iscoroutinefunction(wrapped) else wrapped()
