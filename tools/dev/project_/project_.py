"""
Где корень проекта, чем в нём запускают Python и с каким окружением.

Модуль отвечает на три вопроса, которые каждый разовый скрипт выясняет заново — и
ошибается на них одинаково.

**Где корень.** Обход вверх от рабочего каталога границы репозитория не знает и
находит чужой `.env` в домашнем каталоге — та же беда, что увела `config` на счёт
от себя (см. его шапку). Корень берётся от места самого модуля:
`<корень>/.clacoto/core/tools/dev/project_/` (в прежней раскладке — без этажей),
и это верно, откуда бы процесс ни запустили.

**Чем запускать.** Системный `python3` зависимостей проекта не видит — они в
`.venv`. Отсюда `ModuleNotFoundError` на первой же строке импорта, хотя пакет
установлен.

**С каким `PYTHONPATH`.** Корень **и** `clacoto`, оба сразу: приложение
получает их из compose, тесты — из `pyproject.toml`, а разовый скрипт не получает
ниоткуда, и `from mysql_.mysql_ import …` падает. Порядок тот же, что в бою, —
модули грузятся под теми же именами, а не вторыми копиями (`clacoto.md`, §2).

**Про выкладки.** Роль работает в `<корень>/.claude/worktrees/<ветка>` — это
отдельный рабочий каталог того же репозитория. Для Python он самостоятельный
корень: свой `clacoto`, симлинки на `.env` и `.venv`. А всё, что адресуется
*репозиторием*, а не каталогом, должно смотреть на основную выкладку —
`project_main_root`.
"""
import argparse
import os
import subprocess
import sys
from pathlib import Path

# Имена папок раскладки задаёт конфиг слоя `config/layout.json` (единственная
# строка на весь слой). Читатель — сосед по пакету (`project_/project_layout.py`); нет
# его (плоская выкладка, корень слоя не на пути) — те же значения по умолчанию,
# вписанные ниже: раскладка от этого не меняется, меняется только место, где её подкрутить.
try:
    from project_.project_layout import project_layout
except ImportError:
    project_layout = None

_LAYOUT = (project_layout() if project_layout else
           {'dir': '.clacoto', 'core': 'core', 'tools': 'tools', 'report': 'report'})

# Потолок на один вопрос к git. Секунды: `rev-parse` отвечает мгновенно, а
# git в каталоге на сетевой шаре или с битым индексом висит — и вешает точку
# входа, которая всего лишь спросила, где корень.
PROJECT_GIT_TIMEOUT = 10.0

# Корневая папка проекта для всего, чем правит общий слой (Clacoto): в ней submodule
# слоя (`<dir>/core/`), свои инструменты проекта (`<dir>/tools/<ns>_/`) и артефакты
# слоя — отчёты, скрипты, данные, которые слой создаёт для проекта. Точка входа в
# проекте не живёт: `cct` кладёт в PATH плагин и сам находит проект по `core/`.
# Имя задаёт конфиг (`dir`); у немигрированных проектов инструменты ещё лежат прямо в
# `.clacoto/` (переберёт `clacoto_tool_dirs`), а до того — в `src/` и `project_ai/`
# (см. `PROJECT_LEGACY_TOOLS_DIR`). Не таблицы и не прочий код проекта.
CLACOTO_DIR = _LAYOUT['dir']

# Подпапка инструментов проекта внутри `.clacoto/`: `<dir>/tools/<тема>_/`. У проекта,
# не перенёсшего раскладку, темы лежат прямо в `.clacoto/` — их видит
# `clacoto_tool_dirs` следом за свежим корнем и переносит `project_.project_tools migrate`.
CLACOTO_TOOLS_NAME = _LAYOUT['tools']
CLACOTO_TOOLS_DIR = f'{CLACOTO_DIR}/{CLACOTO_TOOLS_NAME}'

# Прежняя папка инструментов промежуточной раскладки (`src` внутри `.clacoto/`): её
# читают обходы там, где проект не успел перенестись снова, и переносит `migrate`.
CLACOTO_SRC_LEGACY_NAME = 'src'
CLACOTO_SRC_LEGACY_DIR = f'{CLACOTO_DIR}/{CLACOTO_SRC_LEGACY_NAME}'

# Папка-прежник инструментов проекта — где `.clacoto/` жила до переименования. Живая
# там, где проект ещё не мигрировал: слой читает её вторым повсюду и переносит
# `project_.project_tools migrate --layout`.
CLACOTO_LEGACY_DIR = 'project_ai'

# Подпапки `.clacoto/`, которые слой создаёт под свои артефакты: они не namespace-ы
# инструментов и не должны попадать в опись, поиск и заставы — их перечисляет конфиг
# (`report`).
CLACOTO_ARTIFACT_DIRS = (_LAYOUT['report'],)

# Устаревший корень инструментов проекта — то, чем `.clacoto/` был до переезда.
# Живой там, где проект ещё не мигрировал: корни поиска и точка входа включают его
# последним, а `cct_setup` напоминает о переносе одной строкой.
PROJECT_LEGACY_TOOLS_DIR = 'src'

# Каталог слоя внутри проекта: submodule теперь `clacoto/`, прежде был `py_modules/` —
# имя берём от места этого модуля, а не из константы: оно верно и в checkout самого
# Clacoto, и в submodule под любым из двух имён.
CLACOTO_MODULES_DIR = Path(__file__).resolve().parents[3]

# Имя папки submodule у потребителя: свежая раскладка прячет слой в контейнере —
# `.clacoto/core/`, рядом с проектными инструментами; канонической была `clacoto/`
# в корне, прежней — `py_modules/`. Все три ищет поиск и переставляет
# `migrate --submodule`; порядок обхода — этот же: свежая первой.
# Имя папки слоя при свежей раскладке (`core` внутри `.clacoto/`, из конфига): по нему
# (плюс признак checkout внутри) слой отсекают обходы проектных инструментов.
CLACOTO_CORE_NAME = _LAYOUT['core']
CLACOTO_SUBMODULE_HOME = f'{CLACOTO_DIR}/{CLACOTO_CORE_NAME}'
CLACOTO_SUBMODULE_DIR = 'clacoto'
PROJECT_LEGACY_SUBMODULE_DIR = 'py_modules'
CLACOTO_SUBMODULE_DIRS = (CLACOTO_SUBMODULE_HOME, CLACOTO_SUBMODULE_DIR,
                          PROJECT_LEGACY_SUBMODULE_DIR)

# Упразднённая точка входа проекта: `cct` живёт в плагином `bin/` и сам находит проект,
# а `.clacoto/bin/` остаётся только приметой перехода — её снимают `migrate` и заставы.
# Адрес нужен ровно для этого — в текстах команд его быть не должно.
CLACOTO_ENTRY = f'{CLACOTO_DIR}/bin/cct'

# Прежние адреса точки входа: в папке-прежнике и, ещё раньше, в корне `bin/`
# немигрировавшего проекта; приметы перехода и `migrate` включают их следом.
CLACOTO_LEGACY_ENTRY = f'{CLACOTO_LEGACY_DIR}/bin/project_ai'
PROJECT_LEGACY_ENTRY = 'bin/project_ai'

# Имена прежнего брендинга — оставлены, чтобы код проектов импортировался как прежде;
# значения — нынешние, потому что пути слоя переехали вместе с переименованием.
PROJECT_AI_DIR = CLACOTO_DIR
PROJECT_AI_ENTRY = CLACOTO_ENTRY
PROJECT_AI_ARTIFACT_DIRS = CLACOTO_ARTIFACT_DIRS


def project_find_cmd() -> str:
    """Команда поиска по намерению — та, что можно выполнить прямо здесь.

    ⚠ Голый `python` не обещаем нигде: на части систем его нет вовсе. В проекте
    и из плагина — `cct find`: бинарь плагина в PATH сам находит проект по
    `.clacoto/core` и ищет проект вместе со слоем; вне проекта (сам
    репозиторий Clacoto без плагина) — `PYTHONPATH` и `python3`, который
    есть везде.
    """
    if _project_in_plugin() or _project_in_consumer():
        return 'cct find'
    return f'PYTHONPATH={project_layer_label()} python3 -m tool_.tool_find'


def project_entry_shown() -> str:
    """Вход для подсказок и строк запуска: `cct` — одно имя на все проекты."""
    return 'cct'


def project_exec(module: str, *args: str) -> str:
    """Запуск модуля слоя строкой, выполняемой прямо здесь (тот же выбор, что
    `project_find_cmd`: вход проекта или `PYTHONPATH=… python3 -m`)."""
    tail = (' ' + ' '.join(args)) if args else ''
    if _project_in_plugin() or _project_in_consumer():
        return f'cct {module}{tail}'
    return f'PYTHONPATH={project_layer_label()} python3 -m {module}{tail}'


def clacoto_env_value(name: str) -> str:
    """Значение переменной окружения `CLACOTO_*` с откатом на прежнюю `PROJECT_AI_*`.

    Проекты, что писали `.env` под старым именем, после обновления submodule читают
    слой как читали: слой сначала смотрит новое имя, потом старое.
    """
    value = os.environ.get(name)
    if value:
        return value
    if name.startswith('CLACOTO_'):
        return os.environ.get('PROJECT_AI_' + name[len('CLACOTO_'):], '')
    return ''


def project_layer_up(path) -> int:
    """Сколько этажей вверх от файла модуля слоя до корня слоя — по хвосту пути, без диска.

    В прежней плоской выкладке модуль лежит `<слой>/<пакет>/файл.py` (один этаж), в
    нынешней — `<слой>/tools/<тема>/<пакет>/файл.py` (три). Проверки `tools` на своём
    месте хватает: зовут только для файлов самого слоя, чужие файлы сюда не попадают.
    Арифметика не трогает диск — работает и для стендовых путей, которых нет на свете.
    """
    parts = Path(str(path)).resolve().parts
    return 3 if len(parts) >= 4 and parts[-4] == 'tools' else 1


def project_root() -> Path:
    """
    Корень проекта, в который подключён Clacoto.

    Считается от места модуля (`__file__`), а не обходом вверх от рабочего
    каталога: тот уводит в чужой репозиторий. Раскладка подсказывает, сколько
    папок вверх: у свежей слой спрятан в контейнере —
    `<корень>/.clacoto/core/tools/dev/project_/project_.py` (на два этажа глубже),
    у прежних он лежит в корне — `<корень>/.clacoto/core/project_/project_.py` (и так же
    `<корень>/py_modules/...`). В собственном checkout слой и есть корень.

    Returns:
        Абсолютный путь к корню. Для выкладки — корень самой выкладки.
    """
    layer = Path(__file__).resolve().parents[project_layer_up(__file__)]
    if layer.name == CLACOTO_CORE_NAME and layer.parent.name == CLACOTO_DIR:
        return layer.parent.parent                      # `<корень>/.clacoto/core/`
    return layer.parent                                 # `<корень>/clacoto/` или checkout


def clacoto_submodule_dirs(root=None) -> list:
    """
    Папки слоя под данным корнем, которые есть на диске: `.clacoto/core/`, `clacoto/`,
    `py_modules/` — в этом порядке (свежая раскладка первая).

    Единая точка для тех, кто ищет слой у чужого корня (пробы интерпретатора,
    статистика запусков, submodule-состояние): порядок задал `CLACOTO_SUBMODULE_DIRS`,
    новых директорий функция не создаёт.

    Args:
        root: корень проекта; пусто — `project_root()`.

    Returns:
        list[Path]: существующие папки; для checkout самого Clacoto — пустой список.
    """
    base = Path(root) if root else project_root()
    return [d for d in (base / name for name in CLACOTO_SUBMODULE_DIRS) if d.is_dir()]


def project_is_layer_dir(path) -> bool:
    """Каталог `path` — checkout общего слоя, а не проектную папку с инструментами.

    По этому предикату обходы проектных инструментов (`pytest .clacoto`, опись,
    `find`) отсекают `.clacoto/core/`: слой индексируется один раз — как общий,
    с своей подписью; иначе тысячи файлов слоя полезли бы в проектную опись.
    Признак — не только имя `core` (слишком обыденно), а имя на своём месте плюс
    признаки checkout слоя внутри.

    Args:
        path: каталог, encounter обхода (обычно `Path` внутри prune-предиката).

    Returns:
        bool: True — ветку обхода срезать: это слой, его судят в нём самом.
    """
    path = Path(path)
    if path.name != CLACOTO_CORE_NAME or path.parent.name != CLACOTO_DIR:
        return False
    # Признак checkout слоя: прежняя раскладка — пакет в корне, нынешняя — на этаже
    # `tools/dev/`, а с переездом вернее всего корневой `clacoto_path.py`.
    return any((path / one).exists() for one in
               ('clacoto_path.py', 'project_/project_.py', 'tools/dev/project_/project_.py'))


def project_layer_label() -> str:
    """Папка слоя относительно корня для подсказок: `.clacoto/core`, `clacoto`,
    `py_modules`; в собственном checkout — имя самой папки.

    Голое `CLACOTO_MODULES_DIR.name` в свежей раскладке сказало бы «core» —
    по такому пути ничего не найти; здесь — путь, который можно вставить в команду.
    """
    layer, root = CLACOTO_MODULES_DIR, project_root()
    if layer == root:
        return layer.name
    try:
        return str(layer.relative_to(root))
    except ValueError:                                 # слой вне корня — зовём как есть
        return layer.name


def clacoto_dir(root=None, part: str = '') -> Path:
    """
    Папка раскладки `.clacoto/` в корне проекта: вход `bin/`, слой `core/`, свои
    инструменты `src/` и артефакты слоя — отчёты, скрипты и данные, созданные
    слоем для этого проекта.

    Args:
        root: корень проекта; пусто — `project_root()`.
        part: подпапка или файл внутри `.clacoto/`, например 'report'.

    Returns:
        Path: `<корень>/.clacoto[/part]`; каталог может ещё не существовать.

    ⚠ Имя папки — константа `CLACOTO_DIR`: инструменты и артефакты слоя идут
    сюда, а не в скрытые каталоги и не в корень проекта. Подпапки-артефакты
    перечислены в `CLACOTO_ARTIFACT_DIRS` — в опись инструментов они не входят.
    """
    base = Path(root) if root else project_root()
    return base / CLACOTO_DIR / part if part else base / CLACOTO_DIR


def clacoto_tool_dirs(root=None) -> list:
    """
    Каталоги инструментов проекта, существующие на диске: `.clacoto/tools/`,
    `.clacoto/src/`, `.clacoto/`, `project_ai/`, `src/`.

    Единая точка для всего слоя, кому нужны namespace-ы проекта: диспетчеру, поиску,
    описи и заставам. Порядок важен: `.clacoto/tools/` первым — там свежие инструменты;
    `.clacoto/` следом — у неперенёсшего проект тем внутри проекта его записи
    перекрывают унаследованные, а перенесённые (`src/` первым) только перекрываются
    именами, но не теряются. Ни одного из каталогов — пустой список: проекта без
    инструментов это не ошибка, это библиотека.

    Args:
        root: корень проекта; пусто — `project_root()`.

    Returns:
        list[Path]: существующие каталоги; новых директорий эта функция не создаёт.
    """
    base = Path(root) if root else project_root()
    dirs = [d for d in (base / CLACOTO_TOOLS_DIR,) if d.is_dir()]
    for name in (CLACOTO_SRC_LEGACY_DIR, CLACOTO_DIR, CLACOTO_LEGACY_DIR,
                 PROJECT_LEGACY_TOOLS_DIR):
        d = base / name
        if not d.is_dir():
            continue
        if (name == CLACOTO_SRC_LEGACY_DIR and (base / CLACOTO_TOOLS_DIR).is_dir()
                and not any(d.glob('*_/'))):
            continue                                 # перенесённый `src/`: темы уже в `tools/`
        if (name == CLACOTO_DIR and any((base / one).is_dir()
                                        for one in (CLACOTO_TOOLS_DIR, CLACOTO_SRC_LEGACY_DIR))
                and not any(d.glob('*_/'))):
            continue                                 # перенесённый `.clacoto/`: темы уже в `tools/`
        if (name == CLACOTO_LEGACY_DIR and (base / CLACOTO_DIR).is_dir()
                and not any(d.glob('*_/'))):
            continue                                 # от переехавшей папки остался только старый вход
        dirs.append(d)
    return dirs


def clacoto_src_leftovers(root=None) -> list:
    """Имена того, что лежит в `.clacoto/` вне раскладки: хвосты ждут переезда в `tools/`.

    Раскладка оставляет в `.clacoto/` только `core/`, `tools/`, папки-артефакты
    и dot-файлы (`.gitignore`); всё остальное — хвосты прежних раскладок: упразднённый
    вход в `bin/`, промежуточный `src/`, темы поодиночке; их переносит
    `project_.project_tools migrate`.

    Args:
        root: корень проекта; пусто — `project_root()`.

    Returns:
        list[str]: имена детей `.clacoto/` по алфавиту; нет папки — пустой список.
    """
    base = Path(root) if root else project_root()
    keep = {CLACOTO_CORE_NAME, CLACOTO_TOOLS_NAME, *CLACOTO_ARTIFACT_DIRS}
    try:
        return sorted(e.name for e in (base / CLACOTO_DIR).iterdir()
                      if e.name not in keep and not e.name.startswith('.'))
    except OSError:
        return []


# Имена прежнего брендинга — оставлены, чтобы код проектов импортировался как прежде.
project_ai_dir = clacoto_dir
project_ai_tool_dirs = clacoto_tool_dirs


def project_layout_legacy_notice(root=None) -> str:
    """
    Одна строка об устаревшей раскладке — для `setup` и доктора; пусто — проект свеж.

    Проект живёт и по-старому (`project_ai/` или инструменты в `src/` со входом
    в `bin/project_ai`), но слой помнит, куда это переехало, и напоминает ровно один
    раз на запуск — не пилой, а строкой с готовой командой. Есть слой на месте
    (`.clacoto/core`), но в `.clacoto/` ещё лежат темы вне `tools/` — или прежний
    вход (`bin/`), или промежуточный `src/`: раскладка наполовину свежая, перенести
    остальное просит той же строкой.

    Args:
        root: корень проекта; пусто — `project_root()`.

    Returns:
        str: строка `⚠ …` с командой переноса, либо '' — напоминать не о чем.
    """
    base = Path(root) if root else project_root()
    fresh = (base / CLACOTO_SUBMODULE_HOME).is_dir() or (base / CLACOTO_ENTRY).is_file()
    if fresh:
        if clacoto_src_leftovers(base):
            return (f'⚠ устаревшая раскладка: {CLACOTO_DIR}/<тема>_/ и прежние папки → '
                    f'{CLACOTO_TOOLS_DIR}/ — project_.project_tools migrate')
        return ''                                    # слой и темы на местах — проект свеж
    if (base / CLACOTO_LEGACY_ENTRY).is_file() or (base / CLACOTO_LEGACY_DIR).is_dir():
        return (f'⚠ устаревшая раскладка: {CLACOTO_LEGACY_DIR}/ → {CLACOTO_TOOLS_DIR}/ — '
                'project_.project_tools migrate --layout')
    if (base / PROJECT_LEGACY_TOOLS_DIR).is_dir() or (base / PROJECT_LEGACY_ENTRY).is_file():
        return (f'⚠ устаревшая раскладка: {PROJECT_LEGACY_TOOLS_DIR}/ и {PROJECT_LEGACY_ENTRY}'
                f' → {CLACOTO_TOOLS_DIR}/ — '
                'project_.project_tools migrate --layout --from-src')
    return ''


def project_main_root(root=None) -> Path:
    """
    Корень основной выкладки — один и тот же для проекта и всех его worktree.

    Нужен всему, что помнит проект по каталогу, а не по рабочей копии. Живой
    пример: docker compose запоминает имя проекта от каталога, где его подняли,
    поэтому из выкладки `docker compose port <сервис> <порт>` отвечает
    «service is not running», хотя контейнер работает.

    Args:
        root: чужой checkout, для которого ищут основную выкладку (инструментам,
            нацеленным на соседний проект). Пусто — checkout самого Clacoto.

    Returns:
        Корень основной выкладки; вне git — тот же `root` (без аргумента —
        `project_root()`).
    """
    base = Path(root) if root else project_root()
    # `--git-common-dir` в обычной копии отдаёт относительный `.git`, в выкладке —
    # абсолютный путь к `.git` основной. И то и другое сводится к «родитель `.git`».
    common = project_git(base, 'rev-parse', '--git-common-dir')
    if not common:
        return base

    path = Path(common)
    if not path.is_absolute():
        path = (base / path).resolve()
    return path.parent if path.name == '.git' else base


def project_python() -> Path:
    """
    Интерпретатор проекта: из виртуального окружения, если оно есть.

    Порядок поиска — активное окружение (`VIRTUAL_ENV`), `.venv` и `venv` в корне,
    `.venv` основной выкладки, и только затем текущий интерпретатор. Последний
    шаг — честный запасной путь, а не рабочий: зависимостей проекта в нём обычно
    нет, и импорт упадёт.

    Returns:
        Путь к исполняемому файлу интерпретатора.
    """
    venv = os.environ.get('VIRTUAL_ENV')
    if venv and _executable(Path(venv) / 'bin' / 'python'):
        return Path(venv) / 'bin' / 'python'

    root = project_root()
    for candidate in (root / '.venv' / 'bin' / 'python', root / 'venv' / 'bin' / 'python'):
        if _executable(candidate):
            return candidate

    # Основную выкладку спрашиваем последней: она стоит запуска git.
    candidate = project_main_root() / '.venv' / 'bin' / 'python'
    return candidate if _executable(candidate) else Path(sys.executable)


def project_env(extra: dict | None = None, strip: tuple = ()) -> dict:
    """
    Окружение дочернего процесса: `PYTHONPATH` с корнем проекта и с `clacoto`.

    Унаследованный `PYTHONPATH` не затирается, а дописывается в хвост — свои пути
    должны побеждать.

    Args:
        extra: переменные поверх готового окружения; значения приводятся к строке.
        strip: имена унаследованных переменных, которые дочернему процессу не
            достаются (с хвостовым `*` — префикс целиком). Без этого чужой шум
            побеждает проект: `config` читает `.env` без `override`, и то, что
            уже пришло в `os.environ`, из `.env` уже не вытеснить.

    Returns:
        Словарь, готовый для `subprocess(env=…)`.
    """
    root = project_root()
    layer = str(CLACOTO_MODULES_DIR)                  # submodule/checkout — где мы лежим сами
    parts = [str(root)] if str(root) == layer else [str(root), layer]
    inherited = os.environ.get('PYTHONPATH')
    if inherited:
        parts.append(inherited)

    env = dict(os.environ)
    for pat in strip:
        if pat.endswith('*'):
            for k in [k for k in env if k.startswith(pat[:-1])]:
                del env[k]
        else:
            env.pop(pat, None)
    env['PYTHONPATH'] = os.pathsep.join(parts)
    if extra:
        env.update({str(key): str(value) for key, value in extra.items()})
    return env


def project_git(cwd, *args: str) -> str:
    """Спросить git одну строку в этом каталоге; не ответил — пустая строка.

    Args:
        cwd: каталог, из которого спрашиваем (корень репозитория или чекаут
            подмодуля — git сам разберётся).
        *args: аргументы после `git` (`'rev-parse', 'HEAD'`).

    Returns:
        stdout без хвостовых пробелов; пусто — git не установлен, каталог не
        репозиторий или команда вернула ненулевой код.

    ⚠ Отказ неотличим от пустого ответа — так задумано: вызывающему здесь
    нужен факт («вот sha» / «sha нет»), а не разбор причины. Нужна причина —
    зовите `subprocess` сами.

    ⚠ Потолок 10 с: `git` в каталоге на сетевой шаре или с битым индексом
    висит, а корень проекта спрашивают из каждой точки входа.
    """
    try:
        done = subprocess.run(['git', *args], cwd=str(cwd), capture_output=True,
                              text=True, timeout=PROJECT_GIT_TIMEOUT)
    except (OSError, subprocess.SubprocessError):
        return ''
    return done.stdout.strip() if done.returncode == 0 else ''


# ── детали реализации ──

def _project_in_consumer() -> bool:
    """Слой исполняется из проекта-потребителя: этот checkout — `.clacoto/core` проекта."""
    return f'/{CLACOTO_SUBMODULE_HOME}/' in CLACOTO_MODULES_DIR.as_posix() + '/'


def _project_in_plugin() -> bool:
    """Слой исполняется из кэша плагина Claude Code: `cct` в PATH, а относительного пути к слою нет."""
    return '/.claude/plugins/' in CLACOTO_MODULES_DIR.as_posix()


def _executable(path: Path) -> bool:
    return path.is_file() and os.access(path, os.X_OK)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description='Корень проекта, его интерпретатор и окружение.')
    parser.add_argument('command', choices=['root', 'main-root', 'python', 'env'],
                        help='root — корень выкладки; main-root — корень репозитория; '
                             'python — интерпретатор; env — переменные для дочернего процесса')
    parser.add_argument('--only', default='',
                        help='env: только ключи с этими префиксами через запятую '
                             '(значения из .env, прочитанного конфигом)')
    args = parser.parse_args()

    if args.command == 'root':
        print(project_root())
    elif args.command == 'main-root':
        print(project_main_root())
    elif args.command == 'python':
        print(project_python())
    elif args.only:
        from config.config import config_get   # импорт читает .env в os.environ
        for key in sorted(os.environ):
            if any(key.startswith(p.strip()) for p in args.only.split(',')):
                print(f'{key}={config_get(key)}')
    else:
        print(f"PYTHONPATH={project_env()['PYTHONPATH']}")
