"""
Диспетчер инструментов проекта: `bin/<имя>` над своими `src/<ns>_/` и общим слоем py_modules.

Проект, подключивший py_modules подмодулем, получает вторую половину инструментов — свои
модули в `src/`. Запускать их голым `python -m` значит каждый раз вспоминать `PYTHONPATH`,
а поиск без своих корней видит только слой. Здесь механика одной точки входа — та, что в
эталонном потребителе разложена по файлам `cai_*` и `bin/cai`, — вычищенная от проектных
имён и параметризованная именем и корнем:

* `list` — все инструменты `src` с первой строкой докстринга и точной строкой запуска;
* `find "<что нужно>"` — поиск словами: свой класс-наследник `ToolFindProject`, если он в
  проекте есть, иначе дефолтный — по `<root>/src` плюс общий слой;
* `usage` — сводка журнала `tool_usage` по этому проекту (что запускают, что не находится);
* запуск инструмента — коротким именем (`<файл>` → `src/*/<файл>.py`, затем `<файл>_.py`,
  дефис равен подчёркиванию) или полным `ns_.module` (полное работает и для py_modules);
  у неизвестного имени — `unknown module …; did you mean: …` вместо python-трейсбака;
* `init` — scaffold точки входа с нуля (шаблоны в `project_/template/`): `bin/<имя>`,
  поисковый класс, пример инструмента с тестом, `.env.example`, секция `CLAUDE.md`,
  `conftest.py` для `pytest src`. Идемпотентен: существующее не перезаписывает.

Каждый запуск пишется в журнал `tool_usage` (`run` с `rc`, секундами и номером сессии) —
точка входа не обязана быть python-скриптом ради статистики: журнал ведёт этот модуль, а
хук Bash (`claude_hook_tool_usage`) такие команды пропускает, чтобы не считать дважды.

    bin/<имя> find "разовый запрос к базе"
    bin/<имя> <короткое-имя> [args…]            # из bin-скрипта проекта
    python -m project_.project_tools init --name <имя> [--root .]
    python -m project_.project_tools --name <имя> --root <корень> <команда|модуль> [args…]
"""
import argparse
import ast
import difflib
import importlib
import importlib.util
import re
import sys
import time
from functools import lru_cache
from pathlib import Path

# Файл запускают и путём (`python3 py_modules/project_/project_tools.py`). Тогда первым
# в путях лежит каталог файла, и `import project_` находит не пакет, а соседний модуль.
if __package__ in (None, ''):
    _here = str(Path(__file__).resolve().parent)
    sys.path[:] = [item for item in sys.path if item not in ('', '.', _here)]
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

# Ширина колонки имён — та же таблица, что печатает база проектного поиска.
PROJECT_TOOLS_WIDTH = 20
# Обвязка пакета — не инструмент; тесты живут рядом с модулем и в список не просятся.
PROJECT_TOOLS_SKIP = ('__init__',)
PROJECT_TOOLS_SUFFIX_SKIP = ('_test',)
# Слово в имени модуля весит больше слова в описи; короче трёх букв — шум, не слово.
PROJECT_TOOLS_FIND_WEIGHT = {'name': 3.0, 'summary': 1.0}
PROJECT_TOOLS_FIND_SPLIT = re.compile(r'[^0-9a-zа-яё]+')
PROJECT_TOOLS_FIND_MIN = 3
PROJECT_TOOLS_FIND_STEM = 3      # общее начало-кусик, с которого слова считаются роднёй
PROJECT_TOOLS_SUGGEST = 6        # потолок подсказок «did you mean»
# Ярлык запуска: буква, затем буквы/цифры/`-`/`.`/`_` — годится и в bin-скрипт, и в env.
PROJECT_TOOLS_NAME_RE = re.compile(r'[A-Za-z][0-9A-Za-z._-]*$')


def project_tools_index(root) -> list[dict]:
    """Записи про каждый `.py` в `<root>/src/*/` — без импортов, одним `ast`.

    Опись строится на лету, поэтому не устаревает: добавленный модуль появляется в `list`
    и в поиске в тот же день. Ни отсутствие ключа, ни несовместимая зависимость, ни
    синтаксическая ошибка соседа обход не ломают — прочесть модуль здесь значит прочесть
    файл. Кэшируется по корню на процесс: поиск дёргает индекс на каждый шаг цепочки.

    Args:
        root: корень проекта; обходятся `<root>/src/*/`.

    Returns:
        list[dict]: `package`, `name`, `module` (`db_.db_query`), `path`, `summary`
        (первая строка докстринга модуля), `runnable` (верхнеуровневая стража
        `__main__` — без неё `python -m` модуль не исполнить), `broken` (файл не
        разобрался). Порядок — по `module`.

    ⚠ `broken` — не «модуль плохой», а «файл не разобран»: синтаксис или кодировка.
    Такой модуль помечается прямо в `list`, чтобы молча не исчезнуть из ответа.
    """
    return list(_project_tools_scan(str((Path(root) / 'src').resolve())))


@lru_cache(maxsize=None)
def _project_tools_scan(src: str) -> tuple:
    """Обход `src` один раз за процесс; наружу — список, кэш не пачкается правками."""
    records = []
    for file in sorted(Path(src).glob('*/*.py')):
        if file.stem in PROJECT_TOOLS_SKIP or file.stem.endswith(PROJECT_TOOLS_SUFFIX_SKIP):
            continue
        record = {'package': file.parent.name, 'name': file.stem,
                  'module': f'{file.parent.name}.{file.stem}', 'path': str(file),
                  'summary': '', 'runnable': False, 'broken': False}
        try:
            tree = ast.parse(file.read_text(encoding='utf-8'))
        except (SyntaxError, ValueError, UnicodeDecodeError, OSError):
            record['broken'] = True
            records.append(record)
            continue
        for line in (ast.get_docstring(tree) or '').splitlines():
            if line.strip():
                record['summary'] = line.strip()
                break
        record['runnable'] = _project_tools_main_guard(tree)
        records.append(record)
    return tuple(records)


def project_tools_tools(root) -> list[dict]:
    """Запускаемые модули `src` — то, что показывает `list` и ищет `find`."""
    return [r for r in project_tools_index(root) if r['runnable'] and not r['broken']]


def project_tools_list_text(name: str, root) -> str:
    """Список инструментов проекта: по пакету — заголовок, по модулю — опись и строка запуска.

    Совпадающие стебли в двух пакетах редки, но строка запуска тогда берётся полная
    (`pkg.mod`) — чтобы напечатанное и запускаемое были одним и тем же. Пустой докстринг
    не скрывается: такой модуль помечен — его не найдёт `find`, и лечится одной строкой.

    Args:
        name: ярлык проекта — из него точка входа `bin/<имя>` в строках запуска.
        root: корень проекта.
    """
    records = [r for r in project_tools_index(root) if r['runnable'] or r['broken']]
    stems: dict = {}
    for record in records:
        stems[record['name']] = stems.get(record['name'], 0) + 1

    entry = f'bin/{name}' if name else 'bin/ПРОЕКТ'
    lines = [f'инструменты src ({len(records)}); поиск словами — {entry} find "<что нужно>"', '']
    package = None
    for record in sorted(records, key=lambda r: (r['package'], r['name'])):
        if record['package'] != package:
            package = record['package']
            lines.append(f'{package}/')
        if record['broken']:
            lines.append(f'  {record["name"]:<{PROJECT_TOOLS_WIDTH}} '
                         '⚠ файл не разбирается (синтаксис/кодировка) — запуска не будет')
            continue
        run = record['module'] if stems[record['name']] > 1 else record['name']
        summary = record['summary'] or '⚠ докстринг пуст — скажи в строку, о чём модуль'
        lines.append(f'  {record["name"]:<{PROJECT_TOOLS_WIDTH}} {summary}')
        lines.append(f'  {"":<{PROJECT_TOOLS_WIDTH}} запуск: {entry} {run} [args…]')
    return '\n'.join(lines)


def project_tools_find_local(query: str, root=None, records=None, limit: int = 0) -> list[dict]:
    """Свои находки по докстрингам модулей — то, чего общий слой не индексирует.

    Общий слой ранжирует докстринги **функций**, а намерение модуля живёт в докстринге
    **модуля** (первая строка, та же, что в `list`). Чтобы такой модуль не терялся в
    удачной выдаче, его ранжируют здесь; база решает, какие находки сильны и сколько
    встанут первыми. Родство лексическое: то же слово, общее начало, вхождение —
    морфологию заменяет только основной путь, `tool_find`.

    Args:
        query: что нужно сделать, обычными словами.
        root: корень проекта; опись берётся из `<root>/src`.
        records: готовая опись (`project_tools_index`); пусто — опись `root`.
        limit: сколько кандидатов вернуть; 0 — потолок общего слоя.

    Returns:
        list[dict]: записи описи с полем `score`, лучшие первыми; без совпадений — пусто.
        Имена полей те, что ждёт база: `name`, `summary`, `module` — по нему база узнаёт
        модуль, уже показанный общим слоем.
    """
    from tool_.tool_find import TOOL_FIND_LIMIT, TOOL_FIND_STOP

    tokens = set(_project_tools_tokens(query, TOOL_FIND_STOP))
    records = project_tools_index(root) if records is None else records

    out = []
    for record in records:
        if record['broken'] or not record['runnable']:
            continue
        haystacks = {'name': record['name'].replace('_', ' ').lower(),
                     'summary': record['summary'].lower()}
        score = 0.0
        for field, weight in PROJECT_TOOLS_FIND_WEIGHT.items():
            for token in tokens:
                best = max((_project_tools_kin(token, word)
                            for word in haystacks[field].split()), default=0.0)
                score += weight * best
        if score:
            item = dict(record)
            item['score'] = round(score, 2)
            out.append(item)

    out.sort(key=lambda item: (-item['score'], item['module']))
    return out[:(limit or TOOL_FIND_LIMIT)]


def project_tools_resolve(name: str, root) -> dict:
    """Что делает точка входа с именем запуска: короткое → `pkg.mod`, неизвестное → подсказки.

    Args:
        name: как позвали модуль — короткое (`db_query`), полное (`db_.db_query`) или
            через дефис (`db-query` — то же, что подчёркивание).
        root: корень проекта; короткое ищется файлом в `<root>/src/*/`, полное — файлом
            в `src/` или `py_modules/` проекта, а не найдясь файлом — импортируемостью.

    Returns:
        dict: `module` — дот-имя (пусто, если такого нет), `known` — заведомо ли оно,
        `suggest` — близкие имена для неизвестного: короткие и полные имена `src` плюс
        полные имена py_modules (опечатка в слоевом имени тоже подсказывается).
    """
    flat = name.replace('-', '_')

    if '.' in name:
        known = bool(_project_tools_file(flat, root)) or _project_tools_spec(name) is not None
        return {'module': name if known else '', 'known': known,
                'suggest': [] if known else project_tools_suggest(name, root)}

    module = _project_tools_short(flat, root)
    if module:
        return {'module': module, 'known': True, 'suggest': []}
    return {'module': '', 'known': False, 'suggest': project_tools_suggest(name, root)}


def project_tools_suggest(name: str, root, n: int = PROJECT_TOOLS_SUGGEST) -> list[str]:
    """Близкие имена: на что похожа опечатка в запуске (`difflib` по живой описи)."""
    pool = set()
    for record in project_tools_index(root):
        pool.add(record['name'])
        pool.add(record['module'])
    for file in sorted((Path(root) / 'py_modules').glob('*/*.py')):
        if file.stem not in PROJECT_TOOLS_SKIP and not file.stem.endswith(PROJECT_TOOLS_SUFFIX_SKIP):
            pool.add(f'{file.parent.name}.{file.stem}')
    return difflib.get_close_matches(name.replace('-', '_'), sorted(pool), n=n, cutoff=0.6)


def project_tools_run(module: str, argv: list, project: str) -> int:
    """Выполнить модуль и записать запуск в журнал: `rc`, секунды, номер сессии — в `tool_usage`.

    Падение отличается от отказа (`tool_run`: необработанное исключение — 70), а в журнал
    идёт и то и другое; аргументы не пишутся никогда — в них бывают ключи. Запись молчит
    при сбое и при `TOOL_USAGE_OFF=1` — журнал не должен ломать запуск.

    Args:
        module: дот-имя (`hello_.hello_world`).
        argv: аргументы модуля.
        project: ярлык проекта — по нему `usage` фильтрует свой журнал.

    Returns:
        int: код возврата модуля; он же — код возврата точки входа.
    """
    from tool_.tool_run import tool_run
    from tool_.tool_usage import tool_usage_log

    started = time.monotonic()
    rc = tool_run(module, list(argv))
    tool_usage_log('run', project, name=module, rc=rc, sec=round(time.monotonic() - started, 2))
    return rc


def project_tools_usage(name: str, root, days: int = 0, probe: bool = False,
                        top: int = 10, path: str = '') -> str:
    """Сводка журнала по проекту: что запускают, что не находится и почему.

    Без `--probe` нетронутые инструменты делятся на «показывались» и «не показывались»;
    с `--probe` каждому ещё задаётся вопрос его собственным описанием — не найденный по
    нему помечается `unfindable`: дефект описи, а не редкость. Проба гоняет поиск по
    каждому инструменту, это секунды на каждый.

    Args:
        name: ярлык проекта — по нему фильтр журнала (его пишет точка входа).
        root: корень проекта — из него опись инструментов для пробы и «нетронутых».
        days: окно в днях; 0 — всё время.
        probe: проверить находимость каждого инструмента по его описанию.
        top: сколько самых частых показать.
        path: свой файл журнала; пусто — общий (`TOOL_USAGE_FILE` или `~/.cache`).
    """
    from tool_.tool_usage import (tool_usage_format, tool_usage_load, tool_usage_probe,
                                  tool_usage_stats)

    inventory = [{'module': t['module'], 'summary': t['summary']} for t in project_tools_tools(root)]
    ranks = tool_usage_probe(inventory, project_tools_find_class(name, root).search) if probe else None
    events = tool_usage_load(path, days, name)
    if not events and not probe:
        return f'журнал пуст: запусков и поисков ещё не было (пишется со следующего вызова bin/{name})'
    return tool_usage_format(tool_usage_stats(events, inventory, ranks), top, len(inventory))


def project_tools_find_class(name: str, root):
    """Класс поиска проекта: наследник `ToolFindProject` из `src/<имя>_/<имя>_find.py` или дефолтный.

    Класс ищется по имени, заданному в самом файле (импортированные имена не в счёт), и
    обязан строиться без аргументов — так его собирает `tool_find_project_main`. Битый или
    отсутствующий файл — не ошибка: поиск идёт дефолтным классом по `src` плюс общий слой,
    человек получает рабочий `find`, а не трейсбака.
    """
    from tool_.tool_find_project import ToolFindProject

    py = project_tools_python_name(name)
    try:
        module = importlib.import_module(f'{py}_.{py}_find')
    except Exception:  # noqa: BLE001 — своего поискового файла может просто не быть
        module = None
    if module:
        for value in vars(module).values():
            if (isinstance(value, type) and issubclass(value, ToolFindProject)
                    and value.__module__ == module.__name__ and value is not ToolFindProject):
                return value()
    return _project_tools_default_find_cls()(name, root)


def _project_tools_default_find_cls() -> type:
    """Дефолтный класс поиска — наследник `ToolFindProject` по `src` плюс общий слой (раз за процесс).

    Держится отдельно от тела модуля затем, чтобы импорт базы (а с ней описи слоя) не
    случался при каждом `bin/<имя> list` или запуске инструмента: `find` и `usage` —
    единственные команды, которым база нужна.
    """
    global _PROJECT_TOOLS_FIND_CLS
    if _PROJECT_TOOLS_FIND_CLS is None:
        from tool_.tool_find_project import ToolFindProject

        class ProjectToolsFind(ToolFindProject):
            """Поиск словами проекта без своего поискового файла: свои корни плюс общий слой."""

            def __init__(self, name: str = 'project', root='.'):
                self._name, self._root = name, Path(root)

            def roots(self) -> list:
                """Инструменты проекта — `src`; его подкаталоги и есть namespace-ы описи."""
                return [self._root / 'src']

            def entry(self) -> str:
                """Как человек зовёт этот поиск — та же строка в подсказке и в `--map`."""
                return f'bin/{self._name} find'

            def local(self, query: str, limit: int) -> list[dict]:
                """Находки по докстрингам модулей — то, чего общий слой не индексирует."""
                return project_tools_find_local(query, root=self._root, limit=limit)

        _PROJECT_TOOLS_FIND_CLS = ProjectToolsFind
    return _PROJECT_TOOLS_FIND_CLS


_PROJECT_TOOLS_FIND_CLS: type | None = None


# ---------------------------------------------------------------------- scaffold

# Файлы scaffold: путь относительно корня (`str.format` от `project_tools_names`) → шаблон
# из `project_/template/`; `None` — пустая обвязка пакета.
PROJECT_TOOLS_SCAFFOLD = {
    'bin/{name}': 'bin.sh.tmpl',
    'src/{py}_/{py}_find.py': 'find.py.tmpl',
    'src/{py}_/__init__.py': None,
    'src/hello_/hello_world.py': 'hello_world.py.tmpl',
    'src/hello_/hello_world_test.py': 'hello_world_test.py.tmpl',
    'src/hello_/__init__.py': None,
    '.env.example': 'env.example.tmpl',
    'conftest.py': 'conftest.py.tmpl',
}
# Что дописывается в `.gitignore`: локальные ключи и личные рецепты в git не попадают.
PROJECT_TOOLS_GITIGNORE = ('.env.local', '.recipe/')
# Маркер секции в `CLAUDE.md` — по нему сверяется идемпотентность правки, а не по имени файла.
PROJECT_TOOLS_CLAUDE_MARK = '## Инструменты: сначала поиск'


def project_tools_init(name: str, root='.') -> list[tuple]:
    """Развернуть инструменты проекта: точка входа, поиск, пример, конфиги — не трогая своё.

    Идемпотентен: существующий файл остаётся как есть (`skipped`) — проект мог править его
    руками. Правятся только дописываемые: `CLAUDE.md` и `.gitignore` получают свою часть,
    если маркера (секции, строки) в файле ещё нет. `bin/<имя>` получает бит исполнения.

    Args:
        name: ярлык проекта — он же имя bin-скрипта; из него имя класса поиска и
            префикс `<ИМЯ>_PYTHON` для интерпретатора.
        root: корень проекта; по умолчанию текущий каталог.

    Returns:
        list[tuple]: `(путь относительно корня, 'created' | 'appended' | 'skipped')`
        по каждому затронутому файлу, в порядке касания.
    """
    root = Path(root).resolve()
    root.mkdir(parents=True, exist_ok=True)     # корня мог ещё не быть — `init` с нуля
    values = project_tools_names(name)
    report = []

    for path_tpl, template in PROJECT_TOOLS_SCAFFOLD.items():
        rel = path_tpl.format(**values)
        file = root / rel
        if file.exists():
            report.append((rel, 'skipped'))
            continue
        file.parent.mkdir(parents=True, exist_ok=True)
        if template:
            text = _project_tools_template(template).read_text(encoding='utf-8')
            file.write_text(project_tools_render(text, values), encoding='utf-8')
        else:
            file.write_text('', encoding='utf-8')
        if rel.startswith('bin/'):
            file.chmod(file.stat().st_mode | 0o755)
        report.append((rel, 'created'))

    for rel, marks in (('.gitignore', PROJECT_TOOLS_GITIGNORE), ('CLAUDE.md', (PROJECT_TOOLS_CLAUDE_MARK,))):
        file = root / rel
        have = file.read_text(encoding='utf-8', errors='replace') if file.is_file() else ''
        missing = [mark for mark in marks if mark not in have]
        if not missing:
            report.append((rel, 'skipped'))
            continue
        chunk = '\n'.join(_project_tools_appended(rel, missing, values))
        file.write_text((have.rstrip('\n') + '\n\n' + chunk + '\n') if have else chunk + '\n',
                        encoding='utf-8')
        report.append((rel, 'appended' if have else 'created'))

    return report


def project_tools_render(text: str, values: dict) -> str:
    """Подставить `{{ключ}}` в текст шаблона; неизвестный ключ остаётся как есть (видно в diff)."""
    return re.sub(r'\{\{(\w+)\}\}', lambda m: str(values.get(m.group(1), m.group(0))), text)


def project_tools_names(name: str) -> dict:
    """Имя проекта во всех формах шаблонов: `name` (как дано), `py` (идентификатор),
    `Name` (класс поиска), `NAME` (префикс env-переменной)."""
    py = project_tools_python_name(name)
    words = [w for w in re.split(r'[^0-9A-Za-z]+', name) if w]
    classed = ''.join(w[:1].upper() + w[1:] for w in words) or py or 'Project'
    return {'name': name, 'py': py, 'Name': classed,
            'NAME': re.sub(r'[^0-9A-Z]', '_', py.upper()).strip('_') or 'PROJECT'}


def project_tools_python_name(name: str) -> str:
    """Имя в форме python-идентификатора: дефисы и точки — подчёркивание, строчные."""
    py = re.sub(r'[^0-9a-z]+', '_', str(name).lower()).strip('_')
    return f'_{py}' if py[:1].isdigit() else py


def project_tools_main(argv=None) -> int:
    """CLI-диспетчер: `--name` и `--root` (их кладёт bin-скрипт), затем команда или имя модуля.

    Args:
        argv: аргументы после имени модуля; пусто — `sys.argv[1:]`.

    Returns:
        int: 0 — успех, 2 — имя не нашлось или команда без аргументов; коды запускаемого
        модуля проходят как есть (поиск отвечает своим `SystemExit` из разбора аргументов).
    """
    argv = list(sys.argv[1:] if argv is None else argv)
    name, root, command, rest = _project_tools_split(argv)
    root = Path(root).resolve()
    if not name:
        name = project_tools_python_name(root.name) or 'project'

    if command in ('-h', '--help', 'help'):
        print('usage: bin/<имя> <модуль> [args…]  |  list  |  find "<что нужно>"  |  usage  '
              '|  init --name <имя>', file=sys.stderr)
        return 0
    if command == 'init':
        return _project_tools_init_cmd(name, root, rest)
    if not command:
        print('usage: bin/<имя> <модуль> [args…]   (список — list, поиск — find "<что нужно>", '
              'статистика — usage)', file=sys.stderr)
        return 2
    if command == 'list':
        print(project_tools_list_text(name, root))
        return 0
    if command == 'find':
        code = project_tools_find_class(name, root).main(rest)
        return int(code or 0)
    if command == 'usage':
        return _project_tools_usage_cmd(name, root, rest)

    got = project_tools_resolve(command, root)
    if not got['module']:
        suggest = ', '.join(got['suggest']) or 'ничего близкого'
        print(f'unknown module {command}; did you mean: {suggest}?', file=sys.stderr)
        print(f'  поиск словами: bin/{name} find "{command}"   полный список: bin/{name} list',
              file=sys.stderr)
        return 2
    return project_tools_run(got['module'], rest, name)


# -------------------------------------------------------------------- internals

def _project_tools_split(argv: list) -> tuple:
    """Начало командной строки: `--name`/`--root` (оба вида, `--флаг значение` и `=`) до команды."""
    name, root, i = '', '.', 0
    while i < len(argv) and str(argv[i]).startswith('-') and argv[i] != '-':
        key, eq, value = str(argv[i]).partition('=')
        if key not in ('--name', '--root'):
            break
        if not eq:
            if i + 1 >= len(argv):
                raise SystemExit(f'{key}: нужно значение')
            value = argv[i + 1]
            i += 1
        if key == '--name':
            name = value
        else:
            root = value
        i += 1
    command = str(argv[i]) if i < len(argv) else ''
    return name, root, command, argv[i + 1:]


def _project_tools_init_cmd(name: str, root: Path, rest: list) -> int:
    """`init --name <имя> [--root .]`: свои флаги не спорят с флагами диспетчера."""
    given = '' if PROJECT_TOOLS_NAME_RE.match(name or '') else name
    ap = argparse.ArgumentParser(
        prog='project_tools init',
        description='Поднять инструменты проекта: bin/<имя>, поисковый класс, пример, '
                    'конфиги. Идемпотентно: существующее не перезаписывается.')
    ap.add_argument('--name', default=given or project_tools_python_name(root.name),
                    help='ярлык проекта — имя bin-скрипта (по умолчанию — имя каталога)')
    ap.add_argument('--root', default=str(root))
    ns = ap.parse_args(rest)
    if not PROJECT_TOOLS_NAME_RE.match(str(ns.name or '')):
        print(f'init: имя проекта {ns.name!r} не годится для bin-скрипта '
              '(буква, затем буквы/цифры/-/./_)', file=sys.stderr)
        return 2
    marks = {'created': '+', 'appended': '~', 'skipped': '='}
    for rel, action in project_tools_init(ns.name, ns.root):
        print(f'{marks[action]} {rel}')
    print(f'готово: bin/{ns.name} list; проверка — bin/{ns.name} hello_world && pytest src',
          file=sys.stderr)
    return 0


def _project_tools_usage_cmd(name: str, root: Path, rest: list) -> int:
    """`usage [--days N] [--probe] [--top N] [--file ФАЙЛ]` — флаги поверх `project_tools_usage`."""
    ap = argparse.ArgumentParser(prog='project_tools usage',
                                 description='Статистика запусков и поисков этого проекта.')
    ap.add_argument('--days', type=int, default=0)
    ap.add_argument('--probe', action='store_true', help='проверить находимость по описанию')
    ap.add_argument('--top', type=int, default=10)
    ap.add_argument('--file', default='')
    ns = ap.parse_args(rest)
    print(project_tools_usage(name, root, ns.days, ns.probe, ns.top, ns.file))
    return 0


def _project_tools_template(name: str) -> Path:
    """Файл шаблона из `project_/template/`."""
    return Path(__file__).resolve().parent / 'template' / name


def _project_tools_appended(rel: str, missing: list, values: dict) -> list:
    """Строки дописки: секция `CLAUDE.md` берётся из шаблона, `.gitignore` — просто имена."""
    if rel == 'CLAUDE.md':
        text = _project_tools_template('claude_section.md.tmpl').read_text(encoding='utf-8')
        return [project_tools_render(text, values).rstrip('\n')]
    return list(missing)


def _project_tools_main_guard(tree: ast.Module) -> bool:
    """Есть ли в модуле верхнеуровневая стража `if __name__ == '__main__':` (пуск через `runpy`)."""
    for node in tree.body:
        test = node.test if isinstance(node, ast.If) else None
        if (isinstance(test, ast.Compare) and isinstance(test.left, ast.Name)
                and test.left.id == '__name__'
                and any(isinstance(c, ast.Constant) and c.value == '__main__'
                        for c in test.comparators)):
            return True
    return False


def _project_tools_tokens(text: str, stop: frozenset) -> list[str]:
    """Слова запроса для местных находок: нижний регистр, не короче `PROJECT_TOOLS_FIND_MIN`.

    ⚠ Список связок взят у общего слоя: ранжировщик местный, а корпус тот же — слово,
    которым описывают намерение («что», «для»), не значит ни в докстринге модуля, ни в
    докстринге функции.
    """
    return [word for word in PROJECT_TOOLS_FIND_SPLIT.split(text.lower())
            if len(word) >= PROJECT_TOOLS_FIND_MIN and word not in stop]


def _project_tools_kin(want: str, token: str) -> float:
    """Родство слова запроса со словом индекса: то же — 1.0, общее начало — 0.9, вхождение — 0.5."""
    if want == token:
        return 1.0
    stem = min(len(want), len(token))
    common = 0
    while common < stem and want[common] == token[common]:
        common += 1
    if common >= PROJECT_TOOLS_FIND_STEM:
        return 0.9
    # вхождение ловит форму слова, а не предлог против слова: короткое слово внутри
    # длинного — совпадение по букве, а не по смыслу, потому и порог по длине
    if min(len(want), len(token)) >= PROJECT_TOOLS_FIND_MIN and (want in token or token in want):
        return 0.5
    return 0.0


def _project_tools_short(flat: str, root) -> str:
    """Короткое имя — `pkg.mod` по файлу `src/*/flat.py`, затем `flat_.py`."""
    for suffix in ('.py', '_.py'):
        for file in sorted((Path(root) / 'src').glob(f'*/{flat}{suffix}')):
            if file.stem not in PROJECT_TOOLS_SKIP:
                return f'{file.parent.name}.{file.stem}'
    return ''


def _project_tools_file(flat: str, root) -> str:
    """Файл полного имени `pkg.mod`: в `src/` или `py_modules/` проекта; пусто — нет."""
    parts = flat.replace('.', '/')
    for base in (Path(root) / 'src', Path(root) / 'py_modules'):
        if (base / f'{parts}.py').is_file() or (base / parts / '__init__.py').is_file():
            return str(base / parts)
    return ''


def _project_tools_spec(module: str):
    """Модуль по полному имени: spec или None (импортируемость из PYTHONPATH точки входа)."""
    try:
        return importlib.util.find_spec(module)
    except (ImportError, ValueError, ModuleNotFoundError):
        return None


if __name__ == '__main__':
    sys.exit(project_tools_main())
