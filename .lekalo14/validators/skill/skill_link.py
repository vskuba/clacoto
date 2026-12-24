"""Every relative Markdown link in a skill leads to an existing file.

Search: skill_link validator, check skill_link, skill_link helper
"""
import re
from pathlib import Path
from urllib.parse import unquote

from ..helpers.skill_record import skill_record

_LINK = re.compile(r'!?\[[^\]]*\]\(([^)]+)\)')
_DEF = re.compile(r'^\s*\[[^\]]+\]:\s*(\S+)')
BAD = {
    'skills/sample/SKILL.md': (
        '---\n'
        'name: sample\n'
        'description: A sample skill.\n'
        '---\n\n'
        '# Sample\n\n'
        'See [the guide](../../docs/guide/missing.md).\n'
    ),
}


def skill_link(file):
    """Report relative links in skill prose whose target file does not exist.
    
    Search: skill_link validator, check skill_link, skill_link helper
    """
    record = skill_record(file)
    if record['front_error']:
        return f"line 1: a readable SKILL.md, found error: {record['front_error']}"
    out = []
    for number, line in record['prose']:
        targets = _LINK.findall(line)
        targets.extend(_DEF.findall(line))
        for target in targets:
            if _absolute(target):
                continue
            clean = _target(target)
            if not clean:
                continue
            if not _exists(file, clean):
                out.append(f'line {number}: file {clean} exists, found missing {clean}')
    return '\n'.join(out) if out else True


def _absolute(target):
    value = target.strip()
    return (value.startswith(('http://', 'https://', 'mailto:', 'data:', 'file:', '#'))
            or value.startswith('/'))


def _target(target):
    value = target.strip()
    if value.startswith('<') and value.endswith('>'):
        value = value[1:-1]
    value = value.split()[0] if value.split() else ''
    value = value.split('#', 1)[0].split('?', 1)[0]
    return unquote(value)


def _exists(file, clean):
    candidate = (file.root / file.path).parent.joinpath(clean).resolve()
    try:
        rel = candidate.relative_to(file.root.resolve()).as_posix()
    except ValueError:
        return False
    try:
        file.open(rel)
    except (OSError, ValueError):
        return False
    return True
