"""
Раскладка слоя: как находят namespace-пакеты clacoto, когда они разложены по `plugin/` и `tools/<тема>/`.

Проект кладёт на путь только корень слоя (переменной `PYTHONPATH`, строкой `sys.path.insert`
или `pythonpath` в pytest-ini) — а пакеты слоя лежат этажом глубже. Этот файл один раз
раскладывает этажи по `sys.path`: сам вызывается из `sitecustomize` (когда корень слоя
попал в `PYTHONPATH`), из корневого `conftest.py` (свои тесты) и из обвязок файлов-хуков
(когда хук запускают как файл). Повторный импорт ничего не делает.

Порядок записей — записью позже корня слоя: собственные пакеты проекта остаются
главными, `import config` в проекте находит проект `config`, а не слой (тень
`pkgutil.extend_path` при этом работает как раньше).

Три вопроса, на которые здесь отвечают, — в одном месте:
    где корень слоя            → `layer_root` (принимает и старую плоскую раскладку),
    какие каталоги положить    → `topic_dirs` (для путей), `layer_dirs` (для списков),
    как зовётся модуль по пути → `module_name` (тот же адрес и в старой раскладке).

Сама раскладка:
    <слой>/plugin/            код Claude Code: `claude_`, `dsh_`
    <слой>/tools/<тема>/      универсальные пакеты шести тем (data, web, media, service, system, dev)
"""
import os
import sys
from pathlib import Path

# Корень этого checkout слоя: файл лежит в нём самом.
CLACOTO_PATH_CORE = Path(__file__).resolve().parent

# Каталог раскладки тем и каталог кода Claude Code — имена этого checkout, не наследуются.
CLACOTO_PATH_TOOLS = 'tools'
CLACOTO_PATH_PLUGIN = 'plugin'

# Признаки checkout слоя: новые — эти файлы, старые — плоская раскладка до переезда.
_MARKER_NEW = 'clacoto_path.py'
_MARKER_OLD = ('requirements.txt', 'project_/project_.py')

_SETUP_DONE = '_clacoto_path_done'


def clacoto_path_expand(core=None) -> list:
    """Разложить эту раскладку по `sys.path` и вернуть добавленные записи.

    Записи вставляются сразу за записью корня слоя (или в конец, если корня в пути нет):
    собственные пакеты проекта остаются выше, stdlib — ниже. Идемпотентно: уже стоящие
    записи не дублируются.

    Args:
        core: корень слоя; пусто — корень этого файла.

    Returns:
        list: строки sys.path, добавленные этим вызовом (пусто — всё уже стояло).
    """
    core = Path(core) if core else CLACOTO_PATH_CORE
    core_entry = str(core)
    added = []

    # Корень слоя — сам на пути: без него `import clacoto_path` следующего круга не найдёт.
    if not _on_path(core_entry):
        sys.path.append(core_entry)

    wanted = [str(d) for d in clacoto_path_topic_dirs(core)]
    for entry in wanted:
        if not _on_path(entry):
            added.append(entry)
            _insert_after(core_entry, entry)
    return added


def clacoto_path_layer_root(start=None) -> Path:
    """Корень слоя по файлу или каталогу внутри него; старый плоский checkout тоже.

    Новый checkout узнаётся по этому файлу, старый (проекты держат pinned submodule) —
    по паре `requirements.txt` + `project_/project_.py`. Ошибочных срабатываний нет:
    каталог темы (`tools/dev`) второго признака не имеет.

    Args:
        start: файл или каталог внутри слоя; пусто — корень этого файла.

    Returns:
        Path: корень слоя; при пустом входе — корень этого файла.
    """
    if not start:
        return CLACOTO_PATH_CORE
    here = Path(start).resolve()
    if here.is_file():
        here = here.parent
    for base in (here, *here.parents):
        if (base / _MARKER_NEW).is_file():
            return base
        if all((base / part).exists() for part in _MARKER_OLD):
            return base
    return CLACOTO_PATH_CORE


def clacoto_path_topic_dirs(core=None) -> list:
    """Каталоги этой раскладки, которые должны стоять на пути: `plugin/` и каждая тема `tools/`.

    Темы находятся списком каталогов, а не списком из головы: новая тема — это папка, а не
    правка этого файла. Старая плоская раскладка даёт пустой список: там всё и так лежит
    в корне.
    """
    core = Path(core) if core else CLACOTO_PATH_CORE
    dirs = []
    plugin = core / CLACOTO_PATH_PLUGIN
    if plugin.is_dir():
        dirs.append(plugin)
    tools = core / CLACOTO_PATH_TOOLS
    if tools.is_dir():
        try:
            dirs.extend(sorted(p for p in tools.iterdir() if p.is_dir() and not p.name.startswith(('__', '.'))))
        except OSError:
            pass
    return dirs


def clacoto_path_layer_dirs(core=None) -> list:
    """Каталоги-пакеты слоя для списков и меток: та же витрина, что была у плоского корня.

    Новая раскладка выставляет пакеты с обоих этажей (`plugin/*`, `tools/<тема>/*`) плюс
    то, что всегда лежало в корне (`docs`, `bin`); старая — детей корня как раньше.
    """
    core = Path(core) if core else CLACOTO_PATH_CORE
    dirs = _child_dirs(core)
    if (core / CLACOTO_PATH_TOOLS).is_dir() or (core / CLACOTO_PATH_PLUGIN).is_dir():
        dirs = [d for d in dirs if d.name not in (CLACOTO_PATH_TOOLS, CLACOTO_PATH_PLUGIN)]
        for base in clacoto_path_topic_dirs(core):
            dirs.extend(_child_dirs(base))
    return sorted(set(dirs), key=lambda p: p.name)


def clacoto_path_module_name(where, core=None) -> str:
    """Имя модуля по пути к файлу: `tools/dev/tool_/tool_find.py` → `tool_.tool_find`.

    Адрес модуля не зависит от этажа раскладки — и в старом плоском checkout, и рядом с
    точкой входа `cct` модуль зовётся одинаково. Пути проекта (не слоя) возвращаются как
    лежали: этажа раскладки у них нет.

    Args:
        where: путь к .py (или module-строка через `/`) относительно корня слоя или абсолютный.
        core: корень слоя; нужен только для абсолютных путей вне этого checkout.

    Returns:
        str: имя вида `package.module`; без `.py` на конце.
    """
    text = str(where).replace(os.sep, '/')
    if text.endswith('.py'):
        text = text[:-3]
    parts = [p for p in text.split('/') if p not in ('', '.')]
    if parts and parts[-1] == '__init__':
        parts = parts[:-1]
    if parts and parts[0] == CLACOTO_PATH_PLUGIN:
        parts = parts[1:]
    elif len(parts) > 2 and parts[0] == CLACOTO_PATH_TOOLS:
        parts = parts[2:]
    return '.'.join(parts)


def clacoto_path_module_path(module: str, core=None):
    """Файл модуля по имени: `tool_.tool_find` → `.../tools/dev/tool_/tool_find.py`; нет — None.

    Тот же адрес, что печатает `module_name`, в обе стороны и для обеих раскладок — по нему
    статистика решает, чей модуль (слой или этот проект).
    """
    parts = str(module).split('.')
    if not parts or parts == ['']:
        return None
    core = Path(core) if core else CLACOTO_PATH_CORE
    for base in [core, *clacoto_path_topic_dirs(core)]:
        target = base.joinpath(*parts)
        if target.with_suffix('.py').is_file():
            return target.with_suffix('.py')    # модуль — файл
        if (target / '__init__.py').is_file():
            return target                       # модуль — пакет
    return None



def clacoto_path_owner(base, path) -> str:
    """Имя области-пакета, которой принадлежит файл внутри корня (слой или каталог инструментов).

    Считает область по относительному пути: `tools/dev/tool_/tool_find.py` → `tool_`,
    `plugin/claude_/hook/...` → `claude_`, плоский путь → первый компонент, как раньше.
    """
    parts = Path(path).relative_to(Path(base)).parts
    if parts and parts[0] == CLACOTO_PATH_TOOLS:
        return parts[2] if len(parts) > 3 else ''
    if parts and parts[0] == CLACOTO_PATH_PLUGIN:
        return parts[1] if len(parts) > 2 else ''
    return parts[0] if parts else ''


# ------------------------------------------------------------------ internals


def _on_path(entry: str) -> bool:
    """Запись уже стоит на пути — сравнение реализованных путей (PYTHONPATH бывает относительным)."""
    want = os.path.realpath(entry)
    return any(os.path.realpath(item or os.getcwd()) == want for item in sys.path)


def _insert_after(anchor: str, entry: str):
    """Вставить `entry` сразу за записью `anchor`; нет якоря — в конец (тень проекта важнее порядка)."""
    try:
        want = os.path.realpath(anchor)
        index = max(i for i, item in enumerate(sys.path)
                    if os.path.realpath(item or os.getcwd()) == want)
    except ValueError:
        sys.path.append(entry)
        return
    sys.path.insert(index + 1, entry)


def _child_dirs(base: Path) -> list:
    """Неслужебные подкаталоги: без скрытых и без `__pycache__`."""
    try:
        return [p for p in base.iterdir() if p.is_dir() and not p.name.startswith(('__', '.'))]
    except OSError:
        return []


# ------------------------------------------------------------------ setup на импорте

# Импорт уже был (второй заход в том же процессе) — путь не трогаем.
if not getattr(sys.modules[__name__], _SETUP_DONE, False):
    clacoto_path_expand()
    setattr(sys.modules[__name__], _SETUP_DONE, True)
