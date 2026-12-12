"""
Раскладка проекта: имена папок `.clacoto/` — из одного конфига, а не из десятка строк.

Один файл `.clacoto/` проекта устроен одинаково во всех проектах, и задаётся раскладка
один раз — `config/layout.json` в checkout слоя:

    {"dir": ".clacoto", "core": "core", "tools": "tools", "report": "report"}

    dir     — папка проекта, где живёт всё, что относится к слою;
    core    — submodule слоя (`<dir>/<core>/`);
    tools   — инструменты проекта (`<dir>/<tools>/<тема>_/`);
    report  — артефакты слоя, в git не входят (`<dir>/<report>/`).

Точки входа в проекте нет: `cct` кладёт в PATH плагин и сам находит проект по
`core`. Прежний вход (`<dir>/bin/cct`) — только примета перехода, её снимает
`project_.project_tools migrate`.

Файл читают все, кому нужны эти имена (`project_.project_` и через него весь слой).
Читается один раз за процесс, с кешем; файла нет, файл битый или значения не годятся —
молча берутся значения по умолчанию: раскладка — настройка, а не условие жизни.

⚠ Модуль грузится рано (рядом с `clacoto_path`), поэтому здесь только stdlib:
`json`/`os`, без `pathlib` на старте.
"""
import json
import os
import re

# Значения по умолчанию: они же — эталон, которому обязаны годиться значения из файла.
PROJECT_LAYOUT_DEFAULTS = {'dir': '.clacoto', 'core': 'core', 'tools': 'tools',
                           'report': 'report'}

# Файл конфига в этом checkout слоя: `config/layout.json` в корне слоя. Модуль лежит
# на три этажа ниже (`tools/dev/project_/`), потому корень — три `dirname`-а вверх.
PROJECT_LAYOUT_FILE = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))))), 'config', 'layout.json')

# Имя папки — один сегмент пути: буква/цифра/точка/дефис/подчёркивание, не `..`.
# Пути с разделителями и точки-две в конфиге — не настройка, а поломка.
_CLACOTO_LAYOUT_NAME = re.compile(r'^[A-Za-z0-9._-]+$')

# Кеш на процесс: `{}` — ещё не читали.
_LAYOUT: dict | None = None


def project_layout() -> dict:
    """Имена папок раскладки: из `config/layout.json`, иначе — по умолчанию.

    Значение берётся одно за процесс (кеш); чтение и разбор — в первый вызов. Битый
    JSON, отсутствующий файл, неизвестные или недостойные значения — молча полный
    набор по умолчанию: половины «из конфига, половины из головы» не бывает.

    Returns:
        dict: тот же набор ключей, что `PROJECT_LAYOUT_DEFAULTS`.
    """
    global _LAYOUT
    if _LAYOUT is None:
        _LAYOUT = _read()
    return dict(_LAYOUT)


def _read() -> dict:
    """Прочесть и проверить конфиг; любой сбой — значения по умолчанию."""
    try:
        with open(PROJECT_LAYOUT_FILE, encoding='utf-8') as fh:
            raw = json.load(fh)
    except (OSError, ValueError):
        return dict(PROJECT_LAYOUT_DEFAULTS)
    if not isinstance(raw, dict):
        return dict(PROJECT_LAYOUT_DEFAULTS)
    out = {}
    for key, default in PROJECT_LAYOUT_DEFAULTS.items():
        value = raw.get(key, default)
        if not _ok_name(value):
            return dict(PROJECT_LAYOUT_DEFAULTS)      # одно сомнительное — сомнительны все
        out[key] = value
    return out


def _ok_name(value) -> bool:
    """Имя папки годится: непустой один сегмент, не точка и не точка-две."""
    return (isinstance(value, str) and value not in ('.', '..')
            and bool(_CLACOTO_LAYOUT_NAME.match(value)))
