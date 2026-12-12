"""
Пути для своих тестов: репозиторий должен запускаться чистым `python -m pytest` из корня.

Без `PYTHONPATH` и обвязок: `clacoto_path` раскладывает `hooks/`, `scripts/` и `tools/<тема>/`, и
коллекция видит тесты, а сами тесты — модули слоя по обычным именам (`tool_.tool_find`).
Запуск из другого каталога тоже работает: якорь — этот файл, а не текущий каталог.
"""
import sys
from pathlib import Path

_HERE = str(Path(__file__).resolve().parent)
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

import clacoto_path  # noqa: E402,F401  — сам раскладывает этажи при импорте
