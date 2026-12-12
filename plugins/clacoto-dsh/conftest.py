# pytest: пути для тестов этого плагина, когда их зовут напрямую (`pytest plugins/clacoto-dsh`).
# Из корня репозитория сюда заглянет этаж `harness/` соседнего clacoto — этот файл страхует
# два случая: запуск изнутри плагина и случай, когда родительский корень ещё не в пути.
import sys
from pathlib import Path

_PLUGIN = Path(__file__).resolve().parent
for _floor in (_PLUGIN / 'harness', _PLUGIN / 'harness' / 'claude_dsh'):
    if str(_floor) not in sys.path:
        sys.path.insert(0, str(_floor))

try:
    import clacoto_path  # noqa: F401,E402  — этажи родительского clacoto
except ImportError:
    _root = _PLUGIN.parents[1]           # рабочая копия: <корень>/plugins/clacoto-dsh
    if (_root / 'clacoto_path.py').is_file():
        sys.path.insert(0, str(_root))
        import clacoto_path  # noqa: F401,E402
