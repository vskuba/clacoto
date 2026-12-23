"""The front matter carries name and description; their combined text stays within 1,536.

Search: skill_fields validator, check skill_fields, skill_fields helper
"""
from ..helpers.skill_record import skill_record

BAD = {
    'skills/sample/SKILL.md': (
        '---\n'
        'name: sample\n'
        '---\n\n'
        '# Sample\n'
    ),
}


def skill_fields(file):
    """Report missing name or description and a description over the listing cap.
    
    Search: skill_fields validator, check skill_fields, skill_fields helper
    """
    record = skill_record(file)
    if record['front_error']:
        return (f"line 1: front matter with name and description, "
                f"found {record['front_error']}")
    fields = record['fields']
    missing = [key for key in ('name', 'description') if not fields.get(key)]
    if missing:
        return (f'line {_line(file, missing[0] + ":")}: fields name and description, '
                f'found missing: {", ".join(missing)}')
    description = str(fields.get('description', ''))
    when = str(fields.get('when_to_use', ''))
    total = len(description) + len(when)
    if total > 1536:
        return (f'line {_line(file, "description:")}: combined description and when_to_use '
                f'at most 1536 characters, found {total} characters')
    return True


def _line(file, needle):
    spot = file.anywhere.find(needle)
    return file.anywhere.count('\n', 0, spot) + 1 if spot >= 0 else 1
