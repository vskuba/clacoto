"""
Tool chain for a multi-step query: each step is searched separately, steps are coordinated by areas.

`tool_find` answers a question with a ranked list; a person asks several at once: "make the report
in plain language, then in PDF, then send it to the client in WhatsApp". A word-bag smears the
ranking — words of neighbouring steps drown the right ones (a step's own tool may not surface at
all). Here the query is cut into steps ("then", "→", "->", ";", "and also" — always; "after",
"next", "following" — only at a part boundary), and each gets its own search.

Two refinements, both measured on three chains of 13 steps with a known answer:

* **Wordings via `|`**: `drop the officialese | plain human text; in PDF | …`.
  Each is searched separately, a step's candidates are decided by voting: first in how many
  wordings it surfaced, then the sum `1/(rank+1)`; documentation topics — after functions. First
  the right one 9/13 → 11/13, in the first two — 11/13 → 13/13. The rank sum without the wording
  count came out worse in the prototype — the key order is not accidental.
* **Area affinity** (`tool_find_affinity`): from each step's top the combination is chosen where
  neighbouring steps come from the more closely related namespace. Made for the "wrong area"
  error. ⚠ On the measurement it has not shown a benefit yet: both remaining errors are inside
  one area, and the cross-area one ("phone screenshot" called not from its own area) is already
  fixed by the voting. It did not worsen a single step; proof of benefit — on a larger set.

Stored recipes (`tool_/recipe/`) are searched BEFORE the step cut and printed as a separate block
on top: a ready chain for the task — an answer, a chain of steps — a draft.
Recipe staleness is kept by the liveness check at show time: a dead step is marked, not hidden.

    python3 -m tool_.tool_find_steps "report in plain language, then in PDF, then send in WhatsApp"
    python3 -m tool_.tool_find_steps "wake the screen | turn on the phone screen; take a screenshot | screen shot of the device"

⚠ Affinity does not tell apart tools of **one** area (`ssh_put` against `ssh_x`) — they share
neighbours. Against that — the wordings and two findings per step: in the first two the right one
stood in all 13 steps of the measurement.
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
    import clacoto_path  # noqa: F401,E402  — сам раскладывает hooks/, scripts/ и tools/* по пути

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
TOOL_FIND_STEPS_CAVEAT = ('  ⚠ The chain is approximate, not binding: steps are cut by the query words, '
                          'a step tool is the closest match, not necessarily the best one. Read the docstring '
                          'and the "more:" lines; if not right — search the step on its own.')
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
    """Split the query into steps: "do A, then B" — two separate questions for the search.

    Hard separators ("потом", "then", "and then", "→", "->", ";", "заодно", "попутно";
    case does not matter, whole words only) always cut. "Затем", "далее" and "после" — only at a
    part boundary: at the start of the query, after a comma or semicolon, or in the turns "after
    this", "after which", "and after". Soft ones (comma, the conjunction "и" / "and") cut only
    when each resulting part is searched confidently: no fewer than two significant words and the
    best `coverage` no lower than `TOOL_FIND_STEPS_STRONG`, no worse than the best of the whole
    piece — otherwise the parts stay glued. Exception: a part starting with a verb (infinitive) is
    a task of its own, not a dependent word of someone else's phrase; it is enough with the
    coverage of `TOOL_FIND_WEAK`, also no worse than the whole. "Enter the stage dashboard, find
    the transaction by uuid, take a screenshot for the report" — three actions and three steps;
    "the build and model loading process" — the second part "loading…" is not a verb, the cut is
    glued (W34).

    Args:
        query: what to do, possibly several actions in one line.
        search: callable `(text, limit=N) -> list[dict]` for the soft check;
            default `tool_find`.

    Returns:
        list[str]: steps in the query order; no steps — the list with the original query.
        A step's wordings (`a | b`) stay inside the step as a string.

    ⚠ "images and video" stays one step: one word per part — these are the words of one query,
    not two tasks; apart they are searched worse than together.

    ⚠ "check the logs after the rollout" stays one step: inside the part "after" is a word
    modifier ("logs — after what?"), not an order of actions; a cut on it produced a junk step
    "rollout".

    ⚠ A step with wordings (`|`) is not cut by soft separators: a comma inside a wording — its
    own words, steps in such a query are separated by `;` or "потом".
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
    """Find a tool chain: one tool per step, steps coordinated by the affinity of areas.

    Args:
        query: what to do; cut into steps — `tool_find_steps_split`; a step's wordings —
            via `|`.
        per_step: no more than how many findings per step; a step moved by affinity gets one
            more: the moved peak does not push the step's own findings out of the output.
        root: clacoto root; empty — the one where this file lies.
        roots: extra project roots — the same meaning as `--root` in `tool_find`.
        search: callable `(text, limit=N) -> list[dict]`; default `tool_find` with the
            passed root/roots.
        affinity: `tool_find_affinity` table (tests); by default computed from the same roots
            and journal — only when there is more than one step.

    Returns:
        dict: `steps` — the list of `{'text', 'variants', 'found', 'weak', 'seen', 'moved'}`:
        `found` — the step's findings, the first one chosen for the chain; `seen` — in how many
        wordings it surfaced; `moved` — affinity changed the step's first place; `weak` — the
        step's output is weak by `tool_find_weak` (coverage below `TOOL_FIND_WEAK` and the top
        finding's weight below `TOOL_FIND_WEAK_WEIGHT`) or there are no findings at all.

    ⚠ The chain is chosen by brute force over the top-`TOOL_FIND_STEPS_CHOICE` of each step: on
    six steps that is 729 combinations — instant; towards dozens of steps the brute force does
    not scale.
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
    """The step-by-step output in the same text the CLI prints: steps, votes, weak places.

    Args:
        result: what `tool_find_steps()` returned. Along the way of printing it is enriched with
            data for the search journal: every step gains `rerank` — the reranker's choice for
            this step (`tool_find_rerank_choice` or empty when the reranker did not work), and at
            the chain level — `saved_recipe` — the top recipe finding (`tool_recipe_show` or empty).
        roots: extra project roots — for the semantic top-up "by meaning:" block
            (`tool_find_semantic_hits`); empty — the top-up takes only the shared layer.
        query: the original query as a whole — for the stored-recipes block on top
            (`tool_recipe_show`); empty — the recipes are searched by the glued step texts.
        sem: an explicit call of the top-up on every step (`--sem`, like `--all`); by default the
            top-up is called lazily (`tool_find_semantic_needed`) — weak steps only.

    Returns:
        str: the recipes block (`tool_recipe_show`, if any found) and under it the header
        "Chain of N steps:" with `TOOL_FIND_STEPS_CAVEAT` — an honest warning that the chain is a
        sketch, not a plan; per step — a line with the chosen finding (weight, CLI mark, "in K/N
        wordings"), below — a run line when the finding has a `run` field (project roots), and
        "wraps: …" when the finding wraps a found function; further below — "more:" lines for the
        rest; a weak step — "⚠ weak — ask differently", an empty one — "— nothing found", a choice
        by affinity — "↺ by affinity with neighbouring steps". Under each step — the "by meaning:"
        block (`tool_find_semantic_block`): up to three embedding findings the step's lexical output
        did not show; with project roots the block splits in halves — local (up to three) and layer
        (up to two). The top-up is called lazily: a step with confident lexicon does not warm the
        encoder, and instead of the skipped blocks one line "by meaning — `--sem`" is printed under
        the chain.
            Below the step block — the reranker line "best (reranker): …" (`tool_find_rerank_text`
            from the `tool_find_rerank_choices` choice): the steps are reranked in parallel by their
            own text, the line is an addition and does not reorder the step's output; when the
            reranker is off or silent, there is no line at all.

    ⚠ Printing enriches `result` with data (`rerank` on the steps, `saved_recipe` at the chain
    level): the search journal (`tool_/tool_find_journal.py`) reads them after printing — the
    reranker choice and the recipe are called once and go both to the text and to the record. A
    caller that needs only the text does not notice the enrichment; a caller that writes the journal
    calls printing before recording.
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

    lines.append(f'Chain of {len(steps)} {_count_form(len(steps))}:')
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
            lines.append(f'  {number}. "{label}" — nothing found')
        else:
            top = step['found'][0]
            head = f"  {number}. \"{label}\" → {top['name']}"
            if top['kind'] == 'func':
                head += tool_catalog_cli_mark(top)
            head += f"  (weight {top.get('weight', 0.0):.1f})"
            if len(step.get('variants') or []) > 1:
                head += f"  in {step.get('seen', 0)}/{len(step['variants'])} wordings"
            if step.get('moved'):
                head += '  ↺ by affinity with neighbouring steps'
            if step['weak']:
                head += '  ⚠ weak — ask differently'
            lines.append(head)

            # команда запуска — когда она есть: поле `run` носят записи проектных корней,
            # у общего слоя его нет, а `python3 -m …` под каждым вторым шагом — шум.
            if top.get('run'):
                lines.append(f'       run: {top["run"]}')
            if top.get('wraps'):
                lines.append(f'       wraps: {top["wraps"]}')

            for extra in step['found'][1:]:
                tail = extra['where'] + (f":{extra['name']}" if extra['kind'] == 'func' else '')
                lines.append(f'       more: {tail}')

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
    """Separator tails at the part edges: spaces, punctuation and a dangling lone
    conjunction — ", а потом" is cut at "потом", and "а" is left dangling as one letter
    at the edge; removing the conjunction, we also remove the comma it hid behind."""
    text = text.strip().strip(TOOL_FIND_STEPS_PUNCT).strip()
    text = _TIDY_CONJUNCTION.sub('', text).strip()
    return text.strip(TOOL_FIND_STEPS_PUNCT).strip()


def _piece_best(piece: str, probe) -> float:
    """Best coverage of the part's findings; 0.0 — if there are few words (not a task of its own) or no findings."""
    if _words_count(piece) < TOOL_FIND_STEPS_MIN_WORDS:
        return 0.0
    return max((r.get('coverage', 0.0) for r in probe(piece, limit=TOOL_FIND_STEPS_PROBE)),
               default=0.0)


def _piece_searchable(piece: str, best: float, whole: float) -> bool:
    """The part is searched on its own: no worse than the whole and either confident (not below
    STRONG) or — when it starts with an action rather than a dependent word — not weak (not below
    TOOL_FIND_WEAK). The concessive tail on "хоть/пусть" is a refinement of the previous task, not
    a second task: it is not searched separately and not cut, however strong its coverage looks."""
    if best < whole:
        return False
    words = TOOL_FIND_STEPS_WORD.findall(piece.lower().replace('ё', 'е'))
    if words and words[0] in TOOL_FIND_STEPS_TAIL:
        return False
    if best >= TOOL_FIND_STEPS_STRONG:
        return True
    return best >= TOOL_FIND_WEAK and _starts_with_verb(piece)


def _starts_with_verb(text: str) -> bool:
    """The first word of the part is an action: an infinitive ("снять …") or imperative
    ("проверь …"), but not a stop-list word that resembles them by its ending ("загрузки …", "модель …")."""
    words = TOOL_FIND_STEPS_WORD.findall(text.lower().replace('ё', 'е'))
    if not words or words[0] in TOOL_FIND_STEPS_NOT_VERB:
        return False
    return (TOOL_FIND_STEPS_VERB.search(words[0]) is not None
            or TOOL_FIND_STEPS_IMP.search(words[0]) is not None)


def _words_count(text: str) -> int:
    """Words of letters no shorter than `TOOL_FIND_STEPS_MIN_WORD` (`ё` → `е`, as in search)."""
    return sum(1 for word in TOOL_FIND_STEPS_WORD.findall(text.lower().replace('ё', 'е'))
               if len(word) >= TOOL_FIND_STEPS_MIN_WORD)


def _vote(variants: list, probe) -> tuple:
    """The step's candidates by wording vote; return (pool in decreasing order, best coverage).

    The order key — first in how many wordings the candidate surfaced, then the sum of
    `1/(rank+1)`: that is how on the measurement the right one stood in the first two in all 13 steps.
    Documentation topics go after functions: a chain step is a tool, and a topic with common words
    ("отчёт", "экран") would otherwise take its place and steer the choice.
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
    """The combination of step tops with the greatest sum of votes and neighbour affinity;
    one record does not stand for two steps at once; the chosen — to the front of the pool."""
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
    """Roots for the affinity: project ones if given, plus the shared layer."""
    extra = [roots] if isinstance(roots, (str, Path)) else list(roots or [])
    return [*extra, root or TOOL_CATALOG_ROOT]


def _count_form(count: int) -> str:
    """Plural of the step counter for the chain header: "1 step", "2 steps"."""
    return 'step' if count == 1 else 'steps'


def _project_probe():
    """A chain inside a project is searched by the project search — the same law as the project entry.

    `cct tool_.tool_find_steps` is the shared entry: without the substitution it probes the plain
    `tool_find`, and what only the local index sees (the lifting of its own module,
    `ToolFindProject._halves`) does not reach the step — the step takes a layer function instead of
    the project one that `cct find` calls on the same words. When the current directory is a project
    with tools in `.clacoto` (in the unmigrated ones — in `src`), the probes are given to the
    project search (`chain_probe`, without a journal: the chain journal is kept by `_main`). No
    project — None, the probes stay shared.

    ⚠ Import inside the function: `project_` imports this module, a reverse import at the top level
    would be a cycle. A failure is not a search failure: the probes stay shared.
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
    """CLI: `python3 -m tool_.tool_find_steps "query" [--per-step N] [--root DIR] [--sem]`.

    Inside a project (the auto-root `.clacoto` is visible) the step probes are given to the
    project search — `_project_probe`, the same order law as `cct find`.
    """
    import argparse

    ap = argparse.ArgumentParser(
        description='A multi-step query — a tool chain: the query is cut into steps '
                    '("then", ";"), a step may have several wordings via "|".')
    ap.add_argument('query', nargs='*', help='what to do, possibly several actions')
    ap.add_argument('--per-step', type=int, default=TOOL_FIND_STEPS_PER_STEP, metavar='N',
                    help='how many findings to show per step')
    ap.add_argument('--root', action='append', default=[], metavar='DIR',
                    help='project directory whose subdirectories are namespaces; repeatable')
    ap.add_argument('--sem', action='store_true',
                    help='call the semantic top-up on every step, not only on weak ones '
                         '(default — weak ones only)')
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
    """Every step — a `find` event of the `tool_usage` journal: the search counter and `tool_find_grow` see it.

    `shown` holds what the step actually printed: the peak and the "more:" lines in order (a
    function — with its own name), not only the passable modules in `hits`: the analysis sees what
    the agent SAW, not what survived the compression. The record does not grow beyond the printed list.

    ⚠ Without this the chain is invisible to the journal: `tool_find` writes the event only from its
    own CLI, and here it is called as a function. The write never throws.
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
