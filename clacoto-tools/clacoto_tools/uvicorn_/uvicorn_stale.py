"""
Whether the panel runs the edit or still old code: the container's start against changed files.

Search: does the panel run the edit or old code, container start against changed files, pyc newer than the module check
Documentation: uvicorn_dev

The panel's container has no `--reload`: a file on disk is changed, but the process inside
the container loaded the module at its own start — tests and requests go to the old code,
and the edit "does not work" although it does. Plus dead `.pyc`: a removed module's
compiled bytecode stays in `__pycache__` (often root-owned, you cannot remove it by hand),
and the next one to import the name gets a module that is no longer in the tree.

The module answers two questions: are the freshest edits older than the panel's process
(a restart is needed — `uvicorn_dev_up`), and which `.pyc` outlived their modules.
"""
import argparse
import subprocess
from datetime import datetime, timezone
from pathlib import Path

UVICORN_STALE_SKIP = ('.venv', '.git', 'node_modules')


def uvicorn_stale_check(root='.', service='uvicorn') -> dict:
    """Whether the running panel's code is older, and which .pyc outlived their modules.

    Search: is the running panel code older, which pyc outlived their modules, did the container pick up the edit

    Args:
        root: the project root (a git tree with changed files).
        service: a substring of the panel's compose service name.

    Returns:
        {'started': the container's start time in ISO, 'stale': [a changed file,
        changed later than the start], 'dead_pyc': [*.pyc without their .py nearby],
        'restart': bool — the edits are not older than the process, a restart is needed}.
    """
    base = Path(root).resolve()
    started = _started_at(service)
    stale = []
    if started:
        for where in _changed(base):
            path = base / where
            if path.exists():
                mtime = datetime.fromtimestamp(path.stat().st_mtime, tz=timezone.utc)
                if mtime > started:
                    stale.append(where)
    dead = []
    for cache in base.rglob('__pycache__'):
        if any(part in UVICORN_STALE_SKIP for part in cache.parts):
            continue
        for pyc in sorted(cache.glob('*.pyc')):
            stem = pyc.name.split('.')[0]
            if not (pyc.parent.parent / f'{stem}.py').exists():
                dead.append(pyc.relative_to(base).as_posix())
    return {'started': started.isoformat() if started else '',
            'stale': stale, 'dead_pyc': dead,
            'restart': bool(stale)}


# ── implementation details ──

def _started_at(service: str):
    """The service container's start time; not raised or no docker — None."""
    try:
        names = subprocess.run(['docker', 'ps', '--format',
                                '{{.Names}}\t{{.ID}}'],
                               capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return None
    for line in (names.stdout or '').splitlines():
        parts = line.split('\t')
        if len(parts) >= 2 and service in parts[0]:
            try:
                raw = subprocess.run(['docker', 'inspect', '-f',
                                      '{{.State.StartedAt}}', parts[1]],
                                     capture_output=True, text=True,
                                     timeout=10).stdout.strip()
                return datetime.fromisoformat(
                    raw.replace('Z', '+00:00')) if raw else None
            except (subprocess.SubprocessError, ValueError):
                return None
    return None


def _changed(base: Path) -> list:
    """Files changed in the git tree, without service directories."""
    done = subprocess.run(['git', 'status', '--porcelain'], cwd=str(base),
                          capture_output=True, text=True, timeout=10)
    out = []
    for line in (done.stdout or '').splitlines():
        where = line[3:].split(' -> ')[-1].strip('"')
        if not any(part in UVICORN_STALE_SKIP for part in Path(where).parts):
            out.append(where)
    return out


if __name__ == '__main__':
    ap = argparse.ArgumentParser(
        description='Does the panel run the edit or still old code: is a restart needed?')
    ap.add_argument('--root', default='.', help='the project root with changed code')
    ap.add_argument('--service', default='uvicorn')
    ns = ap.parse_args()
    r = uvicorn_stale_check(ns.root, ns.service)
    print(f'panel: since {r["started"] or "not raised"}')
    for f in r['stale']:
        print(f'  newer than the process: {f}')
    for f in r['dead_pyc']:
        print(f'  dead bytecode: {f}')
    print('a restart is needed: uvicorn_dev_up' if r['restart']
          else 'the panel runs the latest code')
    # The return code 1 — "the panel runs old code": the edit loop reads it
    # and calls a restart itself, without parsing the text.
    raise SystemExit(1 if r['restart'] else 0)
