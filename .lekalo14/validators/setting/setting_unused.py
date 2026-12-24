"""At least one file outside the settings file and tests reads the key.

Search: setting_unused validator, check setting_unused, setting_unused helper
"""
from ..helpers.setting_reads import setting_reads
from ..helpers.setting_records import setting_records

BAD = {'src/sample/settings_/settings.py': 'from clacoto.settings_.settings import ConfigSetting\n'
                                     "ConfigSetting(key='sample.value', label='Value', kind='int', "
                                     "default=1, help='The value', owner='tool_/reader.py')\n",
 'src/sample/__init__.py': '',
 'src/sample/tool_/reader.py': "KEY = 'sample.value'\n"}


def setting_unused(file):
    """Report a declared key that no reader file reads.
    
    Search: setting_unused validator, check setting_unused, setting_unused helper
    """
    declared = [record['key'] for record in setting_records(file)
                if isinstance(record.get('key'), str) and record['key']]
    read = set(setting_reads(file, declared)['read_keys'])
    out = []
    for record in setting_records(file):
        key, line = record.get('key'), record['line']
        if not isinstance(key, str) or not key or key in read:
            continue
        out.append(f'line {line}: a reader of key {key} outside settings_/settings.py and tests, '
                   f'found no reader of key {key}')
    return '\n'.join(out) if out else True
