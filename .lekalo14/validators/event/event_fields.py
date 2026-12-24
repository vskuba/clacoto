"""A literal payload field at a write site is in the kind's record.

Search: event_fields validator, check event_fields, event_fields helper
"""
from ..helpers.event_records import event_records
from ..helpers.event_scan import event_scan

BAD = {'src/sample/writer.py': 'from clacoto.clacoto.clacoto_journal import clacoto_journal_append\n'
                         '\n'
                         'def write():\n'
                         "    clacoto_journal_append('sample.done', {'wrong': 1})\n",
 'src/sample/event_/event.py': 'from clacoto.event_.event import EventRecord, EventField\n'
                               '\n'
                               "EVENT = EventRecord(kind='sample.done', "
                               "fields=(EventField(name='value'),))\n"}


def event_fields(file):
    """Report literal payload keys that the event's record does not declare.
    
    Search: event_fields validator, check event_fields, event_fields helper
    """
    records = {}
    for declaration in event_scan(file)['declarations']:
        records.setdefault(declaration['kind'], declaration['fields'])
    out = []
    for site in event_scan(file)['sites']:
        fields = records.get(site['kind'])
        if fields is None or site['keys'] is None:
            continue
        for key in site['keys']:
            if key not in fields:
                out.append(f"line {site['line']}: field '{key}' in the record for "
                           f"'{site['kind']}', found field '{key}' written, not in the record")
    return '\n'.join(out) if out else True
