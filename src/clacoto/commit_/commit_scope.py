"""
Staging own paths in a tree where several work: own files, foreign lines.

Search: stage own changes, commit scope by subsystem, separate foreign lines, what to commit, staged modules without doc line.

A parallel shift edits the working tree — foreign changes sit next to
own ones in one `git status`. Taking everything with a star — drag foreign into own commit;
taking from memory — drag a half. Plus the project rule: a module change goes
as one change with a doc line — easy to forget the docstring line in `.claude/docs`.

The tool answers two questions: what is changed by subsystems (with the last
file edit — to see the foreign) and which staged modules go into the commit
without their own line in the docs. File names come from git, it knows nothing about the project.
"""
import argparse
import subprocess
from pathlib import Path

from clacoto.config_.config_root import (CLACOTO_ARTIFACT_DIRS, CLACOTO_DIR,
                                         CLACOTO_LEGACY_DIR, PROJECT_LEGACY_TOOLS_DIR)


def commit_scope_changes(root='.') -> list[dict]:
    """What is changed in the tree by subsystems: file, status, last edit.

    Args:
        root: git tree root.

    Returns:
        [{'file', 'status', 'area', 'last'}, ...]: `area` — the top layer of the path
        (subsystem), `last` — the last file edit (`short name: subject`),
        by it the foreign is visible: own edit here is the one not yet in history.
    """
    base = Path(root).resolve()
    done = subprocess.run(['git', 'status', '--porcelain'], cwd=str(base),
                          capture_output=True, text=True, timeout=10)
    out = []
    for line in (done.stdout or '').splitlines():
        status, where = line[:2], line[3:].split(' -> ')[-1].strip('"')
        out.append({'file': where, 'status': status.strip() or '?',
                    'area': Path(where).parts[0] if Path(where).parts else '',
                    'last': _last(base, where)})
    out.sort(key=lambda c: (c['area'], c['file']))
    return out


def commit_scope_guard(root='.') -> list[dict]:
    """Staged modules without their own line in the also staged docs — a hole in the change.

    Args:
        root: git tree root.

    Returns:
        [{'module', 'docs_touched'}]: changed `.py` in the tools directory
        (`.clacoto/`, for non-migrated — `src/`), whose name was not
        found in any staged `.md` — the doc does not go in this commit.
    """
    base = Path(root).resolve()
    staged = subprocess.run(['git', 'diff', '--cached', '--name-only'],
                            cwd=str(base), capture_output=True, text=True,
                            timeout=10).stdout.splitlines()
    mods = {Path(s).stem for s in staged if s.endswith('.py') and _staged_code(Path(s))}
    docs = '\n'.join(_diff_cached(base, s) for s in staged
                     if s.endswith('.md'))
    return [{'module': m, 'docs_touched': False}
            for m in sorted(mods) if m not in docs]


def _staged_code(rel: Path) -> bool:
    """The path leads to a module of the tools directory: under `.clacoto/` artifacts are not code."""
    if rel.parts[0] == PROJECT_LEGACY_TOOLS_DIR:
        return len(rel.parts) > 1
    return (rel.parts[0] in (CLACOTO_DIR, CLACOTO_LEGACY_DIR) and len(rel.parts) > 2
            and rel.parts[1] not in CLACOTO_ARTIFACT_DIRS)


# ── implementation details ──

def _last(base: Path, where: str) -> str:
    """The last commit that touched the file: `name: subject` — the foreign is visible at once."""
    done = subprocess.run(['git', 'log', '-1', '--format=%an: %s', '--', where],
                          cwd=str(base), capture_output=True, text=True, timeout=10)
    return (done.stdout or '').strip()[:120]


def _diff_cached(base: Path, where: str) -> str:
    done = subprocess.run(['git', 'diff', '--cached', '--', where], cwd=str(base),
                          capture_output=True, text=True, timeout=10)
    return done.stdout or ''


if __name__ == '__main__':
    ap = argparse.ArgumentParser(
        description='What is changed by subsystems and what would go into the commit without a doc.')
    ap.add_argument('--root', default='.')
    ns = ap.parse_args()
    last = ''
    for c in commit_scope_changes(ns.root):
        if c['area'] != last:
            print(f'\n— {c["area"]}')
            last = c['area']
        print(f'  [{c["status"]}] {c["file"]}  ← {c["last"]}')
    holes = commit_scope_guard(ns.root)
    for h in holes:
        print(f'  without a doc line in this change: {h["module"]}')
