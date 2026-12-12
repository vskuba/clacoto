"""Smoke по путям: каждый хук и заставу плагина зовут файлом по абсолютному пути.

Тот же договор, что у `clacoto` (`claude_hook_files_test`): вызов — `python3 <путь>` без
PYTHONPATH и из постороннего каталога; на пустом JSON-вводе файл обязан молча (или своим
штатным решением) выйти, без traceback — обвязка `import clacoto_path` обязательна.
"""
import subprocess
import sys
from pathlib import Path

import pytest

_HERE = Path(__file__).resolve().parent
_FILES = sorted(
    {p for d in (_HERE / 'hook', _HERE / 'gate') for p in d.glob('*.py') if '_test' not in p.name and p.name != '__init__.py'}
)


@pytest.mark.parametrize('hook', _FILES, ids=lambda p: f'{p.parent.name}/{p.name}')
def test_dsh_hook_by_path_without_pythonpath(hook, tmp_path):
    """Пустой JSON, каталог — не проект, окружение — чистое: молчаливый выход без traceback."""
    proc = subprocess.run(
        [sys.executable, str(hook)], input='{}', capture_output=True, text=True,
        cwd=tmp_path, env={'PATH': '/usr/bin:/bin', 'HOME': str(tmp_path)}, timeout=90)
    assert 'Traceback' not in proc.stderr, f'{hook.name}: {proc.stderr[-400:]}'
    assert proc.returncode == 0, f'{hook.name}: rc={proc.returncode} {proc.stderr[-300:]}'
