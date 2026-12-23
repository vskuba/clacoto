"""A kind declared in this file is written somewhere in the project.

Search: event_unwritten validator, check event_unwritten, event_unwritten helper
"""
from pathlib import Path

from ..helpers.event_records import event_records
from ..helpers.event_scan import event_scan

BAD = {
    'src/sample/event_/event.py': (
        "from clacoto.event_.event import EventRecord, EventField\n\n"
        "EVENT = EventRecord(kind='sample.done', fields=(EventField(name='value'),))\n"
    ),
}


def event_unwritten(file):
    """Report declared kinds that no write site or dotted literal names.
    
    Search: event_unwritten validator, check event_unwritten, event_unwritten helper
    """
    spot = Path(file.path)
    if spot.parent.name != 'event_' or spot.name != 'event.py':
        return True
    declared = event_records(file)['declarations']
    scan = event_scan(file, frozenset(item['kind'] for item in declared))
    written = {site['kind'] for site in scan['sites']}
    written.update(scan['literals'])
    out = []
    for declaration in declared:
        if declaration['kind'] not in written:
            out.append(f"line {declaration['line']}: event '{declaration['kind']}' written "
                       f"somewhere, found event '{declaration['kind']}' declared, never written")
    return '\n'.join(out) if out else True
