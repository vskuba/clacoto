"""
Pinned dependencies: the uv lock, its exported requirements, and the drift check.

Search: pin dependencies uv lock, export pinned requirements, lock drift check, deps changed lock
stale, regenerate uv lock and export, requirements-pinned install.
Documentation: deploy_precheck

Every venv rebuild used to pull new versions because nothing was pinned (`>=` floors, no `==`).
The fix is a committed `uv.lock` per repository that has dependencies, plus a committed
`requirements-pinned.txt` exported from it, and installer paths that install FROM the export
instead of the unpinned floors. This module owns the mechanic:

* `deploy_lock_regenerate(root, ...)` runs `uv lock` then `uv export` to refresh both files;
* `deploy_lock_drift(base)` is the precheck `lock` check: a dependency declaration that changed
  without the lock being regenerated is a `stop` (the pin would silently drift), and a lock that
  changed without the export being refreshed is a `stop` too (the installer reads the export).

The drift check is pure file and git reads — it never invokes uv, so it runs anywhere the precheck
runs. Regeneration is the only half that needs uv on PATH.

    PYTHONPATH=src:. python -m clacoto.deploy_.deploy_lock .            # regenerate lock + export
    PYTHONPATH=src:. python -m clacoto.deploy_.deploy_lock . --check    # the drift findings
"""
import argparse
import re
import subprocess
import sys
from pathlib import Path

from clacoto_tools.git_.git_ref import git_ref_default_branch

# The committed lock and the exported pinned requirements the installers read.
DEPLOY_LOCK_FILE = 'uv.lock'
DEPLOY_LOCK_EXPORT = 'requirements-pinned.txt'

# The dependency declarations watched by the drift check: the project manifest, the legacy setup
# script, the workspace member manifest of the monorepo (`clacoto-tools/`), and every requirements
# half. A change to any of them must carry a regenerated lock.
DEPLOY_LOCK_MANIFESTS = ('pyproject.toml', 'setup.py', 'clacoto-tools/pyproject.toml')

# The fallback base ref when the repository has no local default branch to name.
DEPLOY_LOCK_BASE = 'origin/master'


def deploy_lock_regenerate(root='.', extras=None, no_emit=None, export=DEPLOY_LOCK_EXPORT,
                           runner=None) -> dict:
    """Refresh `uv.lock` and the exported pinned requirements; one report dict.

    Search: regenerate uv lock and pinned export, uv lock then uv export, refresh pinned requirements.

    Runs `uv lock` then `uv export --no-emit-project --no-emit-workspace --no-hashes
    --format requirements-txt` (plus `--extra` per `extras` and `--no-emit-package` per
    `no_emit`) into `export`. `--no-emit-workspace` matters in the monorepo: the default
    export of a workspace emits every member as an editable `-e ./clacoto-tools` line,
    and an editable line in the pinned file breaks the plugin venv (its cache is replaced
    on update, an editable path would die with it) — the members are installed from their
    own source floors or a local non-editable install instead. The export command writes the
    repo-relative `export` name, so the header records no machine-specific absolute path.
    When `extras` or `no_emit` is None, the values already in the existing export header are
    kept (an add-on's `--no-emit-package clacoto` must survive regeneration); an explicit
    value replaces the header's value. `runner` replaces `subprocess.run` (the tests record
    the calls). A failed uv is an `error` in the report, never an exception — the caller
    decides whether to hold.

    Args:
        root: the repository root holding pyproject.toml.
        extras: extra names to include in the export (e.g. `('tools',)` for the base venv);
            None — keep the existing export header's `--extra` values.
        no_emit: package names to leave out of the export (e.g. `('clacoto',)` for an extension);
            None — keep the existing export header's `--no-emit-package` values.
        export: the export file name, repo-relative.
        runner: a `subprocess.run` replacement; None — the real one.

    Returns:
        dict: `{lock, export, commands, error}` — the two file paths, the commands run, and an
        error message when uv failed (else None).
    """
    base = Path(root).resolve()
    run = runner if runner is not None else subprocess.run
    export_path = base / export
    header = _lock_export_header(export_path)
    extras = header['extra'] if extras is None else tuple(extras)
    no_emit = header['no_emit'] if no_emit is None else tuple(no_emit)
    commands = _lock_command_argv(extras, no_emit, export)
    report = {'lock': str(base / DEPLOY_LOCK_FILE), 'export': str(export_path),
              'commands': [' '.join(one) for one in commands], 'error': None}
    for cmd in commands:
        got = run(cmd, cwd=str(base), capture_output=True, text=True, check=False)
        if getattr(got, 'returncode', 1) != 0:
            report['error'] = (f'`{" ".join(cmd)}` failed (exit {getattr(got, "returncode", "?")}): '
                               f'{(getattr(got, "stderr", "") or "").strip()}')
            break
    return report


def deploy_lock_drift(base, changed=None, base_ref=None, runner=None) -> list:
    """The precheck `lock` findings: deps moved without the lock, or the lock without the export.

    Search: lock drift gate, deps changed lock not regenerated, export stale finding.

    A repository-level check (like `plugin`/`smoke`): it reads the dependency declarations and
    compares them with the base ref, ignoring the code-only `going` selection. A dependency
    declaration that changed while `uv.lock` did not is a `stop`; a lock that changed while the
    committed export did not is a `stop`, unless the lock still exports to the same rows (an
    extra the export leaves out moved). No lock at all is a `look` when deps changed (adopt
    pinning) and a note otherwise. No dependency declarations — a note, skipped.

    Args:
        base: the repository root.
        changed: the departing file set (repo-relative); None — computed from git here.
        base_ref: the ref whose copy is compared; None — the local default branch
            (origin/HEAD's target, else master/main), falling back to `origin/master`.
        runner: replaces `subprocess.run` for the comparison export (tests).

    Returns:
        list[dict]: precheck entries `{check: 'lock', level, where, what}`; an empty `level` is a
        note about the check itself.
    """
    base = Path(base).resolve()
    ref = base_ref or _lock_base_ref(base)
    sources = [one for one in DEPLOY_LOCK_MANIFESTS if (base / one).is_file()]
    sources += sorted(one.name for one in base.glob('requirements*.txt'))
    if not sources:
        return [_lock_note('no dependency declarations — skipped')]
    if changed is None:
        changed = _lock_changed(base, ref)
    lock = base / DEPLOY_LOCK_FILE
    export = base / DEPLOY_LOCK_EXPORT
    moved = [one for one in sources if _lock_dep_moved(base, one, changed, ref)]
    out = []
    if not lock.is_file():
        if moved:
            out.append(_lock_row('look', ', '.join(moved),
                                 'dependencies changed but there is no uv.lock — run `uv lock` '
                                 'to pin them (deploy_lock)'))
        else:
            out.append(_lock_note('no uv.lock — pinning not adopted'))
        return out
    if moved and DEPLOY_LOCK_FILE not in changed:
        out.append(_lock_row('stop', ', '.join(moved),
                             'dependency declarations changed but uv.lock was not regenerated — '
                             'run `uv lock` (python -m clacoto.deploy_.deploy_lock)'))
    if (export.is_file() and DEPLOY_LOCK_FILE in changed and DEPLOY_LOCK_EXPORT not in changed
            and not _lock_export_stands(base, runner)):
        out.append(_lock_row('stop', DEPLOY_LOCK_EXPORT,
                             'uv.lock changed but requirements-pinned.txt was not re-exported — '
                             'the installers read the export (python -m clacoto.deploy_.deploy_lock)'))
    return out


def deploy_lock_commands(root='.', extras=None, no_emit=None, export=DEPLOY_LOCK_EXPORT,
                         header=None) -> list:
    """The `uv lock` then `uv export` command lines regeneration would run, without running.

    Search: dry-run uv lock export commands, planned lock regeneration command lines.

    The commands run in `root` (their working directory); the export's `--output-file` is the
    repo-relative `export` name. `extras` and `no_emit` — None keeps the values from the export
    header at `root/export`; `header` supplies that header text instead of reading the file (a
    dry run whose worktree does not exist yet reads the default-branch copy).
    """
    base = Path(root).resolve()
    flags = _lock_export_header_text(
        header if header is not None else _lock_read(base / export))
    extras = flags['extra'] if extras is None else tuple(extras)
    no_emit = flags['no_emit'] if no_emit is None else tuple(no_emit)
    return [' '.join(one) for one in _lock_command_argv(extras, no_emit, export)]


def _lock_command_argv(extras, no_emit, export) -> list:
    """The two regeneration argv lists: `uv lock`, then the export into the relative name."""
    return [
        ['uv', 'lock'],
        [*_lock_export_command(extras, no_emit), '--output-file', export],
    ]


def _lock_export_header(path: Path) -> dict:
    """The `--extra` and `--no-emit-package` values named in an existing uv export header."""
    try:
        text = Path(path).read_text(encoding='utf-8', errors='replace')
    except OSError:
        text = ''
    return _lock_export_header_text(text)


def _lock_export_header_text(text: str) -> dict:
    """The `--extra` and `--no-emit-package` values named in export header text."""
    flags = {'extra': [], 'no_emit': []}
    for line in str(text or '').splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        if not stripped.startswith('#'):
            break
        for option, key in (('extra', 'extra'), ('no-emit-package', 'no_emit')):
            for match in re.finditer(
                    rf'--{option}(?:=|\s+)([A-Za-z0-9][A-Za-z0-9._-]*)', stripped):
                value = match.group(1)
                if value not in flags[key]:
                    flags[key].append(value)
    return flags


def _lock_export_command(extras, no_emit) -> list:
    """The uv export command of this layer, without its destination."""
    cmd = ['uv', 'export', '--no-emit-project', '--no-emit-workspace', '--no-hashes',
           '--format', 'requirements-txt']
    for one in extras:
        cmd += ['--extra', one]
    for one in no_emit:
        cmd += ['--no-emit-package', one]
    return cmd


def _lock_export_stands(base: Path, runner=None) -> bool:
    """Whether the lock still exports to the committed rows; False when uv cannot answer.

    `--frozen --offline` reads the lock alone: nothing is resolved and nothing is written.
    """
    path = base / DEPLOY_LOCK_EXPORT
    header = _lock_export_header(path)
    run = runner if runner is not None else subprocess.run
    try:
        got = run([*_lock_export_command(header['extra'], header['no_emit']), '--frozen',
                   '--offline'], cwd=str(base), capture_output=True, text=True, check=False)
    except OSError:
        return False
    return got.returncode == 0 and _lock_export_rows(got.stdout) == _lock_export_rows(_lock_read(path))


def _lock_export_rows(text: str) -> list:
    """The requirement rows of an export: no comments, no blank lines."""
    rows = (line.strip() for line in str(text or '').splitlines())
    return [one for one in rows if one and not one.startswith('#')]


def _lock_dep_moved(base: Path, name: str, changed: set, ref: str) -> bool:
    """Whether a dependency declaration's dep-bearing content differs from the base ref.

    A file not in the departing change did not move. For any `pyproject.toml` — the root
    manifest and a workspace member's alike — only the dependency arrays and
    `[tool.uv.sources]` are compared (a version bump alone is not a dep change); in the
    requirements halves the version of a package this repository builds itself is left out,
    for the lock takes it from the tree; anything else there, and setup.py, is compared whole.
    """
    if name not in changed:
        return False
    now = _lock_read(base / name)
    before = _lock_show(base, name, ref)
    if before is None:
        return True                                   # a new declaration is a change
    if name == 'pyproject.toml' or name.endswith('/pyproject.toml'):
        return _lock_pyproject_deps(now) != _lock_pyproject_deps(before)
    if name.startswith('requirements'):
        own = _lock_own_packages(base)
        return _lock_requirement_rows(now, own) != _lock_requirement_rows(before, own)
    return now != before


def _lock_own_packages(base: Path) -> set:
    """The names of the packages the repository builds itself, from its own manifests."""
    found = set()
    for one in DEPLOY_LOCK_MANIFESTS:
        if one.endswith('pyproject.toml') and (base / one).is_file():
            named = re.search(r'(?ms)^\[project\]\s*$.*?^name\s*=\s*["\']([^"\']+)', _lock_read(base / one))
            if named:
                found.add(re.sub(r'[-_.]+', '-', named[1]).lower())
    return found


def _lock_requirement_rows(text: str, own: set) -> list:
    """The rows of a requirements file, without the version of the `own` packages."""
    rows = []
    for row in text.splitlines():
        named = re.match(r'([A-Za-z0-9][A-Za-z0-9._-]*)(\[[^\]]*\])?\s*[<>=!~]', row)
        mine = named and re.sub(r'[-_.]+', '-', named[1]).lower() in own
        rows.append(named[1] + (named[2] or '') if mine else row)
    return rows


def _lock_pyproject_deps(text: str):
    """The dep-bearing slice of a pyproject: dependencies, optional-dependencies, uv sources.

    Parsed with tomllib where available; without it (Python 3.10) the whole text is the
    signature — a conservative fallback that over-reports rather than misses a dep change.
    A git-sourced package's lock record has its source commit but not its version floor, so
    the floor is left out of the signature for such a package. A source change, a package
    change, a registry floor change and an optional-dependencies change still move it.
    """
    try:
        import tomllib
    except ImportError:                               # pragma: no cover — 3.10 fallback
        return text
    try:
        data = tomllib.loads(text)
    except ValueError:
        return text
    project = data.get('project') or {}
    sources = (data.get('tool') or {}).get('uv', {}).get('sources')
    git_names = _lock_git_source_names(sources)
    dependencies = _lock_dependency_signature(project.get('dependencies'), git_names)
    optional = project.get('optional-dependencies')
    if isinstance(optional, dict):
        optional = {key: _lock_dependency_signature(value, git_names)
                    for key, value in optional.items()}
    return dependencies, optional, sources


def _lock_git_source_names(sources):
    """Normalized package names whose `[tool.uv.sources]` entry is a git source."""
    names = set()
    if not isinstance(sources, dict):
        return names
    for key, raw in sources.items():
        rows = raw if isinstance(raw, list) else [raw]
        if any(isinstance(row, dict) and row.get('git') for row in rows):
            names.add(_lock_normalize_name(key))
    return names


def _lock_dependency_signature(dependencies, git_names):
    """Dependencies with version floors dropped only for git-sourced packages."""
    if not isinstance(dependencies, list):
        return dependencies
    out = []
    for one in dependencies:
        text = str(one)
        if isinstance(one, str):
            requirement, sep, marker = text.partition(';')
            match = re.match(
                r'^([A-Za-z0-9][A-Za-z0-9._-]*)(\[[^\]]*\])?\s*(.*)$', requirement.strip())
            if match and _lock_normalize_name(match.group(1)) in git_names:
                rest = match.group(3).strip()
                if rest.startswith(('<', '>', '=', '!', '~')):
                    text = match.group(1) + (match.group(2) or '')
                    if sep:
                        text += '; ' + marker.strip()
        out.append(text)
    return out


def _lock_normalize_name(name) -> str:
    """A PEP 503-style distribution name."""
    return re.sub(r'[-_.]+', '-', str(name or '')).lower()


def _lock_base_ref(base: Path) -> str:
    """The ref the lock check compares against: local default branch, else `DEPLOY_LOCK_BASE`."""
    try:
        return git_ref_default_branch(base)
    except Exception:                  # noqa: BLE001 — no git, no default branch: keep the fallback
        return DEPLOY_LOCK_BASE


def _lock_changed(base: Path, ref=None) -> set:
    """The departing files under `base`, relative to it: base ref...HEAD, working tree, index."""
    ref = ref or _lock_base_ref(base)
    out = set()
    for args in (['diff', '--relative', '--name-only', f'{ref}...HEAD'],
                 ['diff', '--relative', '--name-only', 'HEAD'],
                 ['diff', '--relative', '--name-only', '--cached']):
        got = subprocess.run(['git', '-C', str(base), *args],
                             capture_output=True, text=True, check=False)
        if got.returncode == 0:
            out.update(one for one in got.stdout.split('\n') if one.strip())
    return out


def _lock_read(path: Path) -> str:
    """A file's text; '' when unreadable."""
    try:
        return path.read_text(encoding='utf-8')
    except OSError:
        return ''


def _lock_show(base: Path, name: str, ref=None):
    """The base-ref copy of a file; None when the ref or the file is absent."""
    ref = ref or _lock_base_ref(base)
    got = subprocess.run(['git', '-C', str(base), 'show', f'{ref}:./{name}'],
                         capture_output=True, text=True, check=False)
    return got.stdout if got.returncode == 0 else None


def _lock_row(level: str, where: str, what: str) -> dict:
    """One lock finding entry."""
    return {'check': 'lock', 'level': level, 'where': where, 'what': what}


def _lock_note(what: str) -> dict:
    """A note about the lock check itself (empty level)."""
    return {'check': 'lock', 'level': '', 'where': '', 'what': what}


def _main(argv=None) -> int:
    """CLI: regenerate the lock and export (default), or print the drift findings with --check."""
    ap = argparse.ArgumentParser(prog='deploy_lock',
                                 description='Pin dependencies: regenerate uv.lock and the '
                                             'exported requirements-pinned.txt, or check drift.')
    ap.add_argument('root', nargs='?', default='.', help='repository root')
    ap.add_argument('--extra', action='append', default=None,
                    help='an extra to include in the export')
    ap.add_argument('--no-emit-package', action='append', default=None,
                    help='a package to leave out of the export')
    ap.add_argument('--export', default=DEPLOY_LOCK_EXPORT, help='the export file name')
    ap.add_argument('--check', action='store_true', help='print the drift findings; exit 1 on a stop')
    ns = ap.parse_args(argv)
    if ns.check:
        found = deploy_lock_drift(ns.root)
        for one in found:
            print(f"{one['level'] or 'note'}: {one['where']}: {one['what']}" if one['level']
                  else f"note: {one['what']}")
        return 1 if any(one['level'] == 'stop' for one in found) else 0
    report = deploy_lock_regenerate(ns.root, extras=ns.extra, no_emit=ns.no_emit_package,
                                    export=ns.export)
    for cmd in report['commands']:
        print(f'ran: {cmd}')
    if report['error']:
        print(f'error: {report["error"]}')
        return 1
    print(f'lock: {report["lock"]}\nexport: {report["export"]}')
    return 0


if __name__ == '__main__':
    sys.exit(_main())
