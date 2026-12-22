"""The pattern pattern: the nine rules that check a pattern page and its check.

Search: check pattern page, pattern check rules, pattern page headings, pattern rule table,
pattern sample, pattern owner, pattern uniqueness.

Documentation: pattern_lint

The kind is the pair `docs/rule/pattern_<entity>.md` and `pattern_/pattern_<entity>.py`; the root
page is `docs/rule/pattern.md` with the check `pattern_/pattern_pattern.py`.
"""
from __future__ import annotations

import ast
import re
import tempfile
from pathlib import Path

_PATTERN_PATTERN_HEADINGS = (
    '## 1. What it is for',
    '## 2. What counts as one',
    '## 3. Where it lives',
    '## 4. The shape',
    '## 5. The rules',
    '## 6. Exceptions',
    '## 7. Moving old ones',
)


def pattern_pattern_match(path) -> bool:
    """True for a pattern page or a pattern check module.

    Search: is this a pattern, match pattern page, match pattern module.
    """
    spot = Path(path)
    if spot.parent.name == 'rule' and spot.parent.parent.name == 'docs':
        if spot.name == 'pattern.md':
            return True
        if spot.name == 'pattern_lint.md':
            return False
        return bool(re.match(r'^pattern_[a-z][a-z0-9]*\.md$', spot.name))
    if spot.parent.name == 'pattern_':
        if spot.name == 'pattern_lint.py':
            return False
        return bool(re.match(r'^pattern_[a-z][a-z0-9]*\.py$', spot.name))
    return False


def pattern_pattern_pair(path) -> list:
    """The page and the check both exist and have the same name.

    Search: pattern page and check pair, missing pattern check, missing pattern page.
    """
    spot = Path(path)
    root = _pattern_pattern_root(spot)
    if _pattern_pattern_is_page(spot):
        entity = _pattern_pattern_entity(spot)
        module = _pattern_pattern_module_for(root, entity)
        if module is None:
            return [_pattern_pattern_finding(
                1, f'check pattern_/pattern_{entity}.py', f'no check for {entity}')]
        return []
    if _pattern_pattern_is_module(spot):
        entity = _pattern_pattern_entity(spot)
        page = root / 'docs' / 'rule' / _pattern_pattern_page_name(entity)
        if not page.is_file():
            return [_pattern_pattern_finding(
                1, f'page docs/rule/{page.name}', f'no page for {entity}')]
    return []


def pattern_pattern_sections(path) -> list:
    """A pattern page has the seven headings of § 4, in order; the root page has its own.

    Search: pattern page headings, seven pattern sections, pattern section order.
    """
    spot = Path(path)
    if not _pattern_pattern_is_page(spot) or _pattern_pattern_entity(spot) == 'pattern':
        return []
    text, error = _pattern_pattern_text(spot)
    if error:
        return [_pattern_pattern_finding(1, 'a readable pattern page', f'error: {error}')]
    headings = _pattern_pattern_headings(text)
    found = [heading for _line, level, heading in headings if level == 2]
    if tuple(found) == _PATTERN_PATTERN_HEADINGS:
        return []
    for index in range(max(len(found), len(_PATTERN_PATTERN_HEADINGS))):
        expected = _PATTERN_PATTERN_HEADINGS[index] if index < len(_PATTERN_PATTERN_HEADINGS) else None
        actual = found[index] if index < len(found) else None
        if expected != actual:
            line = next((number for number, level, heading in headings
                         if level == 2 and heading == actual), 1)
            if expected is None:
                return [_pattern_pattern_finding(
                    line, 'no heading after the seventh', f'heading {actual}')]
            if actual is None:
                return [_pattern_pattern_finding(
                    line, f'heading {expected}', 'no heading')]
            return [_pattern_pattern_finding(
                line, f'heading {expected}', f'heading {actual}')]
    return []


def pattern_pattern_rules_match(path) -> list:
    """The page table and the PATTERN card list the same rules with the same level and check.

    Search: pattern rules table match, pattern card rules match, rule level and checked match.
    """
    spot = Path(path)
    if not _pattern_pattern_is_page(spot):
        return []
    root = _pattern_pattern_root(spot)
    module = _pattern_pattern_module_for(root, _pattern_pattern_entity(spot))
    if module is None:
        return []
    card = _pattern_pattern_card(module)
    if card is None:
        return [_pattern_pattern_finding(
            1, f'PATTERN card in {module.name}', 'no PATTERN card')]
    text, error = _pattern_pattern_text(spot)
    if error:
        return [_pattern_pattern_finding(1, 'a readable pattern page', f'error: {error}')]
    rows = _pattern_pattern_rule_rows(text)
    if not rows:
        return [_pattern_pattern_finding(
            1, 'a rules table in § 5', 'none')]
    card_rules = card.get('rules') or {}
    table = {row['rule']: row for row in rows}
    out = []
    for name, spec in card_rules.items():
        row = table.get(name)
        expected = f'rule {name} level {spec.get("level")} checked {spec.get("checked")}'
        if row is None:
            out.append(_pattern_pattern_finding(1, expected, 'no row in the table'))
            continue
        actual = f'level {row["level"]} checked {row["checked"]}'
        if row['level'] != spec.get('level') or row['checked'] != spec.get('checked'):
            out.append(_pattern_pattern_finding(row['line'], expected, actual))
    for row in rows:
        if row['rule'] not in card_rules:
            out.append(_pattern_pattern_finding(
                row['line'], f'no rule {row["rule"]} in the card',
                f'rule {row["rule"]} level {row["level"]} checked {row["checked"]}'))
    return out


def pattern_pattern_rule_why(path) -> list:
    """Every rule in the page table has a non-empty reason in the Why column.

    Search: pattern rule reason, Why column filled, rule without reason.
    """
    spot = Path(path)
    if not _pattern_pattern_is_page(spot):
        return []
    text, error = _pattern_pattern_text(spot)
    if error:
        return [_pattern_pattern_finding(1, 'a readable pattern page', f'error: {error}')]
    rows = _pattern_pattern_rule_rows(text)
    if not rows:
        return [_pattern_pattern_finding(1, 'a rules table in § 5', 'none')]
    out = []
    for row in rows:
        if row['why'].strip() in ('', '-', '--', '—'):
            out.append(_pattern_pattern_finding(
                row['line'], f'a reason in Why for rule {row["rule"]}', 'empty'))
    return out


def pattern_pattern_rule_test(path) -> list:
    """Every lint and live rule has a wrong and a right test beside its module.

    Search: pattern rule tests, wrong and right test for rule, missing rule test.
    """
    spot = Path(path)
    module = _pattern_pattern_module_from_path(spot)
    if module is None:
        return []
    card = _pattern_pattern_card(module)
    if card is None:
        return []
    test = module.parent / f'{module.stem}_test.py'
    if not test.is_file():
        return [_pattern_pattern_finding(
            1, f'test file {test.name} beside {module.name}', 'missing')]
    try:
        tree = ast.parse(test.read_text(encoding='utf-8'))
    except (OSError, SyntaxError) as err:
        return [_pattern_pattern_finding(
            1, f'a valid Python test file {test.name}', f'error: {err}')]
    names = {node.name for node in ast.walk(tree)
             if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))}
    out = []
    for name, spec in (card.get('rules') or {}).items():
        if spec.get('checked') not in ('lint', 'live'):
            continue
        missing = []
        if not any(one.startswith(f'test_{name}_wrong') for one in names):
            missing.append(f'test_{name}_wrong')
        if not any(one.startswith(f'test_{name}_right') for one in names):
            missing.append(f'test_{name}_right')
        if missing:
            out.append(_pattern_pattern_finding(
                1, f'tests {", ".join(missing)}', 'missing'))
    return out


def pattern_pattern_sample(path) -> list:
    """The sample from § 4 passes the pattern's own check.

    Search: pattern sample passes, check pattern sample, sample from the page.
    """
    spot = Path(path)
    if not _pattern_pattern_is_page(spot) or _pattern_pattern_entity(spot) == 'pattern':
        return []
    root = _pattern_pattern_root(spot)
    entity = _pattern_pattern_entity(spot)
    if _pattern_pattern_module_for(root, entity) is None:
        return []
    text, error = _pattern_pattern_text(spot)
    if error:
        return [_pattern_pattern_finding(1, 'a readable pattern page', f'error: {error}')]
    section = _pattern_pattern_section(text, 4)
    if section is None:
        return [_pattern_pattern_finding(1, 'a section 4 with a sample', 'no section 4')]
    heading_line, end_line = section
    blocks = _pattern_pattern_code_blocks(text.splitlines(), heading_line, end_line)
    files = []
    for block in blocks:
        file_path, content = _pattern_pattern_sample_file(block, entity)
        if file_path is None:
            continue
        candidate = Path(file_path)
        if candidate.is_absolute() or '..' in candidate.parts:
            return [_pattern_pattern_finding(
                heading_line, 'a relative sample path inside the repository', f'path {file_path}')]
        files.append((file_path, content))
    if not files:
        return [_pattern_pattern_finding(
            heading_line, 'sample files marked with file: in § 4', 'none')]
    with tempfile.TemporaryDirectory(prefix='pattern-lint-sample-') as tmp:
        temp = Path(tmp)
        for rel, content in files:
            target = temp / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(content, encoding='utf-8')
        report = _pattern_pattern_lint_report(temp)
    stops = [row for row in report.get('findings', []) if row.get('level') == 'stop']
    if stops:
        return [_pattern_pattern_finding(
            heading_line, 'sample passes its own check',
            f'{len(stops)} findings: {stops[0]["kind"]}: {stops[0]["what"]}')]
    return []


def pattern_pattern_owner(path) -> list:
    """Every rule of the page is implemented in the repository that owns the kind.

    Search: pattern owner, rule source in repository, public pattern private kind.
    """
    spot = Path(path)
    if not _pattern_pattern_is_page(spot):
        return []
    text, error = _pattern_pattern_text(spot)
    if error:
        return [_pattern_pattern_finding(1, 'a readable pattern page', f'error: {error}')]
    rows = _pattern_pattern_rule_rows(text)
    if not rows:
        return []
    root = _pattern_pattern_root(spot)
    source = _pattern_pattern_source(root)
    missing = [row['rule'] for row in rows
               if not re.search(r'[\'"]' + re.escape(row['rule']) + r'[\'"]', source)]
    if missing:
        return [_pattern_pattern_finding(
            1, 'rule names implemented in this repository',
            'no source for: ' + ', '.join(missing))]
    return []


def pattern_pattern_single(path) -> list:
    """One entity is announced by one pattern package.

    Search: pattern entity unique, duplicate pattern entity, one owner per entity.
    """
    spot = Path(path)
    if not _pattern_pattern_is_module(spot):
        return []
    card = _pattern_pattern_card(spot)
    if card is None:
        return []
    entity = card.get('entity') or _pattern_pattern_entity(spot)
    root = _pattern_pattern_root(spot)
    same = []
    for module in _pattern_pattern_modules(root):
        other = _pattern_pattern_card(module)
        if other is not None and other.get('entity') == entity:
            same.append(module)
    if len(same) > 1:
        rels = ', '.join(str(one.relative_to(root)) for one in same)
        return [_pattern_pattern_finding(
            1, f'one package announces {entity}', f'{len(same)} modules: {rels}')]
    return []


PATTERN = {
    'entity': 'pattern',
    'page': 'pattern',
    'match': pattern_pattern_match,
    'rules': {
        'pattern_pair': {
            'level': 'stop', 'checked': 'lint', 'run': pattern_pattern_pair},
        'pattern_sections': {
            'level': 'stop', 'checked': 'lint', 'run': pattern_pattern_sections},
        'pattern_rules_match': {
            'level': 'stop', 'checked': 'lint', 'run': pattern_pattern_rules_match},
        'pattern_rule_why': {
            'level': 'stop', 'checked': 'lint', 'run': pattern_pattern_rule_why},
        'pattern_rule_test': {
            'level': 'stop', 'checked': 'lint', 'run': pattern_pattern_rule_test},
        'pattern_sample': {
            'level': 'stop', 'checked': 'live', 'run': pattern_pattern_sample},
        'pattern_owner': {
            'level': 'stop', 'checked': 'lint', 'run': pattern_pattern_owner},
        'pattern_single': {
            'level': 'stop', 'checked': 'lint', 'run': pattern_pattern_single},
        'pattern_worth': {
            'level': 'look', 'checked': 'reader'},
    },
}


def _pattern_pattern_text(path) -> tuple:
    from clacoto.pattern_.pattern_lint import _pattern_lint_read_text
    return _pattern_lint_read_text(path)


def _pattern_pattern_root(path) -> Path:
    from clacoto.pattern_.pattern_lint import _pattern_lint_repo_root
    return _pattern_lint_repo_root(path)


def _pattern_pattern_finding(line, expected, found, file=None) -> dict:
    from clacoto.pattern_.pattern_lint import _pattern_lint_finding
    row = _pattern_lint_finding(line, expected, found)
    if file is not None:
        row['file'] = file
    return row


def _pattern_pattern_is_page(path) -> bool:
    spot = Path(path)
    return spot.parent.name == 'rule' and spot.parent.parent.name == 'docs'


def _pattern_pattern_is_module(path) -> bool:
    spot = Path(path)
    if spot.parent.name != 'pattern_' or spot.name == 'pattern_lint.py':
        return False
    return bool(re.match(r'^pattern_[a-z][a-z0-9]*\.py$', spot.name))


def _pattern_pattern_entity(path) -> str:
    stem = Path(path).stem
    return 'pattern' if stem == 'pattern' else stem.removeprefix('pattern_')


def _pattern_pattern_page_name(entity: str) -> str:
    return 'pattern.md' if entity == 'pattern' else f'pattern_{entity}.md'


def _pattern_pattern_module_for(root, entity: str):
    for path in _pattern_pattern_files(root):
        if path.name == f'pattern_{entity}.py' and path.parent.name == 'pattern_':
            return path
    return None


def _pattern_pattern_modules(root) -> list:
    out = []
    for path in _pattern_pattern_files(root):
        if path.parent.name != 'pattern_' or path.name == 'pattern_lint.py':
            continue
        if re.match(r'^pattern_[a-z][a-z0-9]*\.py$', path.name):
            out.append(path)
    return out


def _pattern_pattern_files(root) -> list:
    from clacoto.pattern_.pattern_lint import _pattern_lint_files
    return _pattern_lint_files(Path(root))


def _pattern_pattern_module_from_path(path):
    spot = Path(path)
    if _pattern_pattern_is_module(spot):
        return spot
    if _pattern_pattern_is_page(spot):
        return _pattern_pattern_module_for(
            _pattern_pattern_root(spot), _pattern_pattern_entity(spot))
    return None


def _pattern_pattern_card(path):
    try:
        tree = ast.parse(Path(path).read_text(encoding='utf-8'))
    except (OSError, SyntaxError):
        return None
    for node in tree.body:
        if not isinstance(node, ast.Assign):
            continue
        if not any(isinstance(target, ast.Name) and target.id == 'PATTERN'
                   for target in node.targets):
            continue
        if not isinstance(node.value, ast.Dict):
            return None
        card = {}
        for key, value in zip(node.value.keys, node.value.values):
            if not (isinstance(key, ast.Constant) and isinstance(key.value, str)):
                continue
            if key.value == 'rules' and isinstance(value, ast.Dict):
                rules = {}
                for rule_key, rule_value in zip(value.keys, value.values):
                    if not (isinstance(rule_key, ast.Constant)
                            and isinstance(rule_key.value, str)
                            and isinstance(rule_value, ast.Dict)):
                        continue
                    fields = {}
                    for field_key, field_value in zip(rule_value.keys, rule_value.values):
                        if not (isinstance(field_key, ast.Constant)
                                and isinstance(field_key.value, str)):
                            continue
                        try:
                            fields[field_key.value] = ast.literal_eval(field_value)
                        except (ValueError, SyntaxError):
                            continue
                    rules[rule_key.value] = fields
                card['rules'] = rules
            else:
                try:
                    card[key.value] = ast.literal_eval(value)
                except (ValueError, SyntaxError):
                    continue
        return card
    return None


def _pattern_pattern_headings(text: str) -> list:
    out = []
    fence = None
    for number, line in enumerate(text.splitlines(), 1):
        stripped = line.lstrip()
        if fence is None:
            match = re.match(r'^(`{3,}|~{3,})', stripped)
            if match:
                fence = match.group(1)
                continue
            heading = re.match(r'^(#{1,6})\s+(.*?)\s*$', line)
            if heading:
                out.append((number, len(heading.group(1)), heading.group(0).strip()))
        else:
            if stripped.startswith(fence[0] * len(fence)) and stripped.strip().strip(fence[0]) == '':
                fence = None
    return out


def _pattern_pattern_section(text: str, number: int):
    headings = _pattern_pattern_headings(text)
    for index, (line, level, heading) in enumerate(headings):
        if level != 2:
            continue
        title = heading.removeprefix('## ').strip()
        if not (title.startswith(f'{number}.') or title.startswith(f'{number} ')):
            continue
        end = len(text.splitlines())
        for later_line, later_level, _later_heading in headings[index + 1:]:
            if later_level == 2:
                end = later_line - 1
                break
        return line, end
    return None


def _pattern_pattern_code_blocks(lines: list, start: int, end: int) -> list:
    out = []
    index = start
    while index <= end:
        line = lines[index - 1]
        match = re.match(r'^\s*(`{3,}|~{3,})(.*)$', line)
        if not match:
            index += 1
            continue
        fence = match.group(1)
        info = match.group(2).strip()
        content = []
        first = index
        index += 1
        while index <= end:
            current = lines[index - 1]
            if current.lstrip().startswith(fence[0] * len(fence)) and current.strip().strip(fence[0]) == '':
                index += 1
                break
            content.append(current)
            index += 1
        out.append({'line': first, 'info': info, 'content': '\n'.join(content)})
    return out


def _pattern_pattern_sample_file(block: dict, entity: str) -> tuple:
    lines = block['content'].splitlines()
    marker = None
    if lines:
        found = re.match(r'^\s*(?:#|//)\s*file:\s*(\S+)\s*$', lines[0])
        if found is None:
            found = re.match(r'^\s*<!--\s*file:\s*(\S+)\s*-->\s*$', lines[0])
        if found:
            marker = found.group(1)
    if marker:
        content = '\n'.join(lines[1:])
        return marker, content
    if entity == 'skill' and block['info'].lower() in ('markdown', 'md', 'yaml', ''):
        name = 'sample'
        for line in lines:
            found = re.match(r'^name:\s*(\S+)\s*$', line.strip())
            if found:
                name = found.group(1).strip('"\'')
                break
        return f'skills/{name}/SKILL.md', block['content']
    if entity == 'plugin' and block['info'].lower() == 'json' and '"name"' in block['content']:
        return '.claude-plugin/plugin.json', block['content']
    return None, block['content']


def _pattern_pattern_rule_rows(text: str) -> list:
    tables = []
    current = None
    for number, line in enumerate(text.splitlines(), 1):
        stripped = line.strip()
        if not stripped.startswith('|'):
            if current is not None:
                tables.append(current)
                current = None
            continue
        cells = [cell.strip() for cell in stripped.strip('|').split('|')]
        if current is None:
            lowered = [cell.lower() for cell in cells]
            if ('rule' in lowered and 'level' in lowered and 'checked' in lowered
                    and 'why' in lowered):
                current = []
            continue
        if all(set(cell) <= set('-: ') for cell in cells):
            continue
        if len(cells) < 5:
            continue
        rule = cells[0].strip('`').strip()
        if not rule:
            continue
        current.append({
            'line': number,
            'rule': rule,
            'level': cells[1],
            'checked': cells[2],
            'what': cells[3],
            'why': cells[4],
        })
    if current is not None:
        tables.append(current)
    return max(tables, key=len) if tables else []


def _pattern_pattern_source(root) -> str:
    chunks = []
    for path in _pattern_pattern_files(root):
        if path.suffix != '.py':
            continue
        if path.name.endswith('_test.py') or path.name.startswith('test_') or path.name == 'conftest.py':
            continue
        try:
            chunks.append(path.read_text(encoding='utf-8'))
        except OSError:
            continue
    return '\n'.join(chunks)


def _pattern_pattern_lint_report(root) -> dict:
    from clacoto.pattern_.pattern_lint import pattern_lint_report
    return pattern_lint_report(root, live=False)
