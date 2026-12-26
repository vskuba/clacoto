"""Shared findings, versions and module lookups for every release rule.

Search: release rule base, lint finding, version key, module file lookup.
Documentation: deploy_lint
"""
from packaging.version import InvalidVersion, Version
from pathlib import Path
import ast
import tomllib

def _lint_finding(file, fact, fix):
    return {'file': str(file), 'fact': str(fact), 'fix': str(fix)}

def _lint_unique_findings(found):
    seen, out = set(), []
    for one in found:
        key = (one.get('file'), one.get('fact'), one.get('fix'))
        if key not in seen:
            seen.add(key)
            out.append(one)
    return out

def _lint_relative(root, path):
    try:
        return str(Path(path).relative_to(root))
    except ValueError:
        return str(path)

def _lint_version_key(text):
    try:
        return Version(str(text or '').strip())
    except InvalidVersion:
        return None

def _lint_versions_equal(left, right):
    first, second = _lint_version_key(left), _lint_version_key(right)
    if first is None or second is None:
        return str(left or '').strip() == str(right or '').strip()
    return first == second

def _lint_prune_source(path):
    name = Path(path).name
    return name in ('docs', 'tests') or name.endswith('.egg-info')

def _lint_pyproject(root, relative):
    try:
        data = tomllib.loads((Path(root) / relative).read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}

def _lint_module_candidates(base, module):
    """Candidate module paths from the defaults, package-dir and packages.find.where."""
    base = Path(base)
    parts = [one for one in str(module or '').split('.') if one]
    if not parts:
        return []
    roots = [base / 'src', base]
    data = _lint_pyproject(base, 'pyproject.toml')
    tool = data.get('tool') if isinstance(data.get('tool'), dict) else {}
    setuptools = tool.get('setuptools') if isinstance(tool.get('setuptools'), dict) else {}
    candidates = []
    package_dir = setuptools.get('package-dir')
    if isinstance(package_dir, dict):
        for key, value in package_dir.items():
            if not isinstance(value, str) or not value:
                continue
            key_text = str(key or '').strip('.')
            key_parts = key_text.split('.') if key_text else []
            if key_parts and parts[:len(key_parts)] != key_parts:
                continue
            rest = parts[len(key_parts):]
            if rest:
                candidates.append(base / value / Path(*rest))
            elif key_parts:
                candidates.append(base / value)
    packages = setuptools.get('packages')
    find = packages.get('find') if isinstance(packages, dict) else None
    where = find.get('where') if isinstance(find, dict) else None
    if isinstance(where, str):
        where = [where]
    for one in where or []:
        if isinstance(one, str) and one:
            roots.append(base / one)
    for root in roots:
        candidates.append(root.joinpath(*parts))
    return candidates

def _lint_module_file(base, module):
    """The file a dotted module name lives at under the declared package roots, or None."""
    for candidate in _lint_module_candidates(base, module):
        module_file = candidate.with_suffix('.py')
        if module_file.is_file():
            return module_file
        package_file = candidate / '__init__.py'
        if package_file.is_file():
            return package_file
    return None

def _lint_attr_defined(path, attr):
    """Whether the module file defines `attr` at top level (assign, def, class, import)."""
    try:
        tree = ast.parse(Path(path).read_text(encoding='utf-8'), filename=str(path))
    except (OSError, SyntaxError):
        return False
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) \
                and node.name == attr:
            return True
        if isinstance(node, ast.Assign):
            if any(isinstance(target, ast.Name) and target.id == attr
                   for target in node.targets):
                return True
        if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name) \
                and node.target.id == attr:
            return True
        if isinstance(node, ast.Import):
            if any((alias.asname or alias.name.split('.')[0]) == attr for alias in node.names):
                return True
        if isinstance(node, ast.ImportFrom):
            if any(alias.asname or alias.name == attr for alias in node.names):
                return True
    return False

def _lint_registration_level(path, attr):
    """The `min_api_level` literal of the registration dict assigned to `attr`, or None."""
    try:
        tree = ast.parse(Path(path).read_text(encoding='utf-8'), filename=str(path))
    except (OSError, SyntaxError):
        return None
    for node in tree.body:
        if not isinstance(node, ast.Assign):
            continue
        if not any(isinstance(target, ast.Name) and target.id == attr
                   for target in node.targets):
            continue
        try:
            value = ast.literal_eval(node.value)
        except (ValueError, SyntaxError):
            return None
        if isinstance(value, dict) and isinstance(value.get('min_api_level'), int) \
                and not isinstance(value.get('min_api_level'), bool):
            return value['min_api_level']
        return None
    return None
