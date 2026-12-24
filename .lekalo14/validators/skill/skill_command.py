"""Every module named by python -m or cct in skill code exists in the project.

Search: skill_command validator, check skill_command, skill_command helper
"""
import re

from ..helpers.skill_record import skill_record

_PYTHON = re.compile(r'\bpython[0-9.]*\s+-m\s+([A-Za-z_][\w.]*)')
_CCT = re.compile(r'(?:^|[\s;&|(])cct\s+([A-Za-z_][\w.]*)')
_SPAN = re.compile(r'(?<!`)`([^`]+)`(?!`)')
BAD = {
    'skills/sample/SKILL.md': (
        '---\n'
        'name: sample\n'
        'description: A sample skill.\n'
        '---\n\n'
        '# Sample\n\n'
        '```bash\n'
        'python -m missing.module\n'
        '```\n'
    ),
}


def skill_command(file):
    """Report layer modules named by skill commands that do not exist in the project.
    
    Search: skill_command validator, check skill_command, skill_command helper
    """
    record = skill_record(file)
    if record['front_error']:
        return f"line 1: a readable SKILL.md, found error: {record['front_error']}"
    modules = _modules(file)
    spans = [(number, span) for number, line in record['prose']
             for span in _SPAN.findall(line)]
    out = []
    for number, line in sorted([*record['code'], *spans]):
        names = []
        for name in _PYTHON.findall(line) + _CCT.findall(line):
            if '.' in name or '_' in name:
                names.append(name)
        for name in names:
            if name not in modules:
                out.append(f'line {number}: module {name} exists in the repository or its '
                           f'base, found no module {name}')
    return '\n'.join(out) if out else True


def _modules(file):
    names = set()
    for rel in file.files('**/*.py'):
        if any(part.startswith('.') for part in rel.split('/')):
            continue
        parts = rel.removesuffix('.py').split('/')
        if parts and parts[0] in ('src', 'scripts'):
            parts = parts[1:]
        if parts and parts[0] == 'clacoto-tools':
            parts = parts[1:]
        if not parts:
            continue
        names.add('.'.join(parts))
        if len(parts) > 1:
            names.add('.'.join(parts[1:]))
        if len(parts) >= 2:
            names.add('.'.join(parts[-2:]))
        names.add(parts[-1])
    return names
