"""Saved MCP server configurations: one JSON file per server under the data directory.

Search: saved mcp server configuration files, list configured mcp servers, mcp server launch command and env
Documentation: mcp_config

`mcp_config_list_get`, `mcp_config_get`, `mcp_config_save` and `mcp_config_delete`
manage the files; `mcp_config_tools_json_get` hands the recorded tool schemas out as
raw JSON so nothing is lost on the way to the model.

`McpConfig` describes a stdio server to launch (`cmd`, `args`, `env`); reaching a
server over HTTP by URL is a different question — `mcp_client`.
"""
import json
import os
import traceback
from dataclasses import dataclass, asdict, field
from pathlib import Path
from typing import Optional, Any
from pydantic import BaseModel, Field

from clacoto_tools.config_.config_ import config_get
from clacoto_tools.logging_.logging_ import logger_info


@dataclass
class McpToolInputSchemaProperty:
    type: str = 'string'
    description: str = 'description'


@dataclass
class McpToolInputSchema:
    type: str = 'object'
    properties: Optional[dict[str, McpToolInputSchemaProperty]] = field(default_factory=dict)
    required: list[str] = field(default_factory=list)
    additionalProperties: bool = False


@dataclass
class McpTool:
    name: str
    description: str
    inputSchema: McpToolInputSchema = field(default_factory=McpToolInputSchema)


class McpConfig(BaseModel):
    title: str
    cmd: str
    args: list[str]
    status: str
    env: list[str]
    tools: list[McpTool] = Field(default_factory=list)


def mcp_config_list_get() -> list[str]:
    """Names of saved MCP server configurations, from the settings directory files.

    Search: names of saved mcp server configs, list configured mcp servers, which mcp servers are set up

    Returns:
        list[str]: names without the `.json` extension; missing directory — an
        empty list.
    """
    if not os.path.exists(_mcp_config_dir()):
        return []

    return [os.path.splitext(f)[0] for f in os.listdir(_mcp_config_dir()) if f.endswith('.json')]


def mcp_config_get(name: str) -> McpConfig | None:
    """Read an MCP server configuration: launch command, environment, tools.

    Search: read an mcp server configuration, mcp launch command and environment, mcp server tools config

    Args:
        name: configuration name, as in `mcp_config_list_get`.

    Returns:
        McpConfig | None: `None` both when the file is missing and when it
        cannot be read.

    ⚠ A read error is not raised outward — it goes to the log and `None` is
    returned: "no configuration" and "broken configuration" are indistinguishable
    from here.
    """
    filename = _mcp_config_filename(name)
    if not os.path.exists(filename):
        return None

    try:
        with open(filename, 'r', encoding='utf-8') as f:
            return McpConfig.model_validate(json.load(f))
    except Exception as e:
        backtrace = traceback.format_exc()
        logger_info(
            f"❌ Error reading MCP config: {e}."
            f"Full traceback:\n{backtrace}"
        )
        return None


def mcp_config_tools_json_get(name: str) -> list[dict[str, Any]]:
    """MCP server tools as raw JSON — without parsing into `McpConfig`.

    Search: mcp server tools as raw json, tool schemas without parsing, pass mcp schemas to the model as is

    Needed where the tool schema is handed to the model as is: parsing into a
    dataclass and re-assembling would lose fields not present in `McpTool`.

    Args:
        name: configuration name.

    Returns:
        list[dict]: tools exactly as recorded; missing file, missing key, or a
        broken file — an empty list.
    """
    filename = _mcp_config_filename(name)
    if not os.path.exists(filename):
        return []

    try:
        with open(filename, 'r', encoding='utf-8') as f:
            data = json.load(f)
            return data.get('tools', [])
    except Exception as e:
        backtrace = traceback.format_exc()
        logger_info(
            f"❌ Error reading MCP config: {e}."
            f"Full traceback:\n{backtrace}"
        )
        return []


def mcp_config_save(name: str, config: McpConfig):
    """
    Saves one MCP server configuration to a JSON file.
    Accepts an `McpConfig` (a pydantic model); a dataclass is serialized too.

    Search: save the mcp server config to a file, store an mcp server setup, write mcp settings json

    """
    filename = _mcp_config_filename(name)

    file_path = Path(filename)
    file_path.parent.mkdir(parents=True, exist_ok=True)

    try:
        # Parse before opening the file: 'w' would already erase the previous
        # config, and asdict only handles dataclasses while `McpConfig` is a
        # pydantic model.
        if isinstance(config, BaseModel):
            dict_data = config.model_dump(mode='json')
        else:
            dict_data = asdict(config)
        json_string = json.dumps(dict_data, indent=4, ensure_ascii=False)
        logger_info(f"💾 Saving MCP config: {json_string}")
        with open(filename, 'w', encoding='utf-8') as f:
            json.dump(dict_data, f, ensure_ascii=False, indent=2)
        logger_info(f"MCP configuration saved successfully to {filename}")
    except Exception as e:
        backtrace = traceback.format_exc()
        logger_info(
            f"❌ Error saving MCP config: {e}."
            f"Full traceback:\n{backtrace}"
        )


def mcp_config_delete(name: str):
    """Delete an MCP server configuration file.

    Search: delete an mcp server config, remove an mcp server from settings, forget a saved mcp endpoint

    Args:
        name: configuration name.

    Returns:
        Always `None` — both when the file was deleted and when it did not exist.
    """
    filename = _mcp_config_filename(name)
    file_path = Path(filename)
    if file_path.exists():
        return file_path.unlink()

    return None


def _mcp_config_dir() -> str:
    return '/'.join([
        config_get('data_dir'),
        config_get('mcp_dir')
    ])


def _mcp_config_filename(name: str) -> str:
    return '/'.join([
        _mcp_config_dir(),
        name + '.json'
    ])
