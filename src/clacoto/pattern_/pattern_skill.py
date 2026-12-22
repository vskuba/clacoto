"""The skill pattern: one `skills/<name>/SKILL.md` of a plugin.

Search: check skill front matter, skill name and description, skill command module,
skill relative links, skill uniqueness in a plugin.

Documentation: pattern_lint

The kind is the `SKILL.md` file of a skill folder. The rules read the front matter, the code
blocks and the relative links of that file.
"""
from __future__ import annotations

import re
from pathlib import Path
from urllib.parse import unquote

from clacoto_tools.config_.config_root import config_root_layer_up

_PATTERN_SKILL_NAME = re.compile(r'^[a-z0-9]+(?:-[a-z0-9]+)*$')
_PATTERN_SKILL_PYTHON_MODULE = re.compile(r'\bpython[0-9.]*\s+-m\s+([A-Za-z_][\w.]*)')
_PATTERN_SKILL_CCT_MODULE = re.compile(r'(?:^|[\s;&|(])cct\s+([A-Za-z_][\w.]*)')
_PATTERN_SKILL_CODE_SPAN = re.compile(r'(?<!`)`([^`]+)`(?!`)')
_PATTERN_SKILL_LINK = re.compile(r'!?\[[^\]]*\]\(([^)]+)\)')
_PATTERN_SKILL_LINK_DEF = re.compile(r'^\s*\[[^\]]+\]:\s*(\S+)')


def pattern_skill_match(path) -> bool:
    """True when the file is `skills/<name>/SKILL.md`.

    Search: is this a skill, find skill file, match skill kind.
    """
    spot = Path(path)
    return spot.name == 'SKILL.md' and spot.parent.parent.name == 'skills'


def pattern_skill_name(path) -> list:
    """The front matter name equals the folder name and is lowercase kebab-case.

    Search: skill name matches folder, lowercase kebab-case skill, skill folder name.
    """
    text, error = _pattern_skill_text(path)
    if error:
        return [_pattern_skill_finding(1, 'a readable SKILL.md', f'error: {error}')]
    fields, _end, error = _pattern_skill_front_matter(text)
    if error:
        return [_pattern_skill_finding(1, 'front matter with name', error)]
    folder = Path(path).parent.name
    name = fields.get('name')
    if not name:
        return [_pattern_skill_finding(1, f'name {folder}', 'missing name')]
    if name != folder or not _PATTERN_SKILL_NAME.match(str(name)):
        return [_pattern_skill_finding(
            _pattern_skill_line(text, 'name:'),
            f'lowercase kebab-case name {folder}', f'name {name}')]
    return []


def pattern_skill_fields(path) -> list:
    """The front matter carries name and description; description plus when_to_use stays 1,536.

    Search: skill required fields, skill description limit, skill when_to_use cap.
    """
    text, error = _pattern_skill_text(path)
    if error:
        return [_pattern_skill_finding(1, 'a readable SKILL.md', f'error: {error}')]
    fields, _end, error = _pattern_skill_front_matter(text)
    if error:
        return [_pattern_skill_finding(1, 'front matter with name and description', error)]
    missing = [key for key in ('name', 'description') if not fields.get(key)]
    if missing:
        return [_pattern_skill_finding(
            _pattern_skill_line(text, missing[0] + ':'),
            'fields name and description', 'missing: ' + ', '.join(missing))]
    description = str(fields.get('description', ''))
    when = str(fields.get('when_to_use', ''))
    total = len(description) + len(when)
    if total > 1536:
        return [_pattern_skill_finding(
            _pattern_skill_line(text, 'description:'),
            'combined description and when_to_use at most 1536 characters',
            f'{total} characters')]
    return []


def pattern_skill_command(path) -> list:
    """Every module named by `python -m` or `cct` in code exists in the repo or its base.

    Search: skill command module exists, python -m module check, cct module check.
    """
    text, error = _pattern_skill_text(path)
    if error:
        return [_pattern_skill_finding(1, 'a readable SKILL.md', f'error: {error}')]
    root = _pattern_skill_root(path)
    modules = _pattern_skill_modules(root)
    out = []
    spans = [(number, span) for number, line in _pattern_skill_prose_lines(text)
             for span in _PATTERN_SKILL_CODE_SPAN.findall(line)]
    for number, line in sorted([*_pattern_skill_code_lines(text), *spans]):
        names = []
        for name in (_PATTERN_SKILL_PYTHON_MODULE.findall(line)
                     + _PATTERN_SKILL_CCT_MODULE.findall(line)):
            if '.' in name or '_' in name:      # one plain word (`pytest`, `find`) is not a layer module
                names.append(name)
        for name in names:
            if name not in modules:
                out.append(_pattern_skill_finding(
                    number, f'module {name} exists in the repository or its base',
                    f'no module {name}'))
    return out


def pattern_skill_link(path) -> list:
    """Every relative Markdown link leads to an existing file.

    Search: skill relative link, link target exists, check skill links.
    """
    text, error = _pattern_skill_text(path)
    if error:
        return [_pattern_skill_finding(1, 'a readable SKILL.md', f'error: {error}')]
    out = []
    for number, line in _pattern_skill_prose_lines(text):
        targets = _PATTERN_SKILL_LINK.findall(line)
        targets.extend(_PATTERN_SKILL_LINK_DEF.findall(line))
        for target in targets:
            if _pattern_skill_absolute_link(target):
                continue
            clean = _pattern_skill_link_target(target)
            if not clean:
                continue
            if not (Path(path).parent / clean).is_file():
                out.append(_pattern_skill_finding(
                    number, f'file {clean} exists', f'missing {clean}'))
    return out


def pattern_skill_unique(path) -> list:
    """The skill name appears once among the skills of one plugin.

    Search: unique skill name, duplicate skill in plugin, one skill with this name.
    """
    text, error = _pattern_skill_text(path)
    if error:
        return [_pattern_skill_finding(1, 'a readable SKILL.md', f'error: {error}')]
    fields, _end, _error = _pattern_skill_front_matter(text)
    name = str(fields.get('name') or Path(path).parent.name)
    root = _pattern_skill_root(path)
    same = []
    for skill in sorted(root.glob('skills/*/SKILL.md')):
        other, other_error = _pattern_skill_text(skill)
        if other_error:
            continue
        other_fields, _other_end, _other_error = _pattern_skill_front_matter(other)
        other_name = str(other_fields.get('name') or skill.parent.name)
        if other_name == name:
            same.append(skill)
    if len(same) > 1:
        rels = ', '.join(str(one.relative_to(root)) for one in same)
        return [_pattern_skill_finding(
            _pattern_skill_line(text, 'name:'),
            f'one skill named {name} in the plugin',
            f'{len(same)} skills: {rels}')]
    return []


PATTERN = {
    'entity': 'skill',
    'page': 'pattern_skill',
    'match': pattern_skill_match,
    'rules': {
        'skill_name': {
            'level': 'stop', 'checked': 'lint', 'run': pattern_skill_name},
        'skill_fields': {
            'level': 'stop', 'checked': 'lint', 'run': pattern_skill_fields},
        'skill_command': {
            'level': 'stop', 'checked': 'lint', 'run': pattern_skill_command},
        'skill_link': {
            'level': 'stop', 'checked': 'lint', 'run': pattern_skill_link},
        'skill_unique': {
            'level': 'stop', 'checked': 'lint', 'run': pattern_skill_unique},
    },
}


def _pattern_skill_text(path) -> tuple:
    from clacoto.pattern_.pattern_lint import _pattern_lint_read_text
    return _pattern_lint_read_text(path)


def _pattern_skill_root(path) -> Path:
    from clacoto.pattern_.pattern_lint import _pattern_lint_repo_root
    return _pattern_lint_repo_root(path)


def _pattern_skill_line(text: str, needle: str) -> int:
    spot = text.find(needle)
    return text.count('\n', 0, spot) + 1 if spot >= 0 else 1


def _pattern_skill_finding(line, expected, found, file=None) -> dict:
    from clacoto.pattern_.pattern_lint import _pattern_lint_finding
    row = _pattern_lint_finding(line, expected, found)
    if file is not None:
        row['file'] = file
    return row


def _pattern_skill_front_matter(text: str) -> tuple:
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


def _pattern_skill_prose_lines(text: str):
    fence = None
    for number, line in enumerate(text.splitlines(), 1):
        stripped = line.lstrip()
        if fence is None:
            match = re.match(r'^(`{3,}|~{3,})', stripped)
            if match:
                fence = match.group(1)
                continue
            yield number, line
        else:
            if stripped.startswith(fence[0] * len(fence)) and stripped.strip().strip(fence[0]) == '':
                fence = None


def _pattern_skill_code_lines(text: str):
    fence = None
    for number, line in enumerate(text.splitlines(), 1):
        stripped = line.lstrip()
        if fence is None:
            match = re.match(r'^(`{3,}|~{3,})', stripped)
            if match:
                fence = match.group(1)
                continue
        else:
            if stripped.startswith(fence[0] * len(fence)) and stripped.strip().strip(fence[0]) == '':
                fence = None
                continue
            yield number, line


def _pattern_skill_absolute_link(target: str) -> bool:
    value = target.strip()
    return (value.startswith(('http://', 'https://', 'mailto:', 'data:', 'file:', '#'))
            or value.startswith('/'))


def _pattern_skill_link_target(target: str) -> str:
    value = target.strip()
    if value.startswith('<') and value.endswith('>'):
        value = value[1:-1]
    value = value.split()[0] if value.split() else ''
    value = value.split('#', 1)[0].split('?', 1)[0]
    return unquote(value)


def _pattern_skill_modules(root) -> set:
    from clacoto.pattern_.pattern_lint import _pattern_lint_files
    roots = [Path(root), Path(__file__).resolve().parents[config_root_layer_up(__file__)]]
    extra = Path(root) / '.clacoto' / 'core'
    if extra.is_dir():
        roots.append(extra)
    names = set()
    for base in roots:
        for path in _pattern_lint_files(base):
            if path.suffix != '.py':
                continue
            try:
                rel = path.relative_to(base)
            except ValueError:
                continue
            parts = list(rel.with_suffix('').parts)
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
