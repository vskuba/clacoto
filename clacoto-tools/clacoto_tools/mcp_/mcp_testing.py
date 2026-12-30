"""Test helpers for MCP servers: an in-memory client, the tool list, a call — no ports, no sockets.

Search: test an mcp server in memory, mcp tool list in tests, call mcp tool from a pytest test
Documentation: mcp_kit

The module is named `mcp_testing`, not `mcp_test`: a `*_test.py` name belongs to a test file
(`pattern_test`), and pytest would collect a helper module as one.

`mcp_testing_client(server)` opens the SDK's memory transport pair, runs the low-level
server in a background task and yields a live `ClientSession` — the same protocol, zero
network. On top of it, two one-liners for the usual test claims:
`mcp_testing_tools(server)` and `mcp_testing_call(server, tool, arguments)`.

⚠ The helpers run their own event loop (`asyncio.run`) for sync test bodies. Inside a
running loop, use `mcp_testing_client` directly with `await`.
"""
from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager

import anyio
from mcp.client.session import ClientSession
from mcp.shared.memory import create_client_server_memory_streams


def mcp_testing_tools(server) -> list[dict]:
    """The server's tool listing as plain dicts — what a client would see over the wire.

    Search: list tools of an mcp server in a test, mcp tool names and annotations in tests

    Returns:
        list[dict]: one per tool, with `name`, `title`, `description`, `annotations`
        (wire keys, `readOnlyHint` style) and `outputSchema` when the function is typed.
    """
    async def _run() -> list[dict]:
        async with mcp_testing_client(server) as session:
            result = await session.list_tools()
            return [tool.model_dump(mode='json', by_alias=True, exclude_none=True)
                    for tool in result.tools]
    return asyncio.run(_run())


def mcp_testing_call(server, tool: str, arguments: dict | None = None) -> dict:
    """Call one tool of `server` in memory and unfold the result for assertions.

    Search: call an mcp tool in a test, mcp tool result structured content, mcp call is_error in tests

    Returns:
        dict: `{'is_error': bool, 'text': str, 'structured': dict | None}` — `text` is the
        joined text blocks, `structured` the `structuredContent` of a typed return (None for
        a plain-str tool). An error result is returned, not raised: tests assert on it.
    """
    async def _run() -> dict:
        async with mcp_testing_client(server) as session:
            return _unfold_result(await session.call_tool(tool, arguments or {}))
    return asyncio.run(_run())


@asynccontextmanager
async def mcp_testing_client(server):
    """A live `ClientSession` bound to `server` through the SDK's memory transport.

    Search: in-memory mcp client session, run mcp server in a test without a port

    The handshake runs inside: the caller awaits `list_tools`/`call_tool` as over a real
    connection. The server task is cancelled on exit, so a test leaks nothing.

    ⚠ Reaches into `server._lowlevel_server` — the high-level class exposes no way to run
    it over caller-owned streams; the attribute name is stable in the 2.x line.
    """
    low = server._lowlevel_server
    async with create_client_server_memory_streams() as (client_streams, server_streams):
        async with anyio.create_task_group() as group:
            group.start_soon(low.run, server_streams[0], server_streams[1],
                             low.create_initialization_options())
            async with ClientSession(*client_streams) as session:
                await session.initialize()
                yield session
            group.cancel_scope.cancel()


# ── implementation details ──

def _unfold_result(result) -> dict:
    text = ''.join(getattr(block, 'text', '') or '' for block in result.content)
    structured = getattr(result, 'structured_content', None)
    return {'is_error': bool(result.is_error), 'text': text,
            'structured': structured.model_dump(mode='json') if hasattr(structured, 'model_dump') else structured}
