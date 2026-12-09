"""
Журнал поисков: каждый живой поиск дописывает строку, хук показывает сессии новые.

Хук `PostToolUse` раньше угадывал по stdout Bash, что нашёл поиск: разбор чужого текста
хрупок (формат выдачи меняется — разбор молчит мимо) и зависит от того, уцелел ли вывод
в ленте. Здесь поиск сам оставляет запись — данные, а не текст: запрос, вид поиска
(цепочка шагов или плоская выдача), шаги с выбором инструмента (первая находка лексики,
выбор реранкера и его оценка, сдвиг по связи с соседями) и лучший сохранённый рецепт.
Хук читает журнал, показывает сессии новые строки и двигает курсор сессии — показ
одноразовый: повторный показ того же поиска хук не делает.

    ~/.cache/claude_recipe_show/recipes.jsonl     # записи поисков (дописываются, 0600)
    ~/.cache/claude_recipe_show/cursor-<сессия>   # время последнего показа (пишет хук)

Запись не бросает и не держит ход поиска: любой сбой — молча. `TOOL_USAGE_OFF=1` гасит
запись вовсе (тот же выключатель, что у журнала `tool_usage`). Пишут только текстовые входы
поиска (`tool_find`, `tool_find_steps`, `ToolFindProject.main`) — библиотечные вызовы,
гейты и бенчи журнал не плодят. Шаг, которому реранкер не поверил ни одному кандидату
(`reranker_none`), дописывается ещё и в реестр промахов (`tool_missing`, `docs/tool_find.md` §6.7).

    from tool_.tool_find_journal import tool_find_journal_flat
    tool_find_journal_flat('снять скриншот страницы', hits, rerank=choice, saved_recipe=top)
"""
import json
import os
import time
from pathlib import Path

from tool_.tool_usage import tool_usage_session_id

# Каталог журнала показов: записи и курсоры сессий — в одном месте, как и журнал `tool_usage`.
TOOL_FIND_JOURNAL_DIR = Path.home() / '.cache' / 'claude_recipe_show'
# Файл записей: дописываемый JSONL, по строке на поиск; путь меняется `TOOL_FIND_JOURNAL_FILE`.
TOOL_FIND_JOURNAL_FILE = TOOL_FIND_JOURNAL_DIR / 'recipes.jsonl'
# Выключатель записи — тот же, что у журнала `tool_usage`: один переключатель на обе записи.
TOOL_FIND_JOURNAL_OFF_ENV = 'TOOL_USAGE_OFF'
# Путь журнала из окружения: тесты и тот, кто держит журнал в своём месте.
TOOL_FIND_JOURNAL_FILE_ENV = 'TOOL_FIND_JOURNAL_FILE'
# Вид поиска: цепочка шагов (`tool_find_steps`) или плоская выдача под один запрос — от вида
# зависит, как хук рисует строку показа.
TOOL_FIND_JOURNAL_KIND_CHAIN = 'chain'
TOOL_FIND_JOURNAL_KIND_FLAT = 'flat'
# Знаков после запятой в оценках: журнал читают глазами, лишние — шум. Время записи — полное:
# курсор хука сравнивает его с временем показа, округление потеряло бы запись в тот же миг.
TOOL_FIND_JOURNAL_ROUND = 3


def tool_find_journal_add(query: str, kind: str, steps: list, saved_recipe=None, path=None) -> bool:
    """Дописать одну запись поиска в журнал; никогда не бросает.

    Args:
        query: запрос человека — то, что он спросил; у цепочки запрос целиком, у плоского
            поиска — тот же запрос (он же текст единственного шага).
        kind: `TOOL_FIND_JOURNAL_KIND_CHAIN` или `TOOL_FIND_JOURNAL_KIND_FLAT` — вид поиска.
        steps: шаги поиска — список словарей; из каждого берутся семь полей выбора
            (`text`, `lexical`, `lexical_score`, `reranker`, `reranker_score`, `reranker_none`,
            `affinity_moved`), лишнее отбрасывается, отсутствующее — пусто. Пустой список
            — запись всё равно пишется: поиск был, выдачи не было.
        saved_recipe: лучший сохранённый рецепт — словарь с `title` (и `similarity`) или пусто.
        path: файл журнала; пусто — `TOOL_FIND_JOURNAL_FILE` из окружения или умолчание.

    Returns:
        bool: True — записано; False — выключено (`TOOL_USAGE_OFF=1`, либо идёт pytest без
        явного пути и без пути в окружении) или записать не вышло.

    ⚠ Реранкер здесь не зовётся: вызывающий передаёт уже сделанный выбор, запись не имеет
    права стоить похода к сервису (`tool_find_rerank_choice`). Поля имени — `None`, а не
    пустая строка: в записи нет выбора — это null, а не имя без букв.
    """
    if os.environ.get(TOOL_FIND_JOURNAL_OFF_ENV) == '1':
        return False
    target = _target(path)
    if target is None:
        return False  # под pytest без явного пути домашний журнал не пишется
    record = {'t': time.time(), 'session': tool_usage_session_id(),
              'cwd': os.getcwd(), 'kind': kind, 'query': str(query or ''),
              'steps': [_step_of(step) for step in (steps or [])],
              'saved_recipe': _saved_of(saved_recipe)}
    if not _write(target, record):
        return False
    if any(step['reranker_none'] for step in record['steps']):
        _missing_note(record)                        # промах живёт и в реестре промахов
    return True


def tool_find_journal_chain(query: str, result: dict, path=None) -> bool:
    """Записать цепочку поиска: шаги `tool_find_steps` с выбором реранкера и рецепт.

    Args:
        query: запрос целиком — заголовок показа человека.
        result: что вернула `tool_find_steps()` после печати `tool_find_steps_text()`: шаг —
            `{'text', 'found', 'moved', 'rerank'}`, где `rerank` — выбор `tool_find_rerank_choice`
            (или пусто, когда реранкер не работал), а `result['saved_recipe']` — верхняя
            находка рецептов (или пусто).
        path: файл журнала; пусто — умолчание.

    Returns:
        bool: True — записано (см. `tool_find_journal_add`).
    """
    result = result if isinstance(result, dict) else {}
    return tool_find_journal_add(query, TOOL_FIND_JOURNAL_KIND_CHAIN,
                                 [_chain_step(step) for step in result.get('steps') or []],
                                 saved_recipe=result.get('saved_recipe'), path=path)


def tool_find_journal_flat(query: str, hits, rerank=None, saved_recipe=None, path=None) -> bool:
    """Записать плоский поиск: одна выдача под запрос, без шагов цепочки.

    Args:
        query: запрос человека — он же текст единственного шага записи.
        hits: находки плоской выдачи `tool_find` (первая — выбранная); пусто — выдачи не было.
        rerank: выбор реранкера того же запроса — `tool_find_rerank_choice` или пусто.
        saved_recipe: лучший сохранённый рецепт — словарь с `title` (и `similarity`) или пусто.
        path: файл журнала; пусто — умолчание.

    Returns:
        bool: True — записано (см. `tool_find_journal_add`).
    """
    return tool_find_journal_add(query, TOOL_FIND_JOURNAL_KIND_FLAT,
                                 [_flat_step(query, hits, rerank)],
                                 saved_recipe=saved_recipe, path=path)


def tool_find_journal_load(path=None, session: str = '', since: float = 0.0) -> list:
    """Записи журнала по порядку дописывания; битые строки мимо, `session` и `since` — фильтры.

    Args:
        path: файл журнала; пусто — `TOOL_FIND_JOURNAL_FILE` из окружения или умолчание.
        session: номер сессии; пусто — записи всех сессий.
        since: время последней показанной записи; записи не старше неё (включительно) — мимо.

    Returns:
        list: записи словарями; нет файла или файл не читается — пустой список. Журнал — чужой
        файл: строка может быть мусором, мусор пропускается, а не роняет чтение. Под pytest без
        явного пути — пустой список: домашний журнал в тестах не читается и не пишется.
    """
    target = _target(path)
    if target is None:
        return []
    try:
        rows = target.read_text(encoding='utf-8').splitlines()
    except OSError:
        return []

    records = []

    for row in rows:
        try:
            record = json.loads(row)
        except ValueError:
            continue
        if not isinstance(record, dict):
            continue
        if session and record.get('session') != session:
            continue
        try:
            if float(record.get('t') or 0.0) <= since:
                continue
        except (TypeError, ValueError):
            continue
        records.append(record)

    return records


# ── детали реализации ──

def _target(path):
    """Файл журнала: явный путь, иначе `TOOL_FIND_JOURNAL_FILE` из окружения, иначе умолчание.

    None — под pytest без явного пути и без пути в окружении: тесты не пишут в домашний
    `~/.cache` (то же правило, что у `tool_usage_log`).
    """
    if path:
        return Path(path)
    override = os.environ.get(TOOL_FIND_JOURNAL_FILE_ENV)
    if override:
        return Path(override)
    if 'PYTEST_CURRENT_TEST' in os.environ:
        return None
    return TOOL_FIND_JOURNAL_FILE


def _write(target: Path, record: dict) -> bool:
    """Дописать строку записи в журнал: каталог создаётся, файл — 0600; сбой — False, без выброса."""
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(target, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
        with os.fdopen(fd, 'a', encoding='utf-8') as out:
            out.write(json.dumps(record, ensure_ascii=False) + '\n')
        return True
    except (OSError, TypeError, ValueError):
        return False


def _missing_note(record: dict) -> None:
    """Промахи записи в реестр `tool_missing`: гость журнала, любой его сбой — молчание.

    Реестр сам решает, куда писать и читать ли транскрипт; здесь только факт промаха.
    `tool_missing_add` не бросает, но и эта подстраховка на месте: журнал не теряет
    свою запись из-за чужой поломки.
    """
    try:
        from tool_.tool_missing import tool_missing_add        # поздно: без промаха импорт не нужен
        tool_missing_add(record)
    except Exception:                                          # noqa: BLE001 — поиск не имеет права встать
        pass


def _step_of(step) -> dict:
    """Один шаг записи: семь полей выбора; лишнее — мимо, нет поля — пусто (запись читают иначе)."""
    step = step if isinstance(step, dict) else {}
    return {'text': str(step.get('text') or ''), 'lexical': _tool_name(step.get('lexical')),
            'lexical_score': _score_of(step.get('lexical_score')),
            'reranker': _tool_name(step.get('reranker')), 'reranker_score': _score_of(step.get('reranker_score')),
            'reranker_none': bool(step.get('reranker_none')), 'affinity_moved': bool(step.get('affinity_moved'))}


def _chain_step(step) -> dict:
    """Шаг цепочки в записи: текст, первая находка лексики с весом, выбор реранкера, сдвиг по связи."""
    step = step if isinstance(step, dict) else {}
    found = step.get('found') or []
    top = found[0] if found and isinstance(found[0], dict) else {}
    rerank = step.get('rerank') if isinstance(step.get('rerank'), dict) else {}
    return {'text': str(step.get('text') or ''), 'lexical': _tool_name(top.get('name')),
            'lexical_score': _score_of(top.get('weight')),
            'reranker': _tool_name(rerank.get('head')), 'reranker_score': rerank.get('score'),
            'reranker_none': bool(rerank.get('none')), 'affinity_moved': bool(step.get('moved'))}


def _flat_step(query: str, hits, rerank=None) -> dict:
    """Шаг плоского поиска в записи: шаг один — запрос и его выдача (верх находок с весом и выбор)."""
    hits = [hit for hit in (hits or []) if isinstance(hit, dict)]
    top = hits[0] if hits else {}
    rerank = rerank if isinstance(rerank, dict) else {}
    return {'text': str(query or ''), 'lexical': _tool_name(top.get('name')),
            'lexical_score': _score_of(top.get('weight')),
            'reranker': _tool_name(rerank.get('head')), 'reranker_score': rerank.get('score'),
            'reranker_none': bool(rerank.get('none')), 'affinity_moved': False}


def _saved_of(saved) -> dict:
    """Лучший сохранённый рецепт в записи: заголовок и сходство; нет рецепта — None."""
    if not isinstance(saved, dict):
        return None
    title = str(saved.get('title') or saved.get('id') or '').strip()
    if not title:
        return None
    return {'title': title, 'similarity': _score_of(saved.get('similarity'))}


def _tool_name(value) -> str:
    """Имя инструмента из адреса `путь:имя` или из одного имени; выбора нет — None."""
    name = str(value or '').rsplit(':', 1)[-1].strip()
    return name or None


def _score_of(value):
    """Оценка (реранкера или сходства рецепта) как число с округлением; нет оценки — None."""
    try:
        return round(float(value), TOOL_FIND_JOURNAL_ROUND)
    except (TypeError, ValueError):
        return None