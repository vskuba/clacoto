"""The owner file exists in the same package and carries the key as one string literal.

Search: setting_owner validator, check setting_owner, setting_owner helper
"""
import ast
import io
import re
import tokenize
from pathlib import Path

from ..helpers.setting_records import setting_records

BAD = {'src/sample/settings_/settings.py': 'from clacoto.settings_.settings import ConfigSetting\n'
                                     "ConfigSetting(key='sample.value', label='Value', kind='int', "
                                     "default=1, help='The value', owner='tool_/reader.py')\n",
 'src/sample/__init__.py': '',
 'src/sample/tool_/reader.py': "KEY_PREFIX = 'sample.'\nKEY = KEY_PREFIX + 'value'\n",
 'src/sample/tool_/other.py': 'from clacoto.settings_.settings import config_setting_get\n'
                              '\n'
                              'def read_value():\n'
                              "    return config_setting_get('sample.value')\n"}


def setting_owner(file):
    """Report owners that are empty, outside the package, missing or split around the key.
    
    Search: setting_owner validator, check setting_owner, setting_owner helper
    """
    out = []
    settings_path = file.root / file.path
    package_root = settings_path.parent.parent.resolve()
    for record in setting_records(file):
        line, key = record['line'], record.get('key')
        owner = record.get('owner')
        if not isinstance(owner, str) or not owner.strip():
            out.append(f'line {line}: key {key} has an owner file, found owner is empty')
            continue
        owner_path = Path(owner)
        if owner_path.is_absolute():
            out.append(f'line {line}: key {key} owner file {owner} exists in the same package, '
                       f'found owner {owner} not found in the package of the settings file')
            continue
        candidate = (package_root / owner_path).resolve()
        try:
            candidate.relative_to(package_root)
        except ValueError:
            out.append(f'line {line}: key {key} owner file {owner} exists in the same package, '
                       f'found owner {owner} not found in the package of the settings file')
            continue
        try:
            rel = candidate.relative_to(file.root.resolve()).as_posix()
            text = file.open(rel).anywhere
        except (OSError, ValueError):
            out.append(f'line {line}: key {key} owner file {owner} exists in the same package, '
                       f'found owner {owner} not found in the package of the settings file')
            continue
        if not _whole_literal(candidate.suffix, text, key):
            out.append(f'line {line}: key {key} stands in {owner} as one whole string literal, '
                       f'found key {key} not found as one whole string literal in {owner}')
    return '\n'.join(out) if out else True


def _whole_literal(suffix, text, key):
    if suffix != '.py':
        return bool(re.search(r'([\'"])' + re.escape(str(key)) + r'\1', text))
    try:
        tokens = tokenize.generate_tokens(io.StringIO(text).readline)
        for token in tokens:
            if token.type != tokenize.STRING:
                continue
            try:
                if ast.literal_eval(token.string) == key:
                    return True
            except (ValueError, SyntaxError):
                continue
    except (tokenize.TokenError, IndentationError, SyntaxError):
        return False
    return False
