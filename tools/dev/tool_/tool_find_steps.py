"""
Цепочка инструментов по многошаговому запросу: каждый шаг ищется отдельно, шаги согласуются областями.

`tool_find` отвечает на один вопрос одним списком; человек же спрашивает сразу несколько:
«сделать отчёт человеческим языком, потом в PDF, потом отправить клиенту в WhatsApp».
Одним мешком слов такой запрос размазывает ранжирование — слова соседних шагов топят
нужное (первого шага в выдаче может не оказаться вовсе). Здесь запрос режется на шаги
(«потом», «→», «->», «;», «заодно» — всегда; «после», «затем», «далее» — только на границе
части), и у каждого свой поиск.

Две доводки, обе замерены на трёх цепочках из 13 шагов с известным ответом:

* **Формулировки через `|`**: `убрать канцелярит | текст понятным человеку; в PDF | …`.
  Каждая ищется отдельно, кандидаты шага — голосованием: сначала в скольких формулировках
  всплыл, потом сумма `1/(ранг+1)`; темы документации — после функций. Первым верный
  9/13 → 11/13, в первых двух — 11/13 → 13/13. Сумма рангов без счёта формулировок в
  прототипе вышла хуже — порядок ключа не случаен.
* **Связанность областей** (`tool_find_affinity`): из топа каждого шага выбирается то
  сочетание, где соседние шаги из теснее связанных namespace. Предназначена для ошибки
  «не та область». ⚠ На замере пользы пока не показала: обе оставшиеся ошибки — внутри
  одной области, а межобластную («скриншот телефона» → `dsh_board_ask`) уже чинит
  голосование. Не ухудшила ни одного шага; доказательство пользы — на большем наборе.

Хранимые рецепты (`tool_/recipe/`) ищутся ДО нарезки на шаги и печатаются отдельным
блоком сверху: готовая цепочка под задачу — ответ, а цепочка из шагов — набросок.
Устаревание рецептов держит проверка живости при показе: мёртвый шаг помечен, а не скрыт.

    python3 -m tool_.tool_find_steps "отчёт простым языком, потом в PDF, потом отправить в WhatsApp"
    python3 -m tool_.tool_find_steps "разбудить экран | включить экран телефона; снять скриншот | снимок экрана устройства"

⚠ Связанность не различает инструменты **одной** области (`ssh_put` против `ssh_x`) — у
них одни соседи. Против этого — формулировки и две находки на шаг: в первых двух верный
стоял во всех 13 шагах замера.
"""
import itertools
import re
import sys
from collections import defaultdict
from pathlib import Path

# Файл запускают и путём (`python3 clacoto/tool_/tool_find_steps.py`). Тогда первым в
# путях лежит каталог файла, и `import tool_` находит соседний модуль вместо пакета.
if __package__ in (None, ''):
    _here = str(Path(__file__).resolve().parent)
    sys.path[:] = [item for item in sys.path if item not in ('', '.', _here)]
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
    import clacoto_path  # noqa: F401,E402  — сам раскладывает plugin/ и tools/* по пути

from tool_.tool_catalog import TOOL_CATALOG_ROOT, tool_catalog_cli_mark
from tool_.tool_find import TOOL_FIND_WEAK, tool_find, tool_find_semantic_needed, tool_find_weak
from tool_.tool_find_affinity import tool_find_affinity, tool_find_affinity_namespace, tool_find_affinity_pair
from tool_.tool_find_journal import tool_find_journal_chain
from tool_.tool_find_semantic import (tool_find_semantic_block_text, tool_find_semantic_hint,
                                      tool_find_semantic_hits)
from tool_.tool_find_rerank import tool_find_rerank_choices, tool_find_rerank_text
from tool_.recipe.tool_recipe_block import tool_recipe_show

TOOL_FIND_STEPS_PER_STEP = 4        # находок на шаг в выдаче: 2→4 дало +5 п. видимости на dev за одну строку (07.12.2026);
                                    # шаг, переставленный по связи, печатает на одну больше — перенос не теснит свои находки
# Цепочка — набросок по ближайшему совпадению слов, а не план: агент обязан это видеть
# (решение Хозяина 07.12.2026: дорогая ошибка — не увидеть инструмент, а не порядок шагов).
TOOL_FIND_STEPS_CAVEAT = ('  ⚠ Цепочка приблизительная, не обязательна к исполнению: шаги нарезаны по словам '
                          'запроса, инструмент шага — ближайшее совпадение, а не обязательно самый '
                          'подходящий. Прочти докстринг и «ещё:»; не то — ищи шаг отдельно.')
TOOL_FIND_STEPS_PROBE = 3           # кандидатов при проверке части мягким разделителем
TOOL_FIND_STEPS_POOL = 5            # находок на одну формулировку для голосования
TOOL_FIND_STEPS_CHOICE = 3          # кандидатов шага, между которыми выбирает связанность
TOOL_FIND_STEPS_AFFINITY = 0.1      # вес связанности соседних шагов (0–10) против голосов
TOOL_FIND_STEPS_PROJECT = 0.5       # надбавка проектному нахождению (`project`) в переборе: у своего
                                    # namespace связанности с соседями обычно нет, и без надбавки
                                    # связанность слойной области брала бы шаг у проектного инструмента
TOOL_FIND_STEPS_MIN_WORDS = 2       # значимых слов в части: меньше — это не самостоятельная задача
TOOL_FIND_STEPS_MIN_WORD = 3        # длина слова, короче не считается значимым
TOOL_FIND_STEPS_STRONG = 0.75       # покрытие части, при котором её поиск признан уверенным:
                                    # середина между TOOL_FIND_WEAK и полным покрытием
TOOL_FIND_STEPS_PUNCT = ' \t.,;:!?-–—()[]{}«»"\'…/\\'

TOOL_FIND_STEPS_WORD = re.compile(r'[a-zа-яё]+')

# Окончание инфинитива: часть, которая начинается с действия, — самостоятельная задача,
# чем бы она ни была склеена с соседкой. Родительный падеж («сборки», «загрузки») сюда не
# попадает — это зависимое слово, а не вторая задача.
TOOL_FIND_STEPS_VERB = re.compile(r'(?:ть|ти|чь)(?:ся|сь)?$')
# Повелительное наклонение — те же задания пишут вторым лицом: «запусти сборку и проверь
# логи», «открой страницу, а потом подожди надпись», «сверь кадры, потом склей». Концы
# 2-го лица (-и/-й/-ь/-ите/-йте, возвратные -ись/-йся/-ься) пересекаются с существительными
# и прилагательными («загрузки», «старой», «модель»), поэтому правило закрытое и узкое:
# -ся/-сь и -ите/-йте/-ьте (слов других частей речи с таким концом нет), -ай/-яй/-ей/-уй/-юй,
# -ой только в корне -крой/-рой («открой», «закрой» — но не «старой», «быстрой», «сводкой»),
# -и после согласного, но не -ли (прошедшее «нашли») и не -ами/-ями/-ыми после гласной
# («ногами», «живыми»); повелительное не кончается на -ль («пароль», «метель») и на
# -ешь/-ишь/-ышь 2-го лица («носишь»). Спорное добирает стоп-лист: слово из него —
# не действие ни под каким концом.
TOOL_FIND_STEPS_IMP = re.compile(
    r'(?:ся|сь)$'                       # возвратные: вернись, зарегистрируйся, смойся
    r'|[ийь]те$'                        # 2-е лицо множественного: запустите, читайте, сядьте
    r'|[аеёуяю]й$'                      # -ай/-яй/-ей/-уй/-юй: дай, склей, смелей
    r'|(?<=кр)ой$'                      # -ой в -крой/-рой: открой, закрой (не «старой»)
    r'|[бвгджзкнпрстфхцчшщ]и$'          # -и после согласного: запусти, найди, напиши
    r'|(?<![аеёоуы])ми$'                # -ми, но не творительный («ногами», «живыми»); «сними» можно
    r'|(?<![еёиыо]ш)(?<![аеёиоуыэяю])(?<!л)ь$'  # -ь после согласного: проверь, глянь
                                               # (не «носишь», не «пароль», не частица «хоть»)
)
# Стоп-лист к обоим правилам: частые слова, похожие концом на глагол, — существительные
# родительного и множественного, прилагательные, числительные, наречия. «новый пароль и
# старый логин» обязан остаться одним шагом: без списка «старый» читался бы как «открой».
TOOL_FIND_STEPS_NOT_VERB = frozenset({
    'шесть', 'семь', 'восемь', 'опять', 'прочь', 'сквозь', 'насквозь', 'настежь', 'дрожь',
    'дрожи', 'лебесть', 'прелесть', 'месть', 'весть', 'хоть', 'пусть', 'суть', 'нить',
    'пути', 'путь', 'ветви', 'гусь', 'рысь', 'честь', 'весь', 'печь',
    'людей', 'зверей', 'ночей', 'вещей', 'записей', 'частей', 'статей', 'огней', 'теней',
    'речей', 'дней', 'ключей', 'ножей', 'граблей', 'парней', 'лошадей', 'коней', 'дверей',
    'людьми', 'моей', 'твоей', 'своей',
    'модель', 'запись', 'часть', 'жизнь', 'ночь', 'вещь', 'мысль', 'власть', 'кость',
    'кровь', 'крови', 'любви', 'брови', 'любовь', 'дверь', 'двери', 'дочь', 'площадь',
    'молодежь', 'лошадь', 'тишь', 'ложь', 'покрой',
    'загрузки', 'сборки', 'проверки', 'правки', 'настройки', 'выгрузки', 'заливки', 'грузки',
    'чистки', 'памяти', 'работы', 'силы', 'воды', 'сети', 'власти', 'стали', 'соли',
    'записи', 'модели', 'книги', 'ночи', 'части', 'дороги', 'ноги', 'песни', 'речи',
    'свечи', 'ключи', 'картинки', 'страницы', 'ошибки', 'логи', 'ссылки', 'папки',
    'маски', 'метки', 'ветки', 'ставки', 'дачи', 'сумки', 'полки', 'шаги', 'дни', 'тени',
    'огни', 'плечи', 'ножи', 'кожи', 'вещи', 'груди', 'уровни', 'тысячи', 'сотни',
    'внутри', 'сзади', 'впереди', 'позади',
})
# Уступительные частицы: часть на них — «как угодно, хоть так» — уточнение предыдущей задачи,
# а не вторая задача; на мягком резе такие хвосты не отрываются даже при сильном покрытии.
TOOL_FIND_STEPS_TAIL = frozenset({'хоть', 'пусть'})

# Одинокий союз на краю части после реза: «…, а потом …» даёт «…, а» — буква не слово,
# но портит метку шага; выметается только с краёв, союзы внутри части не трогается.
_TIDY_CONJUNCTION = re.compile(r'^(?:а|и|но)\s+|\s+(?:а|и|но)$', re.IGNORECASE)

# Жёсткие разделители режут всегда: они называют последовательность действий,
# перепутать их с предметом запроса нельзя. «после», «затем» и «далее» — не всегда:
# внутри части «логи после выкладки» это модификатор слова, а не порядок шагов, и
# разрез по нему даёт мусорный шаг («выкладки»; живой промах 05.12.2026). Они режут
# только на границе части — в начале, после запятой или точки с запятой — или в
# оборотах «после этого», «после чего», «а после».
TOOL_FIND_STEPS_HARD = re.compile(
    r'and\s+then'
    r'|\bа\s+после\b(?:\s+(?:этого|чего))?'
    r'|после\s+(?:этого|чего)\b'
    r'|(?:^|(?<=[,;]))\s*(?:после(?:\s+(?:этого|чего))?|затем|далее)\b'
    r'|->|→|;|\b(?:потом|then)\b'
    # «заодно», «попутно» — второй запрос, приклеенный к первому: «сделай А, а заодно Б»
    # — это две задачи, чем бы первая ни была занята.
    r'|\b(?:заодно|попутно)\b', re.IGNORECASE)

# Мягкие — запятая и союз: режут только когда каждая часть уверенно ищется сама.
TOOL_FIND_STEPS_SOFT = re.compile(r',|\bи\b|\band\b', re.IGNORECASE)

TOOL_FIND_STEPS_VARIANT = '|'       # разделитель формулировок одного шага


def tool_find_steps_split(query: str, search=None) -> list[str]:
    """Разбить запрос на шаги: «сделай А, потом Б» — два отдельных вопроса к поиску.

    Жёсткие разделители («потом», «then», «and then», «→», «->», «;», «заодно», «попутно»,
    регистр не важен, только целые слова) режут всегда. «Затем», «далее» и «после» — только
    на границе части: в начале запроса, после запятой или точки с запятой, либо в оборотах
    «после этого», «после чего», «а после». Мягкие (запятая, союз «и» / «and») режут
    лишь когда каждая получившаяся часть ищется уверенно: не меньше двух значимых слов
    и лучшее `coverage` не ниже `TOOL_FIND_STEPS_STRONG`, не хуже лучшего у целого кусочка
    — иначе части остаются склеенными. Исключение: часть, начинающаяся с глагола
    (инфинитив), — самостоятельная задача, а не зависимое слово чужой фразы; ей достаточно
    покрытия `TOOL_FIND_WEAK`, тоже не хуже целого. «Войти в дашборд stage, найти
    транзакцию по uuid, снять скриншот для отчёта» — три действия и три шага; «процесс
    сборки и загрузки модели» — вторая часть «загрузки…» не глагол, рез склеен (W34).

    Args:
        query: что нужно сделать, возможно несколькими действиями в одну строку.
        search: callable `(text, limit=N) -> list[dict]` для мягкой проверки;
            по умолчанию `tool_find`.

    Returns:
        list[str]: шаги по порядку запроса; шага нет — список с исходным запросом.
        Формулировки шага (`a | b`) остаются внутри шага строкой.

    ⚠ «картинки и видео» остаётся одним шагом: по одному слову в части — это слова
    одного запроса, а не две задачи; по отдельности они ищутся хуже, чем вместе.

    ⚠ «проверить логи после выкладки» остаётся одним шагом: внутри части «после» —
    модификатор слова («логи — после чего?»), а не порядок действий; разрез по нему
    рождал мусорный шаг «выкладки».

    ⚠ Шаг с формулировками (`|`) мягкими разделителями не режется: запятая внутри
    формулировки — её слова, шаги в таком запросе разделяют `;` или «потом».
    """
    probe = search or tool_find

    hard = [item for item in (_tidy(p) for p in TOOL_FIND_STEPS_HARD.split(query)) if item]
    steps: list[str] = []

    for piece in hard:
        soft = [item for item in (_tidy(p) for p in TOOL_FIND_STEPS_SOFT.split(piece)) if item]
        if TOOL_FIND_STEPS_VARIANT not in piece and len(soft) > 1:
            # Резать мягко стоит, только если каждая часть ищется сама по себе уверенно
            # и не хуже целого кусочка. Иначе рез теряет контекст второй части из первого
            # шага — живой промах: «проверить процесс сборки и загрузки модели на gx10
            # по ssh» с частями 0.62/0.50 при целом 0.43 режет первый шаг от gx10 и ssh.
            # Часть, начинающаяся с инфинитива, — действие, а не зависимое слово: живой
            # промах 06.12.2026 — «войти в дашборд stage, найти транзакцию по uuid, снять
            # скриншот для отчёта» склеивался именно правилом 0.75, хотя части — три
            # разных задачи.
            bests = {part: _piece_best(part, probe) for part in soft}
            whole = _piece_best(piece, probe)
            if all(_piece_searchable(part, best, whole) for part, best in bests.items()):
                steps += list(bests)
                continue
        steps.append(piece)

    return steps if len(steps) != 1 else [query.strip()]


def tool_find_steps(query: str, per_step: int = TOOL_FIND_STEPS_PER_STEP, root=None,
                    roots=None, search=None, affinity=None) -> dict:
    """Найти цепочку инструментов: инструмент на каждый шаг, шаги согласованы связанностью областей.

    Args:
        query: что нужно сделать; режется на шаги — `tool_find_steps_split`; формулировки
            одного шага — через `|`.
        per_step: не больше скольких находок на шаг; у переставленного по связи шага —
            на одну больше: перенесённый пик не теснит свои находки шага из выдачи.
        root: корень clacoto; пусто — тот, где лежит этот файл.
        roots: дополнительные корни проекта — тот же смысл, что `--root` у `tool_find`.
        search: callable `(text, limit=N) -> list[dict]`; по умолчанию `tool_find`
            с переданными root/roots.
        affinity: таблица `tool_find_affinity` (тесты); по умолчанию считается по тем же
            корням и журналу — только когда шагов больше одного.

    Returns:
        dict: `steps` — список `{'text', 'variants', 'found', 'weak', 'seen', 'moved'}`:
        `found` — находки шага, первой — выбранная в цепочку; `seen` — в скольких
        формулировках она всплыла; `moved` — связанность поменяла первое место шага;
        `weak` — выдача шага слабая по `tool_find_weak` (покрытие ниже `TOOL_FIND_WEAK`
        и вес верхней находки ниже `TOOL_FIND_WEAK_WEIGHT`) либо находок нет вовсе.

    ⚠ Цепочка выбирается перебором топ-`TOOL_FIND_STEPS_CHOICE` каждого шага: на шести
    шагах это 729 сочетаний — мгновенно; к десяткам шагов перебор не масштабируется.
    """
    probe = search or (lambda text, limit: tool_find(text, limit=limit, root=root, roots=roots))

    steps = []
    for text in tool_find_steps_split(query, search=probe):
        variants = [v for v in (_tidy(p) for p in text.split(TOOL_FIND_STEPS_VARIANT)) if v] or [text]
        pool, _ = _vote(variants, probe)
        steps.append({'text': text, 'variants': variants, 'pool': pool,
                      'weak': not pool or tool_find_weak([entry['record'] for entry in pool])})

    if len(steps) > 1 and any(step['pool'] for step in steps):
        if affinity is None:
            affinity = tool_find_affinity(_affinity_roots(root, roots))
        _choose(steps, affinity)

    for step in steps:
        pool = step.pop('pool')
        # Сдвиг по связи добавляет находку, а не отнимает место в печатном списке: свои
        # топ-`per_step` шага остаются под перенесённым пиком, исходная верхняя — первое
        # «ещё». Иначе перенос выталкивал сильную свою находку шага за край выдачи.
        limit = per_step + (1 if step.get('moved') else 0)
        step['found'] = [entry['record'] for entry in pool][:limit]
        step['seen'] = pool[0]['seen'] if pool else 0
        step.setdefault('moved', False)
    return {'steps': steps}


def tool_find_steps_text(result: dict, roots=None, query: str = '', sem: bool = False) -> str:
    """Выдача по шагам тем же текстом, которым её печатает CLI: шаги, голоса, слабые места.

    Args:
        result: что вернула `tool_find_steps()`. По ходу печати дополняется данными для
            журнала поисков: у каждого шага появляется `rerank` — выбор реранкера этого шага
            (`tool_find_rerank_choice` или пусто, когда реранкер не работал), а на уровне
            цепочки — `saved_recipe` — верхняя находка рецептов (`tool_recipe_show` или пусто).
        roots: дополнительные корни проекта — для смыслового добора «по смыслу:»
            (`tool_find_semantic_hits`); пусто — добор берёт только общий слой.
        query: исходный запрос целиком — для блока хранимых рецептов сверху
            (`tool_recipe_show`); пусто — рецепты ищутся по склеенным текстам шагов.
        sem: явный зов добора на каждом шаге (`--sem`, как `--all`); по умолчанию добор
            зовётся лениво (`tool_find_semantic_needed`) — только на слабых шагах.

    Returns:
        str: блок рецептов (`tool_recipe_show`, если нашлись) и под ним заголовок
        «Цепочка из N …» с `TOOL_FIND_STEPS_CAVEAT` —
        честное предупреждение, что цепочка набросок, а не план; на шаг — строка с выбранной находкой (вес,
        метка CLI, «в K/N формулировках»), ниже — строка запуска, если у находки есть
        поле `run` (проектные корни), и «wraps: …», если находка — обёртка найденной
        функции; ещё ниже — «ещё:» на остальные; шаг слабый — «⚠ слабо — спросите
        иначе», пустой — «— не нашлось», выбор по связанности — «↺ по связи с соседними
        шагами». Под каждым шагом — блок «по смыслу:» (`tool_find_semantic_block`):
        до трёх находок эмбеддингов, которых лексическая выдача шага не показала;
        с проектными корнями блок делится половинами — своими (до трёх) и слоем (до двух).
        Зовётся добор лениво: шаг с уверенной лексикой его не греет, а вместо пропущенных
        блоков под цепочкой печатается одна строка «по смыслу — `--sem`».
            Ниже блока шага — строка реранкера «лучшее (реранкер): …» (`tool_find_rerank_text`
            по выбору `tool_find_rerank_choices`): шаги реранкуются параллельно по своему
            тексту, строка — добавка и выдачу шага не переставляет; когда реранкер выключен
            или молчит, строки нет вовсе.

    ⚠ Печать дополняет `result` данными (`rerank` у шагов, `saved_recipe` на уровне цепочки):
    журнал поисков (`tool_/tool_find_journal.py`) читает их после печати — выбор реранкера
    и рецепт зовутся один раз и уходят и в текст, и в запись. Вызывающий, которому нужен
    только текст, дополнения не замечает; вызывающий, который пишет журнал, зовёт печать
    прежде записи.
    """
    steps = result['steps']
    lines = []

    # Блок рецептов — над цепочкой: готовая цепочка под задачу целиком дороже
    # наброска из шагов. Пустая строка (нет рецептов или выключатель) — ничего не печатается.
    whole = query or ' '.join(step['text'] for step in steps)
    block, saved = tool_recipe_show(whole, roots=roots)
    if block:
        lines.append(block)
    result['saved_recipe'] = saved  # лучший рецепт — данные для журнала, печать их не показывает

    lines.append(f'Цепочка из {len(steps)} {_count_form(len(steps))}:')
    lines.append(TOOL_FIND_STEPS_CAVEAT)

    # Строка реранкера каждого шага встаёт после его блока: куда — в `marks`, чем
    # реранковать — в `rerank_items` (запрос шага — его текст, не вся задача).
    marks = []
    rerank_items = []
    lazy_skipped = False        # хотя бы один шаг ответил уверенно — под цепочкой строка про `--sem`

    for number, step in enumerate(steps, 1):
        label = ' | '.join(step.get('variants') or [step['text']])
        query_text = (step.get('variants') or [step['text']])[0]

        if not step['found']:
            lines.append(f'  {number}. «{label}» — не нашлось')
        else:
            top = step['found'][0]
            head = f"  {number}. «{label}» → {top['name']}"
            if top['kind'] == 'func':
                head += tool_catalog_cli_mark(top)
            head += f"  (вес {top.get('weight', 0.0):.1f})"
            if len(step.get('variants') or []) > 1:
                head += f"  в {step.get('seen', 0)}/{len(step['variants'])} формулировках"
            if step.get('moved'):
                head += '  ↺ по связи с соседними шагами'
            if step['weak']:
                head += '  ⚠ слабо — спросите иначе'
            lines.append(head)

            # команда запуска — когда она есть: поле `run` носят записи проектных корней,
            # у общего слоя его нет, а `python3 -m …` под каждым вторым шагом — шум.
            if top.get('run'):
                lines.append(f'       запуск: {top["run"]}')
            if top.get('wraps'):
                lines.append(f'       wraps: {top["wraps"]}')

            for extra in step['found'][1:]:
                tail = extra['where'] + (f":{extra['name']}" if extra['kind'] == 'func' else '')
                lines.append(f'       ещё: {tail}')

        # Смысловой добор — после лексической выдачи шага, не переранжируя её: блок
        # дописывает находки эмбеддингов, которых слова шага не показали. Находки
        # остаются и кандидатами строки реранкера под этим шагом. Зовётся лениво
        # (`tool_find_semantic_needed`): на уверенной лексике шага кодировщик не греется
        # вовсе — пропуск помечается одной строкой под цепочкой.
        sem_hits = []                       # пустой список — добор шагу не кандидат
        if tool_find_semantic_needed(step['found'], forced=sem):
            sem_hits = tool_find_semantic_hits(query_text,
                                               shown=[hit.get('name', '') for hit in step['found']],
                                               roots=roots)
            block = tool_find_semantic_block_text(sem_hits)
            if block:
                lines.append(block)
        else:
            lazy_skipped = True

        marks.append(len(lines))
        rerank_items.append((query_text, step.get('found') or [], sem_hits))

    # Строка реранкера — под блоком каждого шага: шаги реранкуются параллельно, выбор —
    # данные (`tool_find_rerank_choices`), его печать — `tool_find_rerank_text`; строка
    # добавка и выдачу шага не переставляет; None — под шагом выбора нет и печатать нечего.
    # Вставка с хвоста: место каждого шага в `marks` уже посчитано, вставка вперёд сдвинула бы
    # остальные. Выбор шага остаётся в `result` — его читает журнал поисков.
    choices = tool_find_rerank_choices(rerank_items)
    for step, choice in zip(steps, choices):
        step['rerank'] = choice
    for mark, line in zip(reversed(marks), reversed([tool_find_rerank_text(choice) for choice in choices])):
        if line:
            lines.insert(mark, line)

    if lazy_skipped:            # шаги, где добор не позван, — одна строка-отсылка на флаг
        hint = tool_find_semantic_hint()
        if hint:
            lines.append(hint)

    return '\n'.join(lines)


# ── детали реализации ──

def _tidy(text: str) -> str:
    """Хвосты разделителей с краёв части: пробелы, пунктуация и повисший одиночный
    союз — «, а потом» режет по «потом», и от «а» остаётся висеть одна буква на краю;
    сняв союз, снимаем и запятую, за которой он прятался."""
    text = text.strip().strip(TOOL_FIND_STEPS_PUNCT).strip()
    text = _TIDY_CONJUNCTION.sub('', text).strip()
    return text.strip(TOOL_FIND_STEPS_PUNCT).strip()


def _piece_best(piece: str, probe) -> float:
    """Лучшее покрытие находок части; 0.0 — если слов мало (не самостоятельная задача) или находок нет."""
    if _words_count(piece) < TOOL_FIND_STEPS_MIN_WORDS:
        return 0.0
    return max((r.get('coverage', 0.0) for r in probe(piece, limit=TOOL_FIND_STEPS_PROBE)),
               default=0.0)


def _piece_searchable(piece: str, best: float, whole: float) -> bool:
    """Часть ищется сама по себе: не хуже целого и либо уверенно (не ниже STRONG), либо —
    когда она начинается с действия, а не с зависимого слова, — не слабо (не ниже TOOL_FIND_WEAK).
    Уступительный хвост на «хоть/пусть» — уточнение предыдущей задачи, а не вторая задача:
    он не ищется отдельно и не режется, какой бы сильной ни выглядело его покрытие."""
    if best < whole:
        return False
    words = TOOL_FIND_STEPS_WORD.findall(piece.lower().replace('ё', 'е'))
    if words and words[0] in TOOL_FIND_STEPS_TAIL:
        return False
    if best >= TOOL_FIND_STEPS_STRONG:
        return True
    return best >= TOOL_FIND_WEAK and _starts_with_verb(piece)


def _starts_with_verb(text: str) -> bool:
    """Первое слово части — действие: инфинитив («снять …») или повелительное («проверь …»),
    но не стоп-листное слово, похожее на них концом («загрузки …», «модель …»)."""
    words = TOOL_FIND_STEPS_WORD.findall(text.lower().replace('ё', 'е'))
    if not words or words[0] in TOOL_FIND_STEPS_NOT_VERB:
        return False
    return (TOOL_FIND_STEPS_VERB.search(words[0]) is not None
            or TOOL_FIND_STEPS_IMP.search(words[0]) is not None)


def _words_count(text: str) -> int:
    """Слов из букв длиной не короче `TOOL_FIND_STEPS_MIN_WORD` (`ё` → `е`, как в поиске)."""
    return sum(1 for word in TOOL_FIND_STEPS_WORD.findall(text.lower().replace('ё', 'е'))
               if len(word) >= TOOL_FIND_STEPS_MIN_WORD)


def _vote(variants: list, probe) -> tuple:
    """Кандидаты шага голосованием формулировок; вернуть (пул по убыванию, лучшее coverage).

    Ключ порядка — сначала в скольких формулировках кандидат всплыл, потом сумма
    `1/(ранг+1)`: так на замере верный стоял в первых двух во всех 13 шагах.
    Темы документации идут после функций: шаг цепочки — инструмент, а тема с
    общими словами («отчёт», «экран») иначе занимает его место и ход выбора.
    """
    votes, seen, records = defaultdict(float), defaultdict(int), {}
    best = 0.0
    for variant in variants:
        for rank, record in enumerate(list(probe(variant, limit=TOOL_FIND_STEPS_POOL))[:TOOL_FIND_STEPS_POOL]):
            key = (record.get('where'), record.get('name'))
            votes[key] += 1 / (rank + 1)
            seen[key] += 1
            records.setdefault(key, record)
            best = max(best, record.get('coverage', 0.0))
    order = sorted(votes, key=lambda k: (records[k].get('kind') == 'topic', -seen[k], -votes[k]))
    return [{'record': records[k], 'votes': votes[k], 'seen': seen[k]} for k in order], best


def _choose(steps: list, affinity: dict) -> None:
    """Сочетание топов шагов с наибольшей суммой голосов и связанности соседей;
    одна запись не встаёт на два шага сразу; выбранное — вперёд пула."""
    options = [[e for e in step['pool'] if e['record'].get('kind') != 'topic'][:TOOL_FIND_STEPS_CHOICE]
               or step['pool'][:1] or [None] for step in steps]

    def total(combo):
        # ⚠ `seen` в счёте обязателен: порядок пула — сперва `seen`, потом голоса; без него
        # первый из одной формулировки (голос 1.0) обгонял всплывшего во всех (0.5) и
        # перебор переставлял шаг даже внутри одной области, где связанность равна
        score = sum(entry['seen'] + entry['votes'] for entry in combo if entry)
        # Проектная находка получает надбавку: связанность соседних шагов (до 1.0) не должна
        # топить её — у своего namespace своей связанности нет, а голоса у проектного
        # инструмента обычно выше при том же намерении
        score += TOOL_FIND_STEPS_PROJECT * sum(
            1 for entry in combo if entry and entry['record'].get('project'))
        for left, right in zip(combo, combo[1:]):
            if left and right:
                score += TOOL_FIND_STEPS_AFFINITY * tool_find_affinity_pair(
                    tool_find_affinity_namespace(left['record']),
                    tool_find_affinity_namespace(right['record']), affinity)
        return score

    # ⚠ Одна запись — один шаг: связанность внутри одной области максимальна (10), и без
    # этого фильтра запись соседнего шага из той же области выигрывала у сильной своей
    # находки шага и вставала на два шага сразу («отчёт простым языком» и «в PDF» — оба
    # на pdf_report_build, хотя у первого свой №1 — text_humanize).
    def distinct(combo):
        keys = [(e['record'].get('where'), e['record'].get('name')) for e in combo if e]
        return len(set(keys)) == len(keys)

    # ⚠ Все шаги могут дать одну и ту же запись (проект с одним инструментом): тогда
    # фильтр `distinct` вычёркивает все сочетания — берём первое без требования различимости
    combos = list(itertools.product(*options))
    unique = [combo for combo in combos if distinct(combo)]
    best = max(unique or combos[:1], key=total)
    for step, entry in zip(steps, best):
        if entry and step['pool'] and entry is not step['pool'][0]:
            # remove+insert(0): перенесённая встаёт в пик, исходная верхняя опускается
            # ровно на первое «ещё» — свои находки шага сдвигаются на позицию, но не
            # выбрасываются из печатного списка (живой пример: G07.2 «прогнать скрипт
            # на всех узлах» — пик deploy_precheck, а web_drive_page и ssh_fleet_run
            # остаются в «ещё»).
            step['pool'].remove(entry)
            step['pool'].insert(0, entry)
            step['moved'] = True


def _affinity_roots(root, roots) -> list:
    """Корни для связанности: проектные, если заданы, и общий слой."""
    extra = [roots] if isinstance(roots, (str, Path)) else list(roots or [])
    return [*extra, root or TOOL_CATALOG_ROOT]


def _count_form(count: int) -> str:
    """Родительный падеж счётчика: «из 1 шага», «из 3 шагов»."""
    return 'шага' if count % 10 == 1 and count % 100 != 11 else 'шагов'


def _project_probe():
    """Цепочка внутри проекта ищется поиском проекта — тот же закон, что у проектного входа.

    `.clacoto/bin/cct tool_.tool_find_steps` — общий вход: без подмены он пробует
    чистый `tool_find`, и то, что видит только местный индекс (подъём своего модуля,
    `ToolFindProject._halves`), до шага не доезжает — шаг берёт слойную функцию вместо
    проектной, которую на те же слова зовёт `.clacoto/bin/cct find`. Когда текущий
    каталог — проект с инструментами в `.clacoto` (у немигрированных — в `src`), пробы
    отдаются проектному поиску
    (`chain_probe`, без журнала: журнал цепочки ведёт `_main`). Проекта нет — None,
    пробы остаются общими.

    ⚠ Импорт внутри функции: `project_` импортирует этот модуль, встречный импорт
    на верхнем уровне был бы циклом. Сбой — не провал поиска: пробы остаются общими.
    """
    try:
        from project_.project_ import (CLACOTO_DIR, CLACOTO_LEGACY_DIR,
                                       PROJECT_LEGACY_TOOLS_DIR)
        from project_.project_tools import project_tools_find_class
        from tool_.tool_find import _auto_roots

        for src in _auto_roots():
            if Path(src).name in (CLACOTO_DIR, CLACOTO_LEGACY_DIR, PROJECT_LEGACY_TOOLS_DIR):
                return project_tools_find_class(Path(src).parent).chain_probe()
    except Exception:
        return None
    return None


def _main() -> None:
    """CLI: `python3 -m tool_.tool_find_steps «запрос» [--per-step N] [--root DIR] [--sem]`.

    Внутри проекта (авто-корень `.clacoto` виден) пробы шагов отдаются проектному
    поиску — `_project_probe`, тот же закон порядка, что у `.clacoto/bin/cct find`.
    """
    import argparse

    ap = argparse.ArgumentParser(
        description='Многошаговый запрос — цепочка инструментов: запрос режется на шаги '
                    '(«потом», «;»), у шага может быть несколько формулировок через «|».')
    ap.add_argument('query', nargs='*', help='что нужно сделать, возможно несколькими действиями')
    ap.add_argument('--per-step', type=int, default=TOOL_FIND_STEPS_PER_STEP, metavar='N',
                    help='сколько находок показывать на шаг')
    ap.add_argument('--root', action='append', default=[], metavar='DIR',
                    help='каталог проекта, чьи подкаталоги — namespace-ы; повторяемо')
    ap.add_argument('--sem', action='store_true',
                    help='звать смысловой добор на каждом шаге, а не только на слабых '
                         '(по умолчанию — только на слабых)')
    ns = ap.parse_args()

    query = ' '.join(ns.query)
    # Внутри проекта пробы — проектному поиску: подъём своего модуля доезжает до шага.
    # С явными `--root` пробы остаются общими: класс проекта про те корни ничего не знает.
    result = tool_find_steps(query, per_step=ns.per_step, roots=ns.root,
                             search=None if ns.root else _project_probe())
    print(tool_find_steps_text(result, roots=ns.root, sem=ns.sem))
    tool_find_journal_chain(query, result)  # печать уже дополнила `result` данными для журнала
    _log(result)


def _log(result: dict) -> None:
    """Каждый шаг — событие `find` журнала `tool_usage`: его видят счётчик поисков и `tool_find_grow`.

    В `shown` — что шаг действительно печатал: пик и строки «ещё:» по порядку (функция — со своим
    именем), а не только процедируемые модули в `hits`: анализу видно, что агент ВИДЕЛ, а не что
    осталось после сжатия. Запись от этого не растёт сверх печатного списка.

    ⚠ Без этого цепочка невидима журналу: `tool_find` пишет событие только из своего CLI,
    а здесь он зовётся функцией. Запись не бросает.
    """
    from tool_.tool_usage import TOOL_USAGE_HITS, tool_usage_func_key, tool_usage_key, tool_usage_log
    for step in result['steps']:
        found = step.get('found', [])
        keys = list(dict.fromkeys(k for k in (tool_usage_key(f) for f in found) if k))[:TOOL_USAGE_HITS]
        shown = [tool_usage_func_key(f) if f.get('kind') == 'func'
                 else tool_usage_key(f) or str(f.get('where') or '') for f in found]
        best = max((f.get('coverage', 0.0) for f in found), default=0.0)
        tool_usage_log('find', 'tool_find_steps', query=step['text'], hits=keys, n=len(found),
                       best=round(best, 2), weak=bool(step.get('weak')), repo=Path.cwd().name,
                       shown=[s for s in shown if s])


if __name__ == '__main__':
    _main()
