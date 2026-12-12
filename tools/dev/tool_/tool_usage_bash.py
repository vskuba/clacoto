"""
Запуски инструментов, увиденные в команде Bash агента, — в журнал статистики (`tool_usage`).

Сами пишут в журнал только две точки: bin-скрипт проекта, запускающий инструменты с кодом
возврата (общее имя `cct`), и поиск (`ToolFindProject.search`). Всё остальное шло мимо: модуль общего слоя
через `python -m`, импорт в скрипте (`python - <<EOF … from web_.web_shot import …`),
консольный скрипт (`dsh-board`). 02.12 так из статистики выпали `web_shot`, `code_import`,
`dsh-board` и `mysql_query` за целую задачу — а статистика нужна по **всем** инструментам.

Агент зовёт всё через Bash, поэтому сборщик один — хук `PostToolUse` на Bash
(`claude_/hook/claude_hook_tool_usage.py`): разбирает текст команды и пишет `run` на каждый
найденный инструмент. Инструментом считается только модуль, файл которого лежит в корне
`clacoto` или в `.clacoto/` проекта (у немигрированных — в `src/`; каталог хука и `cd`
в команде), — стандартная
библиотека и сторонние пакеты (`json`, `pytest`, `PIL`) отсеиваются сами, без списков.

⚠ Код возврата хуку не виден (мост не отдаёт `PostToolUseFailure`), поэтому `rc` у таких
событий нет — для статистики это «запускали», а не «прошёл». Точный `rc` пишет bin-скрипт
проекта; его команды и поиск хук пропускает, чтобы не считать дважды.
⚠ Аргументы команды в журнал не попадают — только имя модуля, функции и проект.

    echo '{"session_id":"s","cwd":".","tool_name":"Bash","tool_input":{"command":"python3 -m code_.code_import a.py"}}' \\
        | python3 harness/claude_/hook/claude_hook_tool_usage.py
"""
import os
import re
import shutil
from pathlib import Path

from project_.project_ import (CLACOTO_DIR, CLACOTO_LEGACY_DIR, CLACOTO_TOOLS_DIR,
                               CLACOTO_SUBMODULE_HOME,
                               CLACOTO_SUBMODULE_DIR, PROJECT_LEGACY_SUBMODULE_DIR,
                               PROJECT_LEGACY_TOOLS_DIR)
from tool_.tool_usage import TOOL_USAGE_SERVICE_PREFIXES, tool_usage_log

# Пишут журнал сами (bin-скрипт — запуск с rc, поиск — `find`), повторно не считаем. Служебные
# модули поиска и диагностики (`TOOL_USAGE_SERVICE_PREFIXES`) не считаются запусками и здесь.
TOOL_USAGE_BASH_SELF = ('tool_.tool_find', 'tool_.tool_usage', 'tool_.tool_usage_bash')
# Корень общего слоя — проект `clacoto` в журнале.
TOOL_USAGE_BASH_SHARED = Path(__file__).resolve().parents[3]
# Сколько байт консольного скрипта читать в поисках его модуля.
TOOL_USAGE_BASH_SCRIPT_HEAD = 2048

_MODULE_CLI = re.compile(r'(?:^|\s)-m\s+([A-Za-z_][\w.]*)')
_FROM_IMPORT = re.compile(r'^\s*from\s+([A-Za-z_][\w.]*)\s+import\s+\(?([^)\n]+)', re.M)
_IMPORT = re.compile(r'^\s*import\s+([A-Za-z_][\w.]*)', re.M)
_CD = re.compile(r'(?:^|[;&|(\s])cd\s+([^\s;&|)]+)')
_BIN_PREFIX = '(?:' + '|'.join(re.escape(d) + '/' for d in (CLACOTO_DIR, CLACOTO_LEGACY_DIR)) + ')?'
_BIN_CALL = re.compile(rf'(?:(?<=^)|(?<=[\s;&|(])){_BIN_PREFIX}bin/([\w.+-]+)')     # .clacoto/ и прежний project_ai/
_CCT_CALL = re.compile(r'(?:(?<=^)|(?<=[\s;&|(]))(?:\S*/)?cct(?=\s|$)')             # вход `cct` — голый или с путём
_SEGMENT = re.compile(r'(?:^|&&|\|\||[;|(\n])\s*((?:\w+=\S*\s+)*)([\w./~-]+)')
_SCRIPT_IMPORT = re.compile(r'^from\s+([\w.]+)\s+import\s+main', re.M)
_HEREDOC = re.compile(r"<<-?\s*['\"]?(\w+)['\"]?")


def tool_usage_bash_runs(command: str, roots: list) -> list:
    """
    Инструменты, которые запускает команда Bash, — без повторов.

    Args:
        command: текст команды целиком (с heredoc).
        roots: корни, где искать модули (корень общего слоя, каталоги проектов); каталоги
            из `cd` в самой команде добавляются сами.

    Returns:
        [{'name': 'web_.web_shot', 'project': 'clacoto', 'via': 'cli'|'import'|'script',
          'func': 'web_shot_capture'?}]
    """
    text = str(command)
    bases = _tool_usage_bash_bases(roots, _CD.findall(text))
    text = '\n'.join(line for line in _tool_usage_bash_code(text)
                     if not _tool_usage_bash_self_bin(line, bases))
    runs, seen = [], set()

    def add(name, project, via, func=''):
        key = (name, func)
        # Служебный модуль поиска и диагностики — не запуск инструментом: не пишем в журнал.
        if key in seen or name in TOOL_USAGE_BASH_SELF or name.startswith(TOOL_USAGE_SERVICE_PREFIXES):
            return
        seen.add(key)
        runs.append({'name': name, 'project': project, 'via': via, **({'func': func} if func else {})})

    for module in _MODULE_CLI.findall(text):
        project = _tool_usage_bash_project(module, bases)
        if project:
            add(module, project, 'cli')
    for module, names in _FROM_IMPORT.findall(text):
        project = _tool_usage_bash_project(module, bases)
        for func in _tool_usage_bash_names(names) if project else ():
            # `from пакет import модуль` — импортирован сам модуль, а не функция пакета.
            inner = f'{module}.{func}'
            if _tool_usage_bash_project(inner, bases):
                add(inner, project, 'import')
            else:
                add(module, project, 'import', func)
    for module in _IMPORT.findall(text):
        project = _tool_usage_bash_project(module, bases)
        if project:
            add(module, project, 'import')
    for _env, word in _SEGMENT.findall(text):
        project = _tool_usage_bash_script(word)
        if project:
            add(Path(word).name, project, 'script')
    return runs


def tool_usage_bash_log(data: dict, path: str = '') -> int:
    """
    Записать в журнал запуски из ввода хука `PostToolUse` на Bash.

    Args:
        data: ввод хука (`tool_input.command`, `cwd`, `session_id`).
        path: файл журнала; пусто — как у `tool_usage_log`.

    Returns:
        Сколько событий записано.
    """
    command = str(((data.get('tool_input') or {}).get('command')) or '')
    if not command:
        return 0
    roots = [TOOL_USAGE_BASH_SHARED] + ([Path(data['cwd'])] if data.get('cwd') else [])
    session = str(data.get('session_id') or '')
    written = 0
    for run in tool_usage_bash_runs(command, roots):
        fields = {key: value for key, value in run.items() if key != 'project'}
        written += tool_usage_log('run', run['project'], path, src='bash',
                                  **({'session': session} if session else {}), **fields)
    return written


def _tool_usage_bash_code(command: str) -> list:
    """Строки команды без тел heredoc, которые не исполняет Python.

    ⚠ `cat > t.py <<'EOF' … from code_.code_import import … EOF` — запись файла, а не запуск:
    02.12 так в счёт попал «запуск» пакета из теста, который только писали на диск. Тело
    heredoc остаётся, только если строку с `<<` читает `python`.
    """
    out, until, keep = [], '', True
    for line in command.splitlines():
        if until:
            if line.strip() == until:
                until = ''
            elif keep:
                out.append(line)
            continue
        out.append(line)
        marker = _HEREDOC.search(line)
        if marker:
            until, keep = marker.group(1), 'python' in line
    return out


def _tool_usage_bash_self_bin(line: str, bases: list) -> bool:
    """Строка зовёт вход, который пишет журнал сам: диспетчер namespace-ов проекта."""
    for name in _BIN_CALL.findall(line):
        if any(_tool_usage_bash_dispatches(where / 'bin' / name)
               for root, _ in bases for where in (root, root.parent)):
            return True
    if _CCT_CALL.search(line):
        # вход вне проекта: `cct` из PATH или из env — и прежний файл входа у корня.
        cands = [where / 'cct' for root, _ in bases for where in (root, root.parent)]
        env = os.environ.get('CLACOTO_PLUGIN_BIN', '').strip()
        if env:
            cands.append(Path(env))
        found = shutil.which('cct')
        if found:
            cands.append(Path(found))
        if any(_tool_usage_bash_dispatches(cand) for cand in cands):
            return True
    return False


def _tool_usage_bash_dispatches(path: Path) -> bool:
    """Файл зовёт инструменты общего слоя или пишет журнал — значит, сам и считает."""
    try:
        head = path.read_bytes()[:TOOL_USAGE_BASH_SCRIPT_HEAD]
    except OSError:
        return False
    return b'tool_usage' in head or b'tool_.' in head or b'-m ' in head


def _tool_usage_bash_bases(roots: list, cds: list) -> list:
    """Каталоги модулей: (каталог, проект) — корень, `.clacoto/` (у немигрированных —
    `project_ai/` и `src/`) и слой `clacoto/` (у немигрированных — `py_modules/`)."""
    bases = []
    for root in [Path(root) for root in roots] + [Path(cd).expanduser() for cd in cds]:
        if not root.is_absolute() or not root.is_dir():
            continue
        if root.resolve() == TOOL_USAGE_BASH_SHARED:
            bases.append((root.resolve(), 'clacoto'))
            continue
        name = tool_usage_bash_owner(root)
        for sub, project in ((root / CLACOTO_TOOLS_DIR, name),
                            (root / CLACOTO_DIR, name),
                            (root / CLACOTO_LEGACY_DIR, name),
                            (root / PROJECT_LEGACY_TOOLS_DIR, name),
                            (root / CLACOTO_SUBMODULE_HOME, 'clacoto'),
                            (root / CLACOTO_SUBMODULE_DIR, 'clacoto'),
                            (root / PROJECT_LEGACY_SUBMODULE_DIR, 'clacoto'),
                            (root, name)):
            if sub.is_dir():
                bases.append((sub.resolve(), project))
    return bases


def tool_usage_bash_owner(root: Path) -> str:
    """Имя проекта по каталогу; копия репозитория (`<проект>/.claude/worktrees/<имя>`) — её проекта.

    Иначе каждая копия становилась в статистике своим «проектом»: `retro-integration`,
    `dsh-retro-5-cai-doctor-…` вместо `acme-service-ai` (03.12).

    Ищут словами: чей проект у worktree; запуск из копии репозитория в статистике.
    """
    parts = Path(root).parts
    for index in range(len(parts) - 2, 0, -1):
        if parts[index] == '.claude' and parts[index + 1] == 'worktrees':
            return parts[index - 1]
    return Path(root).name


def _tool_usage_bash_project(module: str, bases: list) -> str:
    """Проект, в котором лежит модуль; пусто — не наш (stdlib, сторонний пакет)."""
    parts = module.split('.')
    if len(parts) < 2:
        return ''                              # инструменты слоя и проектов живут в пакетах `x_.x_y`
    from clacoto_path import clacoto_path_module_path
    for base, project in bases:
        if clacoto_path_module_path('.'.join(parts), core=base):
            return project
    return ''


def _tool_usage_bash_names(names: str) -> list:
    """Имена из `from m import a, b as c` — без псевдонимов и звёздочки."""
    out = []
    for item in names.split(','):
        name = item.strip().split(' as ')[0].strip().strip('()')
        if name and name != '*' and name.isidentifier():
            out.append(name)
    return out


def _tool_usage_bash_script(word: str) -> str:
    """Консольный скрипт на Python из чьего-то venv: проект — каталог над `.venv`; иначе пусто."""
    if '/' in word or word in ('cd', 'python', 'python3', 'bash', 'sh'):
        return ''
    found = shutil.which(word)
    if not found:
        return ''
    try:
        head = Path(found).read_text(encoding='utf-8', errors='replace')[:TOOL_USAGE_BASH_SCRIPT_HEAD]
    except OSError:
        return ''
    first = head.splitlines()[0] if head else ''
    if not first.startswith('#!') or 'python' not in first or not _SCRIPT_IMPORT.search(head):
        return ''
    venv = re.search(r'#!\s*(\S+?)/\.?venv/bin/', first)
    return tool_usage_bash_owner(Path(venv.group(1))) if venv else ''
