"""Tests for `mcp_`: reading, listing, and deleting MCP configurations in tmp_path, without network.

The settings directory comes from `DATA_DIR`/`MCP_DIR`: we substitute tmp_path
and leave the live `data/mcp` untouched. Read errors are checked for silence —
the module swallows them into the log and returns emptiness; the log is swapped
for a collector.
"""
import json
import sys
from pathlib import Path

# pytest puts this file's directory into sys.path, and `import mcp_` trips over
# the sibling `mcp_.py`; we unfold the paths the way the layer modules do.
_here = str(Path(__file__).resolve().parent)
sys.path[:] = [item for item in sys.path if item not in ('', '.', _here)]
sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
import clacoto_path  # noqa: F401,E402  — lays out hooks/, scripts/ and src/ on the path itself

import pytest
from pydantic import ValidationError

import clacoto.mcp_.mcp_ as mod
from clacoto.mcp_.mcp_ import (McpConfig, McpTool, McpToolInputSchema,
                       McpToolInputSchemaProperty, mcp_config_delete,
                       mcp_config_get, mcp_config_list_get, mcp_config_save,
                       mcp_config_tools_json_get)


@pytest.fixture
def mcp_dir(tmp_path, monkeypatch):
    """Settings directory — `<tmp>/mcp`: the live `data/mcp` is invisible to tests."""
    monkeypatch.setenv('DATA_DIR', str(tmp_path))
    monkeypatch.setenv('MCP_DIR', 'mcp')
    mcp_dir = tmp_path / 'mcp'
    mcp_dir.mkdir(parents=True, exist_ok=True)
    return mcp_dir


# ————— configuration listing —————

def test_list_gets_json_names_without_extension(mcp_dir):
    """Names are `.json` files without the extension; junk and subdirectories don't count."""
    for name in ('phone.json', 'comfy.json', 'notes.txt', 'draft.json.bak', 'cache.jsonx'):
        (mcp_dir / name).write_text('{}', encoding='utf-8')
    (mcp_dir / 'drafts').mkdir()  # a subdirectory is not a configuration

    assert sorted(mcp_config_list_get()) == ['comfy', 'phone']


def test_list_empty_when_dir_absent(tmp_path, monkeypatch):
    """No settings directory — an empty list, not FileNotFoundError."""
    monkeypatch.setenv('DATA_DIR', str(tmp_path))
    monkeypatch.setenv('MCP_DIR', 'no-such-dir')

    assert mcp_config_list_get() == []


def test_filename_is_dir_plus_name_with_json(mcp_dir):
    """Config file is settings dir + name + `.json` (and everything below it)."""
    assert mod._mcp_config_filename('phone') == str(mcp_dir / 'phone.json')


# ————— reading a configuration —————

def test_get_reads_and_types_full_config(mcp_dir):
    """A full config reads into `McpConfig`; nested tools and schemas are typed."""
    (mcp_dir / 'phone.json').write_text(
        '{"title": "Phone", "cmd": "python", "args": ["-m", "mcp_phone"],'
        ' "status": "on", "env": ["PHONE_KEY"], "tools": ['
        '  {"name": "shot", "description": "screenshot",'
        '   "inputSchema": {"type": "object",'
        '                   "properties": {"w": {"type": "integer", "description": "width"}},'
        '                   "required": ["w"], "additionalProperties": true}}]}',
        encoding='utf-8')

    cfg = mcp_config_get('phone')

    assert (cfg.title, cfg.cmd, cfg.status) == ('Phone', 'python', 'on')
    assert cfg.args == ['-m', 'mcp_phone'] and cfg.env == ['PHONE_KEY']
    [tool] = cfg.tools
    assert isinstance(tool, McpTool) and tool.name == 'shot'
    schema = tool.inputSchema
    assert isinstance(schema, McpToolInputSchema) and schema.required == ['w']
    assert schema.additionalProperties is True
    assert isinstance(schema.properties['w'], McpToolInputSchemaProperty)
    assert schema.properties['w'].type == 'integer'


def test_get_none_when_file_absent(mcp_dir):
    assert mcp_config_get('nope') is None


def test_get_broken_json_logs_and_returns_none(mcp_dir, monkeypatch):
    """Broken JSON gives `None` and a line in the log: the file exists but is broken."""
    logs = []
    monkeypatch.setattr(mod, 'logger_info', lambda msg='', **kw: logs.append(str(msg)))
    (mcp_dir / 'broken.json').write_text('not json at all', encoding='utf-8')

    assert mcp_config_get('broken') is None
    assert any('Error reading MCP config' in line for line in logs)


def test_get_bad_shape_returns_none(mcp_dir, monkeypatch):
    """Valid JSON without the required fields is also `None`, not a half config."""
    monkeypatch.setattr(mod, 'logger_info', lambda msg='', **kw: None)
    (mcp_dir / 'half.json').write_text('{"title": "x"}', encoding='utf-8')

    assert mcp_config_get('half') is None


# ————— raw tools —————

def test_tools_json_keeps_unknown_fields(mcp_dir):
    """Raw returns the tools as recorded — with fields not present in `McpTool`."""
    tools = [{'name': 'shot', 'description': 'screenshot', 'x-annotations': {'risk': 'low'}}]
    (mcp_dir / 'phone.json').write_text(
        json.dumps({'title': 'Phone', 'cmd': 'python', 'args': [], 'status': 'on',
                    'env': [], 'tools': tools}, ensure_ascii=False), encoding='utf-8')

    assert mcp_config_tools_json_get('phone') == tools
    # the same file through parsing: the extra field is lost — that is why the pair exists
    cfg = mcp_config_get('phone')
    assert not hasattr(cfg.tools[0], 'x-annotations')


def test_tools_json_empty_on_any_miss(mcp_dir, monkeypatch):
    """No file, no tools key, broken file — always an empty list without exceptions."""
    monkeypatch.setattr(mod, 'logger_info', lambda msg='', **kw: None)
    assert mcp_config_tools_json_get('nope') == []

    (mcp_dir / 'notools.json').write_text('{"cmd": "python"}', encoding='utf-8')
    assert mcp_config_tools_json_get('notools') == []

    (mcp_dir / 'broken.json').write_text('{oops', encoding='utf-8')
    assert mcp_config_tools_json_get('broken') == []


# ————— deletion —————

def test_delete_removes_file(mcp_dir):
    (mcp_dir / 'phone.json').write_text('{}', encoding='utf-8')

    mcp_config_delete('phone')

    assert not (mcp_dir / 'phone.json').exists()


def test_delete_missing_is_quiet(mcp_dir):
    """Deleting something nonexistent is `None` without an exception: idempotent."""
    assert mcp_config_delete('nope') is None


# ————— saving —————

def test_save_creates_missing_config_dir(tmp_path, monkeypatch):
    """The settings directory does not exist yet — saving creates it together with the parent."""
    monkeypatch.setenv('DATA_DIR', str(tmp_path))
    monkeypatch.setenv('MCP_DIR', 'data/mcp')
    monkeypatch.setattr(mod, 'logger_info', lambda msg='', **kw: None)

    mcp_config_save('phone', _cfg())

    assert (tmp_path / 'data/mcp').is_dir()


def test_save_then_read_gives_same_config(mcp_dir, monkeypatch):
    """A saved config reads back — the save → get round must close."""
    monkeypatch.setattr(mod, 'logger_info', lambda msg='', **kw: None)

    mcp_config_save('phone', _cfg())

    got = mcp_config_get('phone')
    assert got is not None, 'file saved empty: asdict cannot parse a pydantic model'
    assert got.title == 'Phone' and got.env == ['PHONE_KEY']
    assert got.tools[0].name == 'shot'


# ————— schema defaults —————

def test_schema_defaults_are_per_instance():
    """default_factory, not a shared dict: right-side properties of one config do not leak into another."""
    first, second = McpTool(name='a', description='d'), McpTool(name='b', description='d')

    first.inputSchema.properties['w'] = McpToolInputSchemaProperty()
    first.inputSchema.required.append('w')

    assert second.inputSchema.properties == {} and second.inputSchema.required == []
    assert second.inputSchema.type == 'object'
    assert second.inputSchema.additionalProperties is False


def test_config_requires_core_fields():
    """Without title/cmd/args/status/env the config does not build — the fields are not self-validating."""
    with pytest.raises(ValidationError):
        McpConfig(title='t')


# ————— helpers —————

def _cfg() -> McpConfig:
    return McpConfig(title='Phone', cmd='python', args=['-m', 'mcp_phone'],
                     status='on', env=['PHONE_KEY'],
                     tools=[McpTool(name='shot', description='screenshot')])
