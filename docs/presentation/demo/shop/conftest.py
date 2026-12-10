# Импорты для `pytest project_ai`: свои инструменты и общий слой без установки.
# Точку входа (`project_ai/bin/project_ai`) PYTHONPATH задаёт сама; этот файл — для тестов.
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
for _p in (ROOT / 'project_ai', ROOT / 'py_modules'):
    if _p.is_dir() and str(_p) not in sys.path:
        sys.path.insert(0, str(_p))
