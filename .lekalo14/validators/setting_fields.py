"""Every setting record fills its label, help and owner.

Search: setting_fields validator, check setting_fields, setting_fields helper
"""
from ..helpers.setting_records import setting_records

BAD = {'src/sample/settings_/settings.py': 'from clacoto.settings_.settings import ConfigSetting\n'
                                     "ConfigSetting(key='sample.value', label='Value', kind='int', "
                                     "default=1, owner='tool_/reader.py')\n",
 'src/sample/__init__.py': '',
 'src/sample/tool_/reader.py': 'from clacoto.settings_.settings import config_setting_get\n'
                               '\n'
                               'def read_value():\n'
                               "    return config_setting_get('sample.value')\n"}


def setting_fields(file):
    """Report each setting record that lacks a non-empty label, help or owner.
    
    Search: setting_fields validator, check setting_fields, setting_fields helper
    """
    out = []
    for record in setting_records(file):
        missing = []
        for field in ('label', 'help', 'owner'):
            value = record.get(field)
            if not isinstance(value, str) or not value.strip():
                missing.append(field)
        if missing:
            out.append(f"line {record['line']}: label, help and owner filled on every setting, "
                       f"found key {record['key']} missing: {', '.join(missing)}")
    return '\n'.join(out) if out else True
