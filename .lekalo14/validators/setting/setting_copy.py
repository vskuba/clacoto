"""No reader writes a declared default a second time as a fallback.

Search: setting_copy validator, check setting_copy, setting_copy helper
"""
from ..helpers.setting_reads import setting_reads
from ..helpers.setting_records import setting_records

BAD = {'src/sample/settings_/settings.py': 'from clacoto.settings_.settings import ConfigSetting\n'
                                     "ConfigSetting(key='sample.value', label='Value', kind='int', "
                                     "default=1, help='The value', owner='tool_/reader.py')\n",
 'src/sample/__init__.py': '',
 'src/sample/tool_/reader.py': 'from clacoto.settings_.settings import config_setting_get\n'
                               '\n'
                               'def read_value():\n'
                               "    return config_setting_get('sample.value', default=1) or 1\n"}


def setting_copy(file):
    """Report reads of a declared key that pass a default or have an or-ed fallback.
    
    Search: setting_copy validator, check setting_copy, setting_copy helper
    """
    declared = {record['key'] for record in setting_records(file)
                if isinstance(record.get('key'), str) and record['key']}
    out = []
    for read in setting_reads(file, declared)['reads']:
        key = read['key']
        if key not in declared:
            continue
        if read['default']:
            out.append(f"line {read['line']}: key {key} read without a fallback default, "
                       f"found default fallback at read of {key} in {read['path']}")
        if read['or']:
            out.append(f"line {read['line']}: key {key} read without an or-ed fallback, "
                       f"found or fallback at read of {key} in {read['path']}")
    return '\n'.join(out) if out else True
