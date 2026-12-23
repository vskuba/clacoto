"""The front matter, prose lines and code lines of a skill file.

Search: skill_record validator, check skill_record, skill_record helper
"""
import re

_FENCE = re.compile(r'^(`{3,}|~{3,})')


def skill_record(file):
    """Read a SKILL.md into its front-matter fields, prose lines and fenced code lines.
    
    Search: skill_record validator, check skill_record, skill_record helper
    """
    text = file.anywhere
    fields, end, error = _front_matter(text)
    return {'fields': fields, 'front_error': error, 'front_end': end,
            'prose': tuple(_prose_lines(text)), 'code': tuple(_code_lines(text))}


def _front_matter(text):
    lines = text.splitlines()
    if not lines or lines[0].strip() != '---':
        return {}, 0, 'no front matter'
    end = None
    for number in range(1, len(lines)):
        if lines[number].strip() == '---':
            end = number
            break
    if end is None:
        return {}, 0, 'unclosed front matter'
    fields = {}
    current = None
    for line in lines[1:end]:
        if not line.strip() or line.lstrip().startswith('#'):
            continue
        if line[0] in ' \t' and current:
            fields[current] = (fields.get(current, '') + ' ' + line.strip()).strip()
            continue
        if ':' not in line:
            continue
        key, value = line.split(':', 1)
        key = key.strip()
        value = value.strip()
        current = key
        if value in ('>', '|', '>-', '|-'):
            value = ''
        if len(value) >= 2 and value[0] == value[-1] and value[0] in '"\'':
            value = value[1:-1]
        fields[key] = value
    return fields, end + 1, ''


def _prose_lines(text):
    fence = None
    for number, line in enumerate(text.splitlines(), 1):
        stripped = line.lstrip()
        if fence is None:
            match = _FENCE.match(stripped)
            if match:
                fence = match.group(1)
                continue
            yield number, line
        elif stripped.startswith(fence[0] * len(fence)) \
                and stripped.strip().strip(fence[0]) == '':
            fence = None


def _code_lines(text):
    fence = None
    for number, line in enumerate(text.splitlines(), 1):
        stripped = line.lstrip()
        if fence is None:
            match = _FENCE.match(stripped)
            if match:
                fence = match.group(1)
                continue
        elif stripped.startswith(fence[0] * len(fence)) \
                and stripped.strip().strip(fence[0]) == '':
            fence = None
            continue
        else:
            yield number, line
