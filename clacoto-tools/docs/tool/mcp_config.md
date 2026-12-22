# MCP server configs — one JSON file per server, tools as the model wants them

> The layer keeps each configured MCP server in its own JSON file under the data
> directory: launch command, environment, status, and the tool schemas once fetched;
> this module lists, reads, saves and deletes those files.

Search: saved mcp server configuration files, list configured mcp servers, mcp tool schemas passed as is, delete an mcp server config

## 1. Purpose

`mcp_.py` stores what the assistant needs to reach a server: `mcp_config_list_get`
answers which servers are configured, `mcp_config_get` returns one as an `McpConfig`,
`mcp_config_save` writes it, `mcp_config_delete` forgets it, and
`mcp_config_tools_json_get` hands the recorded tool schemas to a model without
re-parsing them.

## 2. How to run

```python
from clacoto_tools.mcp_.mcp_ import McpConfig, mcp_config_list_get, mcp_config_get, mcp_config_save

names = mcp_config_list_get()                       # ['filesystem', ...] — file names
cfg = mcp_config_get('filesystem')                  # McpConfig or None
mcp_config_save('filesystem', McpConfig(
    title='Filesystem', cmd='npx', args=['-y', '@modelcontextprotocol/server-filesystem'],
    status='on', env=[]))
```

## 3. How it works

A configuration is `<data_dir>/<mcp_dir>/<name>.json`, so listing is just reading the
directory and the name **is** the file. `McpConfig` describes a stdio server to launch:
`title`, `cmd`, `args`, `status`, `env`, plus `tools` — the schemas recorded from the
server. `mcp_config_save` creates the directory on the way, serializes a pydantic model
with `model_dump` before touching the file, so a bad value does not erase the previous
config; `mcp_config_tools_json_get` skips the model entirely and returns the stored
`tools` list as is, because `McpTool` knows fewer fields than a real schema can carry.
Reaching a server over HTTP by URL, in contrast, is `mcp_client` — a different question
with different stored fields.

## 4. Known problems

1. **"No config" and "broken config" look the same**: `mcp_config_get` returns `None`
   for both; only the log knows which happened.
2. **Serialization and write errors during a save are a log line, not an exception**
   (a failure to create the directory propagates) — check by reading back.
3. **`mcp_config_tools_json_get` answers an empty list** for missing file, missing key
   and broken file alike.
4. **`mcp_config_delete` returns `None`** whether or not a file existed.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          c7ef2e32
mcp           5711ec85
-->
