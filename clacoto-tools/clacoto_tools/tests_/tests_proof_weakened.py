"""Check 3: a changed test was not weakened against the base.

Search: weakened test, removed assertion, looser comparison, skip added, test removed
Documentation: tests_proof

The check compares the syntax trees of the test files changed between base
and head. A moved or reformatted test is the same tree and gives no finding;
what is compared is the assertions, the skip and xfail constructs, and the
tests themselves, never raw text. An expected value may change together
with the function it tests; when that function did not change, the change
is reported. A removed test is checked against the base trace: when a
function it ran still exists in the head code, the removal is reported; when
the trace is not cheap or does not answer, the finding is `cannot_tell`.
"""
import ast
import builtins
import hashlib
import io
import json
import shutil
import subprocess
import tarfile
import tempfile
from collections import Counter
from pathlib import Path

import clacoto_tools.tests_.tests_proof_lang_python as lang_python

_IGNORE = shutil.ignore_patterns(
    '.git', '__pycache__', '.pytest_cache', '.venv', 'node_modules', '.mypy_cache')
_MAX_TRACE_FILES = 600


def tests_proof_weakened_run(ctx: dict) -> list:
    """Run the weakened-tests check and return its findings.

    Search: run weakened tests check, find removed assertions and looser comparisons
    Args:
        ctx: `{'repo', 'base', 'head', 'command'}` for the change.
    """
    repo, base, head, command = ctx['repo'], ctx['base'], ctx['head'], ctx['command']
    files = lang_python.tests_proof_lang_python_tests_changed_files(repo, base, head)
    if not files:
        return []
    changed = lang_python.tests_proof_lang_python_changed_functions(repo, base, head)
    changed_names = set()
    for item in changed:
        if not lang_python.tests_proof_lang_python_path_is_test(item['file']):
            changed_names.add(item['qualified'].rsplit('.', 1)[-1])
    confirms = _confirms(repo, 'weakened')
    findings = []
    for path in files:
        old_source = lang_python.tests_proof_lang_python_file_text(repo, base, path)
        new_source = lang_python.tests_proof_lang_python_file_text(repo, head, path)
        old_lines = old_source.splitlines()
        new_lines = new_source.splitlines()
        old_tests = _tests(old_source, old_lines)
        new_tests = _tests(new_source, new_lines)
        old_aliases = _import_aliases(old_source, path)
        new_aliases = _import_aliases(new_source, path)
        findings.extend(_skip_findings(
            path, old_source, new_source, new_tests, new_lines, confirms))
        for qualified in sorted(set(old_tests) & set(new_tests)):
            findings.extend(_compare_test(
                path, qualified, old_tests[qualified], new_tests[qualified],
                old_aliases, new_aliases, changed_names, confirms, repo))
        for qualified in sorted(set(old_tests) - set(new_tests)):
            findings.extend(_removed_test(
                repo, base, head, command, path, qualified,
                old_tests[qualified], old_aliases, confirms))
    findings.sort(key=lambda item: (item['file'], item['line'] or 0, item['kind']))
    return findings


def tests_proof_weakened_hash(text: str) -> str:
    """Hash binding a confirmation to the content of one test or line.

    Search: confirmation hash for a test, bind confirm to test content
    """
    return hashlib.sha256(text.strip().encode('utf-8')).hexdigest()


def _confirms(repo, check: str) -> set:
    """Confirmations for this check by `(file, content hash)`.

    Search: load confirmations for a check, read tests_proof confirms
    """
    path = Path(repo) / 'tests_proof_confirms.json'
    if not path.exists():
        return set()
    data = json.loads(path.read_text(encoding='utf-8'))
    return {
        (entry['file'], entry['hash'])
        for entry in data.get('confirms', [])
        if entry.get('check') == check
    }


def _tests(source: str, lines: list) -> dict:
    """Test functions by qualified name with their node and source text.

    Search: collect tests from a test file, map test names to nodes
    """
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return {}
    found = {}

    def visit(node, prefix):
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                if child.name.startswith('test_'):
                    qualified = f'{prefix}.{child.name}' if prefix else child.name
                    start = min([child.lineno] + [d.lineno for d in child.decorator_list])
                    text = '\n'.join(lines[start - 1:child.end_lineno])
                    found[qualified] = {
                        'node': child, 'source': text,
                        'line': child.lineno, 'start': start,
                        'qualname': '::'.join(qualified.split('.')),
                    }
            elif isinstance(child, ast.ClassDef):
                visit(child, f'{prefix}.{child.name}' if prefix else child.name)

    visit(tree, '')
    return found


def _import_aliases(source: str, path: str) -> dict:
    """Local imported names to their original names, for call matching.

    Search: import aliases in a test file, resolve imported function names
    """
    aliases = {}
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return aliases
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            for name in node.names:
                aliases[name.asname or name.name] = name.name
        elif isinstance(node, ast.Import):
            for name in node.names:
                aliases[name.asname or name.name.split('.')[0]] = name.name.split('.')[-1]
    return aliases


def _skip_findings(path, old_source, new_source, new_tests, new_lines, confirms) -> list:
    """Skip and xfail constructs added to a changed test file.

    Search: added skip or xfail, skip decorator and pytest.skip
    """
    old_items = _skip_items(old_source)
    new_items = _skip_items(new_source)
    old_keys = Counter(item['key'] for item in old_items)
    findings = []
    for item in new_items:
        if old_keys[item['key']] > 0:
            old_keys[item['key']] -= 1
            continue
        scope = _scope_text(item['line'], new_tests)
        if (path, tests_proof_weakened_hash(scope)) in confirms:
            continue
        findings.append({
            'check': 'weakened',
            'kind': 'skip_added',
            'file': path,
            'line': item['line'],
            'message': f"skip or xfail added: {item['label']}",
        })
    return findings


def _skip_items(source: str) -> list:
    """Skip/xfail nodes in one source, keyed by normalized syntax tree.

    Search: find skip and xfail constructs, skip decorator syntax
    """
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return []
    found = []
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            for dec in node.decorator_list:
                target = dec.func if isinstance(dec, ast.Call) else dec
                dotted = _dotted(target)
                if _is_skip_dotted(dotted):
                    found.append({'key': ast.dump(dec), 'line': dec.lineno,
                                  'label': dotted})
        elif isinstance(node, ast.Call):
            dotted = _dotted(node.func)
            if _is_skip_dotted(dotted) and not dotted.endswith(
                    ('.mark.skip', '.mark.skipif', '.mark.xfail')):
                found.append({'key': ast.dump(node), 'line': node.lineno,
                              'label': dotted})
    return found


def _is_skip_dotted(dotted: str) -> bool:
    """Whether a dotted name is a skip/xfail construct.

    Search: skip construct names, xfail construct names
    """
    if not dotted:
        return False
    parts = dotted.split('.')
    if parts[-1] == 'importorskip':
        return True
    if parts[-1] in ('skip', 'skipif', 'xfail'):
        root = parts[0]
        if root in ('pytest', 'unittest', 'mark'):
            return True
        if len(parts) == 1 and dotted in ('skip', 'skipif', 'xfail'):
            return True
    return False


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


def _scope_text(line: int, tests: dict) -> str:
    """Source of the test containing a line, else the empty string.

    Search: enclosing test source, confirmation scope of a finding
    """
    for test in tests.values():
        node = test['node']
        if test['start'] <= line <= node.end_lineno:
            return test['source']
    return ''


def _compare_test(path, qualified, old_test, new_test, old_aliases,
                  new_aliases, changed_names, confirms, repo) -> list:
    """Compare the assertions of one test that exists in base and head.

    Search: compare test assertions by syntax tree, find weakened assertion
    """
    old_asserts = _assertions(old_test['node'])
    new_asserts = _assertions(new_test['node'])
    old_keys = Counter(item['key'] for item in old_asserts)
    new_keys = Counter(item['key'] for item in new_asserts)
    matched = {key: min(old_keys[key], new_keys[key])
               for key in set(old_keys) & set(new_keys)}
    old_left = _unmatched(old_asserts, matched)
    new_left = _unmatched(new_asserts, matched)
    findings = []
    scope = new_test['source']
    confirmed = (path, tests_proof_weakened_hash(scope)) in confirms
    pairs = min(len(old_left), len(new_left))
    for index in range(pairs):
        finding = _classify_pair(
            path, qualified, old_left[index], new_left[index], old_test,
            new_test, old_aliases, new_aliases, changed_names, scope,
            confirmed, repo)
        if finding:
            findings.append(finding)
    for item in old_left[pairs:]:
        if confirmed:
            continue
        findings.append({
            'check': 'weakened',
            'kind': 'assertion_removed',
            'file': path,
            'line': new_test['line'],
            'message': f"{qualified}: assertion removed: {_unparse(item['node'])}",
        })
    return findings


def _unmatched(items: list, matched: dict) -> list:
    """Items whose normalized syntax tree is not paired with the other side.

    Search: unmatched assertions, multiset difference preserving order
    """
    remaining = dict(matched)
    left = []
    for item in items:
        if remaining.get(item['key'], 0) > 0:
            remaining[item['key']] -= 1
        else:
            left.append(item)
    return left


def _assertions(node) -> list:
    """Assertions in one test in source order: assert and with-raises.

    Search: collect assertions from a test, assert and pytest.raises nodes
    """
    found = []

    def visit(current):
        for child in ast.iter_child_nodes(current):
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef,
                                  ast.ClassDef, ast.Lambda)):
                continue
            if isinstance(child, ast.Assert):
                found.append({'kind': 'assert', 'node': child,
                              'key': ast.dump(child), 'line': child.lineno})
            elif isinstance(child, (ast.With, ast.AsyncWith)):
                for item in child.items:
                    call = item.context_expr
                    if (isinstance(call, ast.Call)
                            and _dotted(call.func).endswith('raises')):
                        found.append({'kind': 'raises', 'node': child,
                                      'call': call, 'key': ast.dump(call),
                                      'line': child.lineno})
            visit(child)

    visit(node)
    found.sort(key=lambda item: (item['line'], item['key']))
    return found


def _classify_pair(path, qualified, old, new, old_test, new_test, old_aliases,
                   new_aliases, changed_names, scope, confirmed, repo):
    """Classify one removed-old / added-new assertion pair.

    Search: classify changed assertion, loosened comparison or expected change
    """
    if old['kind'] != new['kind']:
        if confirmed:
            return None
        return {
            'check': 'weakened',
            'kind': 'assertion_removed',
            'file': path,
            'line': new_test['line'],
            'message': f"{qualified}: assertion removed: {_unparse(old['node'])}",
        }
    if old['kind'] == 'assert':
        loosened = _loosened_compare(old['node'].test, new['node'].test)
        if loosened:
            if confirmed:
                return None
            return {
                'check': 'weakened',
                'kind': 'loosened',
                'file': path,
                'line': new['line'],
                'message': f"{qualified}: comparison loosened: {loosened}",
            }
        return _expected_changed(
            path, qualified, new_test, new_aliases, changed_names,
            _unparse(old['node']), _unparse(new['node']), new['line'], scope,
            confirmed)
    base_class = _raises_class(old['call'])
    head_class = _raises_class(new['call'])
    if base_class and head_class and base_class != head_class:
        verdict = _is_base_class(repo, head_class, base_class)
        if verdict is True:
            if confirmed:
                return None
            return {
                'check': 'weakened',
                'kind': 'loosened',
                'file': path,
                'line': new['line'],
                'message': f"{qualified}: raises loosened: {base_class} -> {head_class}",
            }
        if verdict is None:
            return {
                'check': 'weakened',
                'kind': 'cannot_tell',
                'file': path,
                'line': new['line'],
                'message': f"{qualified}: cannot tell whether {head_class} is a base class of {base_class}",
            }
    return _expected_changed(
        path, qualified, new_test, new_aliases, changed_names,
        _unparse(old['node']), _unparse(new['node']), new['line'], scope,
        confirmed)


def _expected_changed(path, qualified, new_test, aliases, changed_names,
                      old_text, new_text, line, scope, confirmed):
    """Finding for a changed assertion when its tested function did not change.

    Search: expected value changed, assertion changed without a function change
    """
    touched = _touches_changed_function(new_test['node'], aliases, changed_names)
    if touched is None:
        return {
            'check': 'weakened',
            'kind': 'cannot_tell',
            'file': path,
            'line': line,
            'message': f"{qualified}: cannot tell which function the assertion tests",
        }
    if touched:
        return None
    if confirmed:
        return None
    return {
        'check': 'weakened',
        'kind': 'expected_changed',
        'file': path,
        'line': line,
        'message': f"{qualified}: expected value changed: {old_text} -> {new_text}",
    }


def _raises_class(call) -> str:
    """Dotted class name caught by a pytest.raises call.

    Search: exception class of pytest.raises, raises target name
    """
    if len(call.args) >= 1:
        return _dotted(call.args[0])
    for keyword in call.keywords:
        if keyword.arg == 'expected_exception':
            return _dotted(keyword.value)
    return ''


def _is_base_class(repo, head_class: str, base_class: str):
    """Whether head_class is an ancestor of base_class; None when unknown.

    Search: is a base class of, exception class hierarchy from syntax trees
    """
    if head_class == base_class:
        return False
    base_builtin = getattr(builtins, base_class.split('.')[-1], None)
    head_builtin = getattr(builtins, head_class.split('.')[-1], None)
    if (isinstance(base_builtin, type) and isinstance(head_builtin, type)
            and base_class in dir(builtins) and head_class in dir(builtins)):
        try:
            return issubclass(base_builtin, head_builtin)
        except TypeError:
            return False
    hierarchy = _class_hierarchy(repo)
    base_key = base_class.split('.')[-1]
    head_key = head_class.split('.')[-1]
    if base_key not in hierarchy:
        return None
    seen = set()
    stack = [base_key]
    while stack:
        name = stack.pop()
        if name in seen:
            continue
        seen.add(name)
        for parent in hierarchy.get(name, []):
            parent_key = parent.split('.')[-1]
            if parent_key == head_key:
                return True
            stack.append(parent_key)
    return False


def _class_hierarchy(repo) -> dict:
    """Simple class name to its direct base names, read from syntax trees.

    Search: class hierarchy of a repository, base classes from source trees
    """
    hierarchy = {}
    root = Path(repo)
    for path in sorted(root.rglob('*.py')):
        if any(part in ('.git', '__pycache__', '.venv', 'node_modules')
               for part in path.parts):
            continue
        try:
            tree = ast.parse(path.read_text(encoding='utf-8'))
        except (SyntaxError, OSError, UnicodeDecodeError):
            continue
        for node in ast.walk(tree):
            if isinstance(node, ast.ClassDef):
                bases = [_dotted(base) for base in node.bases]
                hierarchy.setdefault(node.name, []).extend(
                    base for base in bases if base)
    return hierarchy


def _loosened_compare(old, new):
    """Description when an exact comparison became a looser one, else empty.

    Search: exact comparison turned loose, eq to in or truth check
    """
    if not (isinstance(old, ast.Compare) and len(old.ops) == 1
            and isinstance(old.ops[0], ast.Eq)):
        return ''
    if isinstance(new, ast.Compare) and len(new.ops) == 1:
        op = new.ops[0]
        same_left = ast.dump(old.left) == ast.dump(new.left)
        same_right = ast.dump(old.comparators[0]) == ast.dump(new.comparators[0])
        if isinstance(op, ast.In) and same_left:
            return '== to in'
        if isinstance(op, (ast.GtE, ast.LtE, ast.Gt, ast.Lt)) and same_left and same_right:
            return f'== to {type(op).__name__}'
        return ''
    return '== to bare truth check'


def _touches_changed_function(node, aliases, changed_names):
    """Whether a test calls a changed function; None when it calls none at all.

    Search: does a test call a changed function, tested function unchanged
    """
    calls = []
    _collect_calls(node, calls)
    if not calls:
        return None
    names = set()
    for dotted in calls:
        parts = dotted.split('.')
        first = aliases.get(parts[0], parts[0])
        if len(parts) == 1:
            names.add(first.split('.')[-1])
        else:
            names.add(parts[-1])
            names.add(first.split('.')[-1])
    return bool(names & changed_names)


def _collect_calls(node, out: list) -> None:
    """Dotted names of calls in an expression or test body.

    Search: called function names in a test, collect call expressions
    """
    for child in ast.iter_child_nodes(node):
        if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            continue
        if isinstance(child, ast.Call):
            out.append(_dotted(child.func))
        _collect_calls(child, out)


def _removed_test(repo, base, head, command, path, qualified,
                  test, aliases, confirms) -> list:
    """Finding for a test removed while a function it ran still exists.

    Search: removed test still guarded, trace the base for a removed test
    """
    scope_hash = tests_proof_weakened_hash(test['source'])
    if (path, scope_hash) in confirms:
        return []
    nodeid = f"{path}::{test['qualname']}"
    calls = []
    _collect_calls(test['node'], calls)
    if not calls:
        return [_removed_finding(path, test['line'], qualified, 'cannot_tell',
                                 'test removed; it calls no function, cannot tell what it ran')]
    trace = _base_trace(repo, base, command, path, nodeid, calls)
    if trace['reason']:
        return [_removed_finding(path, test['line'], qualified, 'cannot_tell',
                                 f'test removed; {trace["reason"]}')]
    still = _still_present(repo, head, trace['executed'])
    if still:
        return [_removed_finding(
            path, test['line'], qualified, 'test_removed',
            f"test removed while {still[0]} still exists")]
    return []


def _removed_finding(path, line, qualified, kind, message) -> dict:
    """One finding for a test removed from a changed test file.

    Search: build removed test finding, test removed while function exists
    """
    return {
        'check': 'weakened',
        'kind': kind,
        'file': path,
        'line': line,
        'message': f'{qualified}: {message}',
    }


def _base_trace(repo, base, command, path, nodeid, calls) -> dict:
    """Trace the removed base test in a copy of the base sources.

    Search: trace the base commit, removed test base coverage
    """
    with tempfile.TemporaryDirectory(prefix='tests_proof_base_') as tmp:
        root = Path(tmp) / 'base'
        root.mkdir()
        proc = subprocess.run(['git', '-C', str(repo), 'archive', base],
                              capture_output=True)
        if proc.returncode != 0:
            return {'reason': 'base commit could not be read', 'executed': []}
        try:
            with tarfile.open(fileobj=io.BytesIO(proc.stdout)) as archive:
                archive.extractall(root)
        except (tarfile.TarError, OSError):
            return {'reason': 'base sources could not be copied', 'executed': []}
        source_files = sorted(
            str(file.relative_to(root)) for file in root.rglob('*.py')
            if not lang_python.tests_proof_lang_python_path_is_test(
                str(file.relative_to(root))))
        if not source_files:
            return {'reason': 'base has no source files to trace', 'executed': []}
        if len(source_files) > _MAX_TRACE_FILES:
            source_files = _narrow_sources(root, source_files, calls)
        if not source_files:
            return {'reason': 'base trace would not be cheap', 'executed': []}
        try:
            coverage = lang_python.tests_proof_lang_python_coverage_nodes(
                root, command, source_files, [nodeid])
        except (subprocess.TimeoutExpired, OSError):
            return {'reason': 'base trace did not finish', 'executed': []}
        lines = coverage['per_test'].get(nodeid)
        if not lines:
            return {'reason': 'base trace did not run the removed test',
                    'executed': []}
        executed = []
        for absolute, line in sorted(lines):
            file_path = Path(absolute).resolve()
            try:
                relative = file_path.relative_to(root.resolve()).as_posix()
            except ValueError:
                continue
            if lang_python.tests_proof_lang_python_path_is_test(relative):
                continue
            source = file_path.read_text(encoding='utf-8')
            for name, (start, end) in _function_ranges(source).items():
                if start <= line <= end:
                    executed.append((relative, name))
        return {'reason': '', 'executed': sorted(set(executed))}


def _narrow_sources(root: Path, files: list, calls: list) -> list:
    """Base source files whose text names a function the removed test calls.

    Search: narrow base trace files, source files naming called functions
    """
    names = {dotted.rsplit('.', 1)[-1] for dotted in calls if dotted}
    chosen = []
    for relative in files:
        try:
            text = (root / relative).read_text(encoding='utf-8')
        except (OSError, UnicodeDecodeError):
            continue
        if any(name and name in text for name in names):
            chosen.append(relative)
        if len(chosen) > _MAX_TRACE_FILES:
            break
    return chosen


def _function_ranges(source: str) -> dict:
    """Qualified function name to its `(start, end)` line range.

    Search: function ranges from source, map executed lines to functions
    """
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return {}
    found = {}

    def visit(node, prefix):
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                qualified = f'{prefix}.{child.name}' if prefix else child.name
                found[qualified] = (child.lineno, child.end_lineno)
                visit(child, qualified)
            elif isinstance(child, ast.ClassDef):
                visit(child, f'{prefix}.{child.name}' if prefix else child.name)
            else:
                visit(child, prefix)

    visit(tree, '')
    return found


def _still_present(repo, head, executed: list) -> list:
    """Executed base functions that still exist in the head sources.

    Search: function still exists in head, removed test function still present
    """
    still = []
    for relative, qualified in executed:
        source = lang_python.tests_proof_lang_python_file_text(repo, head, relative)
        if not source:
            continue
        if qualified in _function_ranges(source):
            still.append(f'{relative}:{qualified}')
    return sorted(still)


def _unparse(node) -> str:
    """Unparsed source of a syntax node, used in messages.

    Search: node text for a finding message, unparse a syntax node
    """
    try:
        return ast.unparse(node)
    except Exception:
        return ast.dump(node)
