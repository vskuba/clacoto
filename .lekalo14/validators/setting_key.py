"""Each setting key is a lowercase dotted name and appears once in the project.

Search: setting_key validator, check setting_key, setting_key helper
"""
import re
from pathlib import Path

from ..helpers.setting_records import setting_records

_SHAPE = re.compile(r'^[a-z][a-z0-9_]*(\.[a-z0-9_]+)+$')
BAD = {'src/sample/settings_/settings.py': 'from clacoto.settings_.settings import ConfigSetting\n'
                                     "ConfigSetting(key='sample.value', label='Value', kind='int', "
                                     "default=1, help='The value', owner='tool_/reader.py')\n"
                                     "ConfigSetting(key='sample.value', label='Other', kind='int', "
                                     "default=2, help='The other', owner='tool_/reader.py')\n",
 'src/sample/__init__.py': '',
 'src/sample/tool_/reader.py': 'from clacoto.settings_.settings import config_setting_get\n'
                               '\n'
                               'def read_value():\n'
                               "    return config_setting_get('sample.value')\n"}


def setting_key(file):
    """Check the shape of every key and report duplicate keys across the project.
    
    Search: setting_key validator, check setting_key, setting_key helper
    """
    current = _rel(file)
    files = sorted(set(file.files('**/settings_/settings.py')) | {current})
    seen = {}
    out = []
    for rel in files:
        try:
            records = setting_records(file.open(rel))
        except (OSError, ValueError):
            continue
        for record in records:
            key, line = record.get('key'), record['line']
            if not isinstance(key, str) or not key:
                if rel == current:
                    out.append(f'line {line}: a literal setting key, found missing or non-literal')
                continue
            if not _SHAPE.match(key):
                if rel == current:
                    out.append(f'line {line}: a lowercase dotted key <section>.<name>, '
                               f'found key {key}')
            if key in seen:
                if rel == current:
                    out.append(f'line {line}: one declaration of key {key}, '
                               f'found key already declared at {seen[key]}')
            else:
                seen[key] = rel
    return '\n'.join(out) if out else True


def _rel(file):
    return (file.root / file.path).resolve().relative_to(file.root.resolve()).as_posix()
