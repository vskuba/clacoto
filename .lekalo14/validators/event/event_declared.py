"""A kind written in this file has a declaration somewhere in the project.

Search: event_declared validator, check event_declared, event_declared helper
"""
from ..helpers.event_records import event_records
from ..helpers.event_scan import event_scan

BAD = {
    'src/sample/writer.py': (
        "from clacoto.clacoto.clacoto_journal import clacoto_journal_append\n\n"
        "def write():\n"
        "    clacoto_journal_append('sample.missing', {})\n"
    ),
}


def event_declared(file):
    """Report write sites whose event kind has no EventRecord in the project.
    
    Search: event_declared validator, check event_declared, event_declared helper
    """
    kinds = {declaration['kind'] for declaration in event_scan(file)['declarations']}
    out = []
    for site in event_scan(file)['sites']:
        if site['kind'] not in kinds:
            out.append(f"line {site['line']}: event '{site['kind']}' declared in "
                       f"event_/event.py, found event '{site['kind']}' written here, "
                       "not declared")
    return '\n'.join(out) if out else True
