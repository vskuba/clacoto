"""
Развернуть и проверить проект поверх py_modules одной командой: файлы плюс готовность.

`init` раскладывает scaffold, но одних файлов мало: у каждой половины готовности свой
отказ — бит исполнения у `project_ai/bin/project_ai`, раскомментированный реестр, ключ в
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
хуки остаются байт в байт, перед правкой — резервная копия.

    python -m project_.project_tools setup [--root .] [--claude-hooks[=project|user]]
                                           [--force-bin] [--with-rerank] [--json]
    py_modules/project_/bin/project_ai_setup      # то же с голого проекта (bash-вход)

Коды возврата: 0 — ни одного ❌, 1 — есть что чинить (текст строк сам говорит что).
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
from project_.project_ import PROJECT_LEGACY_ENTRY, project_ai_tool_dirs
from project_.project_tools import (PROJECT_TOOLS_CLAUDE_MARK, PROJECT_TOOLS_DOCTOR_FILE,
                                    PROJECT_TOOLS_ENTRY, PROJECT_TOOLS_ENV_FILE,
                                    PROJECT_TOOLS_FIND_FILE, PROJECT_TOOLS_GITIGNORE,
                                    PROJECT_TOOLS_LOGS_FILE, PROJECT_TOOLS_NAME_ENV,
                                    PROJECT_TOOLS_NS, PROJECT_TOOLS_RELEASE_FILE,
                                    PROJECT_TOOLS_REPORT_FILE, PROJECT_TOOLS_RESOLVE_FILE,
                                    PROJECT_TOOLS_SERVICES_FILE, project_tools_declaration,
                                    project_tools_index, project_tools_init,
                                    project_tools_init_text, project_tools_legacy_notice,
                                    project_tools_load, project_tools_project)

# Каталог py_modules, из которого исполняется этот модуль: им и мержатся пути хуков.
PROJECT_SETUP_MODULES_DIR = Path(__file__).resolve().parents[1]
# Файл bin-скрипта и его шаблон: сверка «байт в байт» и починка по `--force-bin`.
PROJECT_SETUP_BIN_FILE = PROJECT_TOOLS_ENTRY
PROJECT_SETUP_BIN_TEMPLATE = 'bin.sh.tmpl'
# Переменная окружения, которую читают хуки целей сессии: настройка машины, а не секреты.
PROJECT_SETUP_SESSION_PYPATH = 'CLAUDE_SESSION_GOAL_PYPATH'
# Интерпретатора project_ai/bin/project_ai мало найти — обязан импортировать слой и его:
# проба запускает выбранный python с тем же PYTHONPATH, что и bin.sh.tmpl, и импортирует эти
# модули; первое имя — сам слой (ловит и слишком старый интерпретатор), остальные — зависимости.
PROJECT_SETUP_INTERPRETER_MODULES = ('project_.project_tools', 'PIL', 'numpy',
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
PROJECT_SETUP_DISPATCH_FILE = 'claude_/hook/claude_hook_dispatch.py'

# Хуки, которые нужны проекту поверх py_modules: шаблон — docs/getting_started.md, §9.
# required — без них смысл слоя теряется (поиск-сначала, подсказка рецептов, журнал);
# факультативные помечаются ➖, пока не зарегистрированы.
# `group` — имя группы диспетчера: такие хуки пишутся одной командой
# `claude_hook_dispatch.py <group>`; пустая строка — хук идёт отдельной командой
# (свои события, свой разбор ввода).
PROJECT_SETUP_HOOKS = (
    {'file': 'claude_/hook/gate/claude_gate_find_first.py', 'label': 'застава «сначала поиск»',
     'event': 'PreToolUse', 'matcher': 'Write|Edit|MultiEdit|NotebookEdit', 'required': True,
     'group': 'pre-write'},
    {'file': 'claude_/hook/gate/claude_gate_tool_exists_check.py', 'label': 'застава «есть ли готовое»',
     'event': 'PreToolUse', 'matcher': 'Write|Edit|MultiEdit|NotebookEdit', 'required': False,
     'group': 'pre-write'},
    {'file': 'claude_/hook/gate/claude_gate_find_first.py', 'label': 'застава «сначала поиск»',
     'event': 'PreToolUse', 'matcher': 'Bash', 'required': True, 'group': 'pre-bash'},
    {'file': 'claude_/hook/gate/claude_gate_deploy.py', 'label': 'застава deploy',
     'event': 'PreToolUse', 'matcher': 'Bash', 'required': False, 'group': 'pre-bash'},
    {'file': 'claude_/hook/claude_hook_recipe_show.py', 'label': 'подсказка рецептов',
     'event': 'PostToolUse', 'matcher': 'Bash', 'required': True, 'group': 'post-bash'},
    {'file': 'claude_/hook/claude_hook_tool_usage.py', 'label': 'журнал tool_usage',
     'event': 'PostToolUse', 'matcher': 'Bash', 'required': True, 'group': 'post-bash'},
    {'file': 'claude_/hook/gate/claude_gate_code_review.py', 'label': 'застава code-review',
     'event': 'PostToolUse', 'matcher': 'Write|Edit|MultiEdit', 'required': False, 'group': ''},
    {'file': 'claude_/hook/claude_hook_session_name.py', 'label': 'имя сессии',
     'event': 'UserPromptSubmit', 'matcher': '', 'required': False, 'group': ''},
    {'file': 'claude_/hook/claude_hook_session_goal.py', 'label': 'цель сессии',
     'event': 'UserPromptSubmit', 'matcher': '', 'required': False, 'group': ''},
    {'file': 'claude_/hook/claude_hook_tool_stats.py', 'label': 'команда статистики инструментов',
     'event': 'UserPromptSubmit', 'matcher': '', 'required': False, 'group': ''},
    {'file': 'claude_/hook/claude_hook_session_goal_stop.py', 'label': 'цель сессии',
     'event': 'Stop', 'matcher': '', 'required': False, 'group': ''},
)

# Файлы объявлений проекта: путь, подпись, чем проверить «объявлено», обязательно ли.
# `probe` получает загруженный модуль; instance-маркеры сверяются по имени класса —
# экземпляр мог быть построен копией импорта (тот же приём, что в project_logs).
PROJECT_SETUP_DECLARATIONS = (
    {'file': PROJECT_TOOLS_FIND_FILE, 'label': 'поисковый класс', 'required': True,
     'probe': lambda m: _project_setup_subclass(m, 'ToolFindProject')},
    {'file': PROJECT_TOOLS_RESOLVE_FILE, 'label': 'хук переименований', 'required': False,
     'probe': lambda m: callable(getattr(m, 'project_ai_resolve', None))},
    {'file': PROJECT_TOOLS_ENV_FILE, 'label': 'реестр сред', 'required': False,
     'probe': lambda m: _project_setup_instance(m, 'EnvRegistry')},
    {'file': PROJECT_TOOLS_SERVICES_FILE, 'label': 'реестр сервисов',
     'required': False, 'probe': lambda m: _project_setup_instance(m, 'ServiceRegistry')},
    {'file': PROJECT_TOOLS_DOCTOR_FILE, 'label': 'проверки доктора', 'required': False,
     'probe': lambda m: callable(getattr(m, 'project_ai_doctor_checks', None))},
    {'file': PROJECT_TOOLS_LOGS_FILE, 'label': 'источники логов', 'required': False,
     'probe': lambda m: _project_setup_instance(m, 'LogSource')},
    {'file': PROJECT_TOOLS_REPORT_FILE, 'label': 'издатель отчётов', 'required': False,
     'probe': lambda m: callable(getattr(m, 'project_ai_report_publisher', None))
     or callable(getattr(m, 'project_ai_report_rules', None))},
    {'file': PROJECT_TOOLS_RELEASE_FILE, 'label': 'флоу релиза', 'required': False,
     'probe': lambda m: callable(getattr(m, 'project_ai_release_flow', None))},
)


def project_setup_checks(root='.', with_rerank=False) -> list:
    """
    Список проверок готовности проекта — по строке чеклиста на каждый `DoctorCheck`.

    Ищут словами: проверка готовности проекта; чеклист после установки py_modules;
    что не настроено в проекте.

    Args:
        root: корень проекта.
        with_rerank: сделать реранкер обязательным (установка — до вызова, см. main).

    Returns:
        list[DoctorCheck]: порядок — файлы, объявления, поиск, ключи, claude code, опции.
    """
    root = Path(root).resolve()
    checks = [
        DoctorCheck(name=PROJECT_TOOLS_ENTRY, group='файлы',
                    run=lambda: _project_setup_bin(root),
                    hint='создаст setup (он же init); отличается от шаблона — '
                         'setup --force-bin (пересоздаёт только bin)'),
        DoctorCheck(name=f'интерпретатор {PROJECT_TOOLS_ENTRY}', group='файлы',
                    run=lambda: _project_setup_interpreter(root),
                    hint='PROJECT_AI_PYTHON, .venv/bin/python или python3 в PATH; '
                         'зависимости — py_modules/requirements.txt'),
        DoctorCheck(name='.gitignore', group='файлы',
                    run=lambda: _project_setup_gitignore(root),
                    hint='setup допишет недостающие строки'),
        DoctorCheck(name='CLAUDE.md: секция инструментов', group='файлы',
                    run=lambda: _project_setup_claude_md(root),
                    hint='setup допишет секцию из шаблона'),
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
             f'{PROJECT_TOOLS_ENTRY} find "поздороваться"'))
    checks.append(DoctorCheck(
        name='ключи окружения', group='ключи',
        run=lambda: _project_setup_keys(root),
        hint='имена ключей — в .env.local корня проекта (в git не входит), права 0600'))
    checks.extend(_project_setup_hook_checks(root))
    checks.append(DoctorCheck(
        name='PROJECT_AI_NAME', group='опции',
        run=lambda: _project_setup_name(root),
        hint='впиши PROJECT_AI_NAME в .env, если имя каталога и имя проекта расходятся'))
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
    Где из хуков таблицы уже зарегистрирован: по файлу — в каком settings.json.

    Ищут словами: проверить хуки проекта; зарегистрирован ли hook в settings.json.

    Args:
        root: корень проекта.

    Returns:
        dict: {'where': {файл хука: 'проектный'|'пользовательский'|''},
               'files': {путь: 'нет файла' | '' | 'не JSON'},} — разбор по подстроке
        пути хука в командах (для групповых — по команде диспетчера с именем группы),
        порядок регистрации и чужие хуки на результат не влияют.
    """
    where, files = {}, {}
    for file, label in zip(project_setup_settings_files(root), ('проектном локальном', 'проектном', 'пользовательском')):
        if not file.is_file():
            files[str(file)] = 'нет файла'
            continue
        try:
            commands = _project_setup_settings_commands(json.loads(file.read_text(encoding='utf-8')))
        except (ValueError, TypeError):
            files[str(file)] = 'не JSON'
            continue
        files[str(file)] = ''
        for spec in PROJECT_SETUP_HOOKS:
            if not where.get(spec['file']) and any(spec['file'] in cmd
                                                   or _project_setup_dispatch_hit(spec, cmd)
                                                   for cmd in commands):
                where[spec['file']] = label
    for spec in PROJECT_SETUP_HOOKS:
        where.setdefault(spec['file'], '')
    return {'where': where, 'files': files}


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
    дописывается `CLAUDE_SESSION_GOAL_PYPATH` — путь к py_modules этого проекта
    (только когда ключа в файле ещё нет). Команды хуков — абсолютные: python, из
    которого запущен setup, и этот checkout py_modules.

    Args:
        root: корень проекта.
        target: 'project' — `<root>/.claude/settings.local.json` (не в git), 'user' — `~/.claude/settings.json`.
        settings_file: явный файл вместо выбора по target (для тестов).
        python: интерпретатор в командах хуков; пусто — тот, что исполняет setup.
        modules: каталог py_modules для абсолютных путей хуков.

    Returns:
        dict: {'file', 'added': [метки дописанных], 'skipped': [метки уже бывших],
               'backup': файл копии или '', 'env': добавленная переменная или ''}.
        Файл не меняется, когда дописывать нечего, — повторный вызов не создаёт
        ни записи, ни копии.

    Raises:
        ValueError: settings.json не разбирается как JSON — чужой битый файл setup
            не правит, человек чинит его сам.
    """
    modules = Path(modules or PROJECT_SETUP_MODULES_DIR)
    python = str(python or sys.executable)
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
            if any(PROJECT_SETUP_DISPATCH_FILE in str(e.get('command', ''))
                   and str(e.get('command', '')).endswith(' ' + group_name)
                   for e in entries if isinstance(e, dict)):
                registered.add(group_name)
                skipped.append(spec['label'])
                continue
            entries.append({'type': 'command',
                            'command': f'{shlex.quote(python)} {shlex.quote(str(dispatch))} {group_name}'})
            registered.add(group_name)
            added.append(spec['label'])
            continue

        if any(spec['file'] in str(e.get('command', '')) for e in entries if isinstance(e, dict)):
            skipped.append(spec['label'])
            continue
        hook_path = modules / spec['file']
        if not hook_path.is_file():
            skipped.append(spec['label'])      # хука в этом checkout нет — писать нечего
            continue
        entries.append({'type': 'command',
                        'command': f'{shlex.quote(python)} {shlex.quote(str(hook_path))}'})
        added.append(spec['label'])

    env_added = ''
    if any(spec['file'] in cmd for spec in PROJECT_SETUP_HOOKS if 'session_goal' in spec['file']
           for cmd in _project_setup_settings_commands(data)):
        env = data.setdefault('env', {})
        if isinstance(env, dict) and PROJECT_SETUP_SESSION_PYPATH not in env:
            env[PROJECT_SETUP_SESSION_PYPATH] = str(modules)
            env_added = PROJECT_SETUP_SESSION_PYPATH

    backup = ''
    if added or env_added or replaced:
        file.parent.mkdir(parents=True, exist_ok=True)
        if had:
            backup = str(file.with_name(f'{file.name}.bak-{datetime.now():%Y%m%d-%H%M%S}'))
            shutil.copy2(file, backup)
        file.write_text(json.dumps(data, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')
    return {'file': str(file), 'added': added, 'skipped': skipped,
            'backup': backup, 'env': env_added}


def project_setup_run(root='.', claude_hooks='', force_bin=False, with_rerank=False,
                      as_json=False) -> int:
    """
    Одна команда «развернуть и проверить»: init, потом чеклист готовности.

    Args:
        root: корень проекта.
        claude_hooks: '' — хуки только проверить; 'project'/'user' — дописать в
            соответствующий settings.json (флаг `--claude-hooks[=...]`).
        force_bin: пересоздать project_ai/bin/project_ai из шаблона (его одного, —
            как у init: существующее не трогается).
        with_rerank: поставить реранкер в текущий venv и сделать его обязательным.
        as_json: наружу один JSON вместо текста.

    Returns:
        int: 0 — ни одного ❌; 1 — есть что чинить (и что — видно в строках).
    """
    root = Path(root).resolve()
    report = project_tools_init(root)
    notice = project_tools_legacy_notice(root)   # ровно одна строка на запуск, до чеклиста
    if notice:
        print(notice, file=sys.stderr)
    if force_bin:
        file = root / PROJECT_SETUP_BIN_FILE
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_bytes((PROJECT_SETUP_MODULES_DIR / 'project_' / 'template' /
                          PROJECT_SETUP_BIN_TEMPLATE).read_bytes())
        file.chmod(file.stat().st_mode | 0o755)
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
    if as_json:
        print(json.dumps({'ok': rc == 0, 'root': str(root),
                          'init': [{'file': rel, 'action': action} for rel, action in report],
                          'hooks': hooks_report, 'checks': results},
                         ensure_ascii=False, default=str, indent=2))
        return rc
    print(project_tools_init_text(report))
    print(f'готово: {PROJECT_TOOLS_ENTRY} list; проверка — {PROJECT_TOOLS_ENTRY} '
          'hello_world && pytest', file=sys.stderr)
    print()
    print(project_doctor_text(results))
    if hooks_report.get('error'):
        print(f'⚠ хуки не записаны: {hooks_report["error"]}', file=sys.stderr)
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
                    help='пересоздать project_ai/bin/project_ai из шаблона (его одного)')
    ap.add_argument('--with-rerank', action='store_true',
                    help='поставить реранкер в текущий venv и сделать его обязательным')
    ap.add_argument('--json', action='store_true', dest='as_json', help='ответ одним JSON')
    # --root после команды тоже принимается (обещан докстрингом модуля): по умолчанию —
    # корень, переданный диспетчером, поверх — указанный после `setup`.
    ap.add_argument('--root', default=str(root), help='корень проекта')
    ns = ap.parse_args(list(sys.argv[1:] if argv is None else argv))
    return project_setup_run(ns.root, claude_hooks=ns.claude_hooks, force_bin=ns.force_bin,
                             with_rerank=ns.with_rerank, as_json=ns.as_json)


# ----------------------------------------------------------------- проверки чеклиста

def _project_setup_bin(root: Path):
    """`project_ai/bin/project_ai`: есть, исполняется, байт в байт с шаблоном слоя.

    Унаследованный вход (`bin/project_ai`, когда нового нет) — тоже вход: проверяем его,
    но ровно «есть и исполняется»: шаблон новой раскладки старому файлу не образец.
    """
    file = root / PROJECT_SETUP_BIN_FILE
    if not file.is_file() and (root / PROJECT_LEGACY_ENTRY).is_file():
        file = root / PROJECT_LEGACY_ENTRY
        if not os.access(file, os.X_OK):
            return False, f'нет бита исполнения: chmod +x {PROJECT_LEGACY_ENTRY}'
        return None, 'старый вход на месте — перенесёт migrate'
    if not file.is_file():
        return False, 'файла нет'
    if not os.access(file, os.X_OK):
        return False, f'нет бита исполнения: chmod +x {PROJECT_SETUP_BIN_FILE}'
    template = (PROJECT_SETUP_MODULES_DIR / 'project_' / 'template' /
                PROJECT_SETUP_BIN_TEMPLATE).read_bytes()
    if file.read_bytes() != template:
        return False, 'отличается от шаблона слоя'
    return True, 'байт в байт с шаблоном слоя'


def _project_setup_interpreter(root: Path):
    """Какой python возьмёт bin/project_ai: PROJECT_AI_PYTHON, .venv проекта, python3.

    Исполнимого мало: проба проверяет, что выбранный интерпретатор импортирует слой и его
    зависимости, — иначе первый запуск любого инструмента падает с ModuleNotFoundError.
    """
    env_py = os.environ.get('PROJECT_AI_PYTHON', '').strip()
    if env_py:
        if not (Path(env_py).is_file() and os.access(env_py, os.X_OK)):
            return False, f'PROJECT_AI_PYTHON={env_py} — не исполняется'
        source, py = 'PROJECT_AI_PYTHON', env_py
    else:
        venv = root / '.venv' / 'bin' / 'python'
        if venv.is_file() and os.access(venv, os.X_OK):
            source, py = '.venv проекта', str(venv)
        else:
            which = shutil.which('python3')
            if not which:
                return False, 'ни PROJECT_AI_PYTHON, ни .venv/bin/python, ни python3 в PATH'
            source, py = 'python3', which
    ok, detail = _project_setup_interpreter_probe(py, root)
    if not ok:
        return False, (f'{source} → {py}: зависимости слоя не импортируются ({detail}); '
                       'починка: python3 -m venv .venv && .venv/bin/python -m pip install '
                       '-r py_modules/requirements.txt — либо PROJECT_AI_PYTHON=<интерпретатор '
                       'с зависимостями>')
    return True, f'{source} → {py}'


def _project_setup_interpreter_probe(py: str, root: Path):
    """Проба: выбранный python импортирует слой и зависимости с PYTHONPATH как у bin/project_ai."""
    env = dict(os.environ, PYTHONPATH=':'.join(
        [str(d) for d in project_ai_tool_dirs(root)] +
        [str(root / 'py_modules'), str(PROJECT_SETUP_MODULES_DIR)]))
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
    """Секция `CLAUDE.md` про инструменты: агент проекта обязан её видеть."""
    file = root / 'CLAUDE.md'
    have = file.read_text(encoding='utf-8', errors='replace') if file.is_file() else ''
    if PROJECT_TOOLS_CLAUDE_MARK not in have:
        return False, 'секции «Инструменты» нет' if have else 'файла нет'
    return True, 'секция на месте'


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
        return False, f'roots() пуст — {PROJECT_TOOLS_ENTRY} find увидит только общий слой'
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
        if found:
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

    Диспетчер сам пишет `PROJECT_AI_NAME` в окружение до запуска, так что одно лишь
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
              'python3 -m venv .venv && py_modules/project_/bin/project_ai_setup --with-rerank',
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


def _project_setup_dispatch_hit(spec, cmd: str) -> bool:
    """Свой ли это хук в командной строке: путь диспетчера + имя группы на конце.

    Строка регистрации — `python .../claude_hook_dispatch.py <group>`; проверяется и
    файл, и группа: без имени группы одна команда диспетчера покрыла бы любое событие.
    """
    return bool(spec.get('group')) and PROJECT_SETUP_DISPATCH_FILE in cmd \
        and cmd.endswith(f' {spec["group"]}')


def _project_setup_settings_commands(data) -> list:
    """Все команды хуков настроек одним списком — по ним и ищется регистрация."""
    commands = []
    hooks = data.get('hooks') if isinstance(data, dict) else None
    for groups in (hooks or {}).values() if isinstance(hooks, dict) else []:
        for group in groups if isinstance(groups, list) else []:
            entries = group.get('hooks', []) if isinstance(group, dict) else []
            for entry in entries if isinstance(entries, list) else []:
                if isinstance(entry, dict) and entry.get('command'):
                    commands.append(str(entry['command']))
    return commands


if __name__ == '__main__':
    sys.exit(project_setup_main('.'))
