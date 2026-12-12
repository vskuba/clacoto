"""
Застава перед выкладкой: узнать команду выкладки и не пустить её с непройденными проверками.

Работает хуком Claude Code, общим для всех проектов, и той же командой — руками:

    echo '{"tool_name":"Bash","tool_input":{"command":"./deploy.sh"},"cwd":"."}' \\
      | python3 hooks/claude_hook/gate/claude_hook_gate_deploy.py

## ⚠⚠ События `pre_deploy` в Claude Code нет, и это устройство, а не обход

Хуки там вешаются на **свои** события: `PreToolUse`, `PostToolUse`,
`UserPromptSubmit`, `Stop` и прочие. Выкладка для них — обычный запуск `Bash`,
ничем не отличимый от `ls`. Поэтому «перед выкладкой» здесь получается так:
застава стоит на каждом `Bash`, смотрит **текст команды** и просыпается только на
приметах выкладки (`CLAUDE_HOOK_GATE_DEPLOY_MARKS`). На всё остальное отвечает мгновенно
и молча.

⚠ Отсюда цена ошибки в приметах: примета шире нужного — застава лезет в каждую
вторую команду; уже нужного — выкладка уходит непроверенной. Список держится
коротким и проверяемым (`--marks`).

## Как отвечает

| Исход | Код | Что видит агент |
|-------|-----|-----------------|
| не выкладка | 0 | ничего |
| выкладка, проверки чисты | 0 | ничего |
| выкладка, есть `стоп` | 2 | отчёт в stderr — и **команда не запускается** |

Код `2` — договор Claude Code: вызов отменяется, а stderr уходит агенту как
замечание. Не `1`: единица для хука значит «сам хук сломался», и вызов проходит.

## ⚠⚠ Заставу можно обойти, и это намеренно

`CLAUDE_HOOK_GATE_DEPLOY_PASS` в окружении снимает проверку целиком. Выкладка бывает срочной —
починка прода в три часа ночи не должна упираться в порядок функций. Но обход
**виден**: он записан здесь, его надо назвать явно, и он не случается сам.

⚠ Чего застава не делает: не гоняет сюиту, не смотрит прод, не ходит в базу.
Она обязана отвечать за секунды — иначе её снимут вместе с пользой.

⚠ Памяти о придирках у этой заставы нет намеренно: выкладку повторяют до успеха, и
«второй раз пропускаем» означало бы «выложить непроверенным со второй попытки».
"""
import re
import subprocess
import sys
from pathlib import Path

# ⚠ Загрузка через `spec_from_file_location` (так делает сюита) не кладёт корень
# слоя в путь поиска сама, а запуск файла по пути — кладёт через sys.path[0].
sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
import clacoto_path  # noqa: F401,E402  — сам раскладывает hooks/, scripts/ и tools/* по пути
from claude_hook.claude_hook import claude_hook_run                     # noqa: E402
from claude_hook.gate.claude_hook_gate import claude_hook_gate_off                # noqa: E402

# Имена проверок — на месте только после первой настоящей выкладки: `deploy_precheck`
# тянет за собой `tool_find` с httpx на 0.11 с, а застава стоит на КАЖДОМ `Bash` и
# на не-выкладке эти проверки не зовутся никогда. Тест подменяет имена здесь же —
# загрузчик трогает только незаполненное.
deploy_precheck = deploy_precheck_stopped = deploy_precheck_format = None


def _precheck() -> None:
    """Заполнить имена проверок; подменённое (тестом) не трогать."""
    if all(one is not None for one in (deploy_precheck, deploy_precheck_stopped,
                                       deploy_precheck_format)):
        return

    import deploy_.deploy_precheck as dp                         # noqa: PLC0415

    for name in ('deploy_precheck', 'deploy_precheck_stopped', 'deploy_precheck_format'):
        if globals()[name] is None:
            globals()[name] = getattr(dp, name)

# Переменная окружения, снимающая заставу. ⚠ Имя своё и длинное: клапан — договор с
# человеком, он записан в документации и нужен в три часа ночи. Чужое короткое имя
# однажды окажется выставленным в общем окружении по чужому делу, и застава замолчит
# навсегда.
CLAUDE_HOOK_GATE_DEPLOY_PASS = 'CLAUDE_GATE_DEPLOY_PASS'

# Инструменты, на которые поставлена застава.
CLAUDE_HOOK_GATE_DEPLOY_TOOLS = ('Bash',)

# Приметы выкладки в тексте команды.
#
# ⚠⚠ Сюда попадает только то, после чего код оказывается **на проде**. Коммита здесь
# нет: он ничего не выкладывает, а застава на каждом коммите — это застава, которую
# снимут к обеду.
#
# ⚠ Отправка в удалённый репозиторий — есть, и не только из-за самого прода: у этих
# проектов `clacoto` подмодулем, и порядок отправок значим (сперва общий слой,
# потом проект). Проверка в этой точке — последняя, где правка ещё дешева.
CLAUDE_HOOK_GATE_DEPLOY_MARKS = (
    r'\./deploy\.sh',
    r'make\s+deploy\b',
    r'git\s+(?:-C\s+\S+\s+)?push\b',
    r'docker\s+compose[^\n]*\bup\b[^\n]*-d',
    r'ssh\s+\S*prod\S*[^\n]*docker\s+compose',
)

# Начало команды: строка целиком, либо после разделителя команд оболочки.
#
# ⚠⚠ Приметы ищутся **только в позиции команды**, а не где угодно в тексте. Без этого
# застава ловила сама себя: строка с приметой внутри строкового довода — это `echo`, а
# не выкладка, и первая же проверка заставы оказалась заблокирована собственной
# приметой. Кавычки при этом не разбираются (полного разбора оболочки здесь не будет),
# но «выкладка внутри довода» отсекается именно позицией.
CLAUDE_HOOK_GATE_DEPLOY_HEAD = r'(?:^|\n|;|&&|\|\||\|)\s*(?:[A-Z_]+=\S+\s+)*'

# Разделители команд оболочки: команда режется на сегменты, чтобы смена каталога
# искалась до отправки, а не после неё (`git push && cd other` — отправка в каталоге
# сессии, а не в `other`).
CLAUDE_HOOK_GATE_DEPLOY_SEGMENTS = r'\n|;|&&|\|\||\|'

# Смена каталога в позиции команды: `cd <dir>` или `pushd <dir>` — обе ведут себя
# одинаково, и застава обязана читать обе.
CLAUDE_HOOK_GATE_DEPLOY_STEP = re.compile(r'\s*(?:[A-Z_]+=\S+\s+)*(?:cd|pushd)\s+([^\s&;|]+)')

# Отправка с явно названным репозиторием: `git -C <dir> push`. `-C` без `push`
# (`git -C a status && git push`) — это каталог только для status, и отправку не меняет.
CLAUDE_HOOK_GATE_DEPLOY_PUSH = re.compile(
    r'\s*(?:[A-Z_]+=\S+\s+)*git\s+(?:-C\s+([^\s&;|]+)\s+)?push\b', re.IGNORECASE)

# Проверки, которые застава не гоняет. ⚠ `pages` требует разбора всех роутеров, и
# на нетронутых шаблонах отвечает шумом; на выкладке её зовут руками.
CLAUDE_HOOK_GATE_DEPLOY_SKIP = ()


def claude_hook_gate_deploy(command, root='.') -> dict:
    """Пропускать ли эту команду.

    Args:
        command: текст команды, которую собираются запустить.
        root: каталог, из которого её запускают — у хука это каталог **сессии**.

    Returns:
        dict: `{deploy, stopped, found, why, root}` — выкладка ли это, сколько
        находок держат, сами находки, строка о решении и репозиторий, который
        вправду проверен. `deploy` ложно — остальные поля пусты, и это самый
        частый ответ.

    ⚠ Проверки запускаются **только** на приметах выкладки: застава стоит на каждом
    `Bash`, и лишние две секунды на `ls` заметит сразу и человек, и агент.

    ⚠⚠ Проверяется репозиторий, в котором команда **вправду выполнится**, а не
    каталог сессии. Хук получает `cwd` сессии, и переход в подмодуль перед отправкой
    проверялся бы по проекту: первая же отправка общего слоя встала из-за долга
    чужого репозитория, к выкладке отношения не имеющего.
    """
    text = str(command or '')
    mark = _mark_of(text)

    if not mark:
        return {'deploy': False, 'stopped': 0, 'found': [], 'why': '', 'root': ''}

    where = _root_of(text, root)

    if claude_hook_gate_off(CLAUDE_HOOK_GATE_DEPLOY_PASS):
        return {'deploy': True, 'stopped': 0, 'found': [], 'root': where,
                'why': f'застава снята через {CLAUDE_HOOK_GATE_DEPLOY_PASS}'}

    _precheck()  # сюда доходит только выкладка: на остальном выходе имена не нужны
    found = deploy_precheck(where, skip=CLAUDE_HOOK_GATE_DEPLOY_SKIP)
    stopped = deploy_precheck_stopped(found)

    return {'deploy': True, 'stopped': stopped, 'found': found, 'root': where,
            'why': f'примета выкладки: {mark} (проверен {where})'}


def claude_hook_gate_deploy_format(verdict) -> str:
    """Замечание для агента: почему выкладка не пошла и что с этим делать."""
    if not verdict.get('stopped'):
        return ''

    _precheck()  # «стоп» есть — значит выкладка, формаття на месте
    return '\n'.join((
        f"Выкладка остановлена заставой: находок «стоп» — {verdict['stopped']}.",
        f"({verdict['why']})",
        '',
        deploy_precheck_format(verdict['found']),
        '',
        'Починить найденное и повторить. Если выкладка срочная и починка ждёт — '
        f'запустить с {CLAUDE_HOOK_GATE_DEPLOY_PASS}=1, назвав это человеку.',
    ))


def claude_hook_gate_deploy_marks(command) -> str:
    """Какая примета выкладки нашлась в команде. Пусто — не выкладка.

    ⚠ Вынесено наружу для проверки самих примет: список короткий, но ошибка в нём
    либо глушит заставу, либо мешает каждой второй команде.
    """
    return _mark_of(str(command or ''))


def main() -> int:
    """Хук `PreToolUse`: код 2 отменяет команду, 0 — пропускает.

    ⚠ Разбор ввода, коды возврата и «при своей поломке пропускать» — в `claude_hook`;
    клапан — в `claude_hook_gate`. Здесь только `--marks` и вопрос про команду.
    """
    if len(sys.argv) > 1 and sys.argv[1] == '--marks':
        for one in CLAUDE_HOOK_GATE_DEPLOY_MARKS:
            print(one)

        return 0

    return claude_hook_run(CLAUDE_HOOK_GATE_DEPLOY_TOOLS, _look)


def _look(data: dict) -> str:
    """Замечание по этой команде либо пусто. Вид проверки для `claude_hook_run`."""
    command = (data.get('tool_input') or {}).get('command', '')

    return claude_hook_gate_deploy_format(claude_hook_gate_deploy(command, data.get('cwd') or '.'))


def _root_of(text: str, cwd) -> str:
    """Репозиторий, в котором команда выкладки вправду выполнится.

    Команда режется на сегменты по разделителям оболочки и идёт слева направо:
    `cd <dir>` / `pushd <dir>` ведут рабочий каталог (относительный — против
    каталога хука), `git -C <dir> push` называет репозиторий самой отправки,
    затем поднимемся до корня git-дерева. Ничего не нашлось — остаётся каталог
    сессии.

    ⚠ Берётся **последняя** смена каталога **до отправки**: уйдя в подмодуль перед
    отправкой, команда выполнится там, и проверять надо его. Смены после отправки
    (`git push && cd other`) на выбор уже не влияют — отправка случилась в каталоге
    сессии.

    ⚠ Корень git ищется `rev-parse`, а не поиском `.git` вверх по дереву: у
    подмодуля `.git` — файл со ссылкой, и наивный поиск отдал бы родителя.
    """
    here = Path(str(cwd or '.'))

    for one in re.split(CLAUDE_HOOK_GATE_DEPLOY_SEGMENTS, text):
        step = CLAUDE_HOOK_GATE_DEPLOY_STEP.match(one)
        if step:
            here = _place_of(here, step.group(1))

        push = CLAUDE_HOOK_GATE_DEPLOY_PUSH.match(one)
        if push:
            if push.group(1):
                here = _place_of(here, push.group(1))

            break

        if _mark_of(one):
            break

    got = subprocess.run(['git', '-C', str(here), 'rev-parse', '--show-toplevel'],
                         capture_output=True, text=True, check=False)

    return got.stdout.strip() if got.returncode == 0 else str(here)


def _place_of(here: Path, word: str) -> Path:
    """Каталог из довода команды: кавычки и `~` сняты, относительный — против `here`."""
    place = Path(word.strip('\'"')).expanduser()
    return place if place.is_absolute() else here / place


def _mark_of(text: str) -> str:
    """Первая примета выкладки, стоящая в позиции команды, — она же объяснение."""
    for one in CLAUDE_HOOK_GATE_DEPLOY_MARKS:
        if re.search(CLAUDE_HOOK_GATE_DEPLOY_HEAD + one, text, re.IGNORECASE):
            return one

    return ''


if __name__ == '__main__':
    sys.exit(main())
