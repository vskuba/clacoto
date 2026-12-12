"""
Поиск рецептов: лексический и смысловой кандидаты, порядок — реранкером или RRF.

Кандидаты — объединение двух списков (дубликаты по `id` сняты) из личной папки
`.recipe/` текущего проекта:

* **лексика** — покрытие слов запроса в задаче, формулировках и текстах шагов тем же
  токенизатором, родством и синонимами, что и `tool_find` (`_tokens`, `_kinship`,
  `_expand`): рецепт ищет словами, а не эмбеддингами;
* **смысл** — cosine-близость запроса к задаче+формулировкам рецепта через тот же
  энкодер `bge-m3` и npz-кэш векторов, что и `tool_find_semantic`; энкодер внедряется
  аргументом — тесты не тянут ONNX.

Порядок двух ветвей:

* реранкер включён (`ai_llm_rerank_enabled`) — каждый рецепт ранжируется вызовом
  `ai_llm_rerank(query, texts)`, текст рецепта — «Задача: …. Шаги: … (fn); …»; ниже
  порога `TOOL_RECIPE_RERANK_MIN` рецепт не проходит;
* реранкера нет (выключен, недоступен, упал) — честный откат: RRF-слияние двух
  списков (`1/(60+ранг)`), в выдачу берутся рецепты, попавшие хотя бы в топ-5 одного
  из списков; в заголовке блока это видно — «рецепты (без реранкера):».

Любой сбой ветви не роняет поиск: лексика работает без numpy, смысл — без энкодера,
реранкер — без сети; блок рецепта при полном молчании печатается пустым.

    hits = tool_recipe_hits('сделать скриншот страницы и отправить в телеграм')
"""
import hashlib
import os
import sys
from pathlib import Path

# Файл запускают и путём (`python3 clacoto/tool_/recipe/tool_recipe_search.py`): тогда
# первым в путях лежит каталог файла, и `import tool_` находит соседний модуль вместо пакета.
if __package__ in (None, ''):
    _here = str(Path(__file__).resolve().parent)
    sys.path[:] = [item for item in sys.path if item not in ('', '.', _here)]
    sys.path.insert(0, str(Path(__file__).resolve().parents[4]))
    import clacoto_path  # noqa: F401,E402  — сам раскладывает hooks/, scripts/ и tools/* по пути

from tool_.tool_find import _expand, _kinship, _roots, _tokens
from tool_.recipe.tool_recipe_live import tool_recipe_live
from tool_.recipe.tool_recipe_store import (
    TOOL_RECIPE_FILE_EXT,
    tool_recipe_dir,
    tool_recipe_load,
)

TOOL_RECIPE_ENV = 'TOOL_RECIPE'              # выключатель блока рецептов: `TOOL_RECIPE=0` — тишина
TOOL_RECIPE_TOP = 3                          # рецептов в блоке: сверху — три самых верных
TOOL_RECIPE_LIST_TOP = 5                     # проход в RRF: рецепт должен быть в топ-5 своего списка
TOOL_RECIPE_RRF_K = 60                       # константа классического RRF: сглаживает ранги
TOOL_RECIPE_RERANK_MIN = 0.2                 # оценка реранкера, ниже которой рецепт не проходит
TOOL_RECIPE_SEMANTIC_MIN = 0.20              # порог cosine смыслового списка (как у «по смыслу»)
TOOL_RECIPE_SEMANTIC_BATCH = 32              # текстов на один вызов энкодера
TOOL_RECIPE_SEMANTIC_CACHE = Path.home() / '.cache' / 'tool_recipe' / 'recipes.npz'


def tool_recipe_enabled() -> bool:
    """Показывать ли блок рецептов: `TOOL_RECIPE=0` выключает, всё остальное — включает.

    Выключатель молчит в stderr и в выдаче: рецепт — надстройка над `tool_find`, и
    у человека, который просит без неё, не должно оставаться следов в выводе.
    """
    return os.environ.get(TOOL_RECIPE_ENV, '1').strip() != '0'


def tool_recipe_hits(query: str, roots=None, limit: int = TOOL_RECIPE_TOP,
                     encoder=None, rerank=None, use_rerank=None) -> list[dict]:
    """Рецепты под запрос: список `{…рецепт, score, via, lists}`, лучший первый.

    Args:
        query: задача человеческими словами.
        roots: корни поиска как у `tool_find` — нужны только живости шагов; где лежат
            рецепты они не решает: читается папка `.recipe/` текущего проекта.
        limit: сколько рецептов вернуть.
        encoder: энкодер `(texts) -> vectors` для смыслового списка; пусто — общий `bge-m3`.
        rerank: вызов реранкера `(query, texts) -> [(index, score)] | None`; пусто — общий.
        use_rerank: ветвь порядка; пусто — решается `ai_llm_rerank_enabled()` на месте.

    Returns:
        list[dict]: рецепты с проставленными `_root`/`_area` (от живости — с `dead` у
        шагов), `score` (оценка реранкера или RRF-балл), `via` (`'rerank'` или `'rrf'`)
        и `lists` — в каких списках кандидат. Пустой список — рецептов под запрос нет,
        блок выключен (`TOOL_RECIPE=0`) или в папке `.recipe/` проекта нет ни одного
        файла: тогда выходим сразу, ничего не читаем и не грузим — пустого случая
        не касается ни секунды.
    """
    if not tool_recipe_enabled():  # выключатель гасит и поиск, не только печать
        return []
    if not _tool_recipe_has_data():
        return []  # рецептов у проекта нет — выходим сразу: ничего не читаем, модель не грузим
    bases, _ = _roots(roots)
    recipes = [tool_recipe_live(recipe, roots=[base['base'] for base in bases])
               for recipe in tool_recipe_load()]
    if not recipes:
        return []

    lexical = _lexical_rank(query, recipes)
    semantic = _semantic_rank(query, recipes, encoder)

    if use_rerank is None:
        use_rerank = _tool_recipe_rerank_available()
    if use_rerank:
        hits = _tool_recipe_rerank_rank(query, recipes, lexical, semantic,
                                        rerank or _tool_recipe_rerank_call(), limit)
        if hits is not None:
            return hits
        # реранкер выключен сервисом (None) — честный откат на RRF, без молчаливой правки

    return _tool_recipe_rrf_rank(recipes, lexical, semantic, limit)


# ── детали реализации ──

def _tool_recipe_has_data() -> bool:
    """Есть ли хоть один файл рецептов (`*.jsonl`) в папке `.recipe/` текущего проекта.

    Проверка дешёвая (список одной папки), а выход из пустого случая — до чтения и до
    энкодера: блок не платит ни секунды там, где показывать нечего.
    """
    folder = tool_recipe_dir()
    return folder.is_dir() and any(folder.glob('*' + TOOL_RECIPE_FILE_EXT))


def _lexical_rank(query: str, recipes: list[dict]) -> list[tuple[dict, float]]:
    """Лексический список: рецепты, покрытые словами запроса, по убыванию покрытия.

    Покрытие — среднее лучшее родство каждого слова запроса с словами рецепта
    (те же `_tokens`/`_kinship`/`_expand`, что и у `tool_find`): слово без единого
    совпадения стоит ноль, рецепт с нулём в список не попадает.
    """
    wanted = _tokens(query)
    if not wanted:
        return []

    ranked = []
    for recipe in recipes:
        tokens = _tokens(_lexical_text(recipe))
        if not tokens:
            continue
        total = 0.0
        for want in wanted:
            best = max(_kinship(want, token) for token in tokens)
            if best <= 0.0:  # синоним запроса может покрыть слово лучше самого слова
                best = max((_kinship(extra, token)
                            for extra in _expand(want) for token in tokens), default=0.0)
            total += best
        if total > 0.0:
            ranked.append((recipe, total / len(wanted)))
    return sorted(ranked, key=lambda pair: -pair[1])


def _semantic_rank(query: str, recipes: list[dict], encoder=None) -> list[tuple[dict, float]]:
    """Смысловой список: близость запроса к задаче+формулировкам рецепта, по убыванию.

    Векторы рецептов берутся из npz-кэша (энкодер дорогой — кэш окупается со второго
    запуска), вектор запроса считается заново: запрос уникален, кэшировать нечего.
    Любой сбой (нет numpy, нет энкодера, кэш не читается) — пустой список: RRF живёт
    и на одной лексике, а блок рецепта не обязан нести эмбеддинги ценой простоя.
    """
    try:
        import numpy as np

        encode = encoder or _semantic_encoder()
        if encode is None:
            return []

        texts = [_semantic_text(recipe) for recipe in recipes]
        vectors = _semantic_vectors(np, texts, encode)
        if vectors is None:
            return []

        query_vector = np.asarray(encode([query])[0], dtype=float)
        norms = np.linalg.norm(vectors, axis=1) * np.linalg.norm(query_vector)
        norms = np.where(norms == 0, 1.0, norms)  # пустой рецепт — нулевой вектор, не падение
        sims = (vectors @ query_vector) / norms
        ranked = [(recipe, float(sim)) for recipe, sim in zip(recipes, sims)
                  if sim >= TOOL_RECIPE_SEMANTIC_MIN]
        return sorted(ranked, key=lambda pair: -pair[1])
    except Exception:
        return []


def _tool_recipe_rerank_rank(query, recipes, lexical, semantic, rerank, limit):
    """Порядок реранкером: `None` — реранкер недоступен (откат на RRF), иначе список.

    Текст рецепта для реранкера — задача и шаги одной строкой: реранкер меряет запрос
    против целого рецепта, а не против отдельной функции, и формулировка «Задача: ….
    Шаги: …» даёт ему целиком то, что обещает рецепт.
    """
    if rerank is None:
        return None
    scored = rerank(query, [_rerank_text(recipe) for recipe in recipes])
    if scored is None:
        return None

    hits = []
    for index, score in sorted(scored, key=lambda pair: -pair[1]):
        if score < TOOL_RECIPE_RERANK_MIN or not 0 <= index < len(recipes):
            continue
        recipe = recipes[index]
        hits.append({**recipe, 'score': float(score), 'via': 'rerank',
                     'lists': _lists_of(recipe, lexical, semantic)})
        if len(hits) >= limit:
            break
    return hits


def _tool_recipe_rrf_rank(recipes, lexical, semantic, limit):
    """RRF-слияние списков: балл `1/(60+ранг)` из каждого списка, допуск — топ-5 любого.

    RRF выбирает рецепт по консенсусу двух мерок, а не по одной: слово и смысл могут
    расходиться, и рецепт, верный в обоих списках, должен обогнать рецепт, верный
    только в одном. В выдачу берутся рецепты, попавшие хотя бы в топ-`LIST_TOP` своего
    списка: хвост lists — шум, который не должен занимать место в блоке.
    """
    fused: dict[str, dict] = {}
    for name, ranked in (('лексика', lexical), ('смысл', semantic)):
        for rank, (recipe, _score) in enumerate(ranked, 1):
            row = fused.setdefault(recipe['id'], {'recipe': recipe, 'score': 0.0,
                                                  'best': {}, 'lists': []})
            row['score'] += 1.0 / (TOOL_RECIPE_RRF_K + rank)
            row['best'][name] = rank
            row['lists'].append(name)

    picked = [row for row in fused.values()
              if any(rank <= TOOL_RECIPE_LIST_TOP for rank in row['best'].values())]
    picked.sort(key=lambda row: -row['score'])

    hits = []
    for row in picked[:limit]:
        recipe = row['recipe']
        hits.append({**recipe, 'score': row['score'], 'via': 'rrf',
                     'lists': list(dict.fromkeys(row['lists']))})
    return hits


def _semantic_vectors(np, texts: list[str], encode) -> 'np.ndarray | None':
    """Матрица векторов рецептов: кэш npz по хэшу текста, недостающие — энкодером.

    Кэш пишется только когда были новые тексты: рецепт изменился — дописался, не
    изменился — файл не тронут. Чтение и запись кэша не обязаны успехом: упавшая
    запись не должна лишать находок, следующий запуск допишет.
    """
    path = TOOL_RECIPE_SEMANTIC_CACHE
    cache: dict[str, 'object'] = {}
    try:
        if path.is_file():
            with np.load(path, allow_pickle=False) as stored:
                cache = {key: np.asarray(stored[key], dtype=float) for key in stored.files}
    except Exception:
        cache = {}

    missing = [text for text in texts
               if _vector_key(text) not in cache]
    if missing:
        try:
            for start in range(0, len(missing), TOOL_RECIPE_SEMANTIC_BATCH):
                batch = missing[start:start + TOOL_RECIPE_SEMANTIC_BATCH]
                for text, vector in zip(batch, encode(batch)):
                    cache[_vector_key(text)] = np.asarray(vector, dtype=float)
        except Exception:
            pass  # энкодер упал на части — что успели, то и посчитаем; остальное — пустота

    try:
        rows = [cache[_vector_key(text)] for text in texts]
        if not rows:
            return None
        matrix = np.vstack(rows)
        if missing:
            path.parent.mkdir(parents=True, exist_ok=True)
            np.savez(path, **{key: vector for key, vector in cache.items()})
        return matrix
    except Exception:
        return None


def _semantic_encoder():
    """Энкодер общего слоя (`bge-m3`) или `None`: рецепт не обязан иметь эмбеддинги.

    Импорт отложен и мягкий: `tool_find_semantic` тянет ONNX и токенизатор, а рецепт
    работает и без них — лексика и RRF не требуют ничего сверх stdlib.
    """
    try:
        from tool_.tool_find_semantic import _semantic_encoder as shared
        return shared()
    except Exception:
        return None


def _tool_recipe_rerank_available() -> bool:
    """Включён ли реранкер: тот же вопрос, что и у `ai_llm_rerank_enabled`, но без падения.

    Ответ `False` при любом сбое импорта — ветка RRF тогда единственная, и это не
    ошибка: реранкер в recipes — надстройка, а не зависимость.
    """
    try:
        from ai.ai_llm_rerank import ai_llm_rerank_enabled
        return bool(ai_llm_rerank_enabled())
    except Exception:
        return False


def _tool_recipe_rerank_call():
    """Вызов реранкера общего слоя или `None`: выключен/недоступен — откат на RRF."""
    try:
        from ai.ai_llm_rerank import ai_llm_rerank
        return ai_llm_rerank
    except Exception:
        return None


def _lexical_text(recipe: dict) -> str:
    """Текст рецепта для лексики: задача, формулировки, тексты шагов и их функции."""
    parts = [recipe.get('task', ''), *recipe.get('phrases', [])]
    parts += [f"{step.get('text', '')} {step.get('fn', '')}"
              for step in recipe.get('steps', [])]
    return ' '.join(part for part in parts if part)


def _semantic_text(recipe: dict) -> str:
    """Текст рецепта для смысла: задача и формулировки — как их энкодерит `bge-m3`."""
    return ' '.join([recipe.get('task', ''), *recipe.get('phrases', [])])


def _rerank_text(recipe: dict) -> str:
    """Текст рецепта для реранкера: задача и шаги одной строкой, функция в скобках."""
    steps = '; '.join(f"{step.get('text', '')} ({step.get('fn', '')})"
                      for step in recipe.get('steps', []))
    return f"Задача: {recipe.get('task', '')}. Шаги: {steps}."


def _lists_of(recipe: dict, lexical: list, semantic: list) -> list[str]:
    """В каких списках кандидат: `['лексика', 'смысл']` — для подписи в блоке."""
    lists = []
    if any(item[0]['id'] == recipe['id'] for item in lexical):
        lists.append('лексика')
    if any(item[0]['id'] == recipe['id'] for item in semantic):
        lists.append('смысл')
    return lists


def _vector_key(text: str) -> str:
    """Ключ кэша векторов: sha1 текста — изменение текста меняет ключ, кэш свеж сам."""
    return hashlib.sha1(text.encode('utf-8')).hexdigest()