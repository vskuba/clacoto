"""The literal default of a setting fits its kind, bounds and choices.

Search: setting_default validator, check setting_default, setting_default helper
"""
import json

from ..helpers.setting_records import setting_records

_KINDS = ('bool', 'int', 'float', 'enum', 'text', 'json')
BAD = {'src/sample/settings_/settings.py': 'from clacoto.settings_.settings import ConfigSetting\n'
                                     "ConfigSetting(key='sample.value', label='Value', kind='int', "
                                     "default=20, help='The value', owner='tool_/reader.py', "
                                     'bounds=(0, 10))\n',
 'src/sample/__init__.py': '',
 'src/sample/tool_/reader.py': 'from clacoto.settings_.settings import config_setting_get\n'
                               '\n'
                               'def read_value():\n'
                               "    return config_setting_get('sample.value')\n"}


def setting_default(file):
    """Report defaults whose kind, bounds or choices do not fit the declaration.
    
    Search: setting_default validator, check setting_default, setting_default helper
    """
    out = []
    for record in setting_records(file):
        line, key = record['line'], record.get('key')
        kind = record.get('kind')
        if not isinstance(kind, str) or kind not in _KINDS:
            out.append(f'line {line}: key {key} has a known kind, found kind {kind!r}')
            continue
        if 'default' not in record['present'] or not record.get('default_literal'):
            out.append(f"line {line}: key {key} has a literal default, "
                       f"found default {record.get('default')!r} is not a literal")
            continue
        default = record['default']
        if not _fits(kind, default):
            out.append(f'line {line}: key {key} default {default!r} fits kind {kind}, '
                       f'found default {default!r} does not fit kind {kind}')
        if 'bounds' in record['present']:
            bounds = record.get('bounds')
            if not record.get('bounds_literal') or not _bounds(bounds):
                out.append(f'line {line}: key {key} has literal bounds (low, high), '
                           f'found bounds {bounds!r}')
            elif isinstance(default, (int, float)) and not isinstance(default, bool):
                if not bounds[0] <= default <= bounds[1]:
                    out.append(f'line {line}: key {key} default {default!r} inside bounds '
                               f'{list(bounds)}, found default {default!r} is outside '
                               f'{list(bounds)}')
        if 'choices' in record['present']:
            choices = record.get('choices')
            if not record.get('choices_literal') or not _choices(choices):
                out.append(f'line {line}: key {key} has literal choices, '
                           f'found choices {choices!r}')
            elif default not in choices:
                out.append(f'line {line}: key {key} default {default!r} in choices '
                           f'{list(choices)}, found default {default!r} is not a choice')
        if kind == 'enum' and 'choices' not in record['present']:
            out.append(f'line {line}: key {key} enum choices, found missing choices')
    return '\n'.join(out) if out else True


def _fits(kind, value):
    if kind == 'bool':
        return isinstance(value, bool)
    if kind == 'int':
        return isinstance(value, int) and not isinstance(value, bool)
    if kind == 'float':
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    if kind in ('enum', 'text'):
        return isinstance(value, str)
    if kind == 'json':
        try:
            json.dumps(value)
        except (TypeError, ValueError):
            return False
        return True
    return False


def _bounds(value):
    return (isinstance(value, (list, tuple)) and len(value) == 2
            and all(isinstance(one, (int, float)) and not isinstance(one, bool)
                    for one in value) and value[0] <= value[1])


def _choices(value):
    return isinstance(value, (list, tuple)) and all(isinstance(one, str) for one in value)
