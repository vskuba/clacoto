"""
Раскладка слоя: как находят namespace-пакеты clacoto, когда они разложены по `harness/` и `tools/<тема>/`.

Проект кладёт на путь только корень слоя (переменной `PYTHONPATH`, строкой `sys.path.insert`
или `pythonpath` в pytest-ini) — а пакеты слоя лежат этажом глубже. Этот файл один раз
раскладывает этажи по `sys.path`: сам вызывается из `sitecustomize` (когда корень слоя
попал в `PYTHONPATH`), из корневого `conftest.py` (свои тесты) и из обвязок файлов-хуков
(когда хук запускают как файл). Повторный импорт ничего не делает.

⚠ Этот файл импортируется на старте каждого python-а, у которого корень слоя на пути
(`sitecustomize`), поэтому здесь только `os`/`sys`: `pathlib` подключается лениво внутри
функций, которым нужен `Path`, — на старте он не грузится вовсе.

Порядок записей — записью позже корня слоя: собственные пакеты проекта остаются
главными, `import config` в проекте находит проект `config`, а не слой (тень
`pkgutil.extend_path` при этом работает как раньше).

Три вопроса, на которые здесь отвечают, — в одном месте:
    где корень слоя            → `layer_root` (принимает и старую плоскую раскладку),
    какие каталоги положить    → `topic_dirs` (для путей), `layer_dirs` (для списков),
    как зовётся модуль по пути → `module_name` (тот же адрес и в старой раскладке).

Сама раскладка:
    <слой>/harness/           код Claude Code: `claude_`
    <слой>/tools/<тема>/      универсальные пакеты шести тем (data, web, media, service, system, dev)
    <слой>/plugins/<плагин>/harness/   этажи плагинов: их точки расширения видны слою

⚠ Этаж плагина сам по себе слою НЕ кладётся: маркетплейс несёт весь репозиторий
каждой установкой, поэтому каталог чужого плагина есть у всех, а расширение,
замеченное молча, работало бы в процессах, где его никто не просил. Этаж виден
только когда плагин включён (`clacoto_path_plugin_enabled`) либо когда его собственный
запускатель положил его на `PYTHONPATH` — тогда раскладка его лишь не дублирует.
"""
import os
import sys

# Корень этого checkout слоя: файл лежит в нём самом. Строка, не Path — старт дешевле.
CLACOTO_PATH_CORE = os.path.dirname(os.path.abspath(__file__))

# Каталог раскладки тем, этаж кода Claude Code и каталог плагинов — имена этого checkout, не наследуются.
CLACOTO_PATH_TOOLS = 'tools'
CLACOTO_PATH_PLUGIN = 'harness'
CLACOTO_PATH_PLUGINS = 'plugins'

# Признаки checkout слоя: новые — эти файлы, старые — плоская раскладка до переезда.
_MARKER_NEW = 'clacoto_path.py'
_MARKER_OLD = ('requirements.txt', 'project_/project_.py')

_SETUP_DONE = '_clacoto_path_done'

# Где Claude Code хранит решение «плагин включён»: файл пользователя (каталог можно
# переназначить переменной `CLAUDE_CONFIG_DIR`), затем файлы проекта — по возрастанию
# приоритета. Ключ вида `<имя>@<что угодно>` в словаре `enabledPlugins`.
CLAUDE_SETTINGS_DIR_ENV = 'CLAUDE_CONFIG_DIR'
CLAUDE_SETTINGS_PROJECT = ('.claude/settings.json', '.claude/settings.local.json')
_CLAUDE_SETTINGS_TRUE = ('1', 'true', 'yes', 'on')
_PLUGIN_ENABLED = {}          # кеш решения: настройки за прогон не меняются


def clacoto_path_plugin_enabled(name, cwd=None, home=None) -> bool:
    """Включён ли плагин `name` в настройках Claude Code — по имени каталога, без имён плагинов.

    Места, по возрастанию приоритета: `~/.claude/settings.json` пользователя (каталог
    может переназначать `CLAUDE_CONFIG_DIR`), затем `.claude/settings.json` и
    `.claude/settings.local.json` проекта — проект перекрывает пользователя. Ключ —
    `enabledPlugins`, имя вида `<name>@<что угодно>`; значение из более позднего места
    перекрывает прежнее, явный false выключает. Ключа нет нигде — выключен: «включено
    по умолчанию» и есть та поломка, из-за которой чужое расширение попадало в чужие
    процессы.

    Args:
        name: имя плагина — имя каталога под `plugins/`.
        cwd: проект, чьи настройки смотреть; пусто — текущий каталог.
        home: дом, чьи настройки смотреть; пусто — `$HOME`.

    Returns:
        bool: включён ли плагин настройками.
    """
    try:
        here = str(cwd) if cwd else os.getcwd()
    except OSError:                       # каталог исчез — остаётся домашнее решение
        here = ''
    key = (str(name), here, str(home) if home else '')
    if key in _PLUGIN_ENABLED:
        return _PLUGIN_ENABLED[key]
    config = os.environ.get(CLAUDE_SETTINGS_DIR_ENV, '').strip()
    files = [os.path.join(config or os.path.join(str(home) if home else
                                                 os.path.expanduser('~'), '.claude'),
                          'settings.json')]
    if here:
        files.extend(os.path.join(here, *rel.split('/')) for rel in CLAUDE_SETTINGS_PROJECT)
    import json                           # лениво: настройки читают процессы с этажами плагинов
    state = False
    for setting in files:
        try:
            with open(setting, encoding='utf-8', errors='replace') as fh:
                plugins = json.load(fh).get('enabledPlugins')
        except (OSError, ValueError, AttributeError):     # нет файла / не JSON / не словарь
            continue
        if not isinstance(plugins, dict):
            continue
        prefix = f'{name}@'
        for one, value in plugins.items():
            if str(one).startswith(prefix):
                state = (value is True or
                         (isinstance(value, str) and value.strip().lower()
                          in _CLAUDE_SETTINGS_TRUE))
    _PLUGIN_ENABLED[key] = state
    return state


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
    core_entry = str(core) if core else CLACOTO_PATH_CORE
    added = []
    # множество реализованных путей считаем один раз: realpath по всему sys.path на каждую
    # запись — это те самые лишние миллисекунды старта
    have = _real_paths()

    # Корень слоя — сам на пути: без него `import clacoto_path` следующего круга не найдёт.
    if os.path.realpath(core_entry) not in have:
        sys.path.append(core_entry)

    for entry in clacoto_path_topic_dirs(core):
        if os.path.realpath(entry) not in have:
            added.append(entry)
            _insert_after(core_entry, entry)
            have.add(os.path.realpath(entry))
    return added


def clacoto_path_layer_root(start=None):
    """Корень слоя по файлу или каталогу внутри него; старый плоский checkout тоже.

    Новый checkout узнаётся по этому файлу, старый (проекты держат pinned submodule) —
    по паре `requirements.txt` + `project_/project_.py`. Ошибочных срабатываний нет:
    каталог темы (`tools/dev`) второго признака не имеет.

    Args:
        start: файл или каталог внутри слоя; пусто — корень этого файла.

    Returns:
        Path: корень слоя; при пустом входе — корень этого файла.
    """
    from pathlib import Path    # лениво: на старте этот путь не проходит

    if not start:
        return Path(CLACOTO_PATH_CORE)
    here = os.path.abspath(str(start))
    if os.path.isfile(here):
        here = os.path.dirname(here)
    for base in _ancestors(here):
        if os.path.isfile(os.path.join(base, _MARKER_NEW)):
            return Path(base)
        if all(os.path.exists(os.path.join(base, part)) for part in _MARKER_OLD):
            return Path(base)
    return Path(CLACOTO_PATH_CORE)


def clacoto_path_topic_dirs(core=None) -> list:
    """Каталоги этой раскладки, которые должны стоять на пути: `harness/`, каждая тема `tools/`, этаж включённого плагина.

    Строки (для `sys.path`); списки пакетов даёт `layer_dirs`. Темы и плагины находятся
    списком каталогов, а не списком из головы: новая тема или новый плагин — это папка,
    а не правка этого файла. Старая плоская раскладка даёт пустой список: там всё и так
    лежит в корне.
    """
    core = str(core) if core else CLACOTO_PATH_CORE
    dirs = []
    plugin = os.path.join(core, CLACOTO_PATH_PLUGIN)
    if os.path.isdir(plugin):
        dirs.append(plugin)
    tools = os.path.join(core, CLACOTO_PATH_TOOLS)
    if os.path.isdir(tools):
        try:
            with os.scandir(tools) as it:
                dirs.extend(sorted(
                    entry.path for entry in it
                    if entry.is_dir() and not entry.name.startswith(('__', '.'))))
        except OSError:
            pass
    # Этажи плагинов этого слоя: `plugins/<имя>/harness` — тот же принцип, что у тем:
    # плагин — это папка, а не правка этого файла. Но кладётся на путь этаж только
    # включённого плагина (`clacoto_path_plugin_enabled`): репозиторий приезжает
    # целиком каждой установкой, и без этого правила точки расширения чужих плагинов молча
    # попадали бы в процессы слоя, где их никто не включал. Свой запускатель плагина
    # кладёт этаж через PYTHONPATH сам — там раскладка его просто не дублирует.
    for floor in _plugin_floors(core):
        if clacoto_path_plugin_enabled(os.path.basename(os.path.dirname(floor))):
            dirs.append(floor)
    return dirs


def clacoto_path_layer_dirs(core=None) -> list:
    """Каталоги-пакеты слоя для списков и меток: та же витрина, что была у плоского корня.

    Новая раскладка выставляет пакеты с обоих этажей (`harness/*`, `tools/<тема>/*`) плюс
    то, что всегда лежало в корне (`docs`, `bin`); старая — детей корня как раньше.
    """
    from pathlib import Path    # лениво: список пакетов нужен спискам, не старту

    core = Path(str(core) if core else CLACOTO_PATH_CORE)
    dirs = _child_dirs(core)
    if (core / CLACOTO_PATH_TOOLS).is_dir() or (core / CLACOTO_PATH_PLUGIN).is_dir():
        dirs = [d for d in dirs if d.name not in (CLACOTO_PATH_TOOLS, CLACOTO_PATH_PLUGIN)]
        for base in (Path(one) for one in clacoto_path_topic_dirs(str(core))):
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
    if parts and parts[0] == CLACOTO_PATH_PLUGINS and parts[2:3] == [CLACOTO_PATH_PLUGIN]:
        # Этаж плагина — не часть адреса: адрес модуля не меняется от переезда
        # пакета в соседний плагин.
        parts = parts[3:]
    if parts and parts[0] == CLACOTO_PATH_PLUGIN:
        parts = parts[1:]
    elif parts and parts[0] == 'plugin':
        parts = parts[1:]                           # прежний этаж: строки статистики старых лет
    elif len(parts) > 2 and parts[0] == CLACOTO_PATH_TOOLS:
        parts = parts[2:]
    return '.'.join(parts)


def clacoto_path_module_path(module: str, core=None):
    """Файл модуля по имени: `tool_.tool_find` → `.../tools/dev/tool_/tool_find.py`; нет — None.

    Тот же адрес, что печатает `module_name`, в обе стороны и для обеих раскладок — по нему
    статистика решает, чей модуль (слой или этот проект).
    """
    from pathlib import Path    # лениво: адрес модуля статистике нужен, не старту

    parts = str(module).split('.')
    if not parts or parts == ['']:
        return None
    core = str(core) if core else CLACOTO_PATH_CORE
    # Этажи плагинов складываются в адреса независимо от включения: адрес по известному
    # имени обязан найтись, даже когда этаж не лежит на пути, — раскладка здесь не для импорта.
    floors = clacoto_path_topic_dirs(core)
    floors += [one for one in _plugin_floors(core) if one not in floors]
    for base in [core, *floors]:
        target = os.path.join(base, *parts)
        if os.path.isfile(target + '.py'):
            return Path(target + '.py')         # модуль — файл
        if os.path.isfile(os.path.join(target, '__init__.py')):
            return Path(target)                 # модуль — пакет
    return None


def clacoto_path_owner(base, path) -> str:
    """Имя области-пакета, которой принадлежит файл внутри корня (слой или каталог инструментов).

    Считает область по относительному пути: `tools/dev/tool_/tool_find.py` → `tool_`,
    `harness/claude_/hook/...` → `claude_`, плоский путь → первый компонент, как раньше.
    """
    rel = os.path.relpath(str(path), str(base)).replace(os.sep, '/')
    parts = [p for p in rel.split('/') if p not in ('', '.')]
    if parts and parts[0] == CLACOTO_PATH_PLUGINS and parts[2:3] == [CLACOTO_PATH_PLUGIN]:
        # Этаж плагина — не часть адреса: область — пакет под ним.
        parts = parts[3:]
    if parts and parts[0] == CLACOTO_PATH_TOOLS:
        return parts[2] if len(parts) > 3 else ''
    if parts and parts[0] == CLACOTO_PATH_PLUGIN:
        return parts[1] if len(parts) > 2 else ''
    return parts[0] if parts else ''


# ------------------------------------------------------------------ internals


def _plugin_floors(core=None) -> list:
    """Все этажи `plugins/<имя>/harness` раскладки, по имени плагина: каталоги, не `sys.path`."""
    core = str(core) if core else CLACOTO_PATH_CORE
    out = []
    try:
        with os.scandir(os.path.join(core, CLACOTO_PATH_PLUGINS)) as it:
            entries = sorted((e.path for e in it if e.is_dir()
                              and not e.name.startswith(('__', '.'))))
    except OSError:
        entries = []
    for one in entries:
        floor = os.path.join(one, CLACOTO_PATH_PLUGIN)
        if os.path.isdir(floor):
            out.append(floor)
    return out


def _real_paths() -> set:
    """Реализованные пути всего sys.path (PYTHONPATH бывает относительным)."""
    cwd = os.getcwd()
    return {os.path.realpath(item or cwd) for item in sys.path}


def _insert_after(anchor: str, entry: str):
    """Вставить `entry` сразу за записью `anchor`; нет якоря — в конец (тень проекта важнее порядка)."""
    want = os.path.realpath(anchor)
    index = -1
    for i, item in enumerate(sys.path):
        if os.path.realpath(item or os.getcwd()) == want:
            index = i
    if index < 0:
        sys.path.append(entry)
        return
    sys.path.insert(index + 1, entry)


def _ancestors(here: str) -> list:
    """Каталог и все его родители до корня файловой системы."""
    out = [here]
    while True:
        parent = os.path.dirname(here)
        if parent == here:
            return out
        out.append(parent)
        here = parent


def _child_dirs(base):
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
