"""The plugin manifest of a project, read as JSON.

Search: plugin_manifest validator, check plugin_manifest, plugin_manifest helper
"""
import functools
import json


def plugin_manifest(file):
    """Read .claude-plugin/plugin.json as a mapping; raise ValueError when it is not one.
    
    Search: plugin_manifest validator, check plugin_manifest, plugin_manifest helper
    """
    return _manifest(file.anywhere)


@functools.cache
def _manifest(text):
    try:
        data = json.loads(text)
    except ValueError as exc:
        raise ValueError(f'plugin.json is not JSON: {exc}') from None
    if not isinstance(data, dict):
        raise ValueError('plugin.json is not a mapping')
    return data
