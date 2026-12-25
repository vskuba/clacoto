"""
Every hook and checkpoint of Claude Code is called by file at an absolute path — without
PYTHONPATH and from whatever directory lands on it (`python3 <layer>/src/clacoto/hook_/claude_hook/x.py`).
The requirement for every file: on an empty JSON input exit silently (or with its own
native decision), without a traceback — the `import clacoto_path` wrapper is mandatory.
"""
import subprocess
import sys
from pathlib import Path

import pytest

_HOOK_DIR = Path(__file__).resolve().parent.parent
_FILES = sorted(
    {p for d in (_HOOK_DIR, _HOOK_DIR / 'gate') for p in d.glob('*.py') if '_test' not in p.name}
)


@pytest.mark.parametrize('hook', _FILES, ids=lambda p: f'{p.parent.name}/{p.name}')
def test_hook_by_path_without_pythonpath(hook, tmp_path):
    """Empty JSON, a directory that is not a project, a clean environment: a silent exit without a traceback."""
    proc = subprocess.run(
        [sys.executable, str(hook)], input='{}', capture_output=True, text=True,
        cwd=tmp_path, env={'PATH': '/usr/bin:/bin', 'HOME': str(tmp_path)}, timeout=90)
    assert 'Traceback' not in proc.stderr, f'{hook.name}: {proc.stderr[-400:]}'
    assert proc.returncode == 0, f'{hook.name}: rc={proc.returncode} {proc.stderr[-300:]}'