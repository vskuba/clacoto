"""The universal tools package's data declaration: the machine settings store.

Search: tools data declaration, settings file declared data, old version reads settings.

Registry: clacoto_tools.data_.data:DATA
Documentation: check_package_check
"""
from clacoto_tools.check_.checks_record import DataRecord

DATA = [
    DataRecord(
        name='settings',
        paths=('.config/clacoto',),
        root='home',
        write='cct settings set memory.similarity 0.71',
        read='cct settings get memory.similarity',
        write_expect='saved',
        read_expect='0.71',
        timeout=15.0,
    ),
]
