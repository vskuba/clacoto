"""The core package's data declarations: the unified journal and the search memory.

Search: core data files, statistics journal declared data, search memory declared data,
old version reads new journal and memory.

Registry: clacoto.data_.data:DATA
Documentation: deploy_ship
"""
from clacoto_tools.check_.checks_record import DataRecord

_MEMORY_WRITE = ('cct find --note "release check marker" '
                 '"Kind: own-code\nDo: wrote release check marker"')

DATA = [
    DataRecord(
        name='journal',
        paths=('.cache/clacoto/journal',),
        root='home',
        write='cct find "release check marker"',
        read='cct usage --json',
        read_expect='version',
        timeout=20.0,
    ),
    DataRecord(
        name='search-memory',
        paths=('.clacoto/memory',),
        root='project',
        write=_MEMORY_WRITE,
        read='cct find "release check marker"',
        read_expect='solved by hand before',
        timeout=60.0,   # the first search of a clean home builds the catalog: 9 s on an idle machine
    ),
]
