"""Python/pytest adapter for tests_proof: diff, executable lines, coverage, functions.

Search: python adapter for tests_proof, pytest coverage by test, executable lines from diff, changed functions python
Documentation: tests_proof

The language-neutral frame (`tests_proof`) knows nothing about Python: it asks
this adapter four questions and trusts the answers.

1. Which lines did the change add, and which of them can run?
   `tests_proof_lang_python_changed_lines` reads `git diff -U0` and keeps
   only lines that belong to a statement in the new file's AST. A `def`
   header, a decorator and a comment never run; a body line does.
2. Which tests run which lines?
   `tests_proof_lang_python_coverage` runs the project's test command once
   with a small pytest plugin that traces only the changed files. The plugin
   records, per test node, the lines executed during the test, plus the
   lines executed outside tests (imports at collection). One run, no
   per-test restarts.
3. Which functions changed body?
   `tests_proof_lang_python_changed_functions` parses the old and the new
   file and matches functions by qualified name. A function present only in
   the new file is new; present only in the old one is gone.
4. What does a revert look like?
   `tests_proof_lang_python_splice` replaces a function's source range in
   the new file with the old range (whole definition, or body only when the
   new signature must stay).

The interface is deliberately small: a PHP/PHPUnit adapter would answer the
same four questions with `git diff`, a token/AST pass, a PHPUnit coverage
driver and a function-range splice, and the two checks would not change.
"""
import ast
import json
import os
import shlex
import subprocess
import sys
import tempfile
from pathlib import Path

# Statements whose lines execute when the code runs. Headers of definitions
# and classes are excluded separately: the definition itself is not a line
# of work, its body lines are.
_EXECUTABLE_NODES = (
    ast.Expr, ast.Assign, ast.AugAssign, ast.AnnAssign, ast.Return,
    ast.If, ast.For, ast.AsyncFor, ast.While, ast.With, ast.AsyncWith,
    ast.Try, ast.TryStar, ast.Raise, ast.Assert, ast.Pass, ast.Break,
    ast.Continue, ast.Delete, ast.Import, ast.ImportFrom, ast.Global,
    ast.Nonlocal, ast.Match,
)


def tests_proof_lang_python_changed_files(repo, base, head) -> list:
    """Changed Python files between base and head, sorted, repo-relative.

    Search: changed python files between refs, list files touched by a change
    """
    out = subprocess.run(
        ['git', '-C', str(repo), 'diff', '--name-only', '--diff-filter=AM',
         base, head],
        capture_output=True, text=True, check=True).stdout
    return sorted(p for p in out.splitlines() if p.endswith('.py'))


def tests_proof_lang_python_path_is_test(path) -> bool:
    """Whether a repository path is a test file under the pytest naming rules.

    Search: is a path a test file, pytest test file naming
    """
    name = Path(path).name
    if name == 'conftest.py':
        return True
    if name.startswith('test_') and name.endswith('.py'):
        return True
    if name.endswith('_test.py'):
        return True
    return 'tests' in Path(path).parts


def tests_proof_lang_python_tests_changed_files(repo, base, head) -> list:
    """Changed test files between base and head, sorted, repo-relative.

    Search: changed test files between refs, list tests touched by a change
    """
    return [path for path in tests_proof_lang_python_changed_files(repo, base, head)
            if tests_proof_lang_python_path_is_test(path)]


def tests_proof_lang_python_file_text(repo, ref, path) -> str:
    """File content at a ref; empty string when the path is absent there.

    Search: file content at a git ref, read old version of a file
    """
    proc = subprocess.run(
        ['git', '-C', str(repo), 'show', f'{ref}:{path}'],
        capture_output=True, text=True)
    return proc.stdout if proc.returncode == 0 else ''


def tests_proof_lang_python_added_lines(repo, base, head, path) -> list:
    """Added lines of one file: `(new line number, text)`, in file order.

    Search: added lines of a diff, new line numbers from git diff
    """
    out = subprocess.run(
        ['git', '-C', str(repo), 'diff', '-U0', '--no-color', base, head,
         '--', path],
        capture_output=True, text=True, check=True).stdout
    added = []
    new_lineno = None
    for line in out.splitlines():
        if line.startswith('@@'):
            header = line.split('@@')[1].strip().split()
            new_lineno = int(header[1].lstrip('+').split(',')[0])
        elif line.startswith('+') and not line.startswith('+++'):
            added.append((new_lineno, line[1:]))
            new_lineno += 1
        elif line.startswith('-') and not line.startswith('---'):
            continue
        elif line.startswith(' ') and new_lineno is not None:
            new_lineno += 1
    return added


def tests_proof_lang_python_executable_lines(source: str) -> set:
    """Line numbers of a Python source that execute when the code runs.

    Search: which lines are executable, statement lines from an ast, skip def headers
    """
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return set()
    headers = set()
    docstrings = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            headers.add(node.lineno)
            for dec in getattr(node, 'decorator_list', []):
                headers.add(dec.lineno)
            body = getattr(node, 'body', [])
            if (body and isinstance(body[0], ast.Expr)
                    and isinstance(body[0].value, ast.Constant)
                    and isinstance(body[0].value.value, str)):
                docstrings.add(body[0].lineno)
        elif isinstance(node, ast.Module):
            body = getattr(node, 'body', [])
            if (body and isinstance(body[0], ast.Expr)
                    and isinstance(body[0].value, ast.Constant)
                    and isinstance(body[0].value.value, str)):
                docstrings.add(body[0].lineno)
    executable = set()
    for node in ast.walk(tree):
        if isinstance(node, _EXECUTABLE_NODES) and node.lineno not in docstrings:
            for lineno in range(node.lineno, (node.end_lineno or node.lineno) + 1):
                if lineno not in headers:
                    executable.add(lineno)
    return executable


def tests_proof_lang_python_statement_ranges(source: str) -> list:
    """`(start, end)` ranges of executable statements in one source.

    Search: statement ranges for coverage, multi-line statement span
    """
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return []
    return sorted(
        (node.lineno, node.end_lineno or node.lineno)
        for node in ast.walk(tree) if isinstance(node, _EXECUTABLE_NODES))


def tests_proof_lang_python_changed_lines(repo, base, head) -> list:
    """Added executable lines of the change: `{'file', 'line', 'text'}`.

    Search: changed executable lines, diff lines that can run
    """
    found = []
    for path in tests_proof_lang_python_changed_files(repo, base, head):
        source = tests_proof_lang_python_file_text(repo, head, path)
        if not source:
            continue
        executable = tests_proof_lang_python_executable_lines(source)
        for lineno, text in tests_proof_lang_python_added_lines(repo, base, head, path):
            if lineno in executable and text.strip():
                found.append({'file': path, 'line': lineno, 'text': text})
    found.sort(key=lambda item: (item['file'], item['line']))
    return found


def tests_proof_lang_python_changed_functions(repo, base, head) -> list:
    """Functions whose body changed: qualified name, ranges and sources.

    Search: functions changed between refs, old and new body of a function
    """
    changed = []
    for path in tests_proof_lang_python_changed_files(repo, base, head):
        old_source = tests_proof_lang_python_file_text(repo, base, path)
        new_source = tests_proof_lang_python_file_text(repo, head, path)
        if not old_source or not new_source:
            continue
        old_map = _function_map(old_source)
        new_map = _function_map(new_source)
        for qualified in sorted(set(old_map) & set(new_map)):
            old_node, old_lines = old_map[qualified]
            new_node, new_lines = new_map[qualified]
            if ast.dump(old_node) == ast.dump(new_node):
                continue
            changed.append({
                'file': path,
                'qualified': qualified,
                'new_range': (new_node.lineno, new_node.end_lineno),
                'old_range': (old_node.lineno, old_node.end_lineno),
                'new_source': '\n'.join(new_lines),
                'old_source': '\n'.join(old_lines),
                'signature_changed': ast.dump(old_node.args) != ast.dump(new_node.args),
                'is_new': False,
            })
        for qualified in sorted(set(new_map) - set(old_map)):
            new_node, new_lines = new_map[qualified]
            changed.append({
                'file': path,
                'qualified': qualified,
                'new_range': (new_node.lineno, new_node.end_lineno),
                'old_range': None,
                'new_source': '\n'.join(new_lines),
                'old_source': '',
                'signature_changed': False,
                'is_new': True,
            })
    changed.sort(key=lambda item: (item['file'], item['qualified']))
    return changed


def tests_proof_lang_python_splice(source: str, new_range, replacement: str,
                                  body_only: bool = False) -> str:
    """Source with one function's range replaced by the old text.

    Search: splice old function into new file, revert one function body
    """
    lines = source.splitlines()
    start, end = new_range
    if body_only:
        # Keep the new `def` line (and its signature); swap only the body,
        # so the replacement's own def line is dropped as well.
        start += 1
        replacement = '\n'.join(replacement.splitlines()[1:])
    new_lines = lines[:start - 1] + replacement.splitlines() + lines[end:]
    return '\n'.join(new_lines) + '\n'


def tests_proof_lang_python_env_run(tmp) -> dict:
    """Environment for one test run: its temp dirs live inside the tool's temp tree.

    Search: test run environment, keep test temp files inside the tool, no temp left behind
    """
    env = dict(os.environ)
    env['TMPDIR'] = env['TEMP'] = env['TMP'] = str(tmp)
    env.setdefault('PYTEST_DISABLE_PLUGIN_AUTOLOAD', '1')
    return env


def tests_proof_lang_python_coverage(repo, command, files, timeout: int = 900) -> dict:
    """Run the test command once and map lines to the tests that run them.

    Search: which tests run which lines, trace coverage per test node
    Returns:
        `{'per_test': {nodeid: set[(file, line)]}, 'session': set[...],
        'returncode': int}`. Files are repo-relative; the sets use
        absolute paths as the tracer sees them.
    """
    repo = Path(repo)
    targets = sorted({str((repo / f).resolve()) for f in files})
    with tempfile.TemporaryDirectory(prefix='tests_proof_trace_') as tmp:
        plugin = Path(tmp) / '_tests_proof_trace.py'
        plugin.write_text(_TRACE_PLUGIN, encoding='utf-8')
        (Path(tmp) / 'sitecustomize.py').write_text(
            _TRACE_PLUGIN, encoding='utf-8')
        out_base = str(Path(tmp) / 'trace')
        env = tests_proof_lang_python_env_run(tmp)
        env['PYTHONPATH'] = tmp + os.pathsep + env.get('PYTHONPATH', '')
        env['TESTS_PROOF_TRACE_OUT'] = out_base
        env['TESTS_PROOF_TRACE_FILES'] = json.dumps(targets)
        # Entry-point plugins (e.g. a session-isolation plugin) change the
        # run's shape and can fight the tracer; conftest plugins still load.
        argv = _prepare_command(command)
        if '_tests_proof_trace' not in argv:
            argv += ['-p', '_tests_proof_trace']
        if 'no:cacheprovider' not in argv:
            argv += ['-p', 'no:cacheprovider']
        if '-n' in argv and 'xdist' not in argv:
            argv += ['-p', 'xdist']
        proc = subprocess.run(
            argv, cwd=str(repo), env=env, capture_output=True, text=True,
            timeout=timeout)
        per_test = {}
        session = set()
        dropped_env = False
        for out_file in sorted(Path(tmp).glob('trace-*.json')):
            data = json.loads(out_file.read_text(encoding='utf-8'))
            dropped_env = dropped_env or bool(data.get('dropped_env'))
            for nodeid, lines in data.get('per_test', {}).items():
                # The trace records absolute paths so a nodeid resolves
                # from any cwd; make it repo-relative again so a later
                # run in a copy of the repo uses the copy's files.
                nodeid = _repo_relative_nodeid(nodeid, repo)
                per_test.setdefault(nodeid, set()).update(
                    (str((repo / f).resolve()), int(line)) for f, line in lines)
            session.update(
                (str((repo / f).resolve()), int(line))
                for f, line in data.get('session', []))
    return {'per_test': per_test, 'session': session,
            'returncode': proc.returncode, 'dropped_env': dropped_env}


def tests_proof_lang_python_coverage_nodes(repo, command, files, nodeids,
                                            timeout: int = 900) -> dict:
    """Trace only the given test nodes and map lines to them.

    Search: trace selected test nodes, coverage of named tests only
    """
    repo = Path(repo)
    targets = sorted({str((repo / f).resolve()) for f in files})
    if not nodeids:
        return {'per_test': {}, 'session': set(), 'returncode': 0}
    with tempfile.TemporaryDirectory(prefix='tests_proof_trace_') as tmp:
        plugin = Path(tmp) / '_tests_proof_trace.py'
        plugin.write_text(_TRACE_PLUGIN, encoding='utf-8')
        (Path(tmp) / 'sitecustomize.py').write_text(
            _TRACE_PLUGIN, encoding='utf-8')
        out_base = str(Path(tmp) / 'trace')
        env = tests_proof_lang_python_env_run(tmp)
        env['PYTHONPATH'] = tmp + os.pathsep + env.get('PYTHONPATH', '')
        env['TESTS_PROOF_TRACE_OUT'] = out_base
        env['TESTS_PROOF_TRACE_FILES'] = json.dumps(targets)
        argv = _strip_positionals(_prepare_command(command)) + list(nodeids)
        if '_tests_proof_trace' not in argv:
            argv += ['-p', '_tests_proof_trace']
        if 'no:cacheprovider' not in argv:
            argv += ['-p', 'no:cacheprovider']
        if '-n' in argv and 'xdist' not in argv:
            argv += ['-p', 'xdist']
        proc = subprocess.run(
            argv, cwd=str(repo), env=env, capture_output=True, text=True,
            timeout=timeout)
        per_test = {}
        session = set()
        dropped_env = False
        for out_file in sorted(Path(tmp).glob('trace-*.json')):
            data = json.loads(out_file.read_text(encoding='utf-8'))
            dropped_env = dropped_env or bool(data.get('dropped_env'))
            for nodeid, lines in data.get('per_test', {}).items():
                nodeid = _repo_relative_nodeid(nodeid, repo)
                per_test.setdefault(nodeid, set()).update(
                    (str((repo / f).resolve()), int(line)) for f, line in lines)
            session.update(
                (str((repo / f).resolve()), int(line))
                for f, line in data.get('session', []))
    return {'per_test': per_test, 'session': session,
            'returncode': proc.returncode, 'dropped_env': dropped_env}


def tests_proof_lang_python_tests_run(repo, command, nodeids=None, timeout: int = 300,
                                      stop_at_first: bool = False) -> tuple:
    """Run the given test nodes, or the whole command when nodeids is None.

    Search: run selected tests only, rerun the tests that execute a function
    """
    if nodeids == []:
        return 0, []
    if nodeids is None:
        argv = _prepare_command(command)
    else:
        argv = _strip_positionals(_prepare_command(command)) + list(nodeids)
    if '-n' in argv and 'xdist' not in argv:
        argv += ['-p', 'xdist']
    if '-rf' not in argv:
        argv += ['-rf']
    if stop_at_first and '-x' not in argv:
        argv += ['-x']
    with tempfile.TemporaryDirectory(prefix='tests_proof_run_') as tmp:
        proc = subprocess.run(
            argv, cwd=str(repo), env=tests_proof_lang_python_env_run(tmp),
            capture_output=True, text=True, timeout=timeout)
    failed = []
    for line in proc.stdout.splitlines():
        if line.startswith('FAILED '):
            failed.append(line[len('FAILED '):].split(' - ', 1)[0].strip())
    return proc.returncode, failed



def tests_proof_lang_python_loaded_files(repo, command, nodeids, qualified,
                                         timeout: int = 300) -> list:
    """Files whose executing code carried the function's name during a test run.

    Search: which file a test loads, trace the loaded copy of a function
    """
    if not nodeids:
        return []
    with tempfile.TemporaryDirectory(prefix='tests_proof_loaded_') as tmp:
        plugin = Path(tmp) / '_tests_proof_loaded.py'
        plugin.write_text(_LOADED_PLUGIN, encoding='utf-8')
        out = Path(tmp) / 'loaded'
        env = tests_proof_lang_python_env_run(tmp)
        env['PYTHONPATH'] = tmp + os.pathsep + env.get('PYTHONPATH', '')
        env['TESTS_PROOF_LOADED_OUT'] = str(out)
        env['TESTS_PROOF_LOADED_NAME'] = qualified.rsplit('.', 1)[-1]
        argv = _strip_positionals(_prepare_command(command)) + list(nodeids)
        if '_tests_proof_loaded' not in argv:
            argv += ['-p', '_tests_proof_loaded']
        if 'no:cacheprovider' not in argv:
            argv += ['-p', 'no:cacheprovider']
        if '-n' in argv and 'xdist' not in argv:
            argv += ['-p', 'xdist']
        subprocess.run(
            argv, cwd=str(repo), env=env, capture_output=True, text=True,
            timeout=timeout)
        loaded = set()
        for out_file in sorted(Path(tmp).glob('loaded-*.json')):
            try:
                loaded.update(json.loads(out_file.read_text(encoding='utf-8')))
            except (OSError, ValueError):
                continue
        return sorted(loaded)


def _repo_relative_nodeid(nodeid: str, repo) -> str:
    """Nodeid with its path made relative to the repo, when it sits inside it.

    Search: nodeid relative to repo root, absolute trace nodeid to relative
    """
    parts = nodeid.split('::')
    if len(parts) < 2:
        return nodeid
    try:
        relative = Path(parts[0]).resolve().relative_to(
            Path(repo).resolve()).as_posix()
    except ValueError:
        return nodeid
    return relative + '::' + '::'.join(parts[1:])


def _strip_positionals(argv: list) -> list:
    """Command without file arguments: options stay, positionals go.

    Search: strip file arguments from test command, run only nodeids
    """
    value_options = {'-m', '-p', '-o', '-c', '-k', '--tb', '--rootdir', '-n',
                     '--timeout', '--dist', '-x', '--ignore', '--deselect'}
    kept = []
    index = 0
    if argv:  # the interpreter itself is not a file argument
        kept.append(argv[0])
        index = 1
    while index < len(argv):
        token = argv[index]
        if token in value_options and index + 1 < len(argv):
            kept += argv[index:index + 2]
            index += 2
        elif token.startswith('-'):
            kept.append(token)
            index += 1
        else:
            index += 1  # a file argument: the nodeids replace it
    return kept

def _prepare_command(command) -> list:
    """Test command as argv; a bare `python` token becomes this interpreter.

    Search: prepare test command argv, replace python token
    """
    argv = shlex.split(command) if isinstance(command, str) else list(command)
    if argv and argv[0] in ('python', 'python3'):
        argv[0] = sys.executable
    return argv


def _function_map(source: str) -> dict:
    """Qualified function name to `(node, its source lines)` for one file.

    Search: map functions by qualified name, old versus new function
    """
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return {}
    lines = source.splitlines()
    mapping = {}

    def visit(node, prefix):
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                qualified = f'{prefix}{child.name}' if not prefix else f'{prefix}.{child.name}'
                mapping[qualified] = (child, lines[child.lineno - 1:child.end_lineno])
                visit(child, qualified)
            elif isinstance(child, ast.ClassDef):
                visit(child, f'{prefix}{child.name}' if not prefix else f'{prefix}.{child.name}')
            else:
                visit(child, prefix)

    visit(tree, '')
    return mapping


# The tracer is a string on purpose: it is written into a temp folder and
# loaded from there, so the project's own tree stays untouched. The same
# file is written as `_tests_proof_trace.py` (loaded with `-p`, before
# conftests and the product itself) and as `sitecustomize.py` (imported by
# `site` at interpreter startup in child processes, which inherit
# PYTHONPATH plus the TESTS_PROOF_TRACE_* environment). The trace installs
# at module level, so import-time lines and lines of threads started by
# tests are traced too; each process reports through its own
# trace-<pid>-<id>.json at exit.
_TRACE_PLUGIN = '''\
"""Trace changed files per test node for tests_proof (generated, temp only)."""
import atexit
import json
import os
import sys
import threading

_FILES = json.loads(os.environ.get("TESTS_PROOF_TRACE_FILES", "[]"))
_OUT = os.environ.get("TESTS_PROOF_TRACE_OUT", "")
_NODE = os.environ.get("TESTS_PROOF_TRACE_NODE", "")

if _FILES and _OUT:
    _TARGETS = set(_FILES)
    _RESULTS = {}
    _SESSION = set()
    # A child process knows only its own node id: every line it traces
    # belongs to the test that spawned it.
    _CURRENT = set() if _NODE else None
    _CURRENT_NODE = _NODE
    _DROPPED_ENV = False

    # Cache code object to filename: `frame.f_code` access fires an
    # audit event, and an audit hook taking a lock the caller holds would
    # deadlock on the first access of every new code object. The flag
    # keeps a nested tracer call (the audit hook calls back into here)
    # from re-entering before the first access lands. Keyed by the code
    # object itself, not its id: a freed code object's id is reused by
    # the next function and would answer with the wrong filename.
    _FILENAMES = {}
    _IN_TRACER = False

    def _tracer(frame, event, arg):
        # Only target files get a local trace: tracing every frame of the
        # whole run would cost more than the tests themselves.
        global _IN_TRACER
        if _IN_TRACER:
            return None
        _IN_TRACER = True
        try:
            code = frame.f_code
            filename = _FILENAMES.get(code)
            if filename is None:
                filename = code.co_filename
                _FILENAMES[code] = filename
            if filename not in _TARGETS:
                return None
            if event == "line":
                hit = (filename, frame.f_lineno)
                _SESSION.add(hit)
                if _CURRENT is not None:
                    _CURRENT.add(hit)
        finally:
            _IN_TRACER = False
        return _tracer

    sys.settrace(_tracer)
    threading.settrace(_tracer)

    def _resolvable(item):
        # Nodeids are relative to the common ancestor of the initial args,
        # which a later run from the repo root may not resolve; an absolute
        # path always does.
        try:
            path = str(item.path)
        except Exception:
            return item.nodeid
        parts = item.nodeid.split("::")
        if len(parts) < 2:
            return item.nodeid
        return path + "::" + "::".join(parts[1:])

    def _write():
        if _NODE and _CURRENT is not None:
            _RESULTS[_NODE] = sorted(_CURRENT)
        data = {"per_test": _RESULTS, "session": sorted(_SESSION),
                "dropped_env": _DROPPED_ENV}
        path = f"{_OUT}-{os.getpid()}-{id(_RESULTS)}.json"
        try:
            with open(path + ".tmp", "w", encoding="utf-8") as fh:
                json.dump(data, fh)
            os.replace(path + ".tmp", path)
        except OSError:
            pass

    atexit.register(_write)

    # Children started by tests: carry the current node id so their lines
    # land on the test, and notice when a test hands a child an environment
    # without the trace markers (then its lines are not seen at all).
    import subprocess

    _orig_popen = subprocess.Popen

    class _Popen(_orig_popen):
        def __init__(self, *args, **kwargs):
            global _DROPPED_ENV
            env = kwargs.get("env")
            if env is None:
                if _CURRENT_NODE:
                    env = dict(os.environ)
                    env["TESTS_PROOF_TRACE_NODE"] = _CURRENT_NODE
                    kwargs["env"] = env
            elif isinstance(env, dict):
                if "TESTS_PROOF_TRACE_FILES" in env and "TESTS_PROOF_TRACE_OUT" in env:
                    if _CURRENT_NODE:
                        env = dict(env)
                        env["TESTS_PROOF_TRACE_NODE"] = _CURRENT_NODE
                        kwargs["env"] = env
                else:
                    _DROPPED_ENV = True
            super().__init__(*args, **kwargs)

    subprocess.Popen = _Popen

    def pytest_runtest_setup(item):
        global _CURRENT, _CURRENT_NODE
        _CURRENT = set()
        _CURRENT_NODE = _resolvable(item)
        sys.settrace(_tracer)
        threading.settrace(_tracer)

    def pytest_runtest_teardown(item):
        global _CURRENT
        _RESULTS[_resolvable(item)] = sorted(_CURRENT or set())
        _CURRENT = None
        sys.settrace(_tracer)

    def pytest_sessionfinish(session, exitstatus):
        _write()
'''


# Records the files whose frames carry the name of the function under control.
_LOADED_PLUGIN = '''\
"""Trace the loaded file of a function (generated, temp only)."""
import json
import os
import sys

_NAME = os.environ["TESTS_PROOF_LOADED_NAME"]
_FILES = set()


def _tracer(frame, event, arg):
    if event == "call" and frame.f_code.co_name == _NAME:
        _FILES.add(frame.f_code.co_filename)
    return _tracer


def pytest_configure(config):
    sys.settrace(_tracer)


def pytest_sessionfinish(session, exitstatus):
    path = f'{os.environ["TESTS_PROOF_LOADED_OUT"]}-{os.getpid()}-{id(_FILES)}.json'
    with open(path + '.tmp', 'w', encoding='utf-8') as fh:
        json.dump(sorted(_FILES), fh)
    os.replace(path + '.tmp', path)
'''
