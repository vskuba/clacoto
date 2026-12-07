"""Строка реранкера для `tool_find`: «лучшее (реранкер): …» под шагом или плоским ответом.

Лексический порядок `tool_find` не переранжируется — это контракт выдачи (раздел 6.3
`docs/tool_find.md`). Реранкер — **добавка**: у шага (или плоского запроса) уже есть
кандидаты — лексическая выдача и смысловой блок; они сливаются в список (лексика —
верхние `TOOL_FIND_RERANK_LEX_TOP`, дубли по имени отбрасываются), отдаются реранкеру
(`ai_llm_rerank`, запрос — текст шага, не всей задачи), и под ответом печатается одна
строка:

    лучшее (реранкер): tool_/tool_find_x.py:foo  (оценка 0.93)

Если лучшее совпало с первой строкой лексической выдачи, строка помечается
`= совпадает с первой строкой` — реранкер подтверждает выбор, а не заменяет его.

Замер цепочного бенчмарка (32 DEV-строки): точность цепочки 72% → 88% при пошаговом
реранке (S1: запрос = текст шага, кандидаты = лексика ∪ смысл). Цепочный реранк одной
строкой (28%) и контекст всей задачи (78%) проигшали — не используются. Медиана
реранк-вызова ~270 мс; шаги цепочки реранкуются параллельно (пул потоков), поэтому
добавка к латентности цепочки — около одного вызова, а не сумма по шагам.

Мягко: нет `LLM_RERANK_API_URL` или сервис лежит — `ai_llm_rerank` отвечает `None`,
строка не печатается; оценка ниже `TOOL_FIND_RERANK_MIN_SCORE` — шум, строка не
печатается; любой сбой — строка молча пропускается (не больше одной отладочной строки
в stderr). Выключается `TOOL_FIND_RERANK=0`.
"""
import os
import sys
from concurrent.futures import ThreadPoolExecutor

# Клиент реранкера тянет httpx (и через logging_ тоже), а `tool_find` импортируют хуки Claude Code
# системным python3, где httpx нет: застава выкладки (`tool_instead` → `tool_find`) падала
# ModuleNotFoundError на каждом Bash (2026-12-07). Нет клиента — реранкер выключен, как
# при пустом `LLM_RERANK_API_URL`; поиск работает без строки реранкера.
try:
    from ai.ai_llm_rerank import ai_llm_rerank, ai_llm_rerank_enabled
except ImportError:                                     # интерпретатор без httpx
    def ai_llm_rerank(query, texts, top_n=None):        # noqa: ARG001 — подпись клиента
        return None

    def ai_llm_rerank_enabled() -> bool:
        return False

# Выключатель строки реранкера: '0' — строка не печатается и реранкер не вызывается.
TOOL_FIND_RERANK_ENV = 'TOOL_FIND_RERANK'

# Сколько верхних лексических находок идут в кандидаты (бенч S1: лексика — верхние 10).
TOOL_FIND_RERANK_LEX_TOP = 10

# Оценка ниже — шум: строка не печатается, чтобы реранкер не подсказывал случайное.
TOOL_FIND_RERANK_MIN_SCORE = 0.2

# Текст строки реранкера, когда лучшая оценка ниже порога: кандидата не выбрал.
TOOL_FIND_RERANK_NONE = 'нет подходящего инструмента'

# Сколько шагов цепочки реранкуются одновременно: добавка к латентности — один вызов.
TOOL_FIND_RERANK_WORKERS = 8


def tool_find_rerank_enabled() -> bool:
    """Строка реранкера разрешена: выключатель не задан и сервис реранкера доступен.

    Выключатель `TOOL_FIND_RERANK=0` гасит строку полностью — ни вызова, ни печати;
    без `LLM_RERANK_API_URL` (или при лежащем сервисе) реранкер молча выключен сам.
    """
    if str(os.environ.get(TOOL_FIND_RERANK_ENV, '1')).strip() == '0':
        return False
    return ai_llm_rerank_enabled()


def tool_find_rerank_candidates(lexical_hits, semantic_hits=()) -> list[dict]:
    """Кандидаты реранкера: верхние `TOOL_FIND_RERANK_LEX_TOP` лексики ∪ смысловые находки.

    Дубли по имени отбрасываются (смысловой блок часто показывает то, что уже стоит в
    лексической выдаче); порядок сохраняется — лексика первыми, смысловые дописываются.
    """
    out, seen = [], set()
    for record in list(lexical_hits)[:TOOL_FIND_RERANK_LEX_TOP] + list(semantic_hits):
        key = record.get('name') or record.get('where') or ''
        if not key or key in seen:
            continue
        seen.add(key)
        out.append(record)
    return out


def tool_find_rerank_doc(record: dict) -> str:
    """Документ кандидата для реранкера — тот же формат, что в цепочном бенчмарке.

    «Квалифицированное имя + первая строка докстринга + фразы „Ищут словами:“» —
    так реранкер видит и адрес, и смысл, и слова, которыми инструмент ищут.
    """
    name = record.get('name') or ''
    where = record.get('where') or ''
    parts = [f'{where}:{name}' if where else name]
    summary = (record.get('summary') or '').strip()
    if summary:
        parts.append(summary)
    search = (record.get('search') or '').strip()
    if search:
        parts.append('Ищут словами: ' + search)
    return '. '.join(parts)


def tool_find_rerank_best(query: str, lexical_hits, semantic_hits=(),
                          limit: int = 1) -> list[tuple[dict, float]]:
    """Лучшие кандидаты под текст шага: `(запись, оценка)`, лучший первым.

    Args:
        query: текст шага (не всей задачи) — под него реранкер оценивает кандидатов.
        lexical_hits: лексическая выдача шага — верхние `TOOL_FIND_RERANK_LEX_TOP` идут
            в кандидаты первыми.
        semantic_hits: смысловые находки блока «по смыслу:» — дописываются к лексике.
        limit: сколько лучших вернуть.

    Returns:
        list[tuple[dict, float]]: пары (запись, оценка) по убыванию оценки; пустой
        список, когда строка выключена, кандидатов нет, реранкер ответил `None` или
        пусто — печать решает вызывающий.
    """
    if not tool_find_rerank_enabled():
        return []
    candidates = tool_find_rerank_candidates(lexical_hits, semantic_hits)
    if not candidates:
        return []
    scored = ai_llm_rerank(query, [tool_find_rerank_doc(record) for record in candidates],
                           top_n=limit)
    if not scored:  # None — сервис недоступен; [] — реранкер не верил ни одному
        return []
    return [(candidates[index], score) for index, score in scored[:limit]]


def tool_find_rerank_line(query: str, lexical_hits, semantic_hits=()) -> str:
    """Печатная строка «лучшее (реранкер): …» под выдачей шага; пустая — не печатать.

    Оценка ниже `TOOL_FIND_RERANK_MIN_SCORE` — строка «нет подходящего инструмента» с лучшей
    оценкой (реранкер не верит ни одному кандидату); если лучшее совпало с
    первой строкой лексической выдачи, строка помечается `= совпадает с первой строкой`.
    Любой сбой — строка молча пропускается, одна отладочная строка в stderr.
    """
    try:
        best = tool_find_rerank_best(query, lexical_hits, semantic_hits, limit=1)
    except Exception as exc:    # строка — добавка; сбой реранкера не трогает выдачу
        print(f'tool_find: строка реранкера пропущена: {exc}', file=sys.stderr)
        return ''
    if not best:
        return ''
    record, score = best[0]
    if score < TOOL_FIND_RERANK_MIN_SCORE:
        # Реранкер отработал, но не поверил ни одному кандидату: это тоже ответ — нужного
        # инструмента среди кандидатов, скорее всего, нет (2026-12-07, по просьбе Хозяина).
        return f'  лучшее (реранкер): {TOOL_FIND_RERANK_NONE}  (лучшая оценка {score:.2f})'
    where = record.get('where') or ''
    head = f'{where}:{record.get("name", "")}' if where else record.get('name', '')
    line = f'  лучшее (реранкер): {head}  (оценка {score:.2f})'
    first = next((hit for hit in lexical_hits or []), None)
    if first is not None and first.get('name') == record.get('name'):
        line += '  = совпадает с первой строкой'
    return line


def tool_find_rerank_lines(items) -> list[str]:
    """Строки реранкера по элементам `(запрос, лексические находки, смысловые находки)`.

    Шаги цепочки реранкуются параллельно (пул потоков): добавка к латентности цепочки —
    около одного вызова реранкера, а не сумма по шагам. Длина ответа равна длине входа;
    пустая строка — строка для этого шага не печатается.
    """
    items = list(items)
    if not items or not tool_find_rerank_enabled():
        return [''] * len(items)

    def line_for(item):
        query, lexical, semantic = item
        return tool_find_rerank_line(query, lexical, semantic)

    if len(items) == 1:
        return [line_for(items[0])]
    with ThreadPoolExecutor(max_workers=min(TOOL_FIND_RERANK_WORKERS, len(items))) as pool:
        return list(pool.map(line_for, items))