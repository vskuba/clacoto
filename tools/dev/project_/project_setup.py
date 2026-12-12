"""
Развернуть и проверить проект поверх clacoto одной командой: файлы плюс готовность.

`init` раскладывает scaffold, но одних файлов мало: у каждой половины готовности свой
отказ — нет `cct` под рукой, раскомментированный реестр, ключ в
`.env.local`, хук в `settings.json`. Раньше это находили по одному руками; здесь —
`setup`: тот же идемпотентный `init` (своё не трогает, всё созданное — списком) плюс
чеклист готовности на механизме `project_.project_doctor`:

* ✅ — работает;
* ❌ — сломано или не сделано обязательное; под строкой — точная команда починки или
  файл, который править;
* ➖ — необязательное и ещё не сделанное (реранкер, пример-объявление, факультативный
  хук); чинить не обязано, на код возврата не влияет.

Ключи чеклист считает именами (`<PREFIX>_<ENV>_<FIELD>` из реестра сред и auth-ключей
`LogSource`) и проверяет их наличие в слоях `.env`/`.env.local`; значений не печатает
никогда. Хуки Claude Code (шаблон — `docs/getting_started.md`, §9) по флагу
`--claude-hooks` дописывает в `settings.json` сам: JSON-мерж без дублей, чужие ключи и
хуки остаются байт в байт, перед правкой — резервная копия; команды пишутся проектовым
python-ом (`.venv`), а не тем, что оказался под рукой. Зависимости — тоже забота setup-а:
на голом python он заводит `.venv` и ставит `requirements-tools.txt` сам
(`project_.project_venv`), продолжая работу уже в нём; `--no-venv` выключает это.

    python3 -m project_.project_tools setup [--root .] [--claude-hooks[=project|user]]
                                           [--force-bin] [--with-rerank] [--no-venv] [--json]
    .clacoto/core/tools/dev/project_/bin/cct_setup --claude-hooks   # то же с голого проекта (bash-вход)

Коды возврата: 0 — ни одного ❌, 1 — есть что чинить (текст строк сам говорит что);
несозданный/.недоустановленный `.venv` — красная строка и 1, файлы при этом разложены.
"""
import argparse
import importlib
import json
import os
import shlex
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path

from project_.project_doctor import (DoctorCheck, project_doctor_rc, project_doctor_run,
                                     project_doctor_text)
from project_.project_ import (CLACOTO_DIR, CLACOTO_LEGACY_ENTRY,                       # noqa: E402
                              PROJECT_LEGACY_ENTRY, clacoto_env_value,
                              clacoto_submodule_dirs, clacoto_tool_dirs)
from project_.project_venv import project_venv_ensure
from project_.project_tools import (PROJECT_TOOLS_CLAUDE_MARK, PROJECT_TOOLS_DOCTOR_FILE,
                                    PROJECT_TOOLS_ENV_FILE,
                                    PROJECT_TOOLS_FIND_FILE, PROJECT_TOOLS_GITIGNORE,
                                    PROJECT_TOOLS_LOGS_FILE, PROJECT_TOOLS_NAME_ENV,
                                    PROJECT_TOOLS_NS, PROJECT_TOOLS_RELEASE_FILE,
                                    PROJECT_TOOLS_REPORT_FILE, PROJECT_TOOLS_RESOLVE_FILE,
                                    PROJECT_TOOLS_SERVICES_FILE, project_tools_claude_state,
                                    project_tools_declaration,
                                    project_tools_index, project_tools_init,
                                    project_tools_init_text, project_tools_legacy_notice,
                                    project_tools_load, project_tools_project)

# Каталог Clacoto, из которого исполняется этот модуль: им и мержатся пути хуков.
PROJECT_SETUP_MODULES_DIR = Path(__file__).resolve().parents[3]
# Вход `cct` в проект не кладётся: его даёт плагин. Setup заводит одну ссылку на
# машину — `~/.local/bin/cct` на вход плагина; `--force-bin` пересоздаёт её.
PROJECT_SETUP_CCT_NAME = 'cct'
# Переменная окружения, которую читают хуки целей сессии: настройка машины, а не секреты.
PROJECT_SETUP_SESSION_PYPATH = 'CLAUDE_SESSION_GOAL_PYPATH'
# Имя плагина в `enabledPlugins` и метка его хуков в чеклисте: включённый плагин
# приносит хуки собой (`hooks/hooks.json`), и setup своих строк не пишет.
PROJECT_SETUP_PLUGIN_NAME = 'clacoto'
PROJECT_SETUP_PLUGIN_LABEL = 'плагин clacoto'
# Страж перезапуска: setup, создавший .venv, продолжает себя уже новым python-ом;
# знак в окружении не даёт второму прогону устроить цикл.
PROJECT_SETUP_REBOOT_ENV = 'PROJECT_SETUP_VENV_REBOOT'
# Интерпретатора `cct` мало найти — обязан импортировать слой и его:
# проба запускает выбранный python с тем же PYTHONPATH, что и bin.sh.tmpl, и импортирует эти
# модули; первое имя — сам слой (ловит и слишком старый интерпретатор), остальные — зависимости
# (dotenv — с него начинается падение на голом python3).
PROJECT_SETUP_INTERPRETER_MODULES = ('project_.project_tools', 'dotenv', 'PIL', 'numpy',
                                     'cryptography', 'Crypto')
PROJECT_SETUP_INTERPRETER_PROBE = '''
import sys
missing = []
for name in sys.argv[1:]:
    try:
        __import__(name)
    except Exception as exc:
        missing.append(f'{name}: {exc}')
if missing:
    print('; '.join(missing))
    sys.exit(1)
'''
# Диспетчер хуков: одна команда на событие вместо перечня застав того же события.
PROJECT_SETUP_DISPATCH_FILE = 'hooks/claude_hook/claude_hook_dispatch.py'

# Право на чтение, которое setup даёт вместе с хуками: поиск и список инструментов
# ничего не меняют, агент зовёт их на каждом ходу и спрашивать разрешение каждый
# раз — шум. Запуск самих инструментов не разрешаем ничего: инструмент может тронуть
# базу, это решает человек на месте.
PROJECT_SETUP_READ_ALLOW = tuple(f'Bash({PROJECT_SETUP_CCT_NAME} {verb}:*)'
                                 for verb in ('find', 'list'))


def _legacy_read_allow(root) -> tuple:
    """Если вход остался прежним путём — право на чтение дают и ему (до migrate)."""
    return tuple(f'Bash({rel} {verb}:*)'
                 for rel in (CLACOTO_LEGACY_ENTRY, PROJECT_LEGACY_ENTRY)
                 for verb in ('find', 'list') if (Path(root) / rel).is_file())

# Хуки, которые нужны проекту поверх Clacoto: шаблон — docs/getting_started.md, §9.
# required — без них смысл слоя теряется (поиск-сначала, подсказка рецептов, журнал);
# факультативные помечаются ➖, пока не зарегистрированы.
# `group` — имя группы диспетчера: такие хуки пишутся одной командой
# `claude_hook_dispatch.py <group>`; пустая строка — хук идёт отдельной командой
# (свои события, свой разбор ввода).
PROJECT_SETUP_HOOKS = (
    {'file': 'hooks/claude_hook/gate/claude_hook_gate_find_first.py', 'label': 'застава «сначала поиск»',
     'event': 'PreToolUse', 'matcher': 'Write|Edit|MultiEdit|NotebookEdit', 'required': True,
     'group': 'pre-write'},
    {'file': 'hooks/claude_hook/gate/claude_hook_gate_tool_exists_check.py', 'label': 'застава «есть ли готовое»',
     'event': 'PreToolUse', 'matcher': 'Write|Edit|MultiEdit|NotebookEdit', 'required': False,
     'group': 'pre-write'},
    {'file': 'hooks/claude_hook/gate/claude_hook_gate_find_first.py', 'label': 'застава «сначала поиск»',
     'event': 'PreToolUse', 'matcher': 'Bash', 'required': True, 'group': 'pre-bash'},
    {'file': 'hooks/claude_hook/gate/claude_hook_gate_deploy.py', 'label': 'застава deploy',
     'event': 'PreToolUse', 'matcher': 'Bash', 'required': False, 'group': 'pre-bash'},
    {'file': 'hooks/claude_hook/claude_hook_recipe_show.py', 'label': 'подсказка рецептов',
     'event': 'PostToolUse', 'matcher': 'Bash', 'required': True, 'group': 'post-bash'},
    {'file': 'hooks/claude_hook/claude_hook_tool_usage.py', 'label': 'журнал tool_usage',
     'event': 'PostToolUse', 'matcher': 'Bash', 'required': True, 'group': 'post-bash'},
    {'file': 'hooks/claude_hook/gate/claude_hook_gate_code_review.py', 'label': 'застава code-review',
     'event': 'PostToolUse', 'matcher': 'Write|Edit|MultiEdit', 'required': False, 'group': ''},
    {'file': 'hooks/claude_hook/claude_hook_session_name.py', 'label': 'имя сессии',
     'event': 'UserPromptSubmit', 'matcher': '', 'required': False, 'group': ''},
    {'file': 'hooks/claude_hook/claude_hook_session_goal.py', 'label': 'цель сессии',
     'event': 'UserPromptSubmit', 'matcher': '', 'required': False, 'group': ''},
    # тот же файл страховкой: на AskUserQuestion свои `prompt` нет — хук только гасит тревогу.
    {'file': 'hooks/claude_hook/claude_hook_session_goal.py', 'label': 'цель сессии',
     'event': 'PostToolUse', 'matcher': 'AskUserQuestion', 'required': False, 'group': '',
     'timeout': 10},
    {'file': 'hooks/claude_hook/claude_hook_tool_stats.py', 'label': 'команда статистики инструментов',
     'event': 'UserPromptSubmit', 'matcher': '', 'required': False, 'group': ''},
    {'file': 'hooks/claude_hook/claude_hook_session_goal_stop.py', 'label': 'цель сессии',
     'event': 'Stop', 'matcher': '', 'required': False, 'group': ''},
)

# Файлы объявлений проекта: путь, подпись, чем проверить «объявлено», обязательно ли.
# `probe` получает загруженный модуль; instance-маркеры сверяются по имени класса —
# экземпляр мог быть построен копией импорта (тот же приём, что в project_logs).
PROJECT_SETUP_DECLARATIONS = (
    {'file': PROJECT_TOOLS_FIND_FILE, 'label': 'поисковый класс', 'required': True,
     'probe': lambda m: _project_setup_subclass(m, 'ToolFindProject')},
    {'file': PROJECT_TOOLS_RESOLVE_FILE, 'label': 'хук переименований', 'required': False,
     'probe': lambda m: callable(getattr(m, 'clacoto_resolve', None)) or
                       callable(getattr(m, 'project_ai_resolve', None))},
    {'file': PROJECT_TOOLS_ENV_FILE, 'label': 'реестр сред', 'required': False,
     'probe': lambda m: _project_setup_instance(m, 'EnvRegistry')},
    {'file': PROJECT_TOOLS_SERVICES_FILE, 'label': 'реестр сервисов',
     'required': False, 'probe': lambda m: _project_setup_instance(m, 'ServiceRegistry')},
    {'file': PROJECT_TOOLS_DOCTOR_FILE, 'label': 'проверки доктора', 'required': False,
     'probe': lambda m: callable(getattr(m, 'clacoto_doctor_checks', None)) or
                       callable(getattr(m, 'project_ai_doctor_checks', None))},
    {'file': PROJECT_TOOLS_LOGS_FILE, 'label': 'источники логов', 'required': False,
     'probe': lambda m: _project_setup_instance(m, 'LogSource')},
    {'file': PROJECT_TOOLS_REPORT_FILE, 'label': 'издатель отчётов', 'required': False,
     'probe': lambda m: any(callable(getattr(m, name, None)) for name in
                            ('clacoto_report_publisher', 'clacoto_report_rules',
                             'project_ai_report_publisher', 'project_ai_report_rules'))},
    {'file': PROJECT_TOOLS_RELEASE_FILE, 'label': 'флоу релиза', 'required': False,
     'probe': lambda m: callable(getattr(m, 'clacoto_release_flow', None)) or
                       callable(getattr(m, 'project_ai_release_flow', None))},
)


def project_setup_checks(root='.', with_rerank=False) -> list:
    """
    Список проверок готовности проекта — по строке чеклиста на каждый `DoctorCheck`.

    Ищут словами: проверка готовности проекта; чеклист после установки clacoto;
    что не настроено в проекте.

    Args:
        root: корень проекта.
        with_rerank: сделать реранкер обязательным (установка — до вызова, см. main).

    Returns:
        list[DoctorCheck]: порядок — файлы, объявления, поиск, ключи, claude code, опции.
    """
    root = Path(root).resolve()
    checks = [
        DoctorCheck(name=PROJECT_SETUP_CCT_NAME, group='файлы',
                    run=lambda: _project_setup_cct_link(root),
                    hint='ссылка `~/.local/bin/cct` на вход плагина — одна на машину; '
                         'создаст setup, пересоздать — setup --force-bin (чужой файл не тронет)'),
        DoctorCheck(name=f'интерпретатор {PROJECT_SETUP_CCT_NAME}', group='файлы',
                    run=lambda: _project_setup_interpreter(root),
                    hint='CLACOTO_PYTHON, .venv/bin/python или python3 в PATH; зависимости '
                         'ставит сам setup в .venv (requirements-tools.txt); починка руками: '
                         'python3 -m venv .venv && .venv/bin/python3 -m pip install -r '
                         'clacoto/requirements-tools.txt'),
        DoctorCheck(name='.gitignore', group='файлы',
                    run=lambda: _project_setup_gitignore(root),
                    hint='setup допишет недостающие строки'),
        DoctorCheck(name='CLAUDE.md: секция инструментов', group='файлы',
                    run=lambda: _project_setup_claude_md(root),
                    hint='setup допишет или заменит секцию текстом из шаблона слоя'),
    ]
    for decl in PROJECT_SETUP_DECLARATIONS:
        checks.append(DoctorCheck(
            name=f'объявление: {decl["label"]}', group='объявления',
            run=_project_setup_declaration(root, decl),
            hint=_project_setup_declaration_hint(decl)))
    checks.append(DoctorCheck(
        name='поиск словами', group='поиск',
        run=lambda: _project_setup_search(root),
        hint=f'корни задаются в {PROJECT_TOOLS_FIND_FILE}; проверка руками: '
             f'{PROJECT_SETUP_CCT_NAME} find "поздороваться"'))
    checks.append(DoctorCheck(
        name='ключи окружения', group='ключи',
        run=lambda: _project_setup_keys(root),
        hint='имена ключей — в .env.local корня проекта (в git не входит), права 0600'))
    checks.extend(_project_setup_hook_checks(root))
    checks.append(DoctorCheck(
        name='CLACOTO_NAME', group='опции',
        run=lambda: _project_setup_name(root),
        hint='впиши CLACOTO_NAME в .env, если имя каталога и имя проекта расходятся'))
    checks.append(DoctorCheck(
        name='реранкер поиска', group='опции',
        run=lambda: _project_setup_rerank(with_rerank),
        hint=f'{sys.executable} -m pip install -r '
             f'{PROJECT_SETUP_MODULES_DIR / "requirements-rerank.txt"} (только в venv) '
             '+ llama-server --reranking, адрес — LLM_RERANK_API_URL в .env.local; '
             'или setup --with-rerank'))
    return checks


def project_setup_settings_files(root='.') -> list:
    """
    Файлы настроек Claude Code, где живут хуки: проектный и пользовательский.

    Args:
        root: корень проекта.

    Returns:
        list[Path]: [.claude/settings.local.json и .claude/settings.json проекта, ~/.claude/settings.json]; файл,
        которого нет, в списке остаётся — проверка различает «нет файла» и «пусто».
    """
    return [Path(root) / '.claude' / 'settings.local.json', Path(root) / '.claude' / 'settings.json',
            Path.home() / '.claude' / 'settings.json']


def project_setup_hook_state(root='.') -> dict:
    """
    Где из хуков таблицы уже зарегистрирован: по файлу — в каком settings.json или плагине.

    Ищут словами: проверить хуки проекта; зарегистрирован ли hook в settings.json.

    Args:
        root: корень проекта.

    Returns:
        dict: {'where': {файл хука: 'проектный'|'пользовательский'|PROJECT_SETUP_PLUGIN_LABEL|''},
               'files': {путь: 'нет файла' | '' | 'не JSON'},
               'commands': {файл хука: найденная команда},} — разбор по подстроке
        пути хука в командах (для групповых — по команде диспетчера с именем группы),
        порядок регистрации и чужие хуки на результат не влияют; хуков, не найденных
        ни в одном settings.json, но включённых вместе с плагином clacoto, касается
        метка плагина.
    """
    where, files, commands = {}, {}, {}
    for file, label in zip(project_setup_settings_files(root), ('проектном локальном', 'проектном', 'пользовательском')):
        if not file.is_file():
            files[str(file)] = 'нет файла'
            continue
        try:
            found_commands = _project_setup_settings_commands(json.loads(file.read_text(encoding='utf-8')))
        except (ValueError, TypeError):
            files[str(file)] = 'не JSON'
            continue
        files[str(file)] = ''
        for spec in PROJECT_SETUP_HOOKS:
            if not where.get(spec['file']):
                hit = next((cmd for cmd in found_commands if spec['file'] in cmd
                            or _project_setup_dispatch_hit(spec, cmd)), '')
                if hit:
                    where[spec['file']] = label
                    commands.setdefault(spec['file'], hit)
    for spec in PROJECT_SETUP_HOOKS:
        where.setdefault(spec['file'], '')
    if project_setup_plugin_enabled(root):
        # Плагин включает те же хуки из своего hooks.json — для чеклиста это тоже
        # «зарегистрирован», и команда в settings.json ради этого не нужна.
        for spec in PROJECT_SETUP_HOOKS:
            if not where.get(spec['file']):
                where[spec['file']] = PROJECT_SETUP_PLUGIN_LABEL
    return {'where': where, 'files': files, 'commands': commands}


def project_setup_plugin_enabled(root='.') -> bool:
    """Включён ли плагин clacoto в настройках Claude Code (`enabledPlugins: "clacoto@…": true`).

    Включённый плагин приносит хуки таблицы собой — из `hooks/hooks.json`, — а копия
    хука в плагине с записью в settings.json не дедуплицируется: каждая застава
    звалась бы дважды. Поэтому setup по этому признаку хуки не пишет, а чеклист
    помечает их зарегистрированными со ссылкой на плагин.
    """
    for file in project_setup_settings_files(root):
        try:
            data = json.loads(file.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            continue
        plugins = data.get('enabledPlugins') if isinstance(data, dict) else None
        if isinstance(plugins, dict) and any(str(key).startswith(f'{PROJECT_SETUP_PLUGIN_NAME}@')
                                             and value for key, value in plugins.items()):
            return True
    return False


def project_setup_python(root='.') -> str:
    """Интерпретатор проекта для точек входа и хуков: userConfig `python`, CLACOTO_PYTHON, .venv, этот процесс.

    Тот же порядок, что у `cct`: хук, записанный setup-ом, обязан
    исполняться проектовым python-ом, а не тем, который оказался под рукой в момент
    запуска setup-а (голый system python3 не импортирует ни dotenv, ни сам слой).
    """
    option_py = os.environ.get('CLAUDE_PLUGIN_OPTION_PYTHON', '').strip()
    if option_py:
        return option_py
    env_py = clacoto_env_value('CLACOTO_PYTHON').strip()
    if env_py:
        return env_py
    venv_py = Path(root).resolve() / '.venv' / 'bin' / 'python'
    if venv_py.is_file() and os.access(venv_py, os.X_OK):
        return str(venv_py)
    return sys.executable


def project_setup_claude_hooks(root='.', target='project', settings_file=None,
                               python=None, modules=None) -> dict:
    """
    Дописать хуки слоя в settings.json: JSON-мерж без дублей, с копией перед правкой.

    Чужие ключи и хуки остаются как были: файл читается целиком, дописываются только
    отсутствующие записи (отсутствие — по подстроке пути хука в команде, для групповых
    — по команде диспетчера с именем группы). Сгруппированные хуки (поле `group`)
    пишутся одной командой `claude_hook_dispatch.py <group>` на событие, а свои прежние
    раздельные записи той же группы выметаются — миграция старого формата; чужие
    команды не трогает. Если после мержа активен хук целей сессии, в блок `env`
    дописывается `CLAUDE_SESSION_GOAL_PYPATH` — путь к clacoto этого проекта
    (только когда ключа в файле ещё нет). Команды хуков — абсолютные: python проекта
    (CLACOTO_PYTHON, иначе `.venv/bin/python`, иначе текущий) и этот checkout
    clacoto; свои записи с устаревшим интерпретатором переписываются на месте.

    Args:
        root: корень проекта.
        target: 'project' — `<root>/.claude/settings.local.json` (не в git), 'user' — `~/.claude/settings.json`.
        settings_file: явный файл вместо выбора по target (для тестов).
        python: интерпретатор в командах хуков; пусто — python проекта (`project_setup_python`).
        modules: каталог clacoto для абсолютных путей хуков.

    Returns:
        dict: {'file', 'added': [метки дописанных], 'skipped': [метки уже бывших],
               'updated': сколько своих записей переписано с новым интерпретатором,
               'backup': файл копии или '', 'env': добавленная переменная или '',
               'permissions': [команды права на чтение, дописанные сейчас]} — либо
        {'plugin': True, 'skipped': все метки}: включён плагин clacoto, файл не тронут.
        Файл не меняется, когда дописывать нечего, — повторный вызов не создаёт
        ни записи, ни копии.

    Raises:
        ValueError: settings.json не разбирается как JSON — чужой битый файл setup
            не правит, человек чинит его сам.
    """
    modules = Path(modules or PROJECT_SETUP_MODULES_DIR)
    root = Path(root).resolve()
    if project_setup_plugin_enabled(root):
        # Плагин уже включает эти хуки собой, а с записью в settings.json его копия
        # не дедуплицируется — каждая застава звалась бы дважды. Файл не трогаем.
        return {'file': '', 'added': [], 'skipped': [spec['label'] for spec in PROJECT_SETUP_HOOKS],
                'updated': 0, 'backup': '', 'env': '', 'permissions': [], 'plugin': True}
    python = str(python or project_setup_python(root))
    file = Path(settings_file) if settings_file else (
        # проектный уровень — settings.local.json: в командах абсолютные пути этой машины,
        # а settings.json проекта обычно коммитят, и у соседа они не совпадут
        Path(root) / '.claude' / 'settings.local.json' if target == 'project'
        else Path.home() / '.claude' / 'settings.json')
    had = file.is_file()
    data = {}
    if had:
        try:
            data = json.loads(file.read_text(encoding='utf-8') or '{}')
        except ValueError as exc:
            raise ValueError(f'{file}: не JSON ({exc}) — почини руками, setup его не трогает')
        if not isinstance(data, dict):
            raise ValueError(f'{file}: ожидается объект настроек')
    hooks = data.setdefault('hooks', {})
    if not isinstance(hooks, dict):
        raise ValueError(f'{file}: ключ hooks — не объект')

    # Наши прежние записи могут держать интерпретатор прошлых дней (setup иногда бегает
    # голым system python-ом) — сверяем и переписываем только первый токен своих команд,
    # чужие строки остаются байт в байт. Дедуп по пути хука этого не делает: запись
    # «уже есть» для него равна записи «с верным python-ом».
    refreshed = 0
    for event_groups in hooks.values():
        for group in event_groups if isinstance(event_groups, list) else []:
            for entry in (group.get('hooks', []) if isinstance(group, dict) else []):
                if not isinstance(entry, dict) or not entry.get('command'):
                    continue
                fresh = _project_setup_command_refresh(str(entry['command']), python, modules)
                if fresh:
                    entry['command'] = fresh
                    refreshed += 1

    added, skipped, replaced = [], [], []
    dispatch = modules / PROJECT_SETUP_DISPATCH_FILE
    registered: set = set()                 # группы, чью команду этот файл уже видит
    for spec in PROJECT_SETUP_HOOKS:
        groups = hooks.setdefault(spec['event'], [])
        if not isinstance(groups, list):
            raise ValueError(f'{file}: hooks.{spec["event"]} — не список')
        group = next((g for g in groups
                      if isinstance(g, dict) and g.get('matcher', '') == spec['matcher']), None)
        if group is None:
            group = {'matcher': spec['matcher'], 'hooks': []}
            groups.append(group)
        entries = group.setdefault('hooks', [])
        if not isinstance(entries, list):
            raise ValueError(f'{file}: hooks.{spec["event"]} — элемент без списка hooks')

        if spec.get('group') and dispatch.is_file():
            # Одна команда на группу вместо отдельных застав; свои прежние записи того же
            # события при этом выметаются — иначе проверки события побеждают дважды.
            # Чужие команды (не из таблицы хуков) остаются как были.
            group_name = spec['group']
            own = [one['file'] for one in PROJECT_SETUP_HOOKS if one.get('group') == group_name]
            stale = [e for e in entries if isinstance(e, dict)
                     and PROJECT_SETUP_DISPATCH_FILE not in str(e.get('command', ''))
                     and any(one in str(e.get('command', '')) for one in own)]
            for one in stale:
                entries.remove(one)
            if stale:
                replaced.append(group_name)
            if group_name in registered:
                skipped.append(spec['label'])
                continue
            # регистрация ищется по всему событию, а не по одной matcher-группе: своя
            # запись прошлых дней могла стоять под другим matcher — вторая команда той
            # же группы заставляла бы проверку срабатывать дважды.
            if any(PROJECT_SETUP_DISPATCH_FILE in cmd and cmd.endswith(' ' + group_name)
                   for cmd in _project_setup_event_commands(groups)):
                registered.add(group_name)
                skipped.append(spec['label'])
                continue
            entries.append({'type': 'command',
                            'command': f'{shlex.quote(python)} {shlex.quote(str(dispatch))} {group_name}'})
            registered.add(group_name)
            added.append(spec['label'])
            continue

        if any(spec['file'] in cmd for cmd in _project_setup_event_commands(groups)):
            skipped.append(spec['label'])
            continue
        hook_path = modules / spec['file']
        if not hook_path.is_file():
            skipped.append(spec['label'])      # хука в этом checkout нет — писать нечего
            continue
        entry = {'type': 'command',
                 'command': f'{shlex.quote(python)} {shlex.quote(str(hook_path))}'}
        if spec.get('timeout'):
            entry['timeout'] = spec['timeout']
        entries.append(entry)
        added.append(spec['label'])

    env_added = ''
    if any(spec['file'] in cmd for spec in PROJECT_SETUP_HOOKS if 'session_goal' in spec['file']
           for cmd in _project_setup_settings_commands(data)):
        env = data.setdefault('env', {})
        if isinstance(env, dict) and PROJECT_SETUP_SESSION_PYPATH not in env:
            env[PROJECT_SETUP_SESSION_PYPATH] = str(modules)
            env_added = PROJECT_SETUP_SESSION_PYPATH

    # Право на `find`/`list` без спроса — в permissions.allow того же файла; чужие
    # записи остаются, дублей не бывает. Структура не та (ручной файл) — не правим.
    perms_added = []
    perms = data.get('permissions')
    if perms is None:
        perms_added = list(PROJECT_SETUP_READ_ALLOW) + list(_legacy_read_allow(root))
        data['permissions'] = {'allow': perms_added}
    elif isinstance(perms, dict):
        allow = perms.setdefault('allow', [])
        if isinstance(allow, list):
            perms = PROJECT_SETUP_READ_ALLOW + _legacy_read_allow(root)
            perms_added = [cmd for cmd in perms if cmd not in allow]
            allow.extend(perms_added)
        else:
            perms_added = []

    backup = ''
    if added or env_added or replaced or refreshed or perms_added:
        file.parent.mkdir(parents=True, exist_ok=True)
        if had:
            backup = str(file.with_name(f'{file.name}.bak-{datetime.now():%Y%m%d-%H%M%S}'))
            shutil.copy2(file, backup)
        file.write_text(json.dumps(data, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')
    return {'file': str(file), 'added': added, 'skipped': skipped, 'updated': refreshed,
            'backup': backup, 'env': env_added, 'permissions': perms_added}


def project_setup_run(root='.', claude_hooks='', force_bin=False, with_rerank=False,
                      as_json=False, no_venv=False, venv=None) -> int:
    """
    Одна команда «развернуть и проверить»: venv, init, потом чеклист готовности.

    Args:
        root: корень проекта.
        claude_hooks: '' — хуки только проверить; 'project'/'user' — дописать в
            соответствующий settings.json (флаг `--claude-hooks[=...]`).
        force_bin: пересоздать ссылку `~/.local/bin/cct` на вход плагина (чужой
            файл не трогает).
        with_rerank: поставить реранкер в текущий venv и сделать его обязательным.
        as_json: наружу один JSON вместо текста.
        no_venv: не создавать .venv и не ставить зависимости (флаг `--no-venv`).
        venv: уже готовый разбор `project_venv_ensure` (CLI передаёт свой, с перезапуском);
            пусто — сделать разбор здесь, без перезапуска.

    Returns:
        int: 0 — ни одного ❌; 1 — есть что чинить (и что — видно в строках).
    """
    root = Path(root).resolve()
    if venv is None:
        venv = project_venv_ensure(root, no_venv=no_venv)
    report = project_tools_init(root)
    notice = project_tools_legacy_notice(root)   # ровно одна строка на запуск, до чеклиста
    if notice:
        print(notice, file=sys.stderr)
    cct_fix = _project_setup_cct_ensure(force=force_bin)
    hooks_report = {}
    if claude_hooks:
        try:
            hooks_report = project_setup_claude_hooks(root, claude_hooks)
        except ValueError as exc:
            hooks_report = {'error': str(exc)}
    if with_rerank:
        _project_setup_rerank_install()
    results = project_doctor_run(project_setup_checks(root, with_rerank=with_rerank))
    rc = project_doctor_rc(results)
    if venv['error']:
        rc = rc or 1                       # файлы разложены, но окружение не довезли — не 0
    if as_json:
        print(json.dumps({'ok': rc == 0, 'root': str(root),
                          'init': [{'file': rel, 'action': action} for rel, action in report],
                          'venv': {k: v for k, v in venv.items() if k != 'reboot'},
                          'hooks': hooks_report, 'checks': results},
                         ensure_ascii=False, default=str, indent=2))
        return rc
    print(project_tools_init_text(report))
    if cct_fix:
        print(cct_fix, file=sys.stderr)
    print(f'готово: {PROJECT_SETUP_CCT_NAME} list; проверка — {PROJECT_SETUP_CCT_NAME} '
          'hello_world && pytest', file=sys.stderr)
    print()
    print(project_doctor_text(results))
    if venv['error']:
        # красная строка — часть чеклиста: окружение не довезли, даже когда файлы на месте
        print(f'❌ {venv["error"]}')
    if hooks_report.get('error'):
        print(f'⚠ хуки не записаны: {hooks_report["error"]}', file=sys.stderr)
    if hooks_report.get('plugin'):
        print('  хуки не записаны: включён плагин clacoto — те же заставы приносит он сам, '
              'вторая копия в settings.json звала бы каждую вдвое')
    if hooks_report.get('permissions'):
        print('  права без спроса — только чтение: ' + ', '.join(hooks_report['permissions']))
    return rc


def project_setup_main(root, argv=None) -> int:
    """CLI `setup`: разбор флагов готовности поверх `project_setup_run`."""
    ap = argparse.ArgumentParser(
        prog='project_tools setup',
        description='Развернуть tools идемпотентно и показать готовность: ✅/❌/➖ '
                    'с командой починки на каждой упавшей строке.')
    ap.add_argument('--claude-hooks', nargs='?', const='project', default='',
                    choices=('project', 'user'),
                    help='дописать хуки Claude Code: в .claude/settings.local.json проекта '
                         '(по умолчанию) или в ~/.claude/settings.json')
    ap.add_argument('--force-bin', action='store_true',
                    help='пересоздать ссылку ~/.local/bin/cct на вход плагина (чужой файл не тронет)')
    ap.add_argument('--with-rerank', action='store_true',
                    help='поставить реранкер в текущий venv и сделать его обязательным')
    ap.add_argument('--no-venv', action='store_true',
                    help='не создавать .venv и не ставить зависимости (только диагноз)')
    ap.add_argument('--json', action='store_true', dest='as_json', help='ответ одним JSON')
    # --root после команды тоже принимается (обещан докстрингом модуля): по умолчанию —
    # корень, переданный диспетчером, поверх — указанный после `setup`.
    ap.add_argument('--root', default=str(root), help='корень проекта')
    args = list(sys.argv[1:] if argv is None else argv)
    ns = ap.parse_args(args)
    # Зависимости — на совести setup-а, не человека: голой system python-овой запуск
    # сначала заводит .venv (см. project_.project_venv), а продолжает себя уже в нём —
    # иначе чеклист и хуки проверяли бы interpreter, в котором пока ничего нет.
    venv = project_venv_ensure(ns.root, no_venv=ns.no_venv)
    if venv['reboot'] and not os.environ.get(PROJECT_SETUP_REBOOT_ENV):
        os.environ[PROJECT_SETUP_REBOOT_ENV] = '1'
        path = os.environ.get('PYTHONPATH', '')
        extra = ':'.join([str(d) for d in clacoto_tool_dirs(ns.root)]
                         + [str(PROJECT_SETUP_MODULES_DIR)] + ([path] if path else []))
        try:
            os.execve(venv['python'], [venv['python'], '-m', 'project_.project_setup', *args,
                                       '--root', str(Path(ns.root).resolve())],
                      dict(os.environ, PYTHONPATH=extra))
        except OSError as exc:                        # execv не смог — продолжим этим python-ом
            print(f'⚠ перезапуск в .venv не удался: {exc}', file=sys.stderr)
    return project_setup_run(ns.root, claude_hooks=ns.claude_hooks, force_bin=ns.force_bin,
                             with_rerank=ns.with_rerank, as_json=ns.as_json, no_venv=ns.no_venv,
                             venv=venv)


# ----------------------------------------------------------------- проверки чеклиста

def _project_setup_plugin_bin() -> Path:
    """Вход плагина — файл, на который setup наводит ссылку `~/.local/bin/cct`.

    Порядок: `CLACOTO_PLUGIN_BIN` (так указывают тесты и обвязка), вход слоя, из
    которого исполняется этот модуль, и, в последнюю очередь, найденный в PATH `cct`.
    """
    env = os.environ.get('CLACOTO_PLUGIN_BIN', '').strip()
    for cand in (Path(env) if env else None, PROJECT_SETUP_MODULES_DIR / 'bin' / 'cct'):
        if cand and cand.is_file():
            return cand
    found = shutil.which(PROJECT_SETUP_CCT_NAME)
    return Path(found) if found else None


def _project_setup_cct_link(root: Path):
    """Ссылка `~/.local/bin/cct` на вход плагина: одна на машину, в проекте входа нет.

    Прежний вход проекта (`bin/project_ai`, `.clacoto/bin/cct`) — ещё не поломка, а
    примета перехода: проверка мягкая, снесёт migrate. Свой `.clacoto/bin/` — ошибка:
    раскладка вход не создаёт, папка из прошлого.
    """
    if (root / CLACOTO_DIR / 'bin').exists():
        return False, f'{CLACOTO_DIR}/bin/ — вход упразднён, снесёт migrate (`git rm -r`)'
    for rel in (CLACOTO_LEGACY_ENTRY, PROJECT_LEGACY_ENTRY):
        if (root / rel).is_file():
            return None, 'старый вход на месте — перенесёт migrate'
    link = Path.home() / '.local' / 'bin' / PROJECT_SETUP_CCT_NAME
    want = _project_setup_plugin_bin()
    if want is None:
        return False, 'вход плагина не найден — плагин clacoto или CLACOTO_PLUGIN_BIN'
    if link.is_symlink() and link.resolve() == want.resolve():
        return True, f'{link} -> {want}'
    if link.is_symlink():
        return False, f'{link} — ссылка на другой вход ({os.readlink(link)}); setup --force-bin'
    if link.exists():
        return False, f'{link} — чужой файл, не перетираем; разберитесь руками'
    return False, f'нет ссылки {link} — создаст setup (он же init)'


def _project_setup_cct_ensure(force=False) -> str:
    """Завести (или починить по `force`) ссылку `~/.local/bin/cct`; строка — что сделано.

    Идемпотентно: своя ссылка на тот же вход остаётся как есть; чужой файл или ссылка
    на другой вход без `force` не трогаются вовсе — проверка расскажет человеку.
    """
    link = Path.home() / '.local' / 'bin' / PROJECT_SETUP_CCT_NAME
    want = _project_setup_plugin_bin()
    if want is None:
        return ''
    if link.is_symlink() and link.resolve() == want.resolve():
        return ''
    if link.exists() and not link.is_symlink():
        return f'⚠ {link} — не ссылка, перенос его не тронет; решите руками'
    if link.is_symlink() and not force:
        return ''
    try:
        link.parent.mkdir(parents=True, exist_ok=True)
        if link.is_symlink() or link.exists():
            link.unlink()
        link.symlink_to(want)
    except OSError as exc:
        return f'⚠ {link}: {exc}'
    return f'- {link} -> {want}'


def _project_setup_interpreter(root: Path):
    """Какой python возьмёт `cct`: userConfig `python` (CLAUDE_PLUGIN_OPTION_PYTHON) или
    CLACOTO_PYTHON, .venv проекта, venv плагина, python3.

    Исполнимого мало: проба проверяет, что выбранный интерпретатор импортирует слой и его
    зависимости, — иначе первый запуск любого инструмента падает с ModuleNotFoundError.
    """
    env_py = (os.environ.get('CLAUDE_PLUGIN_OPTION_PYTHON', '').strip()
              or clacoto_env_value('CLACOTO_PYTHON').strip())
    if env_py:
        if not (Path(env_py).is_file() and os.access(env_py, os.X_OK)):
            return False, (f'CLAUDE_PLUGIN_OPTION_PYTHON/CLACOTO_PYTHON={env_py} — не исполняется')
        source, py = 'userConfig python / CLACOTO_PYTHON', env_py
    else:
        venv = root / '.venv' / 'bin' / 'python'
        if venv.is_file() and os.access(venv, os.X_OK):
            source, py = '.venv проекта', str(venv)
        else:
            which = shutil.which('python3')
            if not which:
                return False, 'ни CLACOTO_PYTHON, ни .venv/bin/python, ни python3 в PATH'
            source, py = 'python3', which
    ok, detail = _project_setup_interpreter_probe(py, root)
    if not ok:
        return False, (f'{source} → {py}: зависимости слоя не импортируются ({detail}); '
                       'setup без --no-venv заведёт .venv и поставит их сам; починка руками: '
                       'python3 -m venv .venv && .venv/bin/python3 -m pip install -r '
                       'clacoto/requirements-tools.txt — либо CLACOTO_PYTHON='
                       '<интерпретатор с зависимостями>')
    return True, f'{source} → {py}'


def _project_setup_interpreter_probe(py: str, root: Path):
    """Проба: выбранный python импортирует слой и зависимости с PYTHONPATH как у `cct`."""
    env = dict(os.environ, PYTHONPATH=':'.join(
        [str(d) for d in clacoto_tool_dirs(root)] +
        [str(d) for d in clacoto_submodule_dirs(root)] +
        [str(PROJECT_SETUP_MODULES_DIR)]))
    try:
        done = subprocess.run([py, '-c', PROJECT_SETUP_INTERPRETER_PROBE,
                               *PROJECT_SETUP_INTERPRETER_MODULES],
                              capture_output=True, text=True, timeout=120, env=env, check=False)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return False, f'проба не запустилась: {exc}'
    if done.returncode != 0:
        detail = done.stdout.strip() or (done.stderr.strip().splitlines() or [''])[-1]
        return False, detail or f'код возврата {done.returncode}'
    return True, ''


def _project_setup_gitignore(root: Path):
    """`.gitignore` закрывает всё локальное: ключи, рецепты, venv."""
    file = root / '.gitignore'
    have = file.read_text(encoding='utf-8', errors='replace') if file.is_file() else ''
    missing = [mark for mark in PROJECT_TOOLS_GITIGNORE if mark not in have]
    if missing:
        return False, 'не закрыто: ' + ', '.join(missing)
    return True, ', '.join(PROJECT_TOOLS_GITIGNORE)


def _project_setup_claude_md(root: Path):
    """Секция `CLAUDE.md` про инструменты: агент проекта обязан её видеть — и свежей."""
    found, fresh = project_tools_claude_state(root)
    if not found:
        return False, ('секции «Инструменты» нет' if (root / 'CLAUDE.md').is_file()
                       else 'файла нет')
    if not fresh:
        return None, 'секция устарела — setup заменит её текст, остальное не тронет'
    return True, 'секция на месте, текст совпадает с шаблоном слоя'


def _project_setup_declaration(root: Path, decl):
    """Одна проверка объявления: объявлено / пример / не грузится / файла нет."""
    def run():
        file = project_tools_declaration(root, decl['file'])   # новый путь или, до migrate, src/
        if not file.is_file():
            if decl['required']:
                return False, 'файла нет'
            return None, 'файла нет (необязательно)'
        module = project_tools_load(file, f'{PROJECT_TOOLS_NS}{file.stem}')
        if module is None:
            return False, 'файл есть, но не загружается (причина выше)'
        if decl['probe'](module):
            return True, 'объявлено'
        return None, 'всё ещё закомментированный пример'
    return run


def _project_setup_declaration_hint(decl) -> str:
    """Подсказка объявления: обязательное чинят сразу, факультативное — по надобности."""
    if decl['required']:
        return f'создаст setup; устройство — docs/project_tools.md'
    return f'раскомментируй и заполни {decl["file"]} (пример в файле); ' \
           'не нужно — пусть остаётся примером'


def _project_setup_search(root: Path):
    """Поиск словами в деле: прогон проектного класса на зонде из примера/имени проекта."""
    from project_.project_tools import project_tools_find_class
    finder = project_tools_find_class(root)
    roots = [str(r) for r in finder.roots()]
    if not roots:
        X
    query = _project_setup_probe(root)
    try:
        hits = finder.search(query)
    except Exception as exc:  # noqa: BLE001 — причина отказа важнее трейсбака
        return False, f'поиск упал: {type(exc).__name__}: {exc}'
    if not hits:
        return False, f'по зонду «{query}» — ни одной находки'
    found = _project_setup_plural(len(hits), 'находка', 'находки', 'находок')
    return True, f'{found} по зонду «{query}»; корни: {", ".join(roots)}'


def _project_setup_probe(root: Path) -> str:
    """Зонд поиска: первое слово описания примера-инструмента, иначе имя проекта."""
    for rec in project_tools_index(root):
        if rec['module'] == 'hello_.hello_world' and rec['summary']:
            return rec['summary'].split()[0].strip('.,;:!?')
    return project_tools_project(root)


def _project_setup_keys(root: Path):
    """Имена обязательных ключей против слоёв .env/.env.local; значений не печатает."""
    names, why = _project_setup_key_names(root)
    if names is None:
        return None, why
    if why:
        return False, why
    if not names:
        return True, 'реестр сред без ключевых полей — спрашивать нечего'
    try:
        from project_.project_keys import project_keys
        values = project_keys(str(root))
    except ImportError as exc:
        return False, f'{exc.name} не импортируется — слои .env не прочесть: ' \
                      f'{sys.executable} -m pip install -r ' \
                      f'{PROJECT_SETUP_MODULES_DIR / "requirements-tools.txt"}'
    missing = [name for name in names if not str(values.get(name, '')).strip()]
    mode_note = _project_setup_env_mode(root)
    if missing:
        return False, (f'не заданы {len(missing)}: ' + ', '.join(missing) + mode_note)
    return True, f'все {len(names)} имён заданы' + mode_note


def _project_setup_key_names(root: Path):
    """Требуемые имена `<PREFIX>_<ENV>_<FIELD>`: mysql-поля реестра + auth-ключи логов."""
    try:
        from project_.project_env import project_env_registry
        from project_.project_logs import project_logs_sources
    except ImportError as exc:
        return None, f'{exc.name} не импортируется — слои .env не прочесть'
    reg = project_env_registry(str(root))
    if reg is None:
        return None, 'реестр сред ещё не раскомментирован — имена ключей вывести не из чего'
    prefix = str(getattr(reg, 'key_prefix', '') or '').upper()
    if not prefix:
        return None, 'в EnvRegistry не задан key_prefix — имена ключей вывести не из чего'
    names = set()
    if reg.databases:
        names |= {f'{prefix}_{env.upper()}_{field.upper()}'
                  for env in reg.envs for field in ('mysql_user', 'mysql_password')}
    for source in project_logs_sources(str(root)):
        if getattr(source, 'kind', '') == 'opensearch' and getattr(source, 'env', ''):
            for field in (getattr(source, 'auth_key', ''), getattr(source, 'auth_saml_key', '')):
                if field:
                    names.add(f'{prefix}_{source.env.upper()}_{str(field).upper()}')
    return sorted(names), ''


def _project_setup_env_mode(root: Path) -> str:
    """Заметка о правах .env.local: файл с секретами обязан быть 0600."""
    local = root / '.env.local'
    if local.is_file() and local.stat().st_mode & 0o077:
        return f' (права .env.local {oct(local.stat().st_mode & 0o777)} — сузи: ' \
               'chmod 0600 .env.local)'
    return ''


def _project_setup_hook_checks(root: Path) -> list:
    """По строке на хук из таблицы: где зарегистрирован, что дописать, если нет."""
    state = project_setup_hook_state(root)
    # Зарегистрирован — не значит жив: запись прошлых дней может звать system python,
    # в котором зависимостей слоя нет; пахнет этим refresh — он меняет только своё и
    # только когда первый токен отличается от python-а проекта.
    python = project_setup_python(root)
    state['stale'] = {file for file, cmd in state['commands'].items()
                      if cmd and _project_setup_command_refresh(cmd, python,
                                                                PROJECT_SETUP_MODULES_DIR)}
    broken = [path for path, note in state['files'].items() if note == 'не JSON']
    checks = []
    if broken:
        checks.append(DoctorCheck(
            name='settings.json читается', group='claude code',
            run=lambda: (False, 'не разбирается: ' + ', '.join(broken)),
            hint='почини JSON руками — setup битый файл не правит'))
    for spec in PROJECT_SETUP_HOOKS:
        checks.append(_project_setup_hook_check(spec, state))
    return checks


def _project_setup_hook_check(spec, state) -> DoctorCheck:
    """Один хук: ✅ где найден, ❌ обязательного нет, ➖ факультативного нет."""
    def run():
        found = state['where'].get(spec['file'], '')
        if found == PROJECT_SETUP_PLUGIN_LABEL:
            return True, 'из плагина clacoto (enabledPlugins)'
        if found:
            if spec['file'] in state.get('stale', ()):
                return None, (f'в {found} settings.json, интерпретатор в команде устарел — '
                              'перепишет setup --claude-hooks')
            return True, f'в {found} settings.json'
        if spec['required']:
            return False, 'не зарегистрирован'
        return None, 'не зарегистрирован (необязательно)'
    return DoctorCheck(
        name=f'хук: {spec["label"]} ({spec["event"]}{" " + spec["matcher"] if spec["matcher"] else ""})',
        group='claude code', run=run,
        hint='допишет setup --claude-hooks (в .claude/settings.local.json проекта; '
             '--claude-hooks=user — в ~/.claude/settings.json)')


def _project_setup_name(root: Path):
    """Эффективное имя проекта и откуда оно: .env, окружение (значение ≠ каталога), каталог.

    Диспетчер сам пишет `CLACOTO_NAME` в окружение до запуска, так что одно лишь
    присутствие переменной ни о чём не говорит: явным считается значение из
    `.env`/`.env.local` или такое значение окружения, что отличается от имени каталога.
    """
    value = project_tools_project(root)
    try:
        from project_.project_keys import project_keys
        if str(project_keys(str(root)).get(PROJECT_TOOLS_NAME_ENV, '')).strip():
            return True, f'«{value}» — из .env/.env.local'
    except ImportError:
        pass
    if os.environ.get(PROJECT_TOOLS_NAME_ENV, '').strip() and value != root.name:
        return True, f'«{value}» — из окружения'
    return None, f'«{value}» — по имени каталога, явно не задано'


def _project_setup_rerank(with_rerank: bool):
    """Реранкер доводки: по умолчанию факультативный, с `--with-rerank` — обязательный."""
    try:
        rerank = importlib.import_module('ai.ai_llm_rerank')
    except ImportError as exc:
        if with_rerank:
            return False, f'после установки не импортируется: {exc.name}'
        return None, 'не установлен — поиск работает и без него'
    try:
        from config.config import config_get
        url = str(config_get('LLM_RERANK_API_URL') or '')
    except Exception:  # noqa: BLE001 — без dotenv адрес просто не задан
        url = os.environ.get('LLM_RERANK_API_URL', '')
    verdict = rerank.ai_llm_rerank('тест', ['текст'])    # модуль бросать не умеет
    if url:
        detail = f'адрес {url}: ' + ('отвечает, доводка живая' if verdict else
                                     'не ответил — поиск идёт без доводки')
        return True, detail
    return True, ('импортируется; адрес не задан (LLM_RERANK_API_URL пуст) — '
                  'поиск работает, доводка выключена')


def _project_setup_rerank_install() -> None:
    """Ставка реранкера в текущий интерпретатор: команда — до прогона, venv — обязателен."""
    req = PROJECT_SETUP_MODULES_DIR / 'requirements-rerank.txt'
    if sys.prefix == sys.base_prefix:
        print(f'⚠ --with-rerank отказ: интерпретатор {sys.executable} — системный python, '
              'не venv. Заведи .venv проекта и повтори из него: '
              'python3 -m venv .venv && .clacoto/core/tools/dev/project_/bin/cct_setup --with-rerank',
              file=sys.stderr)
        return
    cmd = [sys.executable, '-m', 'pip', 'install', '-r', str(req)]
    print('+', ' '.join(cmd), file=sys.stderr, flush=True)
    done = subprocess.run(cmd, capture_output=True, text=True)
    if done.returncode != 0:
        print(f'⚠ pip не прошёл (код {done.returncode}): {done.stderr.strip()[-300:]}',
              file=sys.stderr)
        return
    print('  модель реранкера (Qwen3-Reranker-0.6B, Q8, ~0.6 ГБ) скачивается один раз '
          'для llama-server --reranking; адрес — LLM_RERANK_API_URL в .env.local',
          file=sys.stderr)
    importlib.invalidate_caches()


# ------------------------------------------------------------------ internals

def _project_setup_plural(n: int, one: str, few: str, many: str) -> str:
    """Число с русским склонением: 1 находка, 2 находки, 5 находок."""
    tail = n % 10
    form = one if tail == 1 and n != 11 else few if 2 <= tail <= 4 and n not in (12, 13, 14) else many
    return f'{n} {form}'


def _project_setup_subclass(module, name: str) -> bool:
    """В модуле определён класс-потомок `name` (по MRO, без импорта базы)."""
    return any(isinstance(value, type) and value.__module__ == module.__name__
               and any(getattr(base, '__name__', '') == name for base in value.__mro__[1:])
               for value in vars(module).values())


def _project_setup_instance(module, name: str) -> bool:
    """В модуле есть экземпляр класса `name` (сверка по имени класса, не isinstance)."""
    return any(not isinstance(value, type) and type(value).__name__ == name
               for value in vars(module).values())


def _project_setup_command_refresh(cmd: str, python: str, modules: Path) -> str:
    """Своя хуковая команда этого checkout-а с новым интерпретатором; чужая — ''.

    Заодно переезд раскладки: submodule обновился, а команда зовёт старый адрес
    `harness/claude_/hook/`, `plugin/claude_/hook/` или плоский `claude_/hook/` — если
    того файла нет, а новый (`hooks/claude_hook/`) на месте, правим путь. В чужих
    командах наш путь не наш — не трогаем. Имена застав переехали вместе с раскладкой
    (`gate/claude_gate_*` → `gate/claude_hook_gate_*`): старое имя правим на новое там
    же — если старого файла уже нет, а новый на месте.
    """
    if str(modules) not in cmd or ('/claude_/hook/' not in cmd and '/gate/claude_gate_' not in cmd):
        return ''
    try:
        tokens = shlex.split(cmd)
    except ValueError:
        return ''
    moved = False
    for i, token in enumerate(tokens):
        better = token.replace('/harness/claude_/hook/', '/hooks/claude_hook/')
        better = better.replace('/plugin/claude_/hook/', '/hooks/claude_hook/')
        better = better.replace(f'{modules}/claude_/hook/', f'{modules}/hooks/claude_hook/')
        better = better.replace('/gate/claude_gate_', '/gate/claude_hook_gate_')
        if token != better and not Path(token).exists() and Path(better).exists():
            tokens[i] = better
            moved = True
    if len(tokens) < 2 or (tokens[0] == python and not moved):
        return ''
    tokens[0] = python
    return ' '.join(shlex.quote(token) for token in tokens)


def _project_setup_dispatch_hit(spec, cmd: str) -> bool:
    """Свой ли это хук в командной строке: путь диспетчера + имя группы на конце.

    Строка регистрации — `python .../claude_hook_dispatch.py <group>`; проверяется и
    файл, и группа: без имени группы одна команда диспетчера покрыла бы любое событие.
    """
    if not spec.get('group') or not cmd.endswith(f' {spec["group"]}'):
        return False
    # прежнее расположение диспетчера — тот же свой хук (старые установки проектов).
    return PROJECT_SETUP_DISPATCH_FILE in cmd or 'claude_/hook/claude_hook_dispatch.py' in cmd


def _project_setup_event_commands(groups) -> list:
    """Команды хуков одного события — по всем matcher-группам: регистрация ищется по событию."""
    commands = []
    for group in groups if isinstance(groups, list) else []:
        entries = group.get('hooks', []) if isinstance(group, dict) else []
        for entry in entries if isinstance(entries, list) else []:
            if isinstance(entry, dict) and entry.get('command'):
                commands.append(str(entry['command']))
    return commands


def _project_setup_settings_commands(data) -> list:
    """Все команды хуков настроек одним списком — по ним и ищется регистрация."""
    commands = []
    hooks = data.get('hooks') if isinstance(data, dict) else None
    for groups in (hooks or {}).values() if isinstance(hooks, dict) else []:
        commands.extend(_project_setup_event_commands(groups))
    return commands


if __name__ == '__main__':
    sys.exit(project_setup_main('.'))
