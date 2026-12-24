"""Each event kind is declared once across the project.

Search: event_unique validator, check event_unique, event_unique helper
"""
from pathlib import Path

from ..helpers.event_scan import event_scan

BAD = {
    'src/sample/event_/event.py': (
        "from clacoto.event_.event import EventRecord, EventField\n\n"
        "ONE = EventRecord(kind='sample.done', fields=(EventField(name='value'),))\n"
        "TWO = EventRecord(kind='sample.done', fields=(EventField(name='value'),))\n"
    ),
    'src/sample/writer.py': (
        "from clacoto.clacoto.clacoto_journal import clacoto_journal_append\n\n"
        "def write():\n"
        "    clacoto_journal_append('sample.done', {'value': 1})\n"
    ),
}


def event_unique(file):
    """Report duplicate EventRecord kinds on the file that declares a later copy.
    
    Search: event_unique validator, check event_unique, event_unique helper
    """
    current = (file.root / file.path).resolve().relative_to(file.root.resolve()).as_posix()
    seen = {}
    out = []
    for declaration in event_scan(file)['declarations']:
        kind = declaration['kind']
        if kind in seen:
            if declaration['file'] == current:
                out.append(f"line {declaration['line']}: event '{kind}' declared once, "
                           f"found event '{kind}' declared {seen[kind] + 2} times")
            seen[kind] += 1
        else:
            seen[kind] = 0
    return '\n'.join(out) if out else True
