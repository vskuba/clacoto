"""
Запускатель хуков плагина Clacoto: какой python, молчать ли, этот ли проект clacoto.

Плагин ставится в пользовательский.scope и живёт в read-only кэше (`${CLAUDE_PLUGIN_ROOT}`),
где нет ни `.venv`, ни состояния: каждый хук обязан сам выбрать интерпретатор и сам
решить, не пора ли промолчать. Правила собраны в одном месте — и хуки, и `bin/cct`
выбирают одинаково.

Три вопроса на каждый хук:

* **этот ли проект?** — `.clacoto/`, `project_ai/`, `clacoto/` или `py_modules/` (см.
  `CLACOTO_SUBMODULE_DIR` и его прежнего соседа в `project_/project_.py`). В проекте без
  слоя заставы молчат: установка плагина «на всю машину» не должна начинать блокировать
  запись кода в проектах, живущих своей жизнью;
* **не запущен ли этот же хук из settings.json?** — копия хука в плагине НЕ
  дедуплицируется с той же строкой в настройках, обе зовутся. Пока проект не мигрировал,
  хук ищет свою регистрацию в трёх settings.json по имени скрипта (дешёвая проверка,
  п. 4 `docs/plugin.md`); найден — молчит, двойной проверки события не будет;
* **каким python-ом?** — проектному `.venv`, иначе venv плагина в data-каталоге, иначе
  `python3`. Для застав слоя «python3» — не интерпретатор: без dotenv и самого слоя они
  падают на импорте, поэтому заставить их системным python не может — вместо этого хук
  молчит (лучше недопроверка, чем сломанная сессия).

⚠ Отдельные хуки (имя файла аргументом) на голом python3 исполняются: они stdlib-овые,
а `claude_hook` при своей поломке сам пропускает.

Data-каталог — `~/.claude/plugins/data/{id}/`, в хуках доступен как
`${CLAUDE_PLUGIN_DATA}`. Вне хуков (Bash-инструмент, `bin/cct`) переменной нет, поэтому
каталог ищется по шаблону имени `clacoto*`; для тестов и экзотики — `CLAUDE_PLUGIN_DATA`.
"""
import fnmatch
import json
import os
import subprocess
import sys
from pathlib import Path

# Каталог слоя (корень плагина) — отсюда: scripts/claude_plugin/<этот файл>.
CLAUDE_PLUGIN_ROOT = Path(__file__).resolve().parents[2]

# Имя плагина и шаблоны его data-каталога: id вида `clacoto@clacoto` кладётся на диск
# с заменой `@` на `-`, поэтому ищется префиксом — и под старым, и под новым id.
CLAUDE_PLUGIN_LAUNCHER_NAME = 'clacoto'
CLAUDE_PLUGIN_LAUNCHER_DATA_GLOBS = ('clacoto-*', 'clacoto')

# Признаки проекта Clacoto: нынешняя раскладка, прежняя и оба имени submodule.
CLAUDE_PLUGIN_LAUNCHER_MARKS = ('.clacoto', 'project_ai', 'clacoto', 'py_modules')

# Проверки групп диспетчера — те же файлы, что в таблице `PROJECT_SETUP_HOOKS`
# (равенство сверяет `claude_plugin_hooks_test`; здесь таблица переписана руками,
# чтобы хук не тянул тяжёлый импорт `project_setup` на каждый вызов).
CLAUDE_PLUGIN_LAUNCHER_GROUPS = {
    'pre-write': ('hooks/claude_hook/gate/claude_hook_gate_find_first.py',
                  'hooks/claude_hook/gate/claude_hook_gate_tool_exists_check.py'),
    'pre-bash': ('hooks/claude_hook/gate/claude_hook_gate_find_first.py',
                 'hooks/claude_hook/gate/claude_hook_gate_deploy.py'),
    'post-bash': ('hooks/claude_hook/claude_hook_recipe_show.py',
                  'hooks/claude_hook/claude_hook_tool_usage.py'),
}

# Файлы настроек, где живёт регистрация хуков и включённые плагины.
CLAUDE_PLUGIN_LAUNCHER_SETTINGS = ('.claude/settings.local.json', '.claude/settings.json')

# Команда диспетчера в settings.json: по ней и по имени группы узнаётся групповая запись.
CLAUDE_PLUGIN_LAUNCHER_DISPATCH = 'claude_hook_dispatch.py'

# Переменные окружения с явным интерпретатором — ответ userConfig `python` первым,
# затем устаревшие env (оба читаются, порядок — от нового к старому).
CLAUDE_PLUGIN_LAUNCHER_PYTHON_ENV = ('CLAUDE_PLUGIN_OPTION_PYTHON', 'CLACOTO_PLUGIN_PYTHON',
                                     'CLACOTO_PYTHON', 'PROJECT_AI_PYTHON')

# Сколько секунд ждать пробу импорта: сорванный venv не должен подвешивать хук.
CLAUDE_PLUGIN_LAUNCHER_PROBE_TIMEOUT = 3

# Опция userConfig `everywhere` и прежний env, который она заменяет: правдивые значения
# булевой опции (Claude Code экспортирует их строкой — «1», «true», «yes», «on»).
CLAUDE_PLUGIN_LAUNCHER_EVERYWHERE_ENVS = ('CLAUDE_PLUGIN_OPTION_EVERYWHERE',
                                          'CLACOTO_PLUGIN_EVERYWHERE')
CLAUDE_PLUGIN_LAUNCHER_OPTION_TRUE = ('1', 'true', 'yes', 'on')


def claude_plugin_launcher_everywhere() -> bool:
    """Включены ли заставы во всех папках: ответ userConfig или устаревший env."""
    for name in CLAUDE_PLUGIN_LAUNCHER_EVERYWHERE_ENVS:
        if os.environ.get(name, '').strip().lower() in CLAUDE_PLUGIN_LAUNCHER_OPTION_TRUE:
            return True
    return False


def claude_plugin_launcher_project(cwd=None) -> Path:
    """Корень проекта Clacoto по cwd: cwd, иначе корень git-репозитория; нет — None.

    Args:
        cwd: каталог запуска сессии (поле `cwd` из ввода хука); пусто — текущий.

    Returns:
        Path|None: корень, где есть один из признаков `CLAUDE_PLUGIN_LAUNCHER_MARKS`.
    """
    here = Path(cwd or Path.cwd())
    for base in _launcher_bases(here):
        if any((base / mark).is_dir() for mark in CLAUDE_PLUGIN_LAUNCHER_MARKS):
            return base
    return None


def claude_plugin_launcher_registered(cwd, arg: str) -> bool:
    """Есть ли этот же хук уже в settings.json (в плагине дедупа нет — обе копии зовутся).

    Дешёвая проверка — подстрокой по тексту трёх файлов настроек: имя скрипта в команде
    хука встретится в любом формате записи (новый путь, старый, прямой запуск файла
    вместо диспетчера). Для группы — её проверки (или строка диспетчера с именем
    группы); перекрывает хотя бы одна — молчим всей группой: половина двойного
    запуска хуже, чем половина недопроверки.

    Args:
        cwd: каталог проекта (из ввода хука).
        arg: аргумент запускателя — имя группы, путь хука из таблицы или `session`.

    Returns:
        bool: нашли ли свою регистрацию.
    """
    if arg == 'session':
        return False                                    # такого в settings.json не пишут
    texts = _launcher_settings_text(cwd)
    if not texts:
        return False
    if arg in CLAUDE_PLUGIN_LAUNCHER_GROUPS:
        for text in texts:
            if any(Path(one).name in text
                   for one in CLAUDE_PLUGIN_LAUNCHER_GROUPS[arg]):
                return True
            if CLAUDE_PLUGIN_LAUNCHER_DISPATCH in text and f' {arg}' in text:
                return True
        return False
    return any(Path(arg).name in text for text in texts)


def claude_plugin_launcher_data_dir() -> Path:
    """Data-каталог плагина: `${CLAUDE_PLUGIN_DATA}`, иначе поиск по шаблону имени.

    В процессах хуков переменная есть; в Bash-инструменте и `bin/cct` её нет — там
    каталог находится glob-ом `~/.claude/plugins/data/clacoto*`; пусто — канонический
    путь (его создаст SessionStart, когда venv ещё не заводился).
    """
    env = os.environ.get('CLAUDE_PLUGIN_DATA', '').strip()
    if env:
        return Path(env)
    root = Path.home() / '.claude' / 'plugins' / 'data'
    if root.is_dir():
        for name in sorted(os.listdir(root)):
            if any(fnmatch.fnmatch(name, g) for g in CLAUDE_PLUGIN_LAUNCHER_DATA_GLOBS):
                return root / name
    return root / f'{CLAUDE_PLUGIN_LAUNCHER_NAME}-{CLAUDE_PLUGIN_LAUNCHER_NAME}'


def claude_plugin_launcher_python(root=None, need_deps=True) -> str:
    """Интерпретатор для кода слоя: env, `.venv` проекта, venv плагина; нет — ''.

    Args:
        root: корень проекта; пусто — текущий каталог.
        need_deps: требовать venv (`''`, если venv нет) или смириться с этим процессом.

    Returns:
        str: путь к python или '' — мол, «своими силами»: `need_deps` и ничего нет.
    """
    for name in CLAUDE_PLUGIN_LAUNCHER_PYTHON_ENV:
        value = os.environ.get(name, '').strip()
        if value and Path(value).is_file() and os.access(value, os.X_OK):
            return value
    bases = _launcher_bases(Path(root or Path.cwd()))
    for base in bases:
        for name in ('python', 'python3'):
            one = base / '.venv' / 'bin' / name
            if one.is_file() and os.access(one, os.X_OK):
                return str(one)
    venv = claude_plugin_launcher_data_dir() / 'venv' / 'bin'
    for name in ('python', 'python3'):
        one = venv / name
        if one.is_file() and os.access(one, os.X_OK):
            return str(one)
    return '' if need_deps else sys.executable


def claude_plugin_launcher_python_ready(py: str, timeout=CLAUDE_PLUGIN_LAUNCHER_PROBE_TIMEOUT) -> bool:
    """Годен ли интерпретатор для слоя: импортирует слой (PYTHONPATH=плагин) и dotenv.

    Тот же набор, что у `PROJECT_SETUP_INTERPRETER_MODULES`, но короче: dotenv — узкое
    место голого python3, а импорт слоя ловит слишком старый venv. Проба — один запуск
    с таймаутом: зависший интерпретатор не должен вешать сессию.
    """
    if not py:
        return False
    env = {**os.environ, 'PYTHONPATH': str(CLAUDE_PLUGIN_ROOT)
           + os.pathsep + os.environ.get('PYTHONPATH', '')}
    try:
        return subprocess.run([py, '-c', 'import project_.project_tools, dotenv'],
                              capture_output=True, env=env, timeout=timeout).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def claude_plugin_launcher_plugin_enabled(cwd) -> bool:
    """Включён ли плагин clacoto в каких-нибудь настройках (`enabledPlugins: clacoto@…`).

    По этому же признаку `cct_setup --claude-hooks` пропускает запись хуков: плагинов
    копию хуков приносит с собой, и писать их в настройки не нужно.
    """
    for text in _launcher_settings_text(cwd):
        try:
            plugins = json.loads(text).get('enabledPlugins')
        except ValueError:
            continue
        if isinstance(plugins, dict) and any(str(key).startswith(f'{CLAUDE_PLUGIN_LAUNCHER_NAME}@')
                                             and value for key, value in plugins.items()):
            return True
    return False


# ------------------------------------------------------------------ internals

def _launcher_bases(here: Path) -> list:
    """Каталоги-кандидаты на «это проект Clacoto»: сам cwd и корень git за ним."""
    bases = [here]
    try:
        top = subprocess.run(['git', 'rev-parse', '--show-toplevel'], cwd=str(here),
                             capture_output=True, text=True, timeout=2).stdout.strip()
        if top and Path(top) != here:
            bases.append(Path(top))
    except (OSError, subprocess.TimeoutExpired):
        pass
    return bases


def _launcher_settings_text(cwd) -> list:
    """Тексты файлов настроек, где живут хуки и включённые плагины (несуществующие — мимо)."""
    files = [Path(cwd) / rel for rel in CLAUDE_PLUGIN_LAUNCHER_SETTINGS]
    files.append(Path.home() / '.claude' / 'settings.json')
    texts = []
    for file in files:
        try:
            texts.append(file.read_text(encoding='utf-8', errors='replace'))
        except OSError:
            continue
    return texts
