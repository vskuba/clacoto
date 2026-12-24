"""The front matter name equals the folder name and is lowercase kebab-case.

Search: skill_name validator, check skill_name, skill_name helper
"""
import re
from pathlib import Path

from ..helpers.skill_record import skill_record

_NAME = re.compile(r'^[a-z0-9]+(?:-[a-z0-9]+)*$')
BAD = {
    'skills/sample/SKILL.md': (
        '---\n'
        'name: other\n'
        'description: A sample skill.\n'
        '---\n\n'
        '# Sample\n'
    ),
}


def skill_name(file):
    """Report a missing, mismatched or non-kebab front-matter name.
    
    Search: skill_name validator, check skill_name, skill_name helper
    """
    record = skill_record(file)
    if record['front_error']:
        return f"line 1: front matter with name, found {record['front_error']}"
    folder = Path(file.path).parent.name
    name = record['fields'].get('name')
    if not name:
        return f'line 1: name {folder}, found missing name'
    if name != folder or not _NAME.match(str(name)):
        return (f'line {_line(file, "name:")}: lowercase kebab-case name {folder}, '
                f'found name {name}')
    return True


def _line(file, needle):
    spot = file.anywhere.find(needle)
    return file.anywhere.count('\n', 0, spot) + 1 if spot >= 0 else 1
