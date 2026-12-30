"""Register a Python function as an MCP tool with the metadata the client directories demand.

Search: register python function as mcp tool, tool title and read-only annotation, lint mcp server tools
Documentation: mcp_kit

The SDK's `@server.tool()` accepts a function and invents nothing: a missing `title` leaves
the directory listing bare, and without `readOnlyHint`/`destructiveHint` the Claude
connector directory refuses the listing. This module makes both impossible to forget:

- `mcp_tool_add` takes `title` and `read_only` as required arguments and sets the full
  annotation card (`destructive`, `idempotent`, `open_world` as keywords);
- the description is the first paragraph of the function's docstring — a function without
  a docstring, or without type hints on every parameter and the return, is refused here
  with a message naming what is missing, not registered as an unnamed mystery;
- the function body runs through `mcp_error_wrap`, so a crash never leaves as a traceback;
- every guard the server was created with (`mcp_server_new(guards=[...])`) is wrapped
  around the tool here — one place to switch audit, limits and idempotency on for all;
- `mcp_tool_lint(server)` reports the same gaps for tools someone registered straight
  through the SDK, to be fixed before the listing goes public.

The hints are a declaration, not a sandbox: `read_only=True` promises the tool writes
nothing; the annotation is what the client shows the user and how it decides to ask.
"""
from __future__ import annotations

import inspect

from mcp_types import ToolAnnotations

# Words that claim reading and writing in one name — a tool that does both should be two.
MCP_TOOL_READ_WORDS = frozenset(('get', 'list', 'read', 'show', 'find', 'search', 'fetch'))
MCP_TOOL_WRITE_WORDS = frozenset(('add', 'set', 'create', 'delete', 'remove', 'write',
                                  'save', 'update', 'send', 'put', 'drop', 'kill'))


def mcp_tool_add(server, func, *, title: str, read_only: bool, destructive: bool = False,
                 idempotent: bool = False, open_world: bool = False, name: str | None = None) -> str:
    """Register `func` as a tool of `server`: title, description, annotations, guarded errors.

    Search: add a tool to an mcp server, register function with title and read only hint, mcp tool from docstring

    Args:
        server: an `MCPServer` (or anything with `add_tool`).
        func: the function; every parameter and the return must be annotated, and the
            docstring's first paragraph becomes the tool description.
        title: human-readable name the client shows ("Order a pizza", not `order_pizza`).
        read_only: `readOnlyHint` — the tool changes nothing. Exactly one of `read_only`
            and `destructive` carries the directory's mandatory pair; both `False` is
            allowed ("non-destructive but it writes") yet `mcp_tool_lint` still asks for
            an explicit call.
        destructive: `destructiveHint` — writes that may erase something the user did not create.
        idempotent: `idempotentHint` — calling twice with the same args changes nothing more.
        open_world: `openWorldHint` — the tool touches something outside this server.
        name: tool name; the function name by default.

    Returns:
        str: the registered tool name.

    Raises:
        ValueError: missing docstring, missing type hints, or a missing first paragraph —
            each message names the function and the gap.
    """
    if not name:
        name = func.__name__
    _require_docstring(func, name)
    _require_annotations(func, name)
    description = _description_first_paragraph(func.__doc__)
    if not description:
        raise ValueError(f"Tool '{name}': the docstring's first paragraph is empty — "
                         'say in one paragraph what the tool is for.')
    annotations = ToolAnnotations(
        title=title,
        read_only_hint=read_only,
        destructive_hint=destructive,
        idempotent_hint=idempotent,
        open_world_hint=open_world,
    )
    from clacoto_tools.mcp_.mcp_error import mcp_error_expect, mcp_error_wrap  # a cycle otherwise: mcp_error logs, this registers
    guarded = mcp_error_wrap(func, name=name)
    from clacoto_tools.mcp_.mcp_server import MCP_SERVER_OPTIONS
    # Guards are listed in the order a call flows through them, so the first must end up
    # outermost: wrap from the last one in. Each sees `(tool_name, fn)` and returns a wrapper.
    for guard in reversed(MCP_SERVER_OPTIONS.get(server, {}).get('guards', [])):
        guarded = guard(name, guarded)
    # Refusals raised by the guards (rate limit, spent quota) still need the agent shape.
    server.add_tool(mcp_error_expect(guarded, name=name), name=name, title=title,
                    description=description, annotations=annotations)
    return name


def mcp_tool_lint(server) -> list[str]:
    """Every directory-breaking problem of the tools registered on `server`, one line each.

    Search: check mcp tools for missing title or annotations, tool listing problems, lint an mcp server

    What it catches: no title, no description, no annotation card at all, neither
    `readOnlyHint` nor `destructiveHint` on it (the Claude directory's mandatory pair), and
    a name that claims both reading and writing. An empty list means the listing is
    publishable; these are hints to a human, not a gate — a tool registered straight
    through the SDK is judged here too.

    ⚠ Reads the server's private tool manager (`_tool_manager`): the SDK exposes no sync
    listing, and this stays sync so a test and a CLI can call it without a loop.
    """
    problems: list[str] = []
    for tool in server._tool_manager.list_tools():
        if not (tool.title or '').strip():
            problems.append(f"'{tool.name}': no title — a directory shows the listing without a human name")
        if not (tool.description or '').strip():
            problems.append(f"'{tool.name}': empty description")
        ann = tool.annotations
        if ann is None:
            problems.append(f"'{tool.name}': no annotations at all")
        elif ann.read_only_hint is None and ann.destructive_hint is None:
            problems.append(f"'{tool.name}': neither readOnlyHint nor destructiveHint — the directory rejects it")
        if _name_reads_and_writes(tool.name):
            problems.append(f"'{tool.name}': the name claims reading and writing — split it in two tools")
    return problems


# ── implementation details ──

def _require_docstring(func, tool_name: str) -> None:
    if not (func.__doc__ or '').strip():
        raise ValueError(f"Tool '{tool_name}' has no docstring — its first paragraph is the "
                         f"description the agent reads before calling '{func.__name__}'.")


def _require_annotations(func, tool_name: str) -> None:
    signature = inspect.signature(func)
    missing = [p.name for p in signature.parameters.values()
               if p.annotation is inspect.Parameter.empty
               and p.kind not in (p.VAR_POSITIONAL, p.VAR_KEYWORD)]
    if signature.return_annotation is inspect.Signature.empty:
        missing.append('the return type')
    if missing:
        raise ValueError(f"Tool '{tool_name}' lacks type hints for: {', '.join(missing)} — "
                         'the input schema is built from them.')


def _description_first_paragraph(doc: str) -> str:
    for block in (doc or '').strip().split('\n\n'):
        block = ' '.join(block.split())
        if block and not block.lower().startswith('search:'):
            return block
    return ''


def _name_reads_and_writes(name: str) -> bool:
    words = set(name.lower().replace('-', '_').split('_'))
    return bool(words & MCP_TOOL_READ_WORDS) and bool(words & MCP_TOOL_WRITE_WORDS)
