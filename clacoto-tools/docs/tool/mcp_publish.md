# mcp_publish — hand a finished MCP server over: registry entry, MCPB bundle, client snippets

> `server.json` for the MCP Registry, a deterministic `.mcpb` bundle for Claude Desktop,
> copy-paste connections for Claude Code, Desktop, Cursor and claude.ai, and a readiness
> check for the Claude connector directory — built and checked here, published by a human.

Search: publish mcp server, server json for mcp registry, mcpb bundle for claude desktop, claude mcp add snippet, connector directory readiness check

## 1. Purpose

A server built with the kit still needs a handover. `mcp_publish_server_json` writes the
`server.json` (a remote `remotes` entry, a local `packages` entry, or both) and validates it
against the current official JSON Schema, vendored next to the module as
`mcp_publish_server_schema.json`. `mcp_publish_manifest_new` and `mcp_publish_pack` build
an MCPB bundle for a Python `uv` server. `mcp_publish_snippet_*` print connection snippets
for the four clients. `mcp_publish_readiness` checks a server against the Claude connector
directory criteria. Nothing here uploads: `registry login`, the upload and the portal stay
with the human.

## 2. Run it

```python
from clacoto_tools.mcp_.mcp_publish import (
    mcp_publish_manifest_new, mcp_publish_pack, mcp_publish_readiness,
    mcp_publish_server_json, mcp_publish_server_json_validate, mcp_publish_snippets,
)

entry = mcp_publish_server_json(
    'io.github.<user>/notes', '1.0.0', 'Notes over MCP',
    remote_url='https://mcp.example.test/mcp')
assert mcp_publish_server_json_validate(entry) == []  # offline, vendored schema

manifest = mcp_publish_manifest_new(
    'notes-mcp', '1.0.0', 'Notes over MCP', 'Example Author',
    secrets=[{'key': 'api_key', 'title': 'API Key', 'description': 'The notes API key'}])
mcp_publish_pack('bundle/', 'notes.mcpb', manifest=manifest)  # deterministic zip

print(mcp_publish_snippets('notes', transport='http',
                           url='https://mcp.example.test/mcp', auth='api-key'))
assert mcp_publish_readiness('https://mcp.example.test/mcp') == []
```

CLI (no upload anywhere):

```bash
python -m clacoto_tools.mcp_.mcp_publish server-json --name io.github.<user>/notes \
    --version 1.0.0 --description 'Notes over MCP' --remote-url https://mcp.example.test/mcp
python -m clacoto_tools.mcp_.mcp_publish validate server.json
python -m clacoto_tools.mcp_.mcp_publish pack bundle/ notes.mcpb
python -m clacoto_tools.mcp_.mcp_publish snippets --name notes --url https://mcp.example.test/mcp --auth api-key
python -m clacoto_tools.mcp_.mcp_publish readiness https://mcp.example.test/mcp
```

## 3. How it works

- **Registry.** The name is reverse-DNS with exactly one slash, the description is capped at
  100 characters by the schema, the version is a concrete string (no ranges), and a remote
  entry is `{'type': 'streamable-http', 'url': …}`. Validation uses `jsonschema` Draft7
  against the vendored dated 2025-12-11 schema
  ([`MCP_PUBLISH_SCHEMA_URL`](https://static.modelcontextprotocol.io/schemas/2025-12-11/server.schema.json),
  fetched 2026-12-29), so tests run offline and the stamped `$schema` is the dated one the
  live registry accepts; without `jsonschema` it falls back to the manual
  name/description/version checks.
- **MCPB.** Manifest version `0.4` with `server.type: 'uv'`, the `uv run --directory
  ${__dirname}` command and an `mcp_config` (required even for `uv`). Secrets become
  `user_config` entries with `sensitive: true` and `mcp_config.env` mappings to
  `${user_config.key}` — asked at install time, never written into the bundle. Packing
  applies `.mcpbignore` first, then refuses dotfiles (unless `include` opts one in),
  secret-looking names (`*.env`, `*credential*`, `*.key`, `.netrc`, …), database files
  (`*.sqlite`, `*.db`, `*.sql`, `*.dump`), and content shapes (private-key blocks,
  GitHub/OpenAI/AWS/Google/Slack/Stripe/npm tokens, JWTs, connection URLs carrying a
  password, and a secret-named key assigned a literal of 8+ chars in code, YAML, TOML,
  JSON or INI) with file and line — every assignment on a line is examined, names that
  only describe a secret (`TOKEN_URL`, `token_type`, `API_KEY_ENV`) do not count, and in
  a comment only a quoted value counts. References (`os.environ[…]`, `getpass()`,
  `${user_config.…}`) and placeholders do not trip it. The scan catches common shapes
  only: read the printed file list before handing a bundle over. A false positive gets
  `allow=<path>` (library) / `--allow <path>` (CLI), which skips only the content scan
  and is printed so a human sees the exception. Symlink targets are checked too, earlier
  `*.mcpb` outputs are never re-packed, and the CLI lists the packed files. The zip is
  deterministic (sorted entries, 1980 timestamps, fixed permissions). `npx -y
  @anthropic-ai/mcpb@2.1.2 validate` is the second pass (the `mcpb validate` test), and
  a packed bundle round-trips through `mcpb unpack`.
- **Snippets.** `claude mcp add --transport http …` / `--transport stdio … -- <command>`
  (verified against `claude mcp add --help` via `npx @anthropic-ai/claude-code`),
  Desktop and Cursor `mcpServers` JSON, and claude.ai as text steps (`--web` noted).
  Every part is `shlex.quote`d; the key is always a placeholder (`<API_KEY>`,
  `Bearer <API_KEY>`). The snippets are printed, never executed — the user's own config
  is untouched.
- **Readiness.** For a server object the checks reuse `mcp_tool_lint` and add the
  64-character name rule. For a live URL the tools come from `mcp_client_tools` and must
  carry a title, a description and `readOnlyHint` or `destructiveHint`; a non-loopback
  URL must be HTTPS, and an OAuth server's 401 `resource_metadata` pointer and its
  authorization-server metadata must be reachable (RFC 9728 / RFC 8414 discovery).

## 4. Known problems

- **The dated schema ages.** The vendored copy is 2025-12-11; when the Registry publishes
  a newer dated schema, re-fetch it and update `MCP_PUBLISH_SCHEMA_URL` and the vendor file.
- **`claude` was checked via npx, not a local install.** `claude mcp add --help` came from
  `npx @anthropic-ai/claude-code@latest` (2026-12-29); a local `claude` may be a different
  version.
- **Cursor's OAuth field is `auth`.** The shape follows the Cursor docs (2026-12-29);
  Cursor also accepts a pre-registered `CLIENT_ID`/`CLIENT_SECRET` there.
- **Readiness probes the live server twice.** Once for the tool list (`mcp_client_tools`)
  and once unauthenticated for the 401; a server that refuses the second shape reports an
  OAuth problem it does not have.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          9844fb96
mcp_publish   73fe82cb  unverified
-->
