# Импорты для `pytest .clacoto`: свои инструменты и общий слой без установки.
# Точку входа (`.clacoto/bin/cct`) PYTHONPATH задаёт сама; этот файл — для тестов.
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
for _p in (ROOT / '.clacoto', ROOT / '.clacoto' / 'core', ROOT / 'clacoto'):
    if _p.is_dir() and str(_p) not in sys.path:
        sys.path.insert(0, str(_p))
