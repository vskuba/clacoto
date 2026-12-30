"""Turn a tool's crash into a short actionable line for the agent; the traceback stays in the log.

Search: mcp tool error to one line, exception without stack trace for the model, expected mcp tool error passes through
Documentation: mcp_kit

An agent reads a tool result, not a stack: `TypeError: expected string or bytes-like object`
says nothing it can act on, and a raw exception text can carry a connection string with a
password. So every registered tool runs through this wrapper: an expected failure
(`McpToolError`) reaches the agent with its message unchanged; anything else is a crash —
the full traceback goes to the log via `logger_exception` (and from there to the
installation journal, see [journal](journal)), the agent gets one scrubbed line, a
secret-free sentence of at most `MCP_ERROR_MAX_CHARS` characters.

The wrapper answers both paths itself with a `CallToolResult` marked `is_error` — raising
instead would let the SDK re-wrap the text under its own `Error executing tool <name>`
prefix, and the agent would read the wrapper, not the sentence.
"""
from __future__ import annotations

import functools
import inspect

from mcp.server.mcpserver.exceptions import ToolError
from mcp.shared.exceptions import MCPError
from mcp_types import CallToolResult, TextContent

from clacoto_tools.logging_.logging_ import logger_exception
from clacoto_tools.logging_.logging_secret import logging_secret_clean

# A line for the agent has no right to be longer than this; the log holds the whole thing.
MCP_ERROR_MAX_CHARS = 200


class McpToolError(Exception):
    """A failure the tool saw coming: raise it, and the agent reads your message verbatim.

    The wrapper hands the text over untouched (no class name, no truncation) and nothing
    lands in the error log — an expected refusal is not a crash. Write the message as an
    instruction: what went wrong and what to call instead.
    """


def mcp_error_wrap(fn, name: str | None = None):
    """Wrap a tool function so no exception can escape it as a stack trace.

    Search: wrap mcp tool against exceptions, tool crash becomes one line, guard tool function

    Args:
        fn: the tool function, sync or async; its signature and docstring survive wrapping.
        name: tool name for the log line; the function's own name by default.

    Returns:
        A callable the SDK can register in place of `fn`: an async function stays async,
        a sync one stays sync (the SDK then runs it in a worker thread, not on the loop).
    """
    label = name or getattr(fn, '__name__', 'tool')

    if inspect.iscoroutinefunction(fn):
        @functools.wraps(fn)
        async def _guarded(*args, **kwargs):
            try:
                return await fn(*args, **kwargs)
            except Exception as exc:
                return _on_failure(label, exc)
        return _guarded

    @functools.wraps(fn)
    def _guarded(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except Exception as exc:
            return _on_failure(label, exc)
    return _guarded


def mcp_error_sentence(exc: BaseException) -> str:
    """One scrubbed sentence for the agent about this exception: no traceback, no secrets.

    Search: short error sentence from exception, first line of exception without secrets, truncate error for model

    The text is `ClassName: message`, cut at the first line, secrets cut out by
    `logging_secret_clean`, capped at `MCP_ERROR_MAX_CHARS`.
    """
    first_line = str(exc).strip().splitlines()[0] if str(exc).strip() else ''
    text = f'{type(exc).__name__}: {first_line}' if first_line else type(exc).__name__
    text = logging_secret_clean(text)
    if len(text) > MCP_ERROR_MAX_CHARS:
        text = text[:MCP_ERROR_MAX_CHARS - 1] + '…'
    return text


def mcp_error_expect(fn, name: str | None = None):
    """Wrap the fully guarded tool once more, outside the guards: refusals become `is_error` results.

    Search: guard refusal becomes mcp tool error result, rate limit refusal without traceback, expected errors outside error wrap

    The guards (`mcp_limit_guard`, `function_idem_guard`) raise `McpToolError` subclasses to
    refuse a call; they sit *above* `mcp_error_wrap`, so a raise would otherwise reach the
    SDK as an unexpected exception — its traceback in the log, its prefix in the answer.
    This wrapper converts exactly the expected refusals (an inner crash is already a result
    by the time control returns here) into the same one-line `is_error` content; anything
    else is a kit bug and must not be silenced.
    """
    label = name or getattr(fn, '__name__', 'tool')

    if inspect.iscoroutinefunction(fn):
        @functools.wraps(fn)
        async def _refused(*args, **kwargs):
            try:
                return await fn(*args, **kwargs)
            except McpToolError as exc:
                return _on_failure(label, exc)
        return _refused

    @functools.wraps(fn)
    def _sync(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except McpToolError as exc:
            return _on_failure(label, exc)
    return _sync


# ── implementation details ──

def _on_failure(label: str, exc: BaseException):
    """The single decision point of both wrappers: expected passes, protocol re-raises, crash logs and shortens."""
    if isinstance(exc, McpToolError):
        return CallToolResult(content=[TextContent(type='text', text=str(exc))], is_error=True)
    if isinstance(exc, ToolError):
        # The SDK's own anticipated-error channel: the message is meant for the agent already.
        return CallToolResult(content=[TextContent(type='text', text=str(exc))], is_error=True)
    if isinstance(exc, MCPError):
        # A protocol error is the SDK's own channel; wrapping it would hide it from the transport.
        raise exc
    sentence = mcp_error_sentence(exc)
    logger_exception(f"mcp tool '{label}' failed: {sentence}", exc)
    return CallToolResult(content=[TextContent(type='text', text=sentence)], is_error=True)
