"""Check 6: a stub has the real function's signature.

Search: stub signature, monkeypatch setattr signature, mock patch new mismatch
Documentation: tests_proof

In the changed test files a function given to `monkeypatch.setattr`,
`mock.patch(..., new=)`, `side_effect` or assigned over a module attribute is
checked against the real function read from the syntax tree of the real
module. The fault is a call the code under test makes in the patched module
that the stub accepts and the real signature refuses, or a stub of a name
that does not exist. Parameter names and defaults alone are no fault: a stub
`lambda p, **k` for `def read(path, mode)` is no lie when it is called by
position. A call with `*args`/`**kwargs` that cannot be bound is no finding
each, just one closing count. An async stub for a normal function or the
reverse is a fault.
"""
import ast
import json
import subprocess
import sys
from pathlib import Path

import clacoto_tools.tests_.tests_proof_lang_python as lang_python

_SKIP_PARTS = {'.git', '__pycache__', '.pytest_cache', '.venv', 'node_modules',
               '.mypy_cache'}
_ROOT_NAMES = ('', 'src', 'clacoto-tools', 'hooks', 'scripts', 'tests')


def tests_proof_stub_run(ctx: dict) -> list:
    """Run the stub-signature check over the changed test files.

    Search: run stub check, compare test stubs with real signatures
    Args:
        ctx: `{'repo', 'base', 'head', 'command'}` for the change.
    """
    repo, base, head, command = ctx['repo'], ctx['base'], ctx['head'], ctx['command']
    files = lang_python.tests_proof_lang_python_tests_changed_files(repo, base, head)
    if not files:
        return []
    sites = []
    for path in files:
        source = lang_python.tests_proof_lang_python_file_text(repo, head, path)
        if not source:
            continue
        try:
            tree = ast.parse(source)
        except SyntaxError:
            continue
        imports = _import_map(tree, path)
        for site in _stub_sites(tree):
            site['file'] = path
            site['imports'] = imports
            site['tree'] = tree
            site['source'] = source
            sites.append(site)
    if not sites:
        return []
    index = _module_index(repo)
    names = set()
    external_needs_calls = False
    for site in sites:
        name, module, _ = _external_of(site, repo, index)
        if not name:
            continue
        names.add(name)
        if module is None:
            external_needs_calls = True
    external = _resolve_external(sorted(names), repo)
    external_calls = _external_call_index(repo, index) if external_needs_calls else {}
    findings = []
    unbound = 0
    for site in sites:
        site_findings, site_unbound = _check_site(
            site, repo, index, external, external_calls)
        findings.extend(site_findings)
        unbound += site_unbound
    for name in sorted(names):
        # A builtin without a signature stays cannot_tell, but one line
        # per name, not one per place that stubs it.
        result = external.get(name, {})
        if result.get('status') == 'cannot_tell':
            findings.append({
                'check': 'stub',
                'kind': 'cannot_tell',
                'file': '',
                'line': 0,
                'message': f"cannot tell the signature of {name}: "
                           f"{result.get('reason', '')}",
            })
    if unbound:
        # Calls with *args/**kwargs cannot be bound: not a finding each,
        # one closing line for the whole run.
        findings.append({
            'check': 'stub',
            'kind': 'unbound_calls',
            'file': '',
            'line': 0,
            'message': f'{unbound} stub call(s) with *args/**kwargs could not be bound',
        })
    findings.sort(key=lambda item: (item['file'], item['line'] or 0, item['kind'],
                                    item['message']))
    return findings


def _import_map(tree, path: str) -> dict:
    """Module aliases and from-imported symbols of one test file.

    Search: imports in a test file, resolve module and symbol imports
    """
    modules = {}
    symbols = {}
    package = Path(path).parent.parts
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.asname:
                    modules[alias.asname] = alias.name
                else:
                    root = alias.name.split('.')[0]
                    modules[root] = root
        elif isinstance(node, ast.ImportFrom):
            module = node.module or ''
            if node.level:
                keep = list(package)
                if node.level > 1:
                    keep = keep[:-(node.level - 1)] if node.level - 1 <= len(keep) else []
                module = '.'.join([part for part in keep + ([module] if module else []) if part])
            for alias in node.names:
                local = alias.asname or alias.name
                if node.module:
                    symbols[local] = (module, alias.name)
                else:
                    modules[local] = (f'{module}.{alias.name}'.lstrip('.'))
    return {'modules': modules, 'symbols': symbols}


def _stub_sites(tree) -> list:
    """Calls and assignments that give a stub function to a real target.

    Search: find monkeypatch setattr and mock patch stubs, module attribute stubs
    """
    sites = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            sites.extend(_call_sites(node))
        elif isinstance(node, (ast.Assign, ast.AnnAssign)):
            sites.extend(_assign_sites(node))
    return sites


def _call_sites(call) -> list:
    """Stub sites from one call: setattr, patch and patch.object.

    Search: monkeypatch setattr call, mock patch new or side_effect
    """
    dotted = _dotted(call.func)
    parts = dotted.split('.') if dotted else []
    sites = []
    if parts and parts[-1] == 'setattr':
        parsed = _setattr_site(call)
        if parsed is None:
            return []
        target, stub = parsed
        if _looks_function_stub(stub):
            sites.append({'target': target, 'stub': stub, 'line': call.lineno,
                          'label': _site_label(target, 'setattr')})
        return sites
    if len(parts) >= 2 and parts[-2:] == ['patch', 'object']:
        target = _patch_object_target(call)
        if target is None:
            return []
        for stub in _patch_stubs(call, skip_positional=2):
            if _looks_function_stub(stub):
                sites.append({'target': target, 'stub': stub,
                              'line': call.lineno,
                              'label': _site_label(target, 'patch.object')})
        return sites
    if parts and parts[-1] == 'patch':
        target = ''
        if call.args and isinstance(call.args[0], ast.Constant) \
                and isinstance(call.args[0].value, str):
            target = call.args[0].value
        if not target:
            return []
        for stub in _patch_stubs(call, skip_positional=1):
            if _looks_function_stub(stub):
                sites.append({'target': target, 'stub': stub,
                              'line': call.lineno,
                              'label': _site_label(target, 'patch')})
    return sites


def _setattr_site(call):
    """Target and stub expression of a setattr call, positional or keyword.

    Search: setattr target and value, monkeypatch setattr keyword value
    """
    args = list(call.args)
    keywords = {keyword.arg: keyword.value for keyword in call.keywords
                if keyword.arg}
    if args and isinstance(args[0], ast.Constant) and isinstance(args[0].value, str):
        target = args[0].value
        stub = args[1] if len(args) >= 2 else keywords.get('value')
    else:
        object_expr = args[0] if args else keywords.get('target')
        name = args[1] if len(args) >= 2 else keywords.get('name')
        stub = args[2] if len(args) >= 3 else keywords.get('value')
        if object_expr is None or not (isinstance(name, ast.Constant)
                                       and isinstance(name.value, str)):
            return None
        target = {'object': object_expr, 'name': name.value}
    if stub is None:
        return None
    return target, stub


def _patch_object_target(call):
    """Target expression and name of a patch.object call.

    Search: patch.object target, patched attribute of an object
    """
    if len(call.args) >= 2 and isinstance(call.args[1], ast.Constant) \
            and isinstance(call.args[1].value, str):
        return {'object': call.args[0], 'name': call.args[1].value}
    return None


def _patch_stubs(call, skip_positional: int) -> list:
    """Function stubs given to patch as new= or side_effect=.

    Search: new and side_effect arguments of patch, patched stub function
    """
    stubs = []
    keywords = {keyword.arg: keyword.value for keyword in call.keywords
                if keyword.arg}
    for arg_name in ('new', 'side_effect'):
        if arg_name in keywords:
            stubs.append(keywords[arg_name])
    if 'new' not in keywords and len(call.args) > skip_positional:
        stubs.append(call.args[skip_positional])
    return stubs


def _assign_sites(node) -> list:
    """Stub sites from assignment over a module attribute.

    Search: module attribute assigned a lambda, stub assigned on a module
    """
    targets = node.targets if isinstance(node, ast.Assign) else [node.target]
    if node.value is None or not _looks_function_stub(node.value):
        return []
    sites = []
    for target in targets:
        if not isinstance(target, ast.Attribute):
            continue
        sites.append({'target': {'object': target.value, 'name': target.attr},
                      'stub': node.value, 'line': node.lineno,
                      'label': _dotted(target)})
    return sites


def _looks_function_stub(expr) -> bool:
    """Whether an expression may be a function stub.

    Search: is a stub a function, lambda or function reference
    """
    if isinstance(expr, (ast.Lambda, ast.FunctionDef, ast.AsyncFunctionDef)):
        return True
    if isinstance(expr, ast.Name):
        return True
    if isinstance(expr, ast.Attribute):
        return True
    return False


def _site_label(target, kind: str) -> str:
    """Readable target label for a stub site.

    Search: label of a stub target, target name in a finding
    """
    if isinstance(target, dict):
        name = _dotted(target['object'])
        return f'{name}.{target["name"]}' if name else target['name']
    return str(target)


def _module_index(repo) -> dict:
    """Dotted module name to repo-relative file path, from the checkout.

    Search: module names in a repository, map module to file path
    """
    root = Path(repo)
    index = {}
    for root_name in _ROOT_NAMES:
        base = root / root_name if root_name else root
        if not base.exists():
            continue
        for path in sorted(base.rglob('*.py')):
            relative = path.relative_to(root)
            if any(part in _SKIP_PARTS for part in relative.parts):
                continue
            relative_to_base = path.relative_to(base)
            parts = list(relative_to_base.with_suffix('').parts)
            if parts and parts[-1] == '__init__':
                parts = parts[:-1]
            if not parts or not all(part.isidentifier() for part in parts):
                continue
            index.setdefault('.'.join(parts), relative.as_posix())
    return index


def _expand_dotted(expr, imports: dict) -> str:
    """Dotted expression with imported module/symbol aliases expanded.

    Search: expand import aliases in a target, resolve target dotted name
    """
    raw = _dotted(expr)
    if not raw:
        return ''
    parts = raw.split('.')
    base = parts[0]
    rest = parts[1:]
    if base in imports['modules']:
        expanded = imports['modules'][base].split('.')
    elif base in imports['symbols']:
        module, symbol = imports['symbols'][base]
        expanded = [part for part in module.split('.') if part] + [symbol]
    else:
        return ''
    return '.'.join(expanded + rest)


def _target_parts(target, imports: dict) -> str:
    """Dotted target string from a site target or its object expression.

    Search: target dotted string, stub target for resolution
    """
    if isinstance(target, str):
        return target
    expanded = _expand_dotted(target['object'], imports)
    if not expanded:
        return ''
    return f'{expanded}.{target["name"]}'


def _resolve_module_target(dotted: str, index: dict):
    """Split a dotted target into a module and its attribute path.

    Search: resolve module and attribute, longest module prefix of a target
    """
    parts = dotted.split('.')
    for length in range(len(parts), 0, -1):
        module = '.'.join(parts[:length])
        if module in index:
            return module, parts[length:]
    return None, []


def _check_site(site: dict, repo, index: dict, external: dict = None,
                external_calls: dict = None) -> tuple:
    """Compare one stub with the real function and return findings and unbound.

    Search: check one stub, stub signature versus real function
    """
    label = site['label']
    target_string = _target_parts(site['target'], site['imports'])
    if not target_string:
        return [], 0
    name, external_module, external_attrs = _external_of(site, repo, index)
    if name:
        return _check_external_site(
            site, repo, index, label, name, external_module, external_attrs,
            external or {}, external_calls or {})
    module, attrs = _resolve_module_target(target_string, index)
    if module is None:
        return [_finding(site, 'cannot_tell',
                         f'cannot resolve the real module of {label}')], 0
    if not attrs:
        return [], 0
    node, status = _resolve_target(repo, index, module, attrs, set())
    if status == 'unknown':
        return [_finding(site, 'cannot_tell',
                         f'cannot resolve the real function of {label}')], 0
    if status == 'module':
        return [], 0
    if status == 'missing' or node is None:
        return [_finding(site, 'missing_target',
                         f'stub target does not exist in the real module: {label}')], 0
    if isinstance(node, ast.ClassDef):
        init = _class_init(node)
        if init is None:
            return [], 0
        real_sig = _signature(init, drop_first=True)
    elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
        real_sig = _signature(node)
    else:
        return [], 0
    calls = _module_calls(repo, index, module, attrs)
    return _compare_site(site, repo, index, real_sig, calls)


def _external_of(site: dict, repo, index: dict) -> tuple:
    """External dotted name a site targets, with repo module and attrs when known.

    Search: external target of a stub, standard library or installed module
    """
    target_string = _target_parts(site['target'], site['imports'])
    if not target_string:
        return '', None, []
    module, attrs = _resolve_module_target(target_string, index)
    if module is None:
        return target_string, None, []
    if not attrs:
        return '', None, []
    node, status = _resolve_target(repo, index, module, attrs, set())
    if status == 'external':
        return node, module, attrs
    return '', None, []


def _check_external_site(site: dict, repo, index: dict, label: str, name: str,
                         module, attrs: list, external: dict,
                         external_calls: dict) -> tuple:
    """Compare a stub with a real function resolved in a child process.

    Search: check stub against standard library signature, installed package signature
    """
    result = external.get(name)
    if not result or result.get('status') == 'unimportable':
        return [_finding(site, 'cannot_tell',
                         f'cannot resolve the real function of {label}')], 0
    if result.get('status') == 'missing':
        return [_finding(site, 'missing_target',
                         f'stub target does not exist in the real module: {label}')], 0
    if result.get('status') in ('module', 'cannot_tell'):
        return [], 0
    real_sig = dict(result.get('signature', {}))
    real_sig['async'] = bool(result.get('async'))
    if module is None:
        calls = external_calls.get(name, [])
    else:
        calls = _module_calls(repo, index, module, attrs)
    return _compare_site(site, repo, index, real_sig, calls)


def _compare_site(site: dict, repo, index: dict, real_sig: dict, calls: list) -> tuple:
    """Async and call-site findings for a stub against a resolved signature.

    Search: compare stub signature with resolved real signature
    """
    stub, drop_first = _stub_function(site['stub'], site, repo, index)
    if stub is None:
        return [], 0
    if not isinstance(stub, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
        return [], 0
    stub_sig = _signature(stub, drop_first=drop_first)
    findings = []
    if stub_sig['async'] != real_sig['async']:
        findings.append(_finding(
            site, 'async_mismatch',
            f'{site["label"]}: {"async" if stub_sig["async"] else "normal"} stub for '
            f'{"async" if real_sig["async"] else "normal"} function'))
    bound, unbound = _call_bindings(site, calls, real_sig, stub_sig)
    findings.extend(bound)
    return findings, unbound


def _module_calls(repo, index: dict, module: str, attrs: list) -> list:
    """Call sites of the patched name in the module that holds it.

    Search: call sites in the patched module, calls of the patched name
    """
    name = attrs[-1]
    source = _read_module(repo, index[module])
    if source is None:
        return []
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return []
    return [(index[module], call) for call in ast.walk(tree)
            if isinstance(call, ast.Call) and _is_name_call(call.func, name)]


def _external_call_index(repo, index: dict) -> dict:
    """Calls in the repository keyed by the expanded dotted function name.

    Search: calls of an external module, find call sites by dotted name
    """
    calls = {}
    for path in sorted(set(index.values())):
        source = _read_module(repo, path)
        if source is None:
            continue
        try:
            tree = ast.parse(source)
        except SyntaxError:
            continue
        imports = _import_map(tree, path)
        for call in ast.walk(tree):
            if not isinstance(call, ast.Call):
                continue
            dotted = _expand_dotted(call.func, imports)
            if dotted:
                calls.setdefault(dotted, []).append((path, call))
    return calls


def _call_bindings(site: dict, calls: list, real_sig: dict, stub_sig: dict) -> tuple:
    """Findings for call sites of the patched name, bound to both signatures.

    Search: bind call sites to stub and real signatures, call the stub accepts and real refuses
    """
    findings = []
    unbound = 0
    for path, call in calls:
        stub_result = _bind(stub_sig, call)
        real_result = _bind(real_sig, call)
        if stub_result == 'unbound' or real_result == 'unbound':
            unbound += 1
            continue
        if stub_result is True and real_result is not True:
            findings.append(_finding(
                site, 'call_refused',
                f'{site["label"]}: call at {path}:{call.lineno} binds to the '
                f'stub but not to the real function ({real_result[1]})'))
    return findings, unbound


def _is_name_call(func, name: str) -> bool:
    """Whether a call expression calls the patched name by name or attribute.

    Search: call site of patched name, Name or Attribute call match
    """
    if isinstance(func, ast.Name):
        return func.id == name
    if isinstance(func, ast.Attribute):
        return func.attr == name
    return False


def _read_module(repo, path: str):
    """Read the real module source, or None when it is absent.

    Search: read a module file, source of the real module
    """
    try:
        return (Path(repo) / path).read_text(encoding='utf-8')
    except (OSError, UnicodeDecodeError):
        return None


def _resolve_target(repo, index, module: str, attrs: list, seen: set):
    """Function node at an attribute path, following module re-exports.

    Search: resolve an imported target, real function through module imports
    """
    if not attrs:
        return None, 'module'
    if not module:
        return None, 'unknown'
    if module not in index:
        return '.'.join([module] + list(attrs)), 'external'
    if module in seen:
        return None, 'unknown'
    seen = set(seen)
    seen.add(module)
    source = _read_module(repo, index[module])
    if source is None:
        return None, 'unknown'
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return None, 'unknown'
    return _resolve_attrs(repo, index, module, tree.body, attrs, seen)


def _resolve_external(names: list, repo) -> dict:
    """Signatures of standard-library or installed names, read in a child process.

    Search: inspect.signature of an imported name, resolve stdlib function signature
    """
    if not names:
        return {}
    try:
        proc = subprocess.run(
            [sys.executable, '-c', _EXTERNAL_SCRIPT, json.dumps(names)],
            cwd=str(repo), capture_output=True, text=True, timeout=120)
        data = json.loads(proc.stdout) if proc.returncode == 0 else {}
    except (subprocess.TimeoutExpired, OSError, json.JSONDecodeError):
        data = {}
    return {name: data.get(name, {'status': 'unimportable'}) for name in names}


def _resolve_attrs(repo, index, module: str, body: list, attrs: list, seen: set):
    """Resolve an attribute path inside one module or class body.

    Search: resolve target inside module body, follow module namespace
    """
    attr = attrs[0]
    rest = attrs[1:]
    has_star = False
    for child in _body_statements(body):
        if isinstance(child, ast.ClassDef) and child.name == attr:
            if rest:
                return _resolve_body(repo, index, module, child.body, rest, seen)
            return child, 'ok'
        if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)) \
                and child.name == attr:
            return (child, 'ok') if not rest else (None, 'missing')
        if isinstance(child, (ast.Assign, ast.AnnAssign)):
            targets = child.targets if isinstance(child, ast.Assign) else [child.target]
            if any(isinstance(t, ast.Name) and t.id == attr for t in targets):
                if rest:
                    return None, 'missing'
                return child.value, 'ok'
        if isinstance(child, ast.ImportFrom):
            for alias in child.names:
                if alias.name == '*':
                    has_star = True
                    continue
                local = alias.asname or alias.name
                if local != attr:
                    continue
                origin, known = _import_module_name(module, index, child)
                if not known or not origin:
                    return None, 'unknown'
                candidate = f'{origin}.{alias.name}'
                if candidate in index:
                    if not rest:
                        return None, 'module'
                    return _resolve_target(repo, index, candidate, rest, seen)
                return _resolve_target(repo, index, origin, [alias.name] + rest, seen)
        if isinstance(child, ast.Import):
            for alias in child.names:
                local = alias.asname or alias.name.split('.')[0]
                if local != attr:
                    continue
                target_module, remaining = _import_binding(alias, rest)
                if not target_module:
                    return None, 'unknown'
                if not remaining:
                    return None, 'module'
                return _resolve_target(repo, index, target_module, remaining, seen)
    if has_star:
        return None, 'unknown'
    return None, 'missing'


def _body_statements(body: list):
    """Yield statements including guarded imports and conditional branches.

    Search: statement body traversal, guarded import in try or if
    """
    tries = (ast.Try, ast.TryStar) if hasattr(ast, 'TryStar') else (ast.Try,)
    for child in body:
        yield child
        if isinstance(child, tries):
            for nested in list(child.body) + list(child.orelse) + list(child.finalbody):
                yield from _body_statements([nested])
            for handler in child.handlers:
                yield from _body_statements(handler.body)
        elif isinstance(child, ast.If):
            yield from _body_statements(child.body)
            yield from _body_statements(child.orelse)
        elif isinstance(child, ast.With):
            yield from _body_statements(child.body)


def _resolve_body(repo, index, module: str, body: list, attrs: list, seen: set):
    """Resolve an attribute path inside a class or nested body.

    Search: resolve class attribute path, attribute path in class body
    """
    return _resolve_attrs(repo, index, module, body, attrs, seen)


def _import_binding(alias, rest: list):
    """Module name bound by an import and the attribute path left after it.

    Search: import alias binding, module path bound by import
    """
    if alias.asname:
        return alias.name, rest
    parts = alias.name.split('.')
    if rest[:len(parts) - 1] == parts[1:]:
        return alias.name, rest[len(parts) - 1:]
    return parts[0], rest


def _import_module_name(module: str, index: dict, node):
    """Module named by an ImportFrom node, resolving relative levels.

    Search: resolve relative import module, from import origin module
    """
    if not node.level:
        return node.module or '', True
    path = index.get(module, '')
    if Path(path).name == '__init__.py':
        package = module.split('.')
    else:
        package = module.split('.')[:-1]
    drop = node.level - 1
    if drop > len(package):
        return '', False
    kept = package[:len(package) - drop] if drop else package
    parts = list(kept)
    if node.module:
        parts.extend(node.module.split('.'))
    return '.'.join(part for part in parts if part), True


def _stub_function(expr, site, repo, index):
    """Resolve a stub expression to its function node and whether to drop a self.

    Search: resolve stub function node, lambda or named function stub
    """
    if isinstance(expr, (ast.Lambda, ast.FunctionDef, ast.AsyncFunctionDef)):
        return expr, False
    if isinstance(expr, ast.Name):
        for node in ast.walk(site['tree']):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) \
                    and node.name == expr.id:
                return node, False
            if isinstance(node, ast.ClassDef) and node.name == expr.id:
                return _class_init(node), True
            if isinstance(node, (ast.Assign, ast.AnnAssign)):
                targets = node.targets if isinstance(node, ast.Assign) else [node.target]
                if any(isinstance(t, ast.Name) and t.id == expr.id for t in targets) \
                        and isinstance(node.value, ast.Lambda):
                    return node.value, False
        if expr.id in site['imports']['symbols']:
            module, symbol = site['imports']['symbols'][expr.id]
            return _imported_function(module, [symbol], repo, index)
        return None, False
    if isinstance(expr, ast.Attribute):
        dotted = _expand_dotted(expr, site['imports'])
        if not dotted:
            return None, False
        module, attrs = _resolve_module_target(dotted, index)
        if module is None:
            return None, False
        return _imported_function(module, attrs, repo, index)
    return None, False


def _class_init(node):
    """The `__init__` body of a class stub, or None when it has none.

    Search: class stub signature, __init__ of a stub class
    """
    for child in node.body:
        if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)) \
                and child.name == '__init__':
            return child
    return None


def _imported_function(module: str, attrs: list, repo, index: dict):
    """Function node imported from another module, a class by its `__init__`.

    Search: imported function signature, function from another module
    """
    node, status = _resolve_target(repo, index, module, attrs, set())
    if status != 'ok':
        return None, False
    if isinstance(node, ast.ClassDef):
        return _class_init(node), True
    return node, False


def _signature(node, drop_first: bool = False) -> dict:
    """Bindable signature of a function node: positional and keyword params.

    Search: signature from a syntax tree, bindable parameters of a function
    """
    args = node.args
    positional = list(getattr(args, 'posonlyargs', [])) + list(args.args)
    defaults = [None] * (len(positional) - len(args.defaults)) + list(args.defaults)
    posonly = {argument.arg for argument in getattr(args, 'posonlyargs', [])}
    if drop_first and positional:
        posonly.discard(positional[0].arg)
        positional = positional[1:]
        defaults = defaults[1:]
    return {
        'positional': [(argument.arg, default is None)
                       for argument, default in zip(positional, defaults)],
        'posonly': posonly,
        'kwonly': [(argument.arg, default is None)
                   for argument, default in zip(args.kwonlyargs, args.kw_defaults)],
        'vararg': args.vararg is not None,
        'kwarg': args.kwarg is not None,
        'async': isinstance(node, ast.AsyncFunctionDef),
    }


def _bind(sig: dict, call):
    """Bind one call to one signature: True, (False, reason) or 'unbound'.

    Search: bind call arguments to signature, call binds to signature
    """
    bound = set()
    positional = sig['positional']
    for index, argument in enumerate(call.args):
        if isinstance(argument, ast.Starred):
            return 'unbound'
        if index < len(positional):
            bound.add(positional[index][0])
        elif not sig['vararg']:
            return False, 'too many positional arguments'
    for keyword in call.keywords:
        if keyword.arg is None:
            return 'unbound'
        if keyword.arg in sig['posonly']:
            return False, f"positional-only parameter {keyword.arg} given by keyword"
        if keyword.arg in bound:
            return False, f'multiple values for parameter {keyword.arg}'
        names = {name for name, _ in sig['positional'] + sig['kwonly']}
        if keyword.arg in names:
            bound.add(keyword.arg)
        elif not sig['kwarg']:
            return False, f"unexpected keyword argument {keyword.arg}"
    for name, required in sig['positional'] + sig['kwonly']:
        if required and name not in bound:
            return False, f'missing required parameter {name}'
    return True


def _finding(site, kind, message) -> dict:
    """One stub finding.

    Search: build stub finding, finding shape for a stub site
    """
    return {
        'check': 'stub',
        'kind': kind,
        'file': site['file'],
        'line': site['line'],
        'message': message,
    }


def _dotted(node) -> str:
    """Dotted name of a Name/Attribute chain, empty otherwise.

    Search: dotted name from syntax node, attribute chain name
    """
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        base = _dotted(node.value)
        return f'{base}.{node.attr}' if base else node.attr
    return ''


# Read the signature of a name the repository does not contain: a standard
# library or installed module is imported in this child interpreter and
# `inspect.signature` answers. A class is read by its `__init__` (the first
# parameter dropped). A builtin without a signature answers `cannot_tell`.
_EXTERNAL_SCRIPT = '''\
import importlib
import inspect
import json
import sys


def _parameters(sig):
    positional = []
    posonly = []
    kwonly = []
    for parameter in sig.parameters.values():
        required = parameter.default is inspect.Parameter.empty
        if parameter.kind == inspect.Parameter.POSITIONAL_ONLY:
            positional.append([parameter.name, required])
            posonly.append(parameter.name)
        elif parameter.kind == inspect.Parameter.POSITIONAL_OR_KEYWORD:
            positional.append([parameter.name, required])
        elif parameter.kind == inspect.Parameter.KEYWORD_ONLY:
            kwonly.append([parameter.name, required])
    return {
        'positional': positional,
        'posonly': posonly,
        'kwonly': kwonly,
        'vararg': any(p.kind == inspect.Parameter.VAR_POSITIONAL
                      for p in sig.parameters.values()),
        'kwarg': any(p.kind == inspect.Parameter.VAR_KEYWORD
                     for p in sig.parameters.values()),
    }


def _one(name):
    parts = name.split('.')
    module = None
    rest = []
    for split in range(len(parts), 0, -1):
        try:
            module = importlib.import_module('.'.join(parts[:split]))
        except Exception:
            continue
        rest = parts[split:]
        break
    if module is None:
        return {'status': 'unimportable'}
    obj = module
    for attribute in rest:
        if not hasattr(obj, attribute):
            return {'status': 'missing'}
        obj = getattr(obj, attribute)
    if inspect.ismodule(obj):
        return {'status': 'module'}
    try:
        if inspect.isclass(obj):
            sig = inspect.signature(obj.__init__)
            parameters = list(sig.parameters.values())
            if parameters and parameters[0].kind in (
                    inspect.Parameter.POSITIONAL_ONLY,
                    inspect.Parameter.POSITIONAL_OR_KEYWORD):
                sig = sig.replace(parameters=parameters[1:])
            target = obj.__init__
            kind = 'class'
        else:
            sig = inspect.signature(obj)
            target = obj
            kind = 'function'
    except (TypeError, ValueError) as exc:
        return {'status': 'cannot_tell', 'reason': str(exc)}
    return {'status': 'ok', 'kind': kind,
            'async': inspect.iscoroutinefunction(target),
            'signature': _parameters(sig)}


names = json.loads(sys.argv[1])
json.dump({name: _one(name) for name in names}, sys.stdout)
'''
