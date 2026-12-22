"""
Pinned dependencies: the uv lock, its exported requirements, and the drift gate.

Search: pin dependencies uv lock, export pinned requirements, lock drift check, deps changed lock
stale, regenerate uv lock and export, requirements-pinned install.
Documentation: deploy_precheck

Every venv rebuild used to pull new versions because nothing was pinned (`>=` floors, no `==`).
The fix is a committed `uv.lock` per repository that has dependencies, plus a committed
`requirements-pinned.txt` exported from it, and installer paths that install FROM the export
instead of the unpinned floors. This module owns the mechanic:

* `deploy_lock_regenerate(root, ...)` runs `uv lock` then `uv export` to refresh both files;
* `deploy_lock_drift(base)` is the precheck `lock` gate: a dependency declaration that changed
  without the lock being regenerated is a `stop` (the pin would silently drift), and a lock that
  changed without the export being refreshed is a `stop` too (the installer reads the export).

The drift gate is pure file and git reads — it never invokes uv, so it runs anywhere the precheck
runs. Regeneration is the only half that needs uv on PATH.

    PYTHONPATH=src:. python -m clacoto.deploy_.deploy_lock .            # regenerate lock + export
    PYTHONPATH=src:. python -m clacoto.deploy_.deploy_lock . --check    # the drift findings
"""
import argparse
import subprocess
import sys
from pathlib import Path

from clacoto_tools.git_.git_ref import git_ref_default_branch

# The committed lock and the exported pinned requirements the installers read.
DEPLOY_LOCK_FILE = 'uv.lock'
DEPLOY_LOCK_EXPORT = 'requirements-pinned.txt'

# The dependency declarations watched by the drift gate: the project manifest, the legacy setup
# script, the workspace member manifest of the monorepo (`clacoto-tools/`), and every requirements
# half. A change to any of them must carry a regenerated lock.
DEPLOY_LOCK_MANIFESTS = ('pyproject.toml', 'setup.py', 'clacoto-tools/pyproject.toml')

# The fallback base ref when the repository has no local default branch to name.
DEPLOY_LOCK_BASE = 'origin/master'


def deploy_lock_regenerate(root='.', extras=(), no_emit=(), export=DEPLOY_LOCK_EXPORT,
                           runner=None) -> dict:
    """Refresh `uv.lock` and the exported pinned requirements; one report dict.

    Search: regenerate uv lock and pinned export, uv lock then uv export, refresh pinned requirements.

    Runs `uv lock` then `uv export --no-emit-project --no-emit-workspace --no-hashes
    --format requirements-txt` (plus `--extra` per `extras` and `--no-emit-package` per
    `no_emit`) into `export`. `--no-emit-workspace` matters in the monorepo: the default
    export of a workspace emits every member as an editable `-e ./clacoto-tools` line,
    and an editable line in the pinned file breaks the plugin venv (its cache is replaced
    on update, an editable path would die with it) — the members are installed from their
    own source floors or a local non-editable install instead. `runner` replaces
    `subprocess.run` (the tests record the calls). A failed uv is an `error` in the
    report, never an exception — the caller decides whether to hold.

    Args:
        root: the repository root holding pyproject.toml.
        extras: extra names to include in the export (e.g. `('tools',)` for the base venv).
        no_emit: package names to leave out of the export (e.g. `('clacoto',)` for an extension).
        export: the export file name, repo-relative.
        runner: a `subprocess.run` replacement; None — the real one.

    Returns:
        dict: `{lock, export, commands, error}` — the two file paths, the commands run, and an
        error message when uv failed (else None).
    """
    base = Path(root).resolve()
    run = runner if runner is not None else subprocess.run
    export_path = base / export
    lock_cmd = ['uv', 'lock']
    export_cmd = ['uv', 'export', '--no-emit-project', '--no-emit-workspace', '--no-hashes',
                  '--format', 'requirements-txt', '--output-file', str(export_path)]
    for one in extras:
        export_cmd += ['--extra', one]
    for one in no_emit:
        export_cmd += ['--no-emit-package', one]
    report = {'lock': str(base / DEPLOY_LOCK_FILE), 'export': str(export_path),
              'commands': [' '.join(lock_cmd), ' '.join(export_cmd)], 'error': None}
    for cmd in (lock_cmd, export_cmd):
        got = run(cmd, cwd=str(base), capture_output=True, text=True, check=False)
        if getattr(got, 'returncode', 1) != 0:
            report['error'] = (f'`{" ".join(cmd)}` failed (exit {getattr(got, "returncode", "?")}): '
                               f'{(getattr(got, "stderr", "") or "").strip()}')
            break
    return report


def deploy_lock_drift(base, changed=None, base_ref=None) -> list:
    """The precheck `lock` findings: deps moved without the lock, or the lock without the export.

    Search: lock drift gate, deps changed lock not regenerated, export stale finding.

    A repository-level check (like `plugin`/`smoke`): it reads the dependency declarations and
    compares them with the base ref, ignoring the code-only `going` selection. A dependency
    declaration that changed while `uv.lock` did not is a `stop`; a lock that changed while the
    committed export did not is a `stop`. No lock at all is a `look` when deps changed (adopt
    pinning) and a note otherwise. No dependency declarations — a note, skipped.

    Args:
        base: the repository root.
        changed: the departing file set (repo-relative); None — computed from git here.
        base_ref: the ref whose copy is compared; None — the local default branch
            (origin/HEAD's target, else master/main), falling back to `origin/master`.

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
    if export.is_file() and DEPLOY_LOCK_FILE in changed and DEPLOY_LOCK_EXPORT not in changed:
        out.append(_lock_row('stop', DEPLOY_LOCK_EXPORT,
                             'uv.lock changed but requirements-pinned.txt was not re-exported — '
                             'the installers read the export (python -m clacoto.deploy_.deploy_lock)'))
    return out


def _lock_dep_moved(base: Path, name: str, changed: set, ref: str) -> bool:
    """Whether a dependency declaration's dep-bearing content differs from the base ref.

    A file not in the departing change did not move. For any `pyproject.toml` — the root
    manifest and a workspace member's alike — only the dependency arrays and
    `[tool.uv.sources]` are compared (a version bump alone is not a dep change); for
    setup.py and the requirements halves the whole text is the declaration.
    """
    if name not in changed:
        return False
    now = _lock_read(base / name)
    before = _lock_show(base, name, ref)
    if before is None:
        return True                                   # a new declaration is a change
    if name == 'pyproject.toml' or name.endswith('/pyproject.toml'):
        return _lock_pyproject_deps(now) != _lock_pyproject_deps(before)
    return now != before


def _lock_pyproject_deps(text: str):
    """The dep-bearing slice of a pyproject: dependencies, optional-dependencies, uv sources.

    Parsed with tomllib where available; without it (Python 3.10) the whole text is the
    signature — a conservative fallback that over-reports rather than misses a dep change.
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
    return (project.get('dependencies'), project.get('optional-dependencies'),
            (data.get('tool') or {}).get('uv', {}).get('sources'))


def _lock_base_ref(base: Path) -> str:
    """The ref the lock check compares against: local default branch, else `DEPLOY_LOCK_BASE`."""
    try:
        return git_ref_default_branch(base)
    except Exception:                  # noqa: BLE001 — no git, no default branch: keep the fallback
        return DEPLOY_LOCK_BASE


def _lock_changed(base: Path, ref=None) -> set:
    """The departing file set (all kinds, not only code): base ref...HEAD, working tree, index."""
    ref = ref or _lock_base_ref(base)
    out = set()
    for args in (['diff', '--name-only', f'{ref}...HEAD'],
                 ['diff', '--name-only', 'HEAD'],
                 ['diff', '--name-only', '--cached']):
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
    got = subprocess.run(['git', '-C', str(base), 'show', f'{ref}:{name}'],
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
    ap.add_argument('--extra', action='append', default=[], help='an extra to include in the export')
    ap.add_argument('--no-emit-package', action='append', default=[],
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
