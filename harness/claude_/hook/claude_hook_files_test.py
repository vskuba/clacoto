"""
Каждый хук и заставу Claude Code вызывает файлом по абсолютному пути — без
PYTHONPATH и из попавшегося каталога (`python3 <слой>/harness/claude_/hook/x.py`).
Требование к каждому файлу: на пустом JSON-вводе молча (или своим штатным
решением) выйти, без traceback — обвязка `import clacoto_path` обязательна.
"""
import subprocess
import sys
from pathlib import Path

import pytest

_HOOK_DIR = Path(__file__).resolve().parent
_FILES = sorted(
    {p for d in (_HOOK_DIR, _HOOK_DIR / 'gate') for p in d.glob('*.py') if '_test' not in p.name}
)


@pytest.mark.parametrize('hook', _FILES, ids=lambda p: f'{p.parent.name}/{p.name}')
def test_hook_by_path_without_pythonpath(hook, tmp_path):
    """Пустой JSON, каталог — не проект, окружение — чистое: молчаливый выход без traceback."""
    proc = subprocess.run(
        [sys.executable, str(hook)], input='{}', capture_output=True, text=True,
        cwd=tmp_path, env={'PATH': '/usr/bin:/bin', 'HOME': str(tmp_path)}, timeout=90)
    assert 'Traceback' not in proc.stderr, f'{hook.name}: {proc.stderr[-400:]}'
    assert proc.returncode == 0, f'{hook.name}: rc={proc.returncode} {proc.stderr[-300:]}'
