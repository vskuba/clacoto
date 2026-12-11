"""
Проектный поиск инструментов словами: общий `tool_find` плюс то, что видит только проект.

Решение Хозяина от 2026-12-02: у каждого проекта может быть свой поиск словами
(`.clacoto/bin/cct find "<что нужно>"`), он обязан включать общий `tool_find`, а не заменять его
местным ранжировщиком, и все такие поиски наследуют **один** абстрактный базовый класс,
который лежит здесь.

Зачем база. До неё каждый проект собирал механику сам: первый держал свой индекс по
докстрингам **модулей** и звал общий слой `subprocess`-ом (`python3 -m tool_.tool_find`),
а второй проект приписал бы к нему третий вариант той же склейки. Здесь общее: делегирование
`tool_find()` **в процессе** — не через подпроцесс, ранжирование остаётся одним инструментом;
заголовок `Корни поиска:` с проектными корнями; постановка сильных местных находок поверх
чужой выдачи; откат на местное ранжирование, когда общий слой не позвался; карта и разбор
аргументов. От наследника зависят два слова — где лежат его инструменты и как их зовёт
человек.

Почему у выдачи две половины. Общий слой ранжирует по докстрингам **функций**, а намерение
модуля проекта живёт в докстринге **модуля** (первая строка, та же, что в `.clacoto/bin/cct list`).
Туда `tool_find` не заглядывает, и поиск, ограниченный одним общим слоем, теряет модуль, о
котором человек и спрашивает. Поэтому поверх ранжированного списка ставятся свои находки,
которых в нём нет, — см. `local()`.

Многошаговый запрос («…, потом …») база отвечает цепочкой, как `tool_find_steps`: тот же
закон для всех входов. Свои находки участвуют в шагах на равных с общими: запись местного
индекса, которой цепочка не умеет читать (`kind`/`where`/`coverage`), база дописывает их на
лету (`_chain_hit`). Шаг, выбравший функцию общего слоя, которую проект импортирует, база
переставляет на свою обёртку — инструмент, которым проект и пользуется, — с пометкой
`wraps:` (`_wrapped`). Плоский список остаётся по флагу `--flat`.

⚠⚠ Класс написан заранее, до второго наследника: `docs/code_rules.md` §4.2 зовёт
абстракцию на третьем повторе, а здесь это **база запланированного семейства** — у каждого
проекта со своими инструментами будет свой поиск словами, наследующий этот класс, и это
решение Хозяина от 2026-12-02. Первый наследник — поисковый класс проекта автора
(`.clacoto/clacoto_/clacoto_find.py`), за ним остальные. По той же причине `code_overengineering` показывает у класса `single_impl`: в этом
репозитории у базы пока лишь тестовая подделка, а живых наследников в чужих репозиториях он
не видит. Отложить базу до приезда второго значит оставить каждый проект при его половине
склейки.

Подробности и пример подключения — `docs/tool_find.md`, раздел «Проектный поиск».
"""
import os
import sys

from abc import ABC, abstractmethod
from pathlib import Path

# Файл запускают и путём (`python3 clacoto/tool_/tool_find_project.py`). Тогда первым
# в путях лежит каталог файла, и `import tool_` находит соседний модуль вместо пакета.
if __package__ in (None, ''):
    _here = str(Path(__file__).resolve().parent)
    sys.path[:] = [item for item in sys.path if item not in ('', '.', _here)]
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
    import clacoto_path  # noqa: F401,E402  — сам раскладывает plugin/ и tools/* по пути

# ⚠ Приватные `_roots`/`_roots_line` взяты намеренно: заголовок `Корни поиска:` обязан
# быть тем же текстом, что печатает CLI общего слоя, а не его вторым вариантом (там же и
# правила: корень с нулём записей в заголовок не попадает). Печать же берётся публичными
# `tool_find_text`/`tool_find_map_text` — второй реализации формата здесь нет.
from project_.project_ import clacoto_env_value
from tool_.tool_find import (TOOL_FIND_CARD_TOP, TOOL_FIND_ENTRY, TOOL_FIND_LIMIT,
                             TOOL_FIND_WEAK, _roots, _roots_line, _run, tool_find,
                             tool_find_card, tool_find_map, tool_find_map_text,
                             tool_find_semantic_needed, tool_find_text)
from tool_.tool_catalog import TOOL_CATALOG_FLOOR
from tool_.tool_find_affinity import tool_find_wraps

# Цепочка берётся у `tool_find_steps` как есть: нарезка шагов, голосование формулировок и
# формат шагов — его; второй реализации здесь нет. Задача базы — подставить в `search`
# свой поиск (чтобы находки местных модулей участвовали в шагах) и дописать своей находке
# поля, которые цепочка читает (`_chain_record`).
from tool_.tool_find_steps import tool_find_steps, tool_find_steps_split, tool_find_steps_text
from tool_.recipe.tool_recipe_block import tool_recipe_show

# Смысловой добор («по смыслу:») — общая добавка к выдаче цепочки и плоского списка;
# корни для неё — свои и общий слой (`_roots_all`), вендоренная копия слоя отдельным
# корнем не индексируется (правило внутри `tool_find_semantic`).
from tool_.tool_find_journal import tool_find_journal_chain, tool_find_journal_flat
from tool_.tool_find_semantic import (tool_find_semantic_block_text, tool_find_semantic_hint,
                                      tool_find_semantic_hits)
from tool_.tool_find_rerank import tool_find_rerank_choice, tool_find_rerank_text

# Сколько своих находок ставить над делегированным выводом. ⚠ Мало: первое читают
# первыми, и местный индекс, поставивший десяток своих модулей, заглушил бы готовый
# инструмент из `clacoto` — то самое, против чего этот поиск и затеян.
TOOL_FIND_PROJECT_PREPEND = 3

# Порог, с которого своя находка считается сильной: два полных слова в описи модуля
# (или одно в имени) — намерение, а не шум. То же число, что держал `acme_find`.
TOOL_FIND_PROJECT_STRONG = 2.0

# Глубина дозапроса шага ради обёртки (`_wrapped`): в коротком списке обёртка со
# средним докстрингом не показывается, а связь «проект зовёт через неё» — не слово.
TOOL_FIND_PROJECT_WRAP_PROBE = 15

# Поле имени в блоке своих находок — та же таблица, что печатает `.clacoto/bin/cct list`.
TOOL_FIND_PROJECT_WIDTH = 20


class ToolFindProject(ABC):
    """Поиск инструментов одного проекта: общий слой + свои корни + свои находки.

    Наследник обязан назвать один метод — `roots()`; по желанию добавляет `local()` (что
    проект знает такого, чего общий слой не индексирует), `docs()` и `limit`. Имя входа
    общее для всех проектов (`.clacoto/bin/cct find`), поэтому `entry()` переопределять
    нечем. Ранжирование, заголовок, склейка, откат, карта и разбор аргументов — здесь,
    в наследнике их быть не должно.

    Имена методов без префикса модуля: правило §1 `code_rules.md` держит имена верхнего
    уровня, а здесь контекст уже назван классом — `ClacotoFind.roots()` из чужого
    модуля читается лучше, чем `ClacotoFind.clacoto_find_roots()`.

    Быстрое подключение — `tool_find_project_main`, свой `argparse` наследнику не нужен.

    ⚠ Общий слой зовётся в процессе, опись корней кэшируется `tool_find` на весь запуск.
    Местный же индекс (`local()`) читается на каждый вызов: долгим индексом проекта стоит
    поделиться через `functools.lru_cache` у себя.
    """

    # Сколько кандидатов показывать — он же умолчание для `--limit`.
    limit: int = TOOL_FIND_LIMIT

    # Порог и потолок местной надставки: смысл — у констант модуля.
    strong: float = TOOL_FIND_PROJECT_STRONG
    prepend: int = TOOL_FIND_PROJECT_PREPEND

    # Что было в последнем `search()`: запрос и причина молчания общего слоя (пусто —
    # слой жив). `show()` печатает по списку находок и без этого не знает, каким запросом
    # мерить слабость и стоит ли объяснять пустую выдачу.
    _ask: tuple = ('', None)

    # Лучший рецепт последнего `show()` — для журнала показов: рецепты ищет сам `show()`
    # и печать, и журнал берут один ответ (второй поиск рецепта стоил бы нового похода к
    # реранкеру), а `main()` пишет журнал после печати. Пусто — рецептов не было.
    _saved_recipe: dict | None = None

    @abstractmethod
    def roots(self) -> list:
        """Корни инструментов проекта — каталоги, чьи подкаталоги namespace-ы.

        Обычно это `<корень репозитория>/.clacoto`
        (у немигрированных — `src`). Пути уходят в `tool_find` как `--root`:
        корень репозитория сюда класть не надо, с ним в опись попадут служебные ветки.
        """

    def entry(self) -> str:
        """Как человек зовёт этот поиск: `.clacoto/bin/cct find` — имя входа общее во всех
        проектах. Нужен в подсказке и в `--map`; переопределить стоит лишь проекту,
        оставшемуся при старом `bin/<имя>`."""
        return f'{TOOL_FIND_ENTRY} find'

    def docs(self) -> list:
        """Каталоги документации проекта сверх `roots()`; по умолчанию их нет.

        Темы читаются из `<каталог>/docs/readme.md` тем же `tool_catalog`, что и код,
        поэтому каталог держите лёгким: обход заглянет и под него. Обычно здесь
        репозиторий с собственной таблицей тем, которой нет ни в `.clacoto`, ни в `clacoto`.
        """
        return []

    def local(self, query: str, limit: int) -> list[dict]:
        """Находки, которых нет в общем слое; по умолчанию их нет — поиск только общий.

        Здесь место тому, что `tool_find` не индексирует: первая строка докстринга
        модуля, реестр модулей проекта. Запись обязана нести `summary` и путь модуля —
        `where` (относительно корня, как в описи `tool_find`), абсолютный `path` или
        дот-имя `module` (`ci_.acme_ci_which`), — плюс `name` (для модуля — его файл
        без `.py`) и `score` местного ранжирования.

        ⚠ На поверхность попадают только находки с `score >= strong` и не больше
        `prepend` штук: над общим ответом читают первыми. Запись без `score` считается
        сильной — её отобрал сам проект, ранжировать её нечем.
        """
        return []

    def shadowed(self) -> list:
        """Модули общего слоя, которые проект заменил своими; по умолчанию таких нет.

        Дот-имена (`project_.project_db`): их находки из выдачи убираются. Нужно, когда
        общая основа есть, но у проекта свой инструмент того же назначения и общий у него
        не заработает (другая схема ключей, свой туннель) — иначе поиск ставит общий выше
        своего, и агент зовёт неработающий.
        """
        return []

    def search(self, query: str, limit=None) -> list[dict]:
        """Найти инструментом проекта: общий слой по своим корням, свои находки первыми.

        Args:
            query: что нужно сделать, обычными словами.
            limit: сколько кандидатов; пусто — `limit` класса.

        Returns:
            list[dict]: находки `tool_find()` по `clacoto` и корням проекта (порядок
            общий, ранжирование общее), а над ними — не больше `prepend` своих находок,
            которых в них нет; общего слоя это касается ровно в `limit` штук. Когда общий
            слой не позвался (нет `clacoto`, упал импорт), возвращаются только свои:
            поиск не обрывается, а говорит человеку в `stderr` почему.
        """
        mine, shared, failed = self._halves(query, self._cap(limit))
        self._ask = (query, failed)

        self._log(query, mine + shared)

        if failed is not None:  # печать — дело вызывающего: `show()` скажет то же в выдаче
            print(f'⚠ общий поиск не позвался ({failed}) — ищу только по своим',
                  file=sys.stderr)

        return mine + shared

    def _chain(self, query: str) -> dict | None:
        """Цепочка для многошагового запроса: `tool_find_steps` поверх поиска проекта; None, если шаг один.

        Тот же закон, что у общего слоя: `tool_find_steps_split` даёт больше одного шага —
        запрос многошаговый, и отвечать надо цепочкой, а не мешком слов, где слова одного
        шага топят другой (`tool_find_steps`). Один шаг — None: выдача остаётся обычным
        ранжированным списком, байт в байт как была.

        Пошаговый поиск — не `search()`, а `_halves` с обёрткой `_chain_hit`: цепочка зовёт
        поиск несколько раз на шаг (формулировки, проверка частей при мягкой нарезке), а
        `search()` на каждый вызов пишет запись в журнал — цепочка записала бы один запрос
        раз десять. Журнал цепочки — по событию на шаг, как делает `tool_find_steps`, его
        ведёт `main()`.

        ⚠ Общий слой, который не позвался ни на одном шаге, говорит причину один раз в
        `stderr`: цепочка, где все шаги закрыты только своим индексом, без этой строки
        выглядела бы удачным ответом.

        ⚠ Порядок кандидатов шага — тот же, что у плоской выдачи: поднятые местным
        индексом проектные записи идут первыми (на тех же словах их выбирает `search()`),
        прочие — по весу: местный модуль, подобранный одним общим словом, не должен
        первым голосом обгонять слойную функцию, у которой все слова запроса в докстринге.
        """
        failed: list[Exception] = []

        def probe(text: str, limit: int) -> list[dict]:
            mine, shared, error = self._halves(text, limit)
            if error is not None:
                failed.append(error)
            return self._chain_merged(mine, shared)

        if len(tool_find_steps_split(query, search=probe)) < 2:
            return None

        result = tool_find_steps(query, roots=self._roots_all(), search=probe)
        if failed:
            print(f'⚠ общий поиск не позвался ({failed[0]}) — в цепочке только свои находки',
                  file=sys.stderr)
        return self._wrapped(result, probe)

    def _wrapped(self, result: dict, probe) -> dict:
        """Выбор шага — обёртка проекта: тот инструмент, которым проект и пользуется.

        Если выбор шага — функция общего слоя, которую модуль проекта импортирует
        (скан импортов — `tool_find_wraps`, тот же обход, что у связанности), и этот
        модуль рядом в находках, шагом правит он, а обёрнутая функция уходит в пометку
        `wraps:`. Обёртки в находках нет — шаг дозапрашивается глубже: связь «проект
        зовёт этот слойный вызов через свою функцию» сильнее совпадения слов, и раз
        обёртка есть, шагом правит она, а не чужой адрес. В дозапросе обёртки тоже нет
        — выбор не трогаем: выдать вслепую адрес, о котором в описи не сказано ни слова,
        честнее уверенной подсказки не про то.

        Слабость шага считается до перестановки и здесь не правится: перестановка — выбор
        формулировки запуска, а не покрытие запроса.
        """
        wraps = tool_find_wraps(self._roots_all())
        for step in result['steps']:
            found = step['found']
            if not wraps or not found:
                continue
            deep: list | None = None  # дозапрос формулировки шага — один на шаг
            for hit in found:
                if hit['kind'] != 'func' or 'run' in hit:  # тема, своя или уже проектная
                    continue
                where = TOOL_CATALOG_FLOOR.sub('', hit['where'])  # импорт этажей не знает
                way = wraps.get((where, hit.get('name', ''))) or wraps.get((where, '*'))
                if not way:
                    continue
                alt = next((a for a in found if a['where'] == way and a is not hit), None)
                if alt is None:
                    if deep is None:
                        deep = probe(step['text'], TOOL_FIND_PROJECT_WRAP_PROBE)
                    # обёртка — и своя находка модуля (её `kind` — не `func`), и слойная
                    # запись того же модуля; из функций модуля сперва та, что повторяет
                    # слово обёрнутого имени (`rabbit_scan` ← `rabbitmq_fleet_scan`), —
                    # так называет себя обёртка; прочий сосед по модулю берётся на худой конец
                    cands = [c for c in deep if c.get('where') == way]
                    alt = next((c for c in cands if _name_words(c, hit)), None) or \
                        (cands[0] if cands else None)
                if alt:
                    alt['wraps'] = f"{hit['where']}:{hit['name']}"
                    if alt is not found[0]:
                        step['found'] = [alt] + [x for x in found if x is not alt]
                    break
        return result

    def _chain_text(self, result: dict, query: str = '', sem: bool = False) -> str:
        """Выдача цепочки: тот же `tool_find_steps_text`, плюс строка корней и упоминание `--flat`.

        Формат шагов — один, общий со слоем (`tool_find_steps_text`, он же дописывает
        под шагом блок «по смыслу:» — лениво, `sem` — явный зов — и блок рецептов сверху),
        здесь только шапка корней как в `show()` и подсказка под цепочкой: без неё
        человек, которому нужен обычный список, не узнает, что он всё ещё есть.
        """
        return '\n\n'.join([
            _roots_line(_roots(self._roots_all())[0]),
            tool_find_steps_text(result, roots=self._roots_all(), query=query, sem=sem),
            f'Одним ранжированным списком — `{self.entry()} --flat`; там слова соседних '
            'шагов смешивают ранжирование.'])

    def _chain_merged(self, mine: list[dict], shared: list[dict]) -> list[dict]:
        """Кандидаты шага в том же порядке, что у плоской выдачи: поднятые — первыми.

        Плоская выдача ставит записи проекта, поднятые местным индексом, над общим
        списком (`_halves`); цепочка обязана держать тот же порядок — на тех же словах
        шаг должен выбирать то же, что и запрос вне цепочки, а не видеть проектный
        инструмент только в «ещё». Не поднятными идут общим строем по весу: у местных
        находок весом служит местный счёт, не слойный, и одним общим словом они не
        должны теснить функцию, у которой весь запрос в докстринге.
        """
        lifted = [self._chain_hit(hit) for hit in mine if 'kind' in hit]
        rest = ([self._chain_hit(hit) for hit in mine if 'kind' not in hit]
                + [self._chain_hit(hit) for hit in shared])
        return lifted + sorted(rest, key=lambda hit: -float(hit.get('weight') or 0.0))

    def chain_probe(self):
        """Пошаговый поиск цепочки без журнала: тот же `_halves`, тот же закон порядка.

        Нужен, чтобы цепочка искалась по проектному закону и за пределами `main()`:
        `.clacoto/bin/cct tool_.tool_find_steps` зовёт пробы этим поиском — иначе шагом
        правил бы чистый общий `tool_find`, и подъём местного индекса не доезжал бы
        до шага, живя только в плоском списке.
        """
        def probe(text: str, limit: int) -> list[dict]:
            mine, shared, _ = self._halves(text, limit)
            return self._chain_merged(mine, shared)

        return probe

    def _chain_hit(self, hit: dict) -> dict:
        """Своя находка — записью цепочки; запись общего слоя (`kind` есть) возвращается как есть.

        Строку шага и признак слабости цепочка строит по полям `kind`/`where`/`coverage`,
        которых у записей местного индекса нет: без `kind` формат шага падает, а шаг,
        закрытый сильным местным модулем, считался бы слабым (в `local()` на поверхность
        попадают только находки с `score >= strong`). Покрытие — своё, если источник его
        посчитал (`coverage` в записи есть), иначе полное: выдуманная единица склеивала
        цепочку на мягких разделителях — целый запрос выглядел закрытым целиком, и части
        не были бы «не хуже целого».
        Копия, а не правка на месте: `show()` различает свои и общие по отсутствию `kind`,
        подменять его в выдаче нельзя.
        """
        if 'kind' in hit:
            return hit

        record = {**hit, 'kind': 'module', 'where': _hit_path(hit, self._roots_all()),
                  'coverage': float(hit.get('coverage', 1.0)),
                  'weight': _score(hit, self.strong)}
        raw = hit.get('path') or hit.get('where') or ''
        if raw and record['where'].endswith('.py'):
            # та же строка запуска, что печатает плоский список: шаг, выбравший обёртку,
            # обязан показать, её звать (`_run` сам решает, `bin/…` или `python3 -m …`).
            for base in self._roots_all():
                if str(base) and Path(base).resolve() in Path(raw).resolve().parents:
                    record['run'] = _run(Path(base), record['where'], self._runner())
                    break
        return record

    def _runner(self) -> str:
        """Чем звать найденный модуль: первое слово `entry()`, если это путь к программе."""
        words = (self.entry() or '').split()
        return words[0] if words and '/' in words[0] else ''

    def _log(self, query: str, hits: list[dict]) -> None:
        """Запись поиска в журнал статистики (`tool_usage`): запрос и верхние находки-модули.

        Проект журнала — `CLACOTO_NAME` (его пишет диспетчер `project_tools_main`), а
        без него — имя входа: у старого `bin/cai` подписью оставалось `cai`.
        """
        from tool_.tool_usage import (TOOL_USAGE_HITS, TOOL_USAGE_PROJECT_ENV,
                                      tool_usage_key, tool_usage_log)
        keys = list(dict.fromkeys(key for key in (tool_usage_key(hit) for hit in hits) if key))[:TOOL_USAGE_HITS]
        # Качество — по общему слою: у своих находок `coverage` нет; сильная своя — уже не слабо.
        best = max((hit.get('coverage', 0.0) for hit in hits if 'kind' in hit), default=0.0)
        own = any('kind' not in hit for hit in hits)
        tool_usage_log('find', clacoto_env_value(TOOL_USAGE_PROJECT_ENV)
                       or os.path.basename(self.entry().split()[0]), query=query,
                       hits=keys, n=len(hits), best=round(best, 2),
                       weak=best < TOOL_FIND_WEAK and not own)

    def show(self, hits: list[dict], full: bool = True) -> str:
        """Выдача найденного текстом — тем же форматом, что печатает CLI `tool_find`.

        Свои находки отличаются от записей `tool_find()` отсутствием `kind`: только они
        и печатаются блоком «местный индекс добавляет первыми», остальное — делегированный
        список, слово в слово общий формат. Запрос и причину молчания общего слоя строка
        берёт из последнего `search()`: `show()` видит только список.

        Args:
            hits: то, что вернул `search()` (или его часть — выдача строится по списку).
            full: делегированный список общим текстом целиком; `full=False` — короткая
                карточка верхних (`tool_find_card`), как печатает CLI без `--all`. Свои
                находки карточка не трогает: их блок и так по строке на находку.

        Returns:
            str: заголовок `Корни поиска: …` (свои корни первыми, общий слой последним),
            ниже — блок хранимых рецептов (если нашлись, `tool_recipe_show`), ниже —
            блок своих находок, ниже — ранжированный список `tool_find`. Слабый
            запрос, как в общем слое, кончается честным предупреждением и картой
            namespace-ов и тем. По пути запоминает верхний рецепт в `_saved_recipe`.
        """
        query, failed = self._ask
        mine = [hit for hit in hits if 'kind' not in hit]
        shared = [hit for hit in hits if 'kind' in hit]
        blocks = [_roots_line(_roots(self._roots_all())[0])]

        # Рецепты — над ранжированным списком: корни и свои, и общий слой, чтобы
        # цепочка проекта находилась раньше цепочки общего слоя при равной мере. Верхняя
        # находка остаётся в `_saved_recipe` — журнал показов (`main`) берёт её оттуда.
        recipe_block, self._saved_recipe = tool_recipe_show(query, roots=self._roots_all())
        if recipe_block:
            blocks.append(recipe_block)

        if mine or failed is not None:  # о причине молчать нельзя: список выглядит полным
            blocks.append(_local_block(mine, failed))
        if shared:
            blocks.append(tool_find_text(shared) if full
                          else tool_find_card(shared,
                                              top=min(self.limit, TOOL_FIND_CARD_TOP)))

        # Когда общий слой не позвался, причина уже названа блоком выше, а покрытие
        # мерить нечем: свои находки ранжированы местным индексом, не `coverage`.
        if failed is None:
            best = max((hit.get('coverage', 0.0) for hit in shared), default=0.0)
            if best < TOOL_FIND_WEAK:
                chart = tool_find_map(roots=self._roots_all(), warn=False)
                blocks.append(self._weak_note(query, best) + '\n\n'
                              + tool_find_map_text(chart))

        return '\n\n'.join(blocks)

    def main(self, argv=None) -> None:
        """CLI: `<entry> «намерение» [--limit N] [--map] [--flat] [--all] [--sem]` — слова и флаги разбирает база.

        Точка входа проекта: в `.clacoto/bin/cct find` достаточно
        `tool_find_project_main(ClacotoFind)`.
        Без слов подсказка уходит в `stderr` кодом 2 — так поиск не притворяется удавшимся
        списком.

        Многошаговый запрос («…, потом …», «…; …») отвечает цепочкой шагов, как
        `tool_find_steps`: каждый шаг ищется своим запросом и слова соседних шагов его
        не топят. `--flat` — один ранжированный список, как было до цепочек; плоский
        список показывает короткой карточкой, `--all` — целиком. После
        выдачи каждого шага (и плоской выдачи) дописывается блок «по смыслу:» — сперва
        до трёх находок своего дерева проекта, затем до двух слойных, которых слова не
        показали (`tool_find_semantic_block`; выключается `TOOL_FIND_SEMANTIC=0`). Зовётся
        блок лениво (`tool_find_semantic_needed`): на уверенной лексике — вместо блока одна
        строка «по смыслу — `--sem`», а `--sem` (как и `--all`) зовёт добор всегда. Ниже блока —
        строка реранкера «лучшее (реранкер): …» (`tool_find_rerank_text` по выбору
        `tool_find_rerank_choice`): какое имя из уже найденных лучше всего подходит запросу;
        добавка, порядок выдачи не переставляет, выключается `TOOL_FIND_RERANK=0` или когда
        реранкер недоступен. Каждый показанный поиск пишется в журнал
        `~/.cache/claude_recipe_show/recipes.jsonl` (`tool_/tool_find_journal.py`) — оттуда
        его читает хук `claude_hook_recipe_show`; запись молчит при сбое и при
        `TOOL_USAGE_OFF=1`.
        """
        import argparse

        ap = argparse.ArgumentParser(
            prog=self.entry(),
            description='Найти инструмент проекта и общего слоя по намерению, '
                        'сказанному словами.')
        ap.add_argument('query', nargs='*', help='что нужно сделать, обычными словами')
        ap.add_argument('--limit', type=int, default=self.limit,
                        help='сколько кандидатов показать (в плоском списке)')
        ap.add_argument('--map', action='store_true',
                        help='не искать, а показать карту namespace-ов и тем')
        ap.add_argument('--flat', action='store_true',
                        help='ответить один ранжированный список, не резать запрос на шаги')
        ap.add_argument('--all', action='store_true',
                        help='показать весь список находок, а не короткую карточку '
                             'верхних (по умолчанию — карточка)')
        ap.add_argument('--sem', action='store_true',
                        help='звать смысловой добор, даже когда лексика ответила уверенно '
                             '(по умолчанию добор зовётся только на слабой выдаче)')
        ns = ap.parse_args(argv)

        if ns.map:
            print(tool_find_map_text(tool_find_map(roots=self._roots_all())))
            return

        if not ns.query:
            print(f'usage: {self.entry()} "<что нужно>"   '
                  f'(карта тем — {self.entry()} --map)', file=sys.stderr)
            raise SystemExit(2)

        query = ' '.join(ns.query)

        if not ns.flat:
            chain = self._chain(query)
            if chain is not None:
                print(self._chain_text(chain, query, sem=ns.all or ns.sem))
                # Журнал — по событию на шаг, как у `tool_find_steps`: единым запросом
                # цепочка не искалась, а целым запросом в журнале она выглядела бы
                # неудачным поиском. Двойной записи нет: проб цепочки `_halves` не пишет.
                for step in chain['steps']:
                    self._log(step['text'], step['found'])
                tool_find_journal_chain(query, chain)  # печать дополнила цепочку данными для журнала
                return

        found = self.search(query, limit=ns.limit)
        print(self.show(found, full=ns.all))

        # Смысловой добор — после плоской выдачи, не переранжируя её: свои находки
        # проекта и общий слой уже в списке, блок дописывает находки эмбеддингов,
        # которых слова не показали (корни — свои и общий слой, `_roots_all`).
        # Находки добора — ещё и кандидаты строки реранкера под выдачей. Зовётся лениво
        # (`tool_find_semantic_needed`): на уверенной лексике кодировщик не греется —
        # вместо блока одна строка со ссылкой на флаг (`--sem`, как и `--all`).
        sem_hits = []
        if tool_find_semantic_needed(found, forced=ns.all or ns.sem):
            sem_hits = tool_find_semantic_hits(query, shown=[hit.get('name', '') for hit in found],
                                               roots=self._roots_all())
            block = tool_find_semantic_block_text(sem_hits)
            if block:
                print()
                print(block)
        else:
            hint = tool_find_semantic_hint()
            if hint:
                print(hint)

        # Строка реранкера — добавка под выдачей: лексический порядок не трогает, говорит
        # лишь какое имя из уже найденных лучше всего подходит запросу; когда реранкер
        # выключен или молчит, строки нет вовсе (`tool_find_rerank_text` по выбору
        # `tool_find_rerank_choice`). Тот же выбор уходит в журнал поиска: реранкер зовётся
        # один раз на запрос, рецепт — тот, что напечатала `show()`.
        choice = tool_find_rerank_choice(query, found, sem_hits)
        rerank_line = tool_find_rerank_text(choice)
        if rerank_line:
            print(rerank_line)

        tool_find_journal_flat(query, found, rerank=choice, saved_recipe=self._saved_recipe)

    def _halves(self, query: str, cap: int) -> tuple[list[dict], list[dict], Exception | None]:
        """Две половины выдачи: свои находки (свои — в смысле «не видимые общим слоем») и общие.

        Живой общий слой решает, что показывать первыми: свои находки остаются своими,
        только пока их нет в его списке. Когда слой не позвался, `shared` пуст, `mine` —
        весь местный ответ до `cap` (делить его на «сильные» нечего, конкурента нет), а
        причину говорит вызывающий: `search()` — в `stderr`, `show()` — блоком над выдачей.

        ⚠ Местный индекс читается и при живом общем слое: только так видно, какие свои
        модули остались невидимыми.
        """
        roots = self._roots_all()

        try:
            shared = tool_find(query, limit=cap, roots=roots)
            failed = None
        except Exception as exc:  # слой может быть недоступен вовсе: чужой venv, битый импорт
            shared, failed = [], exc

        hidden = {name.replace('.', '/') + '.py' for name in self.shadowed()}
        shared = [hit for hit in shared if _hit_key(hit, roots) not in hidden]

        hits = self.local(query, cap)

        if failed is not None:
            return hits[:cap], shared, failed

        mine = [hit for hit in hits if _score(hit, self.strong) >= self.strong]
        fresh = _unseen(mine, shared, roots)
        # Сильная своя находка, чей модуль общий слой тоже показал, уходит как дубль — но его
        # запись в общем списке может стоять внизу: опись ранжирует функции, а намерение модуля
        # живёт в его докстринге. Её поднимаем наверх общего списка, иначе лучший кандидат
        # оказывался 10-м из 15 (найдено пробой `tool_usage_probe`, 2026-12-02).
        # Порядок верха — по местному счёту: своя находка или поднятая общая запись её модуля.
        top = []
        for hit in mine:
            if any(hit is f for f in fresh):
                top.append(hit)
                continue
            path = _hit_key(hit, roots)
            lifted = next((h for h in shared if _hit_key(h, roots) == path
                           and not any(h is t for t in top)), None)
            if lifted is not None:
                top.append(lifted)
        top = top[:self.prepend]
        return top, [hit for hit in shared if not any(hit is t for t in top)], None

    def _roots_all(self) -> list:
        """Корни поиска: инструменты проекта, потом его документация; общий слой добавит `tool_find`."""
        return [*self.roots(), *self.docs()]

    def _cap(self, limit) -> int:
        """Сколько кандидатов искать: переданное `limit` или `limit` класса."""
        return self.limit if limit is None else limit

    def _weak_note(self, query: str, best: float) -> str:
        """Честное «не нашлось»: вместо выдуманной выдачи — подсказка и карта ниже."""
        about = f' «{query}»' if query else ''
        return (f'⚠ Запрос{about} покрыт слабо (качество совпадений {best:.0%}) — '
                'выдаче выше верить не стоит: слова совпали обрывками, а не целиком.\n'
                '  Возьмите namespace или тему с карты ниже и спросите ещё раз теми '
                f'словами, которыми описан модуль; полный список — `{self.entry()} --map`.')


def tool_find_project_main(cls: type, argv=None) -> None:
    """Подключить вход проекта в три строки: собрать класс и разобрать `argv`.

    Проектный файл поиска:

        class ClacotoFind(ToolFindProject):
            def roots(self): return [Path(__file__).resolve().parents[4] / '.clacoto']
            def local(self, query, limit): return project_find_local(query, limit=limit)

        if __name__ == '__main__':
            tool_find_project_main(ClacotoFind)

    Ровно то же делает `.clacoto/bin/cct find`, и то же удобно
    `python3 -m clacoto_.clacoto_find`: разбор аргументов, выдача и код возврата —
    в базе, здесь только класс.

    Args:
        cls: наследник `ToolFindProject` — класс, не экземпляр.
        argv: аргументы; пусто — `sys.argv[1:]`, как у `argparse`.
    """
    cls().main(argv)


def _score(hit: dict, strong: float) -> float:
    """Вес своей находки; у записи без поля он взят равным порогу: её отобрал сам проект."""
    return float(hit.get('score', strong))


def _name_words(hit: dict, wrapped: dict) -> bool:
    """Имя кандидата повторяет слово обёрнутого имени: обёртку зовут так же, что она зовёт."""
    mine = {*str(hit.get('name') or '').split('_')} - {''}
    theirs = {*str(wrapped.get('name') or '').split('_')} - {''}
    return bool(mine & theirs)


def _hit_key(hit: dict, roots) -> str:
    """Путь находки для сравнения: без этажей слоя — `shadowed()` и импорты их не знают."""
    return TOOL_CATALOG_FLOOR.sub('', _hit_path(hit, roots))


def _hit_path(hit: dict, roots) -> str:
    """Путь модуля находки относительно корня: `where` общего слоя или `path`/`module` своего."""
    raw = str(hit.get('where') or hit.get('path') or '')
    if not raw and hit.get('module'):  # дот-имя из индекса модулей: `ci_.acme_ci_which`
        raw = str(hit['module']).replace('.', '/') + '.py'
    if not raw:
        return ''

    way = Path(raw)
    if not way.is_absolute():
        return way.as_posix()

    for base in roots:
        try:
            return way.resolve().relative_to(Path(base).resolve()).as_posix()
        except ValueError:
            continue

    return way.as_posix()


def _unseen(hits: list[dict], shared: list[dict], roots) -> list[dict]:
    """Свои находки, которых нет в делегированном выводе; дедупликация по `путь:имя`.

    Общая находка полнее — за ней вся опись, — поэтому своя запись уходит, если общий
    слой показал **тот же модуль** (находка про модуль: имя совпадает с файлом или
    пустое) либо **ту же функцию** (находка про функцию). Иначе местный индекс
    повторял бы то, что человек уже видит ниже, и называл это своим.
    """
    pairs = {(_hit_key(hit, roots), hit.get('name', '')) for hit in shared}
    modules = {path for path, _ in pairs}

    out = []
    for hit in hits:
        path, name = _hit_key(hit, roots), hit.get('name', '')
        about_module = not name or name == Path(path).stem
        if (path, name) in pairs or (about_module and path in modules):
            continue
        out.append(hit)

    return out


def _local_block(hits: list[dict], failed: Exception | None) -> str:
    """Блок своих находок над общим списком: та же таблица, что у `.clacoto/bin/cct list`.

    Пустой список с причиной — случай отдельный: мёртвый общий слой и молчаливый местный
    индекс. Блок остаётся одной строкой причины, чтобы пустая выдача не выглядела удачным
    ответом.
    """
    if failed is not None:
        why = f'⚠ общий поиск не позвался ({failed}) — ниже только местный индекс:'
    else:
        why = '⚠ общий поиск не видит докстрингов модулей — местный индекс добавляет первыми:'

    lines = [why]
    lines += [f"  {hit.get('name', ''):<{TOOL_FIND_PROJECT_WIDTH}} "
              f"{hit.get('summary') or '⚠ докстринг пуст'}" for hit in hits]

    if not hits and failed is not None:
        lines.append('  (местный индекс тоже молчит — искать нечем)')

    return '\n'.join(lines)


if __name__ == '__main__':
    # База одна не запускается: корней у неё нет, они у класса проекта.
    print('ToolFindProject — база, ищи класс проекта (`tool_find_project_main(ClacotoFind)`); '
          'поиск без проекта — `python3 -m tool_.tool_find`', file=sys.stderr)
    raise SystemExit(2)
