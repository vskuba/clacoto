"""
A test that disappears must be named in a commit: the deploy check's own check.

Search: test removed before deploy, test disappeared in a change, removed test commit message,
test_removed check, test function vanished from the head, name the removed test.
Documentation: deploy_precheck

A commit made from an old copy of the files can silently take back work that landed before it —
code and its tests together. The suite stays green, because the tests are gone, and nothing else
in the precheck asks where they went. This check compares the test functions of the base with
those of the head, over the test files the diff touches, and holds the deploy when a test name
that stood in the base stands in no test file of the head any more.

The comparison is by git content, not by import: a test file is read as text and parsed with
`ast`, so a test module that imports a service or a database is still judged. Module-level
`def test_*` functions count, and class methods are named `Class::test`.

| Case | Finding |
|------|---------|
| a test name stood in the base and no test file of the head has it | `stop` |
| the test moved to another file or folder (its name still stands somewhere in the head) | none |
| a test was renamed (the old name is gone, a new one is in the same diff) | `stop` |
| a commit in the range says `Removes test: <name>[, <name>...]` | allowed |
| a whole test file was deleted with `Removes test: all of <path>` in a commit | allowed |
| a touched test file does not parse | `stop` — the check says so instead of guessing |
| the diff touches no test file | none, and nothing is parsed |

There is no setting and no allowance count: a removed test is either named in a commit of the
range, or it holds the deploy. The finding prints the file, the test name and the ready line to
paste into a commit message.
"""
import ast
import subprocess
from pathlib import Path

from clacoto.clacoto.code_.code_deps import code_deps_is_test
from clacoto.deploy_.deploy_place import deploy_place
from clacoto_tools.file_.file_walk import file_walk
from clacoto_tools.git_.git_ref import git_ref_default_branch

# The check's name in the report and the level its findings carry: a vanished test is a fact
# about the tree, not a guess.
DEPLOY_TEST_REMOVED_CHECK = 'test_removed'
DEPLOY_TEST_REMOVED_STOP = 'stop'

# The line a commit message carries to allow the removal: `Removes test: <name>[, <name>...]`
# or `Removes test: all of <path>` for a deleted file.
DEPLOY_TEST_REMOVED_PREFIX = 'Removes test:'
DEPLOY_TEST_REMOVED_ALL_OF = 'all of '

# A git call here is local and fast; a hang must not hold a check standing on every push.
DEPLOY_TEST_REMOVED_TIMEOUT = 10.0


def deploy_test_removed_findings(root='.', base=None) -> list:
    """The `test_removed` findings of a repository: disappeared test functions without a commit.

    Search: tests removed by a change, vanished test function, test_removed findings.

    Args:
        root: the repository root (a working tree or a detached worktree of it).
        base: the base ref to compare against; None — the repository's local default branch.

    Returns:
        list[dict]: precheck entries `{check, level, where, what}`. One row per removed test
        with its file and the ready line to paste into a commit message; a touched test file
        that does not parse is a `stop` of its own; a repository or base git cannot name is a
        note with an empty level (not a finding). No test file touched — no rows at all.
    """
    root = Path(root).resolve()
    resolved = _test_removed_base(root, base)
    if not resolved:
        return [_test_removed_note('no git repository or default branch — test removals not checked')]
    if not _test_removed_commit(root, resolved):
        return [_test_removed_note(f'base {resolved} is not visible — test removals not checked')]
    if not _test_removed_commit(root, 'HEAD'):
        return [_test_removed_note('HEAD is not visible — test removals not checked')]

    touched = [one for one in _test_removed_touched(root, resolved)
               if _test_removed_is_test(one)]
    subdir = str(deploy_place(root).get('subdir') or '')
    if subdir:
        # A plugin package in a shared repository owns only its own subdirectory: changes
        # in sibling plugins are not this package's departing tests.
        touched = [one for one in touched
                   if one == subdir or one.startswith(subdir + '/')]
    if not touched:
        return []

    parse_rows = []
    base_names = {}
    for rel in touched:
        text = _test_removed_show(root, resolved, rel)
        if text is None:
            continue
        names, error = _test_removed_names(text)
        if error:
            parse_rows.append(_test_removed_row(
                rel, f'base {resolved} copy of {rel} does not parse: {error} — '
                     'test removals cannot be checked'))
            continue
        if names:
            base_names[rel] = names

    if not base_names and not parse_rows:
        return []

    head_names, head_errors = _test_removed_head_names(root, touched)
    for rel, error in sorted(head_errors.items()):
        parse_rows.append(_test_removed_row(
            rel, f'{rel} does not parse: {error} — test removals cannot be checked'))
    if parse_rows:
        return parse_rows

    allowed_names, allowed_files = _test_removed_allowed(root, resolved)
    out = []
    for rel in sorted(base_names):
        for name in sorted(base_names[rel]):
            if name in head_names or name in allowed_names:
                continue
            if _test_removed_file_allowed(root, rel, allowed_files):
                continue
            out.append(_test_removed_row(rel, _test_removed_what(root, rel, name)))

    return out


def _test_removed_is_test(rel: str) -> bool:
    """Is this a Python test file by the tool pattern (`*_test.py`, `test_*.py`, `tests/`).

    ⚠ The `.py` suffix is required: `docs/rule/pattern_test.md` is documentation, not a test.
    """
    return rel.endswith('.py') and code_deps_is_test(Path(rel))


def _test_removed_base(root: Path, base) -> str:
    """The base ref in force: the named one, else the local default branch; '' — none."""
    if base:
        return str(base)
    try:
        return git_ref_default_branch(root)
    except Exception:  # noqa: BLE001 — no git or no default branch: the check says so
        return ''


def _test_removed_commit(root: Path, ref: str) -> str:
    """The commit sha `ref` names, or '' when git cannot resolve it."""
    got = _test_removed_git(root, 'rev-parse', '--verify', '--quiet', f'{ref}^{{commit}}')
    return got.strip() if got else ''


def _test_removed_touched(root: Path, base: str) -> list:
    """Repo-relative paths the diff touches, old and new names of a rename apart.

    ⚠ `--no-renames` is deliberate: a renamed file is a deletion of the old path and an
    addition of the new one, so the old path's tests are read from the base and a test the
    rename dropped is still caught.
    """
    out = set()
    for args in (('diff', '--name-only', '--no-renames', f'{base}...HEAD'),
                 ('diff', '--name-only', '--no-renames', 'HEAD'),
                 ('diff', '--name-only', '--no-renames', '--cached')):
        got = _test_removed_git(root, *args)
        if got:
            out.update(one for one in got.splitlines() if one.strip())
    return sorted(out)


def _test_removed_show(root: Path, base: str, rel: str):
    """The file at the base commit; None when the base has no such path."""
    got = _test_removed_git(root, 'show', f'{base}:{rel}', text=False)
    if got is None:
        return None
    return got.decode('utf-8', errors='replace')


def _test_removed_head_names(root: Path, touched) -> tuple:
    """Every test name standing in a test file of the head, and the files that do not parse.

    The search covers the whole head, not only the touched files: a test moved to another
    file or folder is no removal. The touched paths are added explicitly so a path outside
    the tree walk (a dot folder) is still read.
    """
    spots = set()
    for path in file_walk(root, ('.py',)):
        try:
            rel = path.relative_to(root).as_posix()
        except ValueError:
            continue
        if _test_removed_is_test(rel):
            spots.add(rel)
    for rel in touched:
        if (root / rel).is_file():
            spots.add(rel)

    names, errors = set(), {}
    for rel in sorted(spots):
        try:
            text = (root / rel).read_text(encoding='utf-8', errors='replace')
        except OSError as bad:
            errors[rel] = f'cannot read: {bad}'
            continue
        found, error = _test_removed_names(text)
        if error:
            errors[rel] = error
            continue
        names |= found
    return names, errors


def _test_removed_names(text: str) -> tuple:
    """The test names of one module: top-level `def test_*` and `Class::test_*` methods.

    Returns:
        `(names, error)`: names as a set, and a parse error string (empty when parsed).
    """
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError) as bad:
        line = getattr(bad, 'lineno', None)
        where = f' at line {line}' if line else ''
        return set(), f'{type(bad).__name__}: {bad}{where}'
    out = set()
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            if node.name.startswith('test_'):
                out.add(node.name)
        elif isinstance(node, ast.ClassDef):
            _test_removed_class(node, node.name, out)
    return out, ''


def _test_removed_class(node, prefix: str, out: set) -> None:
    """Collect `Class::test_*` methods of a class and nested classes."""
    for child in node.body:
        if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
            if child.name.startswith('test_'):
                out.add(f'{prefix}::{child.name}')
        elif isinstance(child, ast.ClassDef):
            _test_removed_class(child, f'{prefix}::{child.name}', out)


def _test_removed_allowed(root: Path, base: str) -> tuple:
    """Names and paths allowed by `Removes test:` lines of the commits in `base..HEAD`."""
    names, files = set(), set()
    got = _test_removed_git(root, 'log', '--format=%B', f'{base}..HEAD')
    if not got:
        return names, files
    for line in got.splitlines():
        text = line.strip()
        if not text.startswith(DEPLOY_TEST_REMOVED_PREFIX):
            continue
        rest = text[len(DEPLOY_TEST_REMOVED_PREFIX):].strip()
        for part in rest.split(','):
            item = part.strip()
            if not item:
                continue
            if item.startswith(DEPLOY_TEST_REMOVED_ALL_OF):
                path = item[len(DEPLOY_TEST_REMOVED_ALL_OF):].strip()
                if path:
                    files.add(_test_removed_path(path))
            else:
                names.add(item)
    return names, files


def _test_removed_path(path: str) -> str:
    """A repo-relative path from a `Removes test: all of` line, slashes and `./` normalized."""
    return path.replace('\\', '/').removeprefix('./')


def _test_removed_file_allowed(root: Path, rel: str, allowed_files) -> bool:
    """Whether `all of <path>` covers this base file: the path is named and the file is gone."""
    if (root / rel).is_file():
        return False
    return rel in allowed_files or Path(rel).as_posix() in allowed_files


def _test_removed_what(root: Path, rel: str, name: str) -> str:
    """The finding text: the test, its file, and the ready line to paste into a commit."""
    ready = f'{DEPLOY_TEST_REMOVED_PREFIX} {name}'
    if not (root / rel).is_file():
        return (f'test `{name}` disappeared from {rel} — paste into a commit message: '
                f'`{ready}` or `{DEPLOY_TEST_REMOVED_PREFIX} '
                f'{DEPLOY_TEST_REMOVED_ALL_OF}{rel}`')
    return f'test `{name}` disappeared from {rel} — paste into a commit message: `{ready}`'


def _test_removed_row(where: str, what: str) -> dict:
    """One precheck entry of this check."""
    return {'check': DEPLOY_TEST_REMOVED_CHECK, 'level': DEPLOY_TEST_REMOVED_STOP,
            'where': where, 'what': what}


def _test_removed_note(what: str) -> dict:
    """A message about the check itself, not a finding: `level` is empty on purpose."""
    return {'check': DEPLOY_TEST_REMOVED_CHECK, 'level': '', 'where': '', 'what': what}


def _test_removed_git(root: Path, *args: str, text: bool = True):
    """A git answer, or None when git is missing, times out, or says no."""
    try:
        got = subprocess.run(['git', '-C', str(root), *args], capture_output=True,
                             check=False, timeout=DEPLOY_TEST_REMOVED_TIMEOUT,
                             text=text,
                             encoding='utf-8' if text else None,
                             errors='replace' if text else None)
    except (OSError, subprocess.SubprocessError):
        return None
    if got.returncode != 0:
        return None
    return got.stdout
