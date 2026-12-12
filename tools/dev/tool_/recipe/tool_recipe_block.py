"""
Блок рецептов для выдачи поиска: заголовок, рецепты, шаги; любой сбой — тихий пропуск.

Рецепты печатаются НАД лексической выдачей `tool_find` и над «по смыслу:»: готовая
цепочка под задачу дороже списка кандидатов — человек видит сначала ответ, потом
альтернативы. Блок — надстройка: любое его падение (нет рецептов, упал поиск, нет
numpy) не должно ронять сам поиск, поэтому все сбои гасятся здесь: одна строка в
`stderr` за процесс и пустая строка выдачи.

Вид блока:

    рецепты (реранкер):
      ℞ скриншот-страницы-в-телеграм  (оценка 0.42) — сделать скриншот страницы…
        1. снять скриншот страницы → web_/web_shot.py:web_shot_capture
        2. отправить результат боту → telegram_/telegram_ask.py:telegram_ask_send
        заметка: скриншот — jpeg, бот отвечает текстом

Заголовок честен про порядок: «рецепты (реранкер):», когда порядок дал реранкер, и
«рецепты (без реранкера):», когда сработал откат на RRF (реранкер выключен или
недоступен) — человек знает, чем мерен порядок. Мёртвый шаг помечен «⚠ шаг
устарел» (см. `tool_recipe_live`), рецепт без единого живого шага не прячется.

Знак ℞ у рецепта — тот же, что и в столбце ℞ таблицы сессий: каждый показанный
рецепт считается в счётчике (`tool_usage_log('recipe', …)`), и сбой счёта блок не
ломает — рецепты показываются независимо от того, удалась ли запись в журнал.

Поиск берёт не только текст блока, но и лучшую находку (журнал записывает её как
«сохранённый рецепт»): `tool_recipe_show` отдаёт `(текст, находка)` одним вызовом —
повторный поиск рецептов стоил бы второго похода к реранкеру.

    print(tool_recipe_block('сделать скриншот страницы и отправить в телеграм'))
"""
import sys
from pathlib import Path

# Файл запускают и путём (`python3 clacoto/tool_/recipe/tool_recipe_block.py`): тогда
# первым в путях лежит каталог файла, и `import tool_` находит соседний модуль вместо пакета.
if __package__ in (None, ''):
    _here = str(Path(__file__).resolve().parent)
    sys.path[:] = [item for item in sys.path if item not in ('', '.', _here)]
    sys.path.insert(0, str(Path(__file__).resolve().parents[4]))
    import clacoto_path  # noqa: F401,E402  — сам раскладывает hooks/, scripts/ и tools/* по пути

from tool_.recipe.tool_recipe_search import TOOL_RECIPE_TOP, tool_recipe_enabled, tool_recipe_hits

TOOL_RECIPE_HEADER_RERANK = 'рецепты (реранкер):'      # порядок дал реранкер
TOOL_RECIPE_HEADER_RRF = 'рецепты (без реранкера):'    # откат на RRF: реранкера нет
TOOL_RECIPE_DEAD_MARK = '⚠ шаг устарел'                # функция шага уже не существует

# Одно предупреждение в stderr за процесс: блок печатается в каждом запуске поиска, а
# повторять одну и ту же жалобу на каждый рецепт — шум, который никто не читает.
_BLOCK_WARNED = False


def tool_recipe_show(query: str, roots=None, limit: int = TOOL_RECIPE_TOP,
                     encoder=None, rerank=None, use_rerank=None) -> tuple:
    """Рецепты задачи — и текст блока, и лучшая находка: печать и журнал берут одно и то же.

    Args:
        query: задача человеческими словами.
        roots: корни поиска как у `tool_find`; пусто — авто-корни.
        limit: сколько рецептов показать.
        encoder: энкодер смыслового списка (в тесты); пусто — общий `bge-m3`.
        rerank: вызов реранкера (в тесты); пусто — общий.
        use_rerank: ветвь порядка; пусто — решается на месте (`ai_llm_rerank_enabled`).

    Returns:
        tuple[str, dict]: `(блок, находка)` — блок для печати (заголовок и рецепты с шагами;
        при выключателе `TOOL_RECIPE=0`, при пустом списке и при любом сбое — пустая строка,
        сбой — одна строка в stderr) и верхняя находка `tool_recipe_hits` целиком (её заголовок
        и сходство уходят в журнал поиска как «сохранённый рецепт»); при том же выключателе,
        пустом списке и сбое — `None` вместо находки.

    ⚠ Порядок рецептов считает реранкер: повторный вызов за той же выдачей — ещё один поход
    к сервису. Печать и журнал обязаны брать один и тот же ответ, поэтому поиск зовёт этот
    вызов один раз и берёт оттуда и текст, и находку.
    """
    if not tool_recipe_enabled():
        return '', None
    try:
        hits = tool_recipe_hits(query, roots=roots, limit=limit, encoder=encoder,
                                rerank=rerank, use_rerank=use_rerank)
        if not hits:
            return '', None
        _tool_recipe_log_shown(hits)
        return '\n'.join(_tool_recipe_lines(hits)), hits[0]
    except Exception as exc:
        _tool_recipe_warn(exc)
        return '', None


def tool_recipe_block(query: str, roots=None, limit: int = TOOL_RECIPE_TOP,
                      encoder=None, rerank=None, use_rerank=None) -> str:
    """Блок рецептов для печати сверху выдачи; пустая строка — показывать нечего.

    Args:
        query: задача человеческими словами.
        roots: корни поиска как у `tool_find`; пусто — авто-корни.
        limit: сколько рецептов показать.
        encoder: энкодер смыслового списка (в тесты); пусто — общий `bge-m3`.
        rerank: вызов реранкера (в тесты); пусто — общий.
        use_rerank: ветвь порядка; пусто — решается на месте (`ai_llm_rerank_enabled`).

    Returns:
        str: заголовок и рецепты с шагами; при выключателе `TOOL_RECIPE=0`, при
        пустом списке и при любом сбое — пустая строка (сбой — одна строка в stderr).
        Текст и находка — `tool_recipe_show`; блок — только его текст.
    """
    return tool_recipe_show(query, roots=roots, limit=limit, encoder=encoder,
                            rerank=rerank, use_rerank=use_rerank)[0]


# ── детали реализации ──

def _tool_recipe_lines(hits: list[dict]) -> list[str]:
    """Строки блока: заголовок по ветке порядка, затем каждый рецепт с шагами."""
    header = (TOOL_RECIPE_HEADER_RERANK if hits[0].get('via') == 'rerank'
              else TOOL_RECIPE_HEADER_RRF)
    lines = [header]

    for recipe in hits:
        head = f"  ℞ {recipe['id']}"
        head += _tool_recipe_score(recipe)
        head += f" — {recipe.get('task', '')}"
        lines.append(head)

        for number, step in enumerate(recipe.get('steps', []), 1):
            mark = f'  {TOOL_RECIPE_DEAD_MARK}' if step.get('dead') else ''
            lines.append(f"    {number}. {step.get('text', '')} → {step.get('fn', '')}{mark}")

        if recipe.get('note'):
            lines.append(f"    заметка: {recipe['note']}")
        lines.append('')  # рецепты разделяет пустая строка — даже после последнего: блок легко читать

    return lines


def _tool_recipe_score(recipe: dict) -> str:
    """Подпись балла: у реранкера — оценка, у RRF — в каких списках кандидат."""
    if recipe.get('via') == 'rerank':
        return f"  (оценка {recipe.get('score', 0.0):.2f})"
    lists = recipe.get('lists') or []
    return f"  ({' + '.join(lists)})" if lists else ''


def _tool_recipe_warn(exc: Exception) -> None:
    """Одна строка о сбое блока за процесс: рецепт — надстройка, поиск не роняет."""
    global _BLOCK_WARNED
    if not _BLOCK_WARNED:
        _BLOCK_WARNED = True
        print(f'⚠ Блок рецептов пропущен: {exc}', file=sys.stderr)


def _tool_recipe_log_shown(hits: list[dict]) -> None:
    """Счётчик показов: по одной записи на каждый рецепт в выдаче поиска.

    Метка проекта — та же, что `tool_find` сам передаёт своим записям `'find'`:
    счётчик видит всю семью инструментов в одном месте, столбец ℞ таблицы сессий
    знает, какие рецепты реально показывались. Два рецепта в блоке — два вызова.
    Сбой счётчика блок не ломает: журнал — добавка к показу, а не условие его.
    """
    try:
        from tool_.tool_usage import tool_usage_log
        for hit in hits:
            tool_usage_log('recipe', 'tool_find', recipe=hit.get('id', '?'),
                           root=str(hit.get('_root') or ''))
    except Exception:
        pass  # счётчик не имеет права уронить блок: молча пропускаем показ без записи