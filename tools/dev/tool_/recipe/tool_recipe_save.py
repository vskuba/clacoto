"""
CLI сохранения рецепта: `python3 -m tool_.recipe.tool_recipe_save --task … --step …`.

Команда собирает рецепт из аргументов, проверяет его (`tool_recipe_check`), сверяется
с текущим поиском (поиск и так находит цепочку — сохранение шумит: отказ, обход —
`--force`) и пишет строку в `<корень проекта>/.recipe/<область>.jsonl` — в личную папку
рецептов проекта, где запущена команда (рецепты личные и в git не попадают, из каких бы
функций цепочка ни состояла). Печатает, куда записан рецепт, — путь и область видны
тому, кто сохранял, без чтения кода.

    python3 -m tool_.recipe.tool_recipe_save \
        --task 'сделать скриншот страницы и отправить в телеграм' \
        --phrase 'скриншот страницы боту' \
        --step 'снять скриншот страницы=web_/web_shot.py:web_shot_capture' \
        --step 'отправить результат боту=telegram_/telegram_ask.py:telegram_ask_send' \
        --why hidden_step --why-text 'бот должен сам решить, какой скриншот слать'

Обязательная пара `--why`/`--why-text` — причина хранения: скрытый шаг (`hidden_step`),
выбор контекста (`context_choice`), порядок (`order`) или нетривиальная нарезка
(`split`). Без неё рецепт не сохраняется: цепочку, которую поиск и так найдёт, хранить
не стоит — сверка с поиском идёт до записи.

Коды возврата: 0 — записано; 1 — рецепт не сохранить (поиск и так находит цепочку без
`--force`, дубликат `id`); 2 — аргументы не разобраны (пустая задача, битый `--step`,
нет `--why`/`--why-text`) или ссылка шага не ведёт ни к одному файлу ни в одном корне
(лишний префикс вида `.clacoto/`, `src/` правляется сам, остальное — сюда;
сверка — по `--root`).
"""
import argparse
import re
import sys
from datetime import date
from pathlib import Path

# Файл запускают и путём (`python3 clacoto/tool_/recipe/tool_recipe_save.py`): тогда
# первым в путях лежит каталог файла, и `import tool_` находит соседний модуль вместо пакета.
if __package__ in (None, ''):
    _here = str(Path(__file__).resolve().parent)
    sys.path[:] = [item for item in sys.path if item not in ('', '.', _here)]
    sys.path.insert(0, str(Path(__file__).resolve().parents[4]))
    import clacoto_path  # noqa: F401,E402  — сам раскладывает hooks/, scripts/ и tools/* по пути

from project_.project_ import CLACOTO_DIR, PROJECT_LEGACY_TOOLS_DIR
from tool_.tool_find import _kinship, _tokens
from tool_.recipe.tool_recipe_live import tool_recipe_live
from tool_.recipe.tool_recipe_store import (
    TOOL_RECIPE_WHYS,
    tool_recipe_area,
    tool_recipe_check,
    tool_recipe_save,
    tool_recipe_split_fn,
)

TOOL_RECIPE_SAVE_SLUG_SPLIT = re.compile(r'[^0-9a-zа-яё_-]+', re.UNICODE)


def tool_recipe_save_main(argv=None) -> int:
    """CLI сохранения рецепта: разбор аргументов, проверка, сверка с поиском, запись.

    Returns:
        int: код возврата — 0 записано, 1 не сохранить, 2 аргументы не разобраны.
    """
    ns = _tool_recipe_parse(argv)
    if ns is None:
        return 2

    recipe = _tool_recipe_build(ns)
    problems = tool_recipe_check(recipe)
    if problems:
        for problem in problems:
            print(f'⚠ Рецепт не годен: {problem}', file=sys.stderr)
        return 2

    roots = _tool_recipe_roots(ns.root)

    # Ссылки шагов сверяются с корнями ДО записи: битый путь с лишним префиксом
    # правится, найденный однозначно; не найденный вовсе — отказ, а не молчаливый
    # шаг, который потом всплывёт «мёртвым» на показе.
    recipe, dead_steps, fixed_notes = _tool_recipe_verify_steps(recipe, roots)
    for note in fixed_notes:
        print(note, file=sys.stderr)
    if dead_steps:
        for problem in dead_steps:
            print(f'⚠ Шаг не найден: {problem}', file=sys.stderr)
        return 2

    # Сверка с поиском ДО записи: если текущий поиск и так выводит все функции шагов
    # в топ-3 своих шагов — рецепт лишь повторяет то, что поиск делает сам.
    if not ns.force and _tool_recipe_search_finds(recipe['task'], recipe['steps'], roots):
        print('поиск и так находит эту цепочку — не сохраняю;'
              ' если дело в описании, поправь докстринг/«Ищут словами»', file=sys.stderr)
        return 1

    try:
        path = tool_recipe_save(recipe)
    except ValueError as exc:
        print(f'⚠ Не записано: {exc}', file=sys.stderr)
        return 1

    print(f'Сохранено: {path}')
    print(f'  где: личная папка рецептов проекта (в git не попадают);'
          f' область «{tool_recipe_area(recipe["steps"])}» — namespace первого шага;'
          f' id уникален в файле области')
    return 0


# ── детали реализации ──

def _tool_recipe_parse(argv) -> argparse.Namespace | None:
    """Разобрать аргументы CLI; аргументы не годятся — `None` (код возврата 2).

    Пустая задача или пустой список шагов — не рецепт: печатается причина, возвращается
    `None`, вызывающий завершается кодом 2.
    """
    ap = argparse.ArgumentParser(
        description='Сохранить рецепт: задачу словами и цепочку функций, '
                    'которая её закрывает.')
    ap.add_argument('--task', required=True, help='задача человеческими словами')
    ap.add_argument('--phrase', action='append', default=[], metavar='ТЕКСТ',
                    help='ещё формулировка той же задачи; повторяемо, может не быть')
    ap.add_argument('--step', action='append', default=[], required=True,
                    metavar='ТЕКСТ=path.py:fn',
                    help='шаг цепочки: текст шага и ссылка функции через `=`; повторяемо')
    ap.add_argument('--why', required=True, choices=sorted(TOOL_RECIPE_WHYS), metavar='КАТЕГОРИЯ',
                    help='причина хранения: hidden_step, context_choice, order или split')
    ap.add_argument('--why-text', required=True, metavar='ТЕКСТ',
                    help='причина словами: чем рецепт отличается от находки поиска')
    ap.add_argument('--note', default=None, help='необязательная заметка к рецепту')
    ap.add_argument('--id', default=None, help='слаг рецепта; по умолчанию — из задачи')
    ap.add_argument('--root', action='append', default=[], metavar='DIR',
                    help='корни для сверки с поиском; по умолчанию — авто-поиск, как у tool_find')
    ap.add_argument('--force', action='store_true',
                    help='сохранить, даже если поиск и так находит цепочку; в записи появится force: true')
    ns = ap.parse_args(argv)

    if not ns.task.strip():
        print('⚠ --task пустой: рецепт без задачи не сохраняется', file=sys.stderr)
        return None

    steps = []
    for raw in ns.step:
        step = _tool_recipe_step(raw)
        if step is None:
            print(f'⚠ Битый --step «{raw}»: нужен вид «текст шага=path.py:fn»',
                  file=sys.stderr)
            return None
        steps.append(step)
    ns.steps = steps
    return ns


def _tool_recipe_build(ns: argparse.Namespace) -> dict:
    """Рецепт из разобранных аргументов: id — из `--id` или слаг задачи, дата — сегодня."""
    recipe = {
        'id': ns.id.strip() if ns.id and ns.id.strip() else _tool_recipe_slug(ns.task),
        'task': ns.task.strip(),
        'phrases': [phrase.strip() for phrase in ns.phrase if phrase.strip()],
        'steps': ns.steps,
        'why': ns.why,
        'why_text': ns.why_text.strip(),
        'added': date.today().isoformat(),
    }
    if ns.note and ns.note.strip():
        recipe['note'] = ns.note.strip()
    if ns.force:
        recipe['force'] = True  # запись честна: сохранена вопреки сверке с поиском
    return recipe


def _tool_recipe_step(raw: str) -> dict | None:
    """Шаг из аргумента `текст=path.py:fn`; текст и ссылка делятся по первому `=`."""
    text, separator, fn = str(raw).partition('=')
    if not separator or not text.strip() or tool_recipe_split_fn(fn.strip()) is None:
        return None
    return {'text': text.strip(), 'fn': fn.strip()}


def _tool_recipe_search_finds(task: str, steps: list[dict], roots) -> bool:
    """Находит ли текущий поиск эту цепочку: функция каждого шага — в топ-3 своего шага.

    Задача прогоняется через `tool_find_steps` с зондом (tool_find плюс реранкер, если
    он включён — порядок строже, проверка честнее): каждый шаг рецепта сопоставляется
    с ближайшим шагом выдачи по пересечению слов, а функция шага ищется среди топ-3
    находок. Все шаги покрыты — поиск делает работу рецепта сам, запись лишь шумит;
    хоть один шаг вне топ-3 — рецепт несёт что-то новое и сохраняется.
    """
    try:
        from tool_.tool_find_steps import tool_find_steps
        answer = tool_find_steps(task, roots=list(roots), search=_tool_recipe_probe_search(roots))
    except Exception:
        return False  # сам поиск упал — не гасим из-за этого сохранение: рецепт проходит
    result_steps = answer.get('steps', []) if isinstance(answer, dict) else []
    if not result_steps:
        return False

    for step in steps:
        match = _tool_recipe_match_step(step.get('text', ''), result_steps)
        if match is None or step.get('fn', '') not in _tool_recipe_top3(match):
            return False
    return True


def _tool_recipe_probe_search(roots) -> callable:
    """Зонд проверки: `tool_find` по данным корням и, если реранкер включён, его порядок."""
    from tool_.tool_find import tool_find

    def search(text: str, limit: int = 8) -> list[dict]:
        found = tool_find(text, limit=limit, roots=list(roots))
        reranked = _tool_recipe_rerank_probe(text, found)
        return reranked if reranked is not None else found

    return search


def _tool_recipe_rerank_probe(query: str, found: list[dict]) -> list[dict] | None:
    """Переставить находки зонда реранкером: включён и доступен — новый порядок, иначе `None`."""
    try:
        from ai.ai_llm_rerank import ai_llm_rerank, ai_llm_rerank_enabled
        if not ai_llm_rerank_enabled() or not found:
            return None
        texts = [f"{item.get('name', '')} ({item.get('where', '')}) — {item.get('summary', '')}"
                 for item in found]
        scored = ai_llm_rerank(query, texts)
    except Exception:
        return None  # реранкер сломал зонд — проверка работает на лексическом порядке
    if scored is None:
        return None
    ordered = [found[index] for index, _ in sorted(scored, key=lambda pair: -pair[1])
               if isinstance(index, int) and 0 <= index < len(found)]
    seen = {id(item) for item in ordered}
    ordered += [item for item in found if id(item) not in seen]  # на случай неполного ответа
    return ordered


def _tool_recipe_match_step(text: str, result_steps: list[dict]) -> dict | None:
    """Ближайший к шагу рецепта шаг выдачи по пересечению слов; ничья — ранний."""
    wanted = _tokens(text)
    if not wanted:
        return result_steps[0]

    best, best_score = None, -1.0
    for candidate in result_steps:
        pool = _tokens(' '.join([candidate.get('text', ''), *(candidate.get('variants') or [])]))
        if not pool:
            continue
        score = sum(max(_kinship(word, token) for token in pool) for word in wanted) / len(wanted)
        if score > best_score:
            best, best_score = candidate, score
    return best


def _tool_recipe_top3(step_result: dict) -> set[str]:
    """Топ-3 ссылок `where:name` из находок шага — что поиск показывает на этом шаге."""
    return {f"{item.get('where', '')}:{item.get('name', '')}"
            for item in (step_result.get('found') or [])[:3]}


def _tool_recipe_verify_steps(recipe: dict, roots) -> tuple[dict, list[str], list[str]]:
    """Сверить ссылки шагов с корнями: `(рецепт, проблемы, исправленные-заметки)`.

    Шаг жив — идёт как есть; подох из-за лишнего префикса пути (`.clacoto/`, `src/`, `./`) — ссылка
    правится (живость кандидата решает та же сверка, что и шаги), это заметно в выводе;
    файла нет нигде — проблема: писать заведомо мёртвый шаг, который потом всплывёт
    пометкой на показе, незачем.
    """
    bases = [Path(root) for root in roots] if roots else None
    live = tool_recipe_live(recipe, bases)
    steps, problems, notes = [], [], []
    for step, marked in zip(recipe['steps'], live['steps']):
        if not marked['dead']:
            steps.append(step)
            continue
        fixed = _tool_recipe_repoint(step['fn'])
        if fixed and not tool_recipe_live({**recipe, 'steps': [{**step, 'fn': fixed}]},
                                         bases)['steps'][0]['dead']:
            steps.append({**step, 'fn': fixed})
            notes.append(f'путь шага поправлен: {step["fn"]} → {fixed}')
        else:
            where = step['fn']
            problems.append(f'«{step["text"]}» → {where}: файла нет ни в одном корне; '
                            'проверь путь или добавь --root проекта')
    return {**recipe, 'steps': steps}, problems, notes


def _tool_recipe_repoint(fn: str) -> str:
    """Кандидат правки ссылки: снять префикс каталога инструментов (или `./`); живой ли путь — решает сверка."""
    where, _, name = fn.rpartition(':')
    for cut in (f'{CLACOTO_DIR}/', f'{PROJECT_LEGACY_TOOLS_DIR}/', './'):
        if where.startswith(cut):
            return f'{where[len(cut):]}:{name}'
    return ''


def _tool_recipe_roots(given: list[str]) -> list[Path]:
    """Корни сверки с поиском: указанные в порядке аргументов, дубликаты сняты.

    Пустой список — `tool_find` сам берёт авто-корни и общий слой: сверка идёт ровно
    по той выдаче, которую увидел бы человек без `--root`.
    """
    roots: list[Path] = []
    seen: set[str] = set()
    for item in given:
        path = Path(item).resolve()
        if str(path) not in seen:
            seen.add(str(path))
            roots.append(path)
    return roots


def _tool_recipe_slug(text: str) -> str:
    """Слаг id из задачи: нижний регистр, `ё`→`е`, разделители — одиночное `-`."""
    slug = TOOL_RECIPE_SAVE_SLUG_SPLIT.sub('-', text.lower().replace('ё', 'е'))
    return slug.strip('-') or 'рецепт'


if __name__ == '__main__':
    raise SystemExit(tool_recipe_save_main())