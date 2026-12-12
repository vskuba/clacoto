"""
Найти инструмент по намерению: «хочу залогиниться» → чем это здесь делают.

Функций в общем слое больше четырёх сотен, общего реестра нет, и второй вариант уже
существующей функции пишется обычно не от лени — оттого, что первую не нашли. Вход сюда
один: сказать словами, что нужно, и получить короткий список кандидатов с путём и первой
строкой докстринга.

Поиск **лексический**, без эмбеддингов: опись собирается обходом дерева за пару секунд
(`tool_catalog`), повтор того же дерева — из дискового кеша с проверкой меток файлов за
десятые доли секунды (устаревших ответов кеш не отдаёт), а слова запроса сводятся со
словами описи по общему куску — так «логин» находит «автоперелогин», а «кадр» — «кадры».
Голую лексику догоняют три доводки: снятие русских окончаний («вкладку» и «вкладки» —
одно слово), синонимная таблица `tool_find_synonyms.txt` («зависшая» ↔ «не отвечает»,
«chrome» ↔ `browser`) и строка докстринга «Ищут словами: …» — как задачу формулируют
живыми словами; она индексируется под самым большим весом. Клавиша `ё` не условие поиска:
в корпусе и в запросе она сворачивается в `е` — «отчёт» и «отчета» одно слово и без
окончаний. Когда запрос покрыт слабо и
доводки не помогли, вместо выдуманной выдачи печатается карта — namespace'ы и темы
документации, по которым видно, куда идти дальше.

Многошаговый запрос («…, потом …») CLI отвечает цепочкой шагов, как `tool_find_steps`:
каждый шаг ищется своим запросом, а не одним мешком слов; `--flat` — один ранжированный
список, как было до цепочек. `tool_find()` из кода остаётся списком: цепочка — свойство
входа, а не ранжировщика.

Функций из тестовых файлов — `*_test.py` и `test_*.py` — и с именем `test_*` в выдаче
нет: заголовок теста описывает проверку, а не инструмент. Совпал тест — его вес
передаётся функциям проверяемого модуля (`--tests` возвращает тесты в выдачу как есть).

Ищем по нескольким слоям: кроме самого `clacoto` — корни проекта (`--root DIR`
повторяемо или `TOOL_FIND_ROOTS` через `os.pathsep`). Корень — каталог, чьи подкаталоги
— namespace-ы (как сам `clacoto`: `ci_/` с файлами `ci_*.py`); опись каждого корня
собирает тот же `tool_catalog`, отдельного сканера нет. Ни `--root`, ни переменной —
корень берётся сам: `.clacoto/` (у немигрированных — `src/`) git toplevel-а от
текущего каталога, если в нём есть каталоги вида `dashboard_/`; обычный вызов из проекта видит свои инструменты без
наводящих аргументов. Первой строкой печати — перечисление корней, которые реально
прошли поиск (`Корни поиска: [acme-service-ai/.clacoto], [clacoto]`): слепоту на
проектный слой видно сразу. Находки помечены меткой корня
(`[acme-service-ai/.clacoto]`) и строкой запуска (`python3 -m <ns>.<module>`, а при
точке входа рядом с корнем — `<bin> <module>`). Отсутствие или пустота **заданного** корня —
не ошибка: он пропускается одной строкой предупреждения; авто-поиск молчит, когда
git или namespace-ов в нём нет.
"""
import math
import os
import re
import sys

from functools import lru_cache
from pathlib import Path

# Файл запускают и путём (`python3 clacoto/tool_/tool_find.py`). Тогда первым в путях
# лежит каталог файла, и `import tool_` находит соседний модуль вместо пакета.
if __package__ in (None, ''):
    _here = str(Path(__file__).resolve().parent)
    sys.path[:] = [item for item in sys.path if item not in ('', '.', _here)]
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
    import clacoto_path  # noqa: F401,E402  — сам раскладывает hooks/, scripts/ и tools/* по пути

from project_.project_ import (CLACOTO_DIR, CLACOTO_ENTRY, CLACOTO_LEGACY_ENTRY,
                               CLACOTO_SRC_LEGACY_NAME, CLACOTO_TOOLS_NAME, CLACOTO_SUBMODULE_DIR,
                               PROJECT_LEGACY_ENTRY, clacoto_tool_dirs, project_entry_shown)
from tool_.tool_catalog import (TOOL_CATALOG_NESTED_SRC, TOOL_CATALOG_ROOT, tool_catalog,
                                tool_catalog_cli_mark, tool_catalog_namespace)
from tool_.tool_find_journal import tool_find_journal_chain, tool_find_journal_flat
from tool_.tool_find_semantic import (tool_find_semantic_block_text, tool_find_semantic_hint,
                                      tool_find_semantic_hits)
from tool_.tool_find_rerank import tool_find_rerank_choice, tool_find_rerank_text

TOOL_FIND_LIMIT = 12
TOOL_FIND_CARD_TOP = 3          # сколько находок показывает короткая карточка (обычный вызов)
TOOL_FIND_ROOTS_ENV = 'TOOL_FIND_ROOTS'  # дополнительные корни, os.pathsep
# Прошлый вход проекта — адрес приметы: его наличие в папке значит «проект тут»,
# но зовут уже `cct` из плагина (`project_entry_shown`).
TOOL_FIND_ENTRY = 'cct'        # имя входа общее: его кладёт в PATH плагин
TOOL_FIND_MIN_STEM = 5          # общий кусок, с которого слова считаются роднёй
TOOL_FIND_MIN_ROOT = 4          # корень, остающийся после снятия окончания
TOOL_FIND_PREFIX = 0.85         # общее начало: «картинка» и «картинке» — одно слово
TOOL_FIND_FRAGMENT = 0.45       # кусок в середине: «логин» внутри «залогиниться» — может, случайность
TOOL_FIND_WEAK = 0.5            # качество совпадения, ниже которого выдача признаётся слабой
TOOL_FIND_WEAK_WEIGHT = 2.5     # вес верхней находки, при котором слабое покрытие уже не повод сомневаться:
                                # точное совпадение с именем (вес 5.0) при покрытии TOOL_FIND_WEAK — это уже ответ
TOOL_FIND_SEMANTIC_HITS = TOOL_FIND_CARD_TOP   # находок достаточно, чтобы добор «по смыслу» был добавкой,
                                               # а не единственным окном: меньше — лексика ответила тонко
TOOL_FIND_SYNONYM = 0.9         # совпадение словом из синонимной группы — чуть дешевле точного
TOOL_FIND_SYNONYMS_FILE = Path(__file__).resolve().parent / 'tool_find_synonyms.txt'

# Себя инструмент из выдачи убирает: «ищи инструмент искалкой инструментов» — не ответ,
# а слова примеров из его докстрингов иначе становятся корпусом и ловят чужие запросы.
TOOL_FIND_SELF = 'tool_/tool_find.py'


def tool_find_is_self(where: str) -> bool:
    """Это сам поиск? Путь — нынешний, из проекта-подмодуля или старой плоской раскладки."""
    return str(where) == TOOL_FIND_SELF or str(where).endswith('/' + TOOL_FIND_SELF)
# Пакеты, свёрнутые на этажах новой раскладки: `scripts/deploy.py` проекта — не этаж.
_WHERE_FLOORS = {'hooks': ('claude_hook',), 'scripts': ('claude_plugin',)}

TOOL_FIND_WEIGHT = {'name': 5.0, 'summary': 3.0, 'where': 3.0, 'text': 1.0, 'search': 8.0}
TOOL_FIND_SPLIT = re.compile(r'[^0-9a-zа-яё]+')

# этажи выкладки внутри путей в прозе (тот же рез, что `_where_text` для поля пути)
TOOL_FIND_FLOOR = re.compile(r'(?<![\w.-])(?:tools/[a-z0-9_]+|plugins/[^/]+/(?:harness|hooks|scripts)|hooks|scripts|harness|plugin)/')

# Русские окончания, снимаемые перед сравнением слов — только те, за которыми
# корень остаётся не короче `TOOL_FIND_MIN_ROOT`; порядок: от длинных к коротким.
# Чередования корней («закрыть»/«закрывается») окончаний не боятся — для них
# синонимная таблица.
TOOL_FIND_ENDINGS = tuple(sorted((
    'ивать', 'ывать', 'овать', 'евать', 'аться', 'яться',
    'ывали', 'ивали', 'овали', 'ывала', 'ивала', 'овала', 'ывало', 'ивало', 'овало',
    'ются', 'ется', 'ятся', 'аются', 'ались', 'ание', 'ение', 'ние',
    'ться', 'тся', 'ься', 'ала', 'яла', 'ало', 'яло', 'али', 'яли', 'ила', 'ыло',
    'ули', 'или', 'ает', 'яет', 'ует', 'иет', 'ают', 'яют', 'уют', 'ешь', 'ишь',
    'ёт', 'уем', 'им', 'ите', 'ими', 'ями', 'ами', 'ыми', 'ого', 'его', 'ому', 'ему',
    'ых', 'их', 'ах', 'ях', 'ам', 'ям', 'ия', 'ья', 'ию', 'ью', 'ов', 'ев', 'ий',
    'ый', 'ие', 'ые', 'ая', 'яя', 'ую', 'юю', 'ой', 'ей', 'ать', 'ять', 'ть', 'ти',
    'чь', 'ся', 'ла', 'ло', 'ли', 'ет', 'ут', 'ют', 'ат', 'ят', 'ит', 'а', 'я', 'ы',
    'и', 'о', 'е', 'у', 'ю', 'ь',
), key=len, reverse=True))
TOOL_FIND_CYRILLIC = re.compile(r'[а-яё]')

# Слова, которыми описывают намерение, а не предмет: в описи они не значат ничего.
# Указательные и личные местоимения — те же связки: «в какой таблице они спрятали»
# ищет таблицу, а не «они»; журнал показывает, что местоимением ловится мусор.
TOOL_FIND_STOP = frozenset((
    'как', 'что', 'чем', 'где', 'для', 'это', 'или', 'без', 'над', 'под', 'при',
    'хочу', 'нужно', 'надо', 'мне', 'сделать', 'получить', 'py', 'the', 'and',
    'они', 'этот', 'эта', 'эти', 'эту', 'этого', 'этом', 'этой', 'этим',
    'них', 'нее', 'неё', 'него',
))

# Потолок множителя редкости (см. `_idf`): редкое слово — признак, частое — фон;
# выше потолка вклад не растёт, чтобы единственная опечатка в описи не перевешивала имя.
TOOL_FIND_RARE = 1.5

_ROOTS_SCAN: dict[str, list[dict]] = {}  # опись корня один раз за процесс — см. `_scan`


def tool_find(query: str, limit: int = TOOL_FIND_LIMIT, root=None,
              roots=None, tests: bool = False) -> list[dict]:
    """Найти инструмент по намерению, сказанному словами.

    Args:
        query: что нужно сделать — «снять экран телефона», «залогиниться в панель».
        limit: сколько кандидатов вернуть.
        root: корень clacoto; пусто — тот, где лежит этот файл.
        roots: дополнительные корни проекта (каталоги, чьи подкаталоги — namespace-ы);
            читаются и из `TOOL_FIND_ROOTS`, параметр их дополняет, а не заменяет.
            Ни здесь, ни в переменной — авто-поиск: `.clacoto/` (у немигрированных —
            `src/`) git toplevel-а от cwd, если в нём есть каталоги вида `dashboard_/`.
        tests: держать ли в выдаче функции из тестовых файлов (`*_test.py`, `test_*.py`)
            и с именем `test_*`; по умолчанию нет — их вес вместо этого передаётся
            функциям проверяемого модуля.

    Returns:
        list[dict]: записи описи (см. `tool_catalog`) с добавленными `score`,
        `coverage` и `weight` = `score × coverage` — он и есть ключ порядка, его
        печатает CLI. Пусто — не нашлось ничего.
        При нескольких корнях у записи появляется `root` (метка корня), а у функций
        чужого корня — `run` (строка запуска); при одном общем слое записей нет —
        выдача ровно как без этой возможности.

    ⚠ `coverage` важнее `score` и считается **по качеству**, а не по числу слов:
    точное совпадение или та же словоформа после снятия окончания дают 1.0, общее
    начало — `TOOL_FIND_PREFIX`, кусок в середине слова — всего `TOOL_FIND_FRAGMENT`.
    Слово-синоним из таблицы засчитывается в покрытие с множителем
    `TOOL_FIND_SYNONYM` — предупреждение о слабом покрытии остаётся честным и с
    доводкой. Поэтому запрос, совпавший одним обрывком, честно проваливается ниже
    `TOOL_FIND_WEAK`, и CLI печатает карту вместо выдуманной выдачи.

    ⚠ Совпадение лексическое с доводкой: окончания снимаются, слова группы из
    `tool_find_synonyms.txt` зовутся на помощь, когда точное родство не вышло.
    Синоним, которого нет в таблице («залогиниться» и «вошедший клиент»), встретит
    только карта.

    ⚠ Вклад совпадения весится по редкости слова запроса в описи (`_idf`): частое
    слово — фон, редкое — признак; множитель один для всех, кто подошёл этому слову.

    ⚠ Оценивание общее для всех корней: при равном весе находка проектного корня
    идёт выше находки общего слоя — порядком roots (сначала проектные, слой последний).
    У записи проектного корня есть метка `project`: перебор цепочки шагов
    (`tool_find_steps`) даёт такой находке надбавку — иначе связанность соседнего
    шага брала бы шаг у проектного инструмента, у которого своей связанности нет.
    """
    bases, skipped = _roots(roots, root)
    _warn_roots(skipped)

    wanted = _tokens(query)
    if not wanted:
        return []

    records: list[dict] = []
    rank_of: list[int] = []
    for rank, base in enumerate(bases):
        for record in base['records']:
            if tool_find_is_self(record['where']):
                continue
            record = dict(record)  # опись корня кэшируется — правки только в копии
            record['project'] = not base['default']  # метка своего корня: перебор цепочки даёт таким находкам надбавку
            if not base['default'] or len(bases) > 1:
                record['root'] = base['tag']
                if record['kind'] == 'func' and (not base['default']
                                                 or _bin_runner(base['base'])):
                    # строку запуска слоя показываем и у общего корня, когда рядом
                    # есть вход проекта: в submodule-раскладке находку можно запустить,
                    # и агенту честная команда нужнее догадок про `python -m`
                    record['run'] = _run(base['base'], record['where'])
            records.append(record)
            rank_of.append(rank)

    vocab: dict[str, dict[int, float]] = {}

    for index, record in enumerate(records):
        if not tests and _is_test(record):
            # файлы тестов — не слова: перенос тестов в корень (или из корня) не
            # должен двигать частоты слов — и веса — во всех описях, как и этажи путей
            continue
        for field, weight in TOOL_FIND_WEIGHT.items():
            text = str(record.get(field, ''))
            if field == 'where':
                text = _where_text(text)
            elif field != 'name':
                # в прозе путевые этажи — не слова: `tools/<тема>/pkg/` читается как `pkg/`,
                # иначе переезд раскладки двигает частоты слов во всех описях
                text = TOOL_FIND_FLOOR.sub('', text)
            for token in set(_tokens(text)):
                owners = vocab.setdefault(token, {})
                if owners.get(index, 0.0) < weight:
                    owners[index] = weight

    score: dict[int, float] = {}
    covered: dict[int, dict] = {}
    stems = {token: _stem(token) for token in vocab}
    # знаменатель редкости — тот корпус, что дал словарь: иначе сам факт, сколько
    # тестов лежит (или не лежит) в корнях, сдвигает веса всей выдачи
    total = len(records) if tests else sum(1 for one in records if not _is_test(one))

    for want in set(wanted):
        variants = None  # слова синонимной группы; зовутся, только если прямое родство не вышло
        # Редкость считается один раз на слово запроса — по суммарной частоте всех
        # его совпадений (форм и синонимов). Множитель одинаков для всех, кто подошёл
        # этому слову: он решает, сколько весит само слово в запросе, а не какая
        # из его форм где попала; иначе пары «публиковать/публикация», встречаясь
        # в двух соседних описях, роняют верный ответ ниже точного совпадения.
        hits: list[tuple[dict[int, float], float]] = []
        df_sum = 0
        for token, owners in vocab.items():
            kin = _kinship(want, token, stems[token])
            if not kin:
                if variants is None:
                    variants = _expand(want)
                for word in variants:
                    kin = _kinship(word, token, stems[token]) * TOOL_FIND_SYNONYM
                    if kin:
                        break
            if not kin:
                continue
            df_sum += len(owners)
            hits.append((owners, kin))
        rarity = _idf(df_sum, total)
        for owners, kin in hits:
            for index, weight in owners.items():
                score[index] = score.get(index, 0.0) + weight * rarity * kin
                best = covered.setdefault(index, {})
                if best.get(want, 0.0) < kin:
                    best[want] = kin

    if not tests:
        _drop_tests(records, score, covered)

    unique = len(set(wanted))
    coverage = {i: sum(best.values()) / unique for i, best in covered.items()}

    # Вес умножается на покрытие, а не складывается с ним. Иначе одно слово,
    # попавшее в имя функции (вес 5), перевешивает три слова, попавшие в описание
    # темы, — и лучший ответ уезжает вниз, что и случилось на «разовый запрос к базе».
    # третий ключ — путь без этажей: при равных весах порядок словесный,
    # а не «кто на каком этаже живёт» (иначе переезд пакета перетасует хвост выдачи)
    tie = [TOOL_FIND_FLOOR.sub('', record['where']) for record in records]
    ranked = sorted(score, key=lambda i: (-score[i] * coverage[i], rank_of[i], tie[i]))

    out = []
    for index in ranked[:limit]:
        record = dict(records[index])
        record['score'] = round(score[index], 2)
        record['coverage'] = round(coverage[index], 2)
        # `weight` — тот самый ключ порядка; печатается то же число, по чему сортировка:
        # «67% третьей после 64%» агент читает как сломанную выдачу.
        record['weight'] = round(score[index] * coverage[index], 2)
        out.append(record)

    return out


def tool_find_weak(found: list[dict]) -> bool:
    """Выдачу считать слабой: лучшее покрытие ниже `TOOL_FIND_WEAK` и ни одна находка не весит достаточно.

    ⚠ Одно слабое покрытие ещё не приговор: семейные совпадения (несколько функций одной темы,
    каждая покрывает часть слов запроса) дают покрытие ниже порога, но вес верхней находки при
    этом не хуже точного совпадения с именем функции на слабом покрытии
    (`TOOL_FIND_WEIGHT['name']` × `TOOL_FIND_WEAK` = 2.5) — такая выдача уже ответ, и карта
    вместо неё только шумит. Порог держится выше, чтобы «хочу залогиниться» (вес 1.6) осталось слабым.

    Находки местного индекса (`coverage` нет) считаются с полным покрытием — то же
    правило, что у `_chain_hit` в проектном входе: их на поверхность выносит порог
    `strong` местного ранжировщика.
    """
    best = max((f.get('coverage', 1.0) for f in found), default=0.0)
    top = max((f.get('weight', 0.0) for f in found), default=0.0)
    return best < TOOL_FIND_WEAK and top < TOOL_FIND_WEAK_WEIGHT


def tool_find_semantic_needed(found: list[dict], forced: bool = False) -> bool:
    """Звать ли смысловой добор к этой выдаче: лексика ответила слабо или его назвали явно.

    Ленивость стоит двух секунд: индекс и ONNX-кодировщик поднимаются на процесс, и звать
    их при уверенном лексическом ответе — платить за добавку, которая ничего не добавит.
    Добор нужен, когда лексика ответила тонко: находок меньше, чем заполняется карточка
    (`TOOL_FIND_SEMANTIC_HITS`), или ответ слабый (`tool_find_weak`). Флаг `--sem`
    (как и `--all`) зовёт добор всегда — человек попросил полную выдачу.
    """
    return bool(forced) or len(found) < TOOL_FIND_SEMANTIC_HITS or tool_find_weak(found)


def tool_find_map(root=None, roots=None, warn: bool = True) -> dict:
    """Карта библиотеки — куда идти, когда поиск словами не помог.

    Args:
        root: корень clacoto; пусто — тот, где лежит этот файл.
        roots: дополнительные корни проекта; читаются и из `TOOL_FIND_ROOTS`.
        warn: печатать ли строку пропущенных корней (гасят, когда предупреждение
            уже показал предшествующий вызов того же запуска).

    Returns:
        dict: `roots` — список `{tag, namespaces}` по каждому найденному корню, где
        `namespaces` — `(namespace, сколько функций, сколько с CLI)` по убыванию
        размера; `namespaces` — то же для первого корня (совместимость);
        `topics` — список `(тема, о чём она)` из индекса документации.
    """
    bases, skipped = _roots(roots, root)
    if warn:
        _warn_roots(skipped)

    charts = [{'tag': base['tag'], 'namespaces': _namespaces(base['records'])}
              for base in bases]
    topics = [(r['name'], r['summary']) for base in bases for r in base['records']
              if r['kind'] == 'topic']

    return {'roots': charts,
            'namespaces': charts[0]['namespaces'] if charts else [],
            'topics': topics}


def main(argv: list[str] | None = None) -> None:
    """CLI: `cct find «намерение»` в проекте (или `python3 -m
    tool_.tool_find` в выкачке слоя) `[--limit N] [--root DIR] [--map] [--tests]
    [--flat] [--all] [--sem]`.

    Многошаговый запрос («…, потом …», «…; …») отвечает цепочкой шагов, как
    `tool_find_steps`: каждый шаг ищется своим запросом, слова соседних шагов его не
    топят. `--flat` — один ранжированный список, как было до цепочек. Плоский список
    показывает короткой карточкой — верхние `TOOL_FIND_CARD_TOP` находок по строке да
    счётчик остальных; `--all` — прежний список целиком. После выдачи
    каждого шага (и плоской выдачи) дописывается блок «по смыслу:» — до трёх находок
    эмбеддингов, которых слова не показали, а в проектном поиске — до трёх своих и двух
    слойных (`tool_find_semantic_block`; выключается `TOOL_FIND_SEMANTIC=0`). Зовётся блок
    лениво (`tool_find_semantic_needed`): на уверенной лексике — вместо блока одна строка
    «по смыслу — `--sem`», а `--sem` (как и `--all`) зовёт добор всегда. Ниже блока —
    строка реранкера «лучшее (реранкер): …» (`tool_find_rerank_text` по выбору
    `tool_find_rerank_choice`): какое имя из уже найденных лучше всего подходит запросу;
    добавка, порядок выдачи не переставляет, выключается `TOOL_FIND_RERANK=0` или когда
    реранкер недоступен. Каждый показанный поиск пишется в журнал
    `~/.cache/claude_recipe_show/recipes.jsonl` (`tool_/tool_find_journal.py`) — оттуда его
    читает хук `claude_hook_recipe_show` и показывает человеку новые записи; запись молчит
    при сбое и при `TOOL_USAGE_OFF=1`.
    """
    import argparse

    ap = argparse.ArgumentParser(
        description='Найти инструмент по намерению, сказанному словами: общий слой '
                    'Clacoto и корни инструментов проекта.')
    ap.add_argument('query', nargs='*', help='что нужно сделать, обычными словами')
    ap.add_argument('--limit', type=int, default=TOOL_FIND_LIMIT,
                    help='сколько кандидатов показать (в плоском списке)')
    ap.add_argument('--root', action='append', default=[], metavar='DIR',
                    help='каталог проекта, чьи подкаталоги — namespace-ы (`.clacoto`); '
                         'повторяемо; ещё корни читаются из TOOL_FIND_ROOTS')
    ap.add_argument('--map', action='store_true',
                    help='не искать, а показать карту namespace по каждому корню и тем')
    ap.add_argument('--tests', action='store_true',
                    help='держать в выдаче функции из `*_test.py` и `test_*`,'
                         ' по умолчанию их нет, а вес их находки уходит функциям модуля')
    ap.add_argument('--flat', action='store_true',
                    help='ответить один ранжированный список, не резать запрос на шаги')
    ap.add_argument('--all', action='store_true',
                    help='показать весь список находок, а не короткую карточку '
                         'верхних (по умолчанию — карточка)')
    ap.add_argument('--sem', action='store_true',
                    help='звать смысловой добор, даже когда лексика ответила уверенно '
                         '(по умолчанию добор зовётся только на слабой выдаче)')
    ns = ap.parse_args(argv)

    if ns.map or not ns.query:
        print(tool_find_map_text(tool_find_map(roots=ns.root)))
        return

    query = ' '.join(ns.query)
    print(_roots_line(_roots(ns.root)[0]))  # что реально ищем — слепоту видно сразу

    if not ns.flat:
        chain = _steps_answer(query, ns.root, ns.tests, sem=ns.all or ns.sem)
        if chain is not None:
            print()
            print(chain)
            return

    # Рецепты — над ранжированным списком: готовая цепочка под задачу дороже списка
    # кандидатов, человек видит сначала ответ. В ветке цепочки блок едет внутри
    # `tool_find_steps_text` — здесь он печатается только для плоской выдачи. Верхняя
    # находка уходит в журнал поиска как «сохранённый рецепт» — поиск рецептов стоил бы
    # второго похода к реранкеру, если звать его дважды.
    from tool_.recipe.tool_recipe_block import tool_recipe_show
    block, saved = tool_recipe_show(query, roots=ns.root)
    if block:
        print()
        print(block)

    found = tool_find(query, limit=ns.limit, roots=ns.root, tests=ns.tests)
    best = max((f['coverage'] for f in found), default=0.0)
    _log(query, found)

    if found:
        print()
        # Карточка вместо списка: верхние три находки отделены от остального весом
        # порядков, нижние — шум. `--all` (или `--limit` меньше трёх) — прежний список.
        print(tool_find_text(found) if ns.all
              else tool_find_card(found, top=min(ns.limit, TOOL_FIND_CARD_TOP)))

    # Смысловой добор — после лексической выдачи, не переранжируя её: блок «по смыслу:»
    # дописывает находки эмбеддингов, которых слова запроса не показали. Печатается и
    # при пустом списке — тогда цепочка шагов не сработала, а смысл запроса что-то нашёл.
    # Находки добора — ещё и кандидаты строки реранкера под выдачей.
    #
    # Зовётся лениво: кодировщик и индекс стоят процессу ~2 с, и при уверенной лексике
    # за них платить нечем — вместо блока одна строка со ссылкой на флаг (`--sem`, как и
    # `--all`, зовёт добор всегда).
    sem_hits = []
    if tool_find_semantic_needed(found, forced=ns.all or ns.sem):
        sem_hits = tool_find_semantic_hits(query, shown=[hit.get('name', '') for hit in found],
                                           roots=ns.root)
        block = tool_find_semantic_block_text(sem_hits)
        if block:
            print()
            print(block)
    else:
        hint = tool_find_semantic_hint()
        if hint:
            print(hint)

    # Строка реранкера — добавка под выдачей: лексический порядок не трогает, говорит
    # лишь какое имя лучше всего подходит запросу; когда реранкер выключен или молчит,
    # строки нет вовсе (`tool_find_rerank_text` по выбору `tool_find_rerank_choice`).
    # Тот же выбор уходит в журнал поиска: сервис реранкера зовётся один раз на запрос.
    choice = tool_find_rerank_choice(query, found, sem_hits)
    rerank_line = tool_find_rerank_text(choice)
    if rerank_line:
        print(rerank_line)

    tool_find_journal_flat(query, found, rerank=choice, saved_recipe=saved)

    if tool_find_weak(found):
        print(f'\n⚠ Запрос «{query}» покрыт слабо'
              f' (качество совпадений {best:.0%}) — выдаче выше верить не стоит:'
              ' слова совпали обрывками, а не целиком.')
        print('  Возьмите namespace или тему с карты ниже и спросите ещё раз'
              ' теми словами, которыми описан модуль.\n')
        print(tool_find_map_text(tool_find_map(roots=ns.root, warn=False)))


def _log(query: str, found: list[dict]) -> None:
    """Прямой поиск — в журнал статистики `tool_usage` (проект `tool_find`); запись не бросает."""
    from tool_.tool_usage import TOOL_USAGE_HITS, tool_usage_key, tool_usage_log
    keys = list(dict.fromkeys(k for k in (tool_usage_key(f) for f in found) if k))[:TOOL_USAGE_HITS]
    best = max((f.get('coverage', 0.0) for f in found), default=0.0)
    tool_usage_log('find', 'tool_find', query=query, hits=keys, n=len(found),
                   best=round(best, 2), weak=tool_find_weak(found), repo=Path.cwd().name)


def _steps_answer(query: str, roots, tests: bool, sem: bool = False) -> str | None:
    """Выдача цепочкой для многошагового запроса; None, если шаг один — тогда плоский список.

    Тот же закон, что у проектного входа (`tool_find_project`), — чтобы агент, зовущий
    просто `tool_find`, не получал мешок слов там, где один шаг тонит другой. Журнал —
    по событию на шаг: единым запросом цепочка не искалась, а единой записью выглядела
    бы неудачным поиском. Цепочка пишется и в журнал показов (`tool_find_journal_chain`)
    одним запросом: хук показывает человеку всю цепочку сразу, по шагам её никто не читал.
    `sem` — явный зов смыслового добора на каждом шаге (`--sem`, как `--all`).

    ⚠ Импорт внутри функции: `tool_find_steps` импортирует `tool_find` на верхнем
    уровне, встречный импорт на верхнем уровне был бы циклом.
    """
    from tool_.tool_find_steps import tool_find_steps, tool_find_steps_split, tool_find_steps_text

    def search(text: str, limit: int) -> list[dict]:
        return tool_find(text, limit=limit, roots=roots, tests=tests)

    if len(tool_find_steps_split(query, search=search)) < 2:
        return None

    result = tool_find_steps(query, roots=roots, search=search)
    for step in result['steps']:
        _log(step['text'], step['found'])
    answer = tool_find_steps_text(result, roots=roots, sem=sem) + '\n\n' + (
        'Одним ранжированным списком — `--flat`; там слова соседних шагов '
        'смешивают ранжирование.')
    tool_find_journal_chain(query, result)  # печать дополнила `result` выбором реранкера и рецептом
    return answer


def tool_find_text(found: list[dict]) -> str:
    """Выдача одним ранжированным списком — тем же текстом, которым её печатает CLI.

    Args:
        found: находки `tool_find()`; пустой список — пустая строка.

    Returns:
        str: блок без ведущей пустой строки: попадание, при необходимости строка
        запуска и опись. Текст, а не печать, потому что проектный поиск
        (`tool_find_project`) ставит поверх делегированного вывода свои находки и
        отдаёт выдачу целиком — печатающую половину общего слоя он повторяет, а не
        переписывает.

    ⚠ Функции и темы намеренно в одном списке: раздел ломает порядок, и тема,
    покрывшая запрос на 95%, оказывается ниже функций с 33%.
    """
    lines = []

    for item in found:
        lines.append(f"  {_head(item)}  (вес {item['weight']:.1f})")
        if item.get('run'):
            lines.append(f"      запуск: {item['run']}")
        if item['summary']:
            lines.append(f"      {item['summary']}")

    return '\n'.join(lines)


def tool_find_card(found: list[dict], top: int = TOOL_FIND_CARD_TOP) -> str:
    """Короткая карточка выдачи: верхние `top` находок по строке, остальные — одной строкой.

    Полный список из двенадцати блоков человек (и агент вместе с ним) читает как
    опись, а не как ответ: верхние три находки отделены от остального весом
    порядков, а нижние лишь размазывают взгляд. Карточка оставляет верх — по
    строке на находку, где причиной зовёт первая строка докстринга, — и честный
    счётчик остальных: «ещё N — `--all`». Кто хочет список целиком, зовёт `--all`.

    Args:
        found: находки `tool_find()`.
        top: сколько находок показать строками; остальное — счётчиком.

    Returns:
        str: карточка блоком без ведущей пустой строки.
    """
    lines = []

    for item in found[:top]:
        line = f"  {_head(item)}  (вес {item['weight']:.1f})"
        if item.get('run'):                      # чужой корень без строки запуска — не подсказка
            line += f"  ({item['run']})"
        line += f" — {item['summary']}" if item['summary'] else ''
        lines.append(line)

    rest = len(found) - len(lines)
    if rest > 0:
        lines.append(f'  ещё {rest} — `--all`')

    return '\n'.join(lines)


def _head(item: dict) -> str:
    """Шапка находки одним словом: вид, путь, `[CLI]`, корень и ⚠ зависимостей."""
    if item['kind'] == 'func':
        head = f"🔧 {item['where']}:{item['name']}"
        head += tool_catalog_cli_mark(item)
        if item.get('missing'):
            # модуль зовёт библиотеку, которой в этом окружении нет: код есть,
            # заработает после `pip install` — честнее сказать сразу, чем в traceback
            head += f"  ⚠ нет {', '.join(item['missing'])}"
    else:
        head = f"📄 {item['where']}"

    return head + f"  [{item['root']}]" if 'root' in item else head


def tool_find_map_text(chart: dict) -> str:
    """Карта тем же текстом, что печатает CLI: namespace по каждому корню и темы."""
    parts = chart.get('roots') or [{'tag': '', 'namespaces': chart.get('namespaces', [])}]
    multi = len(parts) > 1

    lines = []

    for part in parts:
        title = '📦 NAMESPACE (функций / из них исполняет CLI)'
        lines.append(f'{title} — [{part["tag"]}]' if multi else title)
        for space, total, cli in part['namespaces']:
            lines.append(f'  {space:<22} {total:>3} / {cli}')
        if multi:
            lines.append('')

    if not multi:
        lines.append('')  # пустая строка перед темами — раньше её носил префикс '\n'

    lines.append('📄 ТЕМЫ')
    for name, about in chart['topics']:
        lines.append(f'  {name:<22} {about[:96]}')

    return '\n'.join(lines)


def _declaration_only_root(base: Path) -> bool:
    """Корень с одними проектными объявлениями: тем проекта в нём нет и быть не обещано.

    Core-only проект после переноса слоя: `.clacoto/tools` заведён под объявление
    поиска, реальных `*_`-тем в нём пока не появилось, — индексируемого содержимого
    нет, но это не ошибка раскладки. Пустой или призрачный корень предупреждения
    не теряет: без объявлений он и остаётся пустым.
    """
    try:
        kids = [p for p in base.iterdir() if p.is_dir() and p.name.endswith('_')]
    except OSError:
        return False
    return bool(kids) and all(p.name in TOOL_CATALOG_NESTED_SRC for p in kids)


def _roots(extra=None, root=None) -> tuple[list[dict], list[str]]:
    """Корни поиска: проектные вперёд, общий слой последним.

    Корень — каталог, чьи подкаталоги — namespace-ы (как сам `clacoto`: пакет
    `ci_/` с файлами `ci_*.py`); опись берётся тем же `tool_catalog`, отдельного
    сканера для проекта нет. Повторяющиеся пути считаются один раз. Несуществующий
    или пустой **проектный** корень — не ошибка: он уходит в `skipped`; пустой общий
    слой молча даёт пустую выдачу, как и раньше.

    Args:
        extra: корни из `--root`; к ним добавляются пути из `TOOL_FIND_ROOTS`.
        root: общий слой; пусто — тот, где лежит `tool_catalog`.

    Returns:
        (bases, skipped): bases — `{base, tag, default, records}` в порядке
        ранжирования; skipped — пути пропущенных **заданных** проектных корней.
    """
    default = Path(root) if root else TOOL_CATALOG_ROOT
    if isinstance(extra, (str, Path)):  # один корень строкой не должен разбиться посимвольно
        extra = [extra]
    given = [item for item in (extra or []) if str(item).strip()]
    env = os.environ.get(TOOL_FIND_ROOTS_ENV, '')
    given += [item for item in env.split(os.pathsep) if item.strip()]

    bases: list[dict] = []
    skipped: list[str] = []
    seen: set[str] = set()
    # Заданные корни отключают авто-поиск: раз человек назвал корни — порядок его.
    todo = [(item, True) for item in given]
    todo += [(item, False) for item in ([] if given else _auto_roots())]
    todo.append((default, False))

    for item, is_project in todo:
        base = Path(item).resolve()
        if str(base) in seen:
            continue
        seen.add(str(base))

        records = _scan(base)
        if not records:
            if is_project and not _declaration_only_root(base):
                skipped.append(str(base))
            continue

        bases.append({
            'base': base,
            'tag': _tag(base),
            'default': str(base) == str(Path(default).resolve()),
            'records': records,
        })

    # Порядок решает ничьи: проектные корни раньше общего слоя, внутри порядка — как даны.
    bases.sort(key=lambda item: item['default'])

    return bases, skipped


def _scan(base: Path) -> list[dict]:
    """Опись корня один раз за процесс: заголовок и поиск зовут `_roots` вдвоём.

    Кэш живёт до конца запуска — для CLI это секунды экономии без потери свежести
    (файлы за один запуск не меняются). Выдача копирует записи, кэш не пачкается.
    """
    if not base.is_dir():
        return []
    if str(base) not in _ROOTS_SCAN:
        _ROOTS_SCAN[str(base)] = tool_catalog(base)
    return _ROOTS_SCAN[str(base)]


def _auto_roots() -> list[Path]:
    """Корень проекта сам, из cwd: `.clacoto/` (у немигрированных — `src/`) git toplevel-а, полный namespace-ов.

    Глобальная инструкция зовёт поиск из каталога проекта без `--root`; без этого
    авто-корня проектные инструменты (`.clacoto/provider_/…`) остаются невидимыми, и
    агент пишет своё поверх готового. Нет git, нет корней или в них нет `*_` — не
    предупреждение, а молчание: cwd бывает любым каталогом.
    """
    top = _git_toplevel(Path.cwd())
    if top is None:
        return []
    return [base for base in clacoto_tool_dirs(top) if _has_namespaces(base)]


def _git_toplevel(start: Path) -> Path | None:
    """Ближайший предок с `.git` — то же, что `git rev-parse --show-toplevel`."""
    for base in (start, *start.parents):
        if (base / '.git').exists():
            return base
    return None


def _has_namespaces(base: Path) -> bool:
    """Каталог инструментов — корень, если под ним есть каталоги вида `dashboard_/`."""
    if not base.is_dir():
        return False
    return any(p.is_dir() and len(p.name) > 1 and p.name.endswith('_')
               for p in base.iterdir())


def _roots_line(bases: list[dict]) -> str:
    """Заголовок выдачи: какие корни реально прошли поиск, в порядке ранжирования."""
    return 'Корни поиска: ' + ', '.join(f"[{base['tag']}]" for base in bases)


def _tag(base: Path) -> str:
    """Короткая метка корня для выдачи: `acme-service-ai/.clacoto/tools`, `clacoto`."""
    base = Path(base).resolve()
    if base.name in (CLACOTO_SUBMODULE_DIR, 'py_modules'):
        return base.name                                    # checkout слоя: коротко, по имени
    if base.parent.name == CLACOTO_DIR \
            and base.name in (CLACOTO_TOOLS_NAME, CLACOTO_SRC_LEGACY_NAME):
        return f'{base.parent.parent.name}/{CLACOTO_DIR}/{base.name}'  # `.clacoto/tools` — два верха
    return f'{base.parent.name}/{base.name}' if base.parent.name else (base.name or '.')


def _run(base: Path, where: str, runner: str = '') -> str:
    """Как запустить найденный модуль: `<bin> <module>` или `python3 -m <ns>.<module>`.

    `runner` — точка входа проекта (первое слово `entry()` поискового класса); без неё
    ищем сами: над корнем есть проект — `cct` из плагина, нет — `python3 -m`.
    """
    from clacoto_path import clacoto_path_module_name
    module = clacoto_path_module_name(where) if where.endswith('.py') else where
    runner = runner or _bin_runner(base)
    return f'{runner} {module}' if runner else f'python3 -m {module}'


def _bin_runner(base: Path) -> str:
    """Чем звать инструменты проекта: `cct` из плагина — если вверх от корня инструментов
    встречается проект (папка `.clacoto/` раскладки либо прежний вход как примета
    перехода). Вне проекта — пустая строка: вызывающий остаётся на `python3 -m`.

    Вход в проекте упразднён: `cct` кладёт в PATH плагин и сам находит проект с
    этого места, поэтому строка запуска одинакова во всех проектах и не зависит от
    того, лежат инструменты в `tools/`, в прежних папках или в самом проекте слой.
    """
    for d in [Path(base)] + list(Path(base).resolve().parents):
        if (d / CLACOTO_DIR).is_dir() or _bin_executable(d / CLACOTO_ENTRY) \
                or _bin_executable(d / CLACOTO_LEGACY_ENTRY) \
                or _bin_executable(d / PROJECT_LEGACY_ENTRY):
            return project_entry_shown()
        if (d / '.git').exists() or d.parent == d:
            return ''                                    # репозиторий-слой: проект не мы
    return ''


def _bin_executable(path: Path) -> bool:
    """Файл есть и он запускаемый (бит `x` или shebang) — кандидат на строку запуска."""
    try:
        return path.is_file() and (os.access(path, os.X_OK) or path.open('rb').read(2) == b'#!')
    except OSError:
        return False


def _namespaces(records: list[dict]) -> list[tuple]:
    """Namespace-ы описи: `(имя, функций, из них с CLI)` по убыванию размера."""
    counts: dict[str, list] = {}
    for record in records:
        if record['kind'] != 'func':
            continue
        space = tool_catalog_namespace(record['where'])  # пакет, а не этаж
        row = counts.setdefault(space, [0, 0])
        row[0] += 1
        row[1] += 1 if record['cli'] else 0

    return sorted(((space, row[0], row[1]) for space, row in counts.items()),
                  key=lambda item: (-item[1], item[0]))


def _warn_roots(skipped: list[str]) -> None:
    """Одна строка про пропущенные корни: отсутствие корня — не ошибка запуска."""
    if skipped:
        print(f'⚠ Корни пропущены (нет или пусты): {", ".join(skipped)}', file=sys.stderr)


def _where_text(where: str) -> str:
    """Искать путь по пакету и файлу, этажи архива — не слова.

    `tools/<тема>/`, этажи `hooks/` и `scripts/` (плюс прежние `harness/`, `plugin/`) и
    этаж плагина — служебные этажи
    выкладки: слова `tools`, `web`, `harness` есть у каждого второго пути, частоту слов (`_idf`) они размывают —
    редкое слово запроса, зацепившее через подстроку это общее, теряет вес.
    Срезаем этажи, остаётся прежний вид пути: `<пакет>/<файл>`.
    """
    parts = str(where).split('/')
    if parts and parts[0] == 'tools' and len(parts) > 2:
        parts = parts[2:]                           # tools/<тема>/<пакет>/<файл> → пакет и файл
    elif parts and parts[0] == 'plugins' and parts[2:3] == ['harness'] and len(parts) > 3:
        parts = parts[3:]                    # plugins/<плагин>/harness/<пакет>/… → пакет и файл
    elif parts and parts[0] == 'plugins' and len(parts) > 4 and parts[2] in ('hooks', 'scripts'):
        parts = parts[3:]              # plugins/<плагин>/<этаж>/… → пакет и файл
    elif parts and parts[0] in ('hooks', 'scripts') and tuple(parts[1:2]) == _WHERE_FLOORS.get(parts[0]):
        parts = parts[1:]                  # этаж новой раскладки, свернутый за своим пакетом
    elif parts and parts[0] in ('harness', 'plugin') and len(parts) > 1:
        parts = parts[1:]                 # harness/<пакет>/… → без этажа; прежний `plugin/` — ради старых путей
    return '/'.join(parts)


def _tokens(text: str) -> list[str]:
    """Слова строки: нижний регистр, `ё`→`е`, без коротких и без слов-пустышек.

    Клавиша `ё` — редкая, половина запросов приходит с `е`; в корпусе то же:
    «отчёт» и «отчета» — одно слово, а не две разные основы.
    """
    return [word for word in TOOL_FIND_SPLIT.split(text.lower().replace('ё', 'е'))
            if len(word) >= 3 and word not in TOOL_FIND_STOP]


@lru_cache(maxsize=None)
def _stem(word: str) -> str:
    """Корень русского слова: снято самое длинное из частых окончаний.

    Снимает только то окончание, после которого остаётся не короче
    `TOOL_FIND_MIN_ROOT`: «вкладку» и «вкладки» сводятся к «вкладк», а «год»
    остаётся «год» — нечего снимать. Латиницу не трогает: там формы редкие,
    для них таблица синонимов.
    """
    if not TOOL_FIND_CYRILLIC.search(word):
        return word

    for ending in TOOL_FIND_ENDINGS:
        if word.endswith(ending) and len(word) - len(ending) >= TOOL_FIND_MIN_ROOT:
            return word[:-len(ending)]

    return word


@lru_cache(maxsize=None)
def _synonym_groups() -> tuple[tuple[str, ...], ...]:
    """Группы синонимов из `tool_find_synonyms.txt`; нет файла — пустая доводка.

    Каждая строка — группа слов через `;`; слова разбираются тем же `_tokens`,
    так что пробелы и регистр в таблице не важны. Пустые строки и строки с `#`
    пропускаются.
    """
    try:
        lines = TOOL_FIND_SYNONYMS_FILE.read_text(encoding='utf-8').splitlines()
    except OSError:
        return ()

    groups = []
    for line in lines:
        if not line.strip() or line.lstrip().startswith('#'):
            continue
        words = []
        for member in line.split(';'):
            words += [w for w in _tokens(member) if w not in words]
        if len(words) > 1:
            groups.append(tuple(words))

    return tuple(groups)


def _expand(word: str) -> list[str]:
    """Другие слова группы данного слова: своя форма, перевод, предметное прозвище.

    Слово принадлежит группе, если равно или после снятия окончания равно её
    слову — так «зависшую» тянет за собой «отвечает», а `chrome` — `browser`.
    """
    stem = _stem(word)
    out = []
    for group in _synonym_groups():
        if any(other == word or _stem(other) == stem for other in group):
            out += [other for other in group
                    if other != word and other not in out and _stem(other) != stem]

    return out


def _is_test(record: dict) -> bool:
    """Тестовая ли запись: файл `*_test.py` или `test_*.py`, либо имя `test_*`."""
    file = record['where'].rsplit('/', 1)[-1]
    return (file.endswith('_test.py') or (file.startswith('test_') and file.endswith('.py'))
            or (record['kind'] == 'func' and record['name'].startswith('test_')))


def _drop_tests(records: list[dict], score: dict[int, float],
                covered: dict[int, dict]) -> None:
    """Убрать тесты из выдачи — без следа в весе проверяемого модуля.

    Тест отвечает на вопрос «проверено ли», а не «чем это делают»; его заголовок
    («закрывается только зависшая») описывает проверку тем же языком, каким
    человек описывает задачу, — и лезет в выдачу впереди самой функции.

    ⚠ Вес теста функциям модуля не передаётся — намеренно. До 2026-12-06 модуль
    получал половину веса лучшего своего теста; замер цепочек (§6.1) показал, что
    это только портит: слова проверки («порядок снимка — порядок на странице»,
    «capture» в имени теста, «ssh» в тесте `mysql_remote`) поднимали не тот модуль,
    и с подмешиванием верных было 8 из 19, без него 9 из 19. Модуль находится словами
    своего докстринга; не находится — правят докстринг, а не тесты.
    """
    for index in [i for i in score if _is_test(records[i])]:
        del score[index]
        covered.pop(index, None)


def _idf(df: int, total: int) -> float:
    """Редкость слова запроса: 1 при df ≈ √N, редкое — до `TOOL_FIND_RARE`,
    слово-паразит, которое есть почти в каждой описи, — вплотную к нулю.

    `df` — суммарная частота слова: сколько записей описи упомянули его любой своей
    формой или синонимом. Множитель накладывается на все совпадения одного слова
    запроса разом: он меряет редкость слова, а не удачу формы. Без этого «картинка»
    из полусотни описий и «сетка» из трёх засчитывались одинаково: на «pdf одной
    картинкой, страницы сеткой» многословный сосед набирал вес частым словом
    и обгонял редкое попадание в самый верный ответ.
    """
    if total <= 3:
        return 1.0
    return min(TOOL_FIND_RARE, math.log(1 + total / (1 + df)) / math.log(1 + total ** 0.5))


def _kinship(want: str, token: str, stem_token: str = '') -> float:
    """Родство двух слов: та же словоформа, одно начало или лишь общий кусок.

    Различать два последних обязательно. Общее начало — почти всегда то же слово в
    другой форме («картинка» и «картинке»). Кусок в середине — часто совпадение
    без смысла: «логин» сидит внутри «залогиниться» по делу, а внутри «каталогинг»
    уже случайно, и цена у такой находки должна быть низкой.

    Сравнение идёт дважды: по слова в том виде, как они стоят, и по снятым
    окончаниям. Равные корни — то же слово в другом падеже или лице, цена 1.0;
    начало и кусок меряются и так, и так — «закрыть» и «закрывается» сходятся
    через общий корень «закрыв».
    """
    if want == token:
        return 1.0

    stem_want = _stem(want)
    if stem_want and stem_want == (stem_token or _stem(token)):
        return 1.0

    best = 0.0
    for left, right in ((want, token), (stem_want, stem_token or _stem(token))):
        if len(left) < TOOL_FIND_MIN_STEM or len(right) < TOOL_FIND_MIN_STEM:
            continue

        limit = min(len(left), len(right))
        same = 0
        while same < limit and left[same] == right[same]:
            same += 1

        if same >= TOOL_FIND_MIN_STEM:
            best = max(best, TOOL_FIND_PREFIX)
        elif left in right or right in left:
            best = max(best, TOOL_FIND_FRAGMENT)

    return best


if __name__ == '__main__':
    main()
