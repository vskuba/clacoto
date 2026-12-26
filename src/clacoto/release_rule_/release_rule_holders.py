"""The rule_holders_exist release rule: one specification, findings when it does not hold.

Search: rule_holders_exist rule, deploy lint rule_holders_exist, release rule rule_holders_exist.
Documentation: deploy_lint
"""
from pathlib import Path
import ast
import re
from clacoto.release_rule_.release_rule_base import _lint_finding

DEPLOY_LINT_RULE_PAGES = (
    'docs/rule/deploy.md',
    'docs/rule/deploy_env.md',
    'docs/guide/deploy_ship.md',
)

DEPLOY_LINT_SHIP_STEPS = (
    'integrate', 'push', 'pattern_lock', 'lock', 'release_list', 'build', 'check', 'switch', 'restart',
    'live_check', 'publish', 'rollback', 'pins', 'bump', 'data_dir',
)

def release_rule_holders(context):
    """Every rule page row has an id and an existing holder; no deploy_lint rule is unnamed.
    Search: release_rule_holders release rule, deploy lint release_rule_holders.
    """
    root = context['repo']
    pages = [root / relative for relative in DEPLOY_LINT_RULE_PAGES
             if (root / relative).is_file()]
    if not any(relative in ('docs/rule/deploy.md', 'docs/rule/deploy_env.md')
               for relative in DEPLOY_LINT_RULE_PAGES
               if (root / relative).is_file()):
        return []
    from clacoto.deploy_.deploy_lint import _DEPLOY_LINT_RULES
    lint_rules = {name for name, *_ in _DEPLOY_LINT_RULES}
    found = []
    seen = {}
    named_lint = set()
    tables = 0
    for path in pages:
        relative = path.relative_to(root).as_posix()
        rows, table_count = _lint_rule_table_rows(path)
        tables += table_count
        if not table_count:
            found.append(_lint_finding(
                relative, 'the rule page has no id/rule/holder table',
                'give every rule a row with id, rule and holder'))
            continue
        for line_no, cells in rows:
            if len(cells) != 3:
                found.append(_lint_finding(
                    f'{relative}:{line_no}',
                    f'rule row has {len(cells)} cells, expected id, rule and holder',
                    'write one rule id, its rule and one holder in the row'))
                continue
            rule_id, rule_text, holder = cells
            if not rule_id:
                found.append(_lint_finding(
                    f'{relative}:{line_no}', 'rule row has no id',
                    'give the rule a short stable id'))
                continue
            if not rule_text:
                found.append(_lint_finding(
                    f'{relative}:{line_no}', f"rule {rule_id!r} has no rule text",
                    'state the rule this id names'))
            if not holder:
                found.append(_lint_finding(
                    f'{relative}:{line_no}', f"rule {rule_id!r} has no holder",
                    'name the check or write by hand: <reason>'))
                continue
            if rule_id in seen:
                first = seen[rule_id]
                found.append(_lint_finding(
                    f'{relative}:{line_no}',
                    f'rule id {rule_id!r} is already used at {first}',
                    'give each rule one id and one holder'))
            else:
                seen[rule_id] = f'{relative}:{line_no}'
            error, lint_name = _lint_rule_holder_error(root, holder, lint_rules)
            if error:
                found.append(_lint_finding(
                    f'{relative}:{line_no}',
                    f"rule {rule_id!r} has holder {holder!r}: {error}",
                    'name an existing deploy_lint rule, deploy_ship step, test path::name, '
                    'or by hand: <reason>'))
            if lint_name:
                named_lint.add(lint_name)
    if tables:
        for name in sorted(lint_rules - named_lint):
            found.append(_lint_finding(
                'docs/rule/deploy.md',
                f'deploy_lint rule {name!r} is named by no rule holder',
                f'add a rule row whose holder names deploy_lint:{name}'))
    return found

def _lint_rule_table_rows(path):
    """`(line number, cells)` for every row of an id/rule/holder table; fences are skipped."""
    try:
        lines = Path(path).read_text(encoding='utf-8').splitlines()
    except OSError:
        return [], 0
    rows = []
    tables = 0
    in_fence = False
    index = 0
    while index < len(lines):
        line = lines[index]
        stripped = line.strip()
        if stripped.startswith('```'):
            in_fence = not in_fence
            index += 1
            continue
        if in_fence or not stripped.startswith('|'):
            index += 1
            continue
        header = _lint_table_cells(stripped)
        if tuple(header) != ('id', 'rule', 'holder'):
            index += 1
            continue
        tables += 1
        index += 1
        while index < len(lines) and lines[index].strip().startswith('|'):
            cells = _lint_table_cells(lines[index].strip())
            if cells and all(re.fullmatch(r':?-{3,}:?', cell) for cell in cells if cell):
                index += 1
                continue
            rows.append((index + 1, cells))
            index += 1
    return rows, tables

def _lint_table_cells(line):
    parts = line.strip().strip('|').split('|')
    return [part.strip().strip('`').strip() for part in parts]

def _lint_rule_holder_error(root, holder, lint_rules):
    """The error and the named lint rule (or empty) for one holder cell."""
    text = str(holder or '').strip()
    if text.startswith('by hand:'):
        reason = text[len('by hand:'):].strip()
        return ('' if reason else 'by hand has no reason'), ''
    for prefix, kind in (('deploy_lint:', 'lint'), ('lint:', 'lint'),
                         ('deploy_ship:', 'step'), ('step:', 'step'),
                         ('test:', 'test')):
        if not text.startswith(prefix):
            continue
        name = text[len(prefix):].strip()
        if kind == 'lint':
            if name not in lint_rules:
                return f'{name!r} is not a deploy_lint rule', ''
            return '', name
        if kind == 'step':
            if name not in DEPLOY_LINT_SHIP_STEPS:
                return f'{name!r} is not a deploy_ship step', ''
            return '', ''
        text = name
        break
    if '::' in text:
        relative, _, name = text.partition('::')
        path = root / relative
        if not relative or not path.is_file():
            return f'test file {relative!r} does not exist', ''
        if not name:
            return 'test holder has no test name', ''
        try:
            tree = ast.parse(path.read_text(encoding='utf-8'), filename=str(path))
        except (OSError, SyntaxError) as bad:
            return f'test file {relative!r} cannot be read: {bad}', ''
        if not any(isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
                   and node.name == name for node in tree.body):
            return f'{relative} has no top-level test {name!r}', ''
        return '', ''
    if text in lint_rules:
        return '', text
    if text in DEPLOY_LINT_SHIP_STEPS:
        return '', ''
    return 'not a deploy_lint rule, deploy_ship step, test path::name or by hand reason', ''
