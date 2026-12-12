#!/usr/bin/env python3
"""Застава дизайна на конце хода: правку страницы отпустили — спросить, смотрели ли вживую.

Правило, которое она сторожит, живёт в `clacoto/docs/frontend_check_rules.md`
и повторено в `~/.dsh/AGENTS.md`: **правка без снятого кадра — гипотеза, а не работа**.
Ход, в котором тронули `.html`/`.css`/`.jsx`, но так и не сняли страницу, выглядит
готовым ровно настолько, насколько выглядит непроверенное. Застава возвращает ход
назад с одним вопросом: где кадр.

Вешается на точку `Stop` в `~/.claude/settings.json`:

    "Stop": [{"hooks": [{"type": "command",
        "command": "/usr/bin/python3 clacoto/plugins/clacoto-dsh/harness/claude_dsh/gate/claude_gate_design_review_live.py",
        "timeout": 30}]}]

## Что она видит и чего не видит

Видит: последние записи `.jsonl`-транскрипта — правки инструментов `Write`/`Edit`/
`MultiEdit`/`NotebookEdit` в файлы вёрстки и кадры. Кадром считается снимок страницы
(`browser_take_screenshot`, `web_shot`, `web_drive --shot`, питоновский вызов
`screenshot(...)` внутри `Bash`) **и** то, что агент открыл этот снимок глазами (`Read`
на картинку). Дальше арифметика порядка: правка **после** последнего кадра — не снята;
кадр после последней правки — принят, но только открытый.

⚠ Кадр без просмотра — это не проверка, а файл на диске: страница могла съехать ровно
в тот момент, когда её не смотрели. Поэтому застава держит и тот случай, где снимок
сделан, но в него не заглянули, и говорит об этом прямо.

Не видит (и честно отходит): правки, втиснутые в `Bash` (`sed -i`, `cat >`), — разбор
команды под каждую оболочку не окупается ценой ложных удержаний. Отсюда правило:
**застава держит только то, во что уверена**.

## ⚠⚠ Держит дважды и отпускает

Застава, отменяющая всегда, — это застава, которую снимают в тот же вечер, поэтому
своё слово она имеет **два раза на эпизод**: после второй придирки отпускает ход,
записку в памяти гасит, и эпизод начинается заново с ближайшей новой правки. Считает
сама и по своей метке, а не по `stop_hook_active`: этот флаг значит лишь «ход уже
возвращали», а наш предел — сколько раз мы успели спросить.

⚠ Забыть записать придирку — значит держать вечно: проверка неидемпотентна по
своей природе (между проверками агент правит снова), поэтому состояние пишется
**внутри** проверки, а сбой записи глотается — лучше выпустить без счёта, чем
держать без конца. Отсюда проверка после записи: счётчик не сдвинулся — ход
отпущен. Полагаться на `stop_hook_active` нельзя: мост DSH приносит его всегда
ложным, то есть харнес круг не разрывает.

## Как отойти

    CLAUDE_GATE_DESIGN_REVIEW_LIVE_PASS=1                # один ход, без правки конфига
"""
import os
import re
import sys
from pathlib import Path

# ⚠ Загрузка через `spec_from_file_location` (так делает сюита) не кладёт корень
# слоя в путь поиска сама, а запуск файла по пути — кладёт через sys.path[0].
_HERE = Path(__file__).resolve()
sys.path.insert(0, str(_HERE.parents[2]))          # harness этого плагина
try:
    import clacoto_path  # noqa: F401,E402  — сам раскладывает этажи родительского слоя
except ImportError:
    # рабочая копия: корень clacoto — на пять уровней выше файла (`harness/claude_dsh/<папка>/`).
    sys.path.insert(0, str(_HERE.parents[5]))
    import clacoto_path  # noqa: F401,E402
from claude_.hook.claude_hook import (claude_hook_is_tool, claude_hook_journal_path,      # noqa: E402
                                      claude_hook_stop_run,
                                      claude_hook_tool_calls, claude_hook_transcript_rows)
from claude_.hook.gate.claude_gate import (claude_gate_asked,                 # noqa: E402
                                      claude_gate_forget, claude_gate_note,
                                      claude_gate_noted, claude_gate_off,
                                      claude_gate_remember, claude_gate_spot)
from project_.project_ import project_exec                                         # noqa: E402

CLAUDE_GATE_DESIGN_REVIEW_LIVE_SEEN = Path.home() / '.cache' / 'claude_gate_design_review_live_seen.json'
# Вердикт «веб ли проект» живёт отдельно и сутки: обход дерева на каждом конце хода
# стоил бы дороже проверки. Промах в плюс — проект, у которого вёрстка появилась
# сегодня, застава увидит завтра.
CLAUDE_GATE_DESIGN_REVIEW_LIVE_WEB = Path.home() / '.cache' / 'claude_gate_design_review_live_web.json'
CLAUDE_GATE_DESIGN_REVIEW_LIVE_ASKS = 2                              # придирок на эпизод, третью не будет
CLAUDE_GATE_DESIGN_REVIEW_LIVE_ROWS = 400                            # записей транскрипта на разбор
CLAUDE_GATE_DESIGN_REVIEW_LIVE_PASS = 'CLAUDE_GATE_DESIGN_REVIEW_LIVE_PASS'
CLAUDE_GATE_DESIGN_REVIEW_LIVE_RULES = 'clacoto/docs/frontend_check_rules.md'
# То, что правят глазами: расширение или имя каталога решают, что файл — вёрстка.
CLAUDE_GATE_DESIGN_REVIEW_LIVE_SUFFIXES = ('.html', '.htm', '.xhtml', '.css', '.scss', '.sass', '.less',
                        '.styl', '.jsx', '.tsx', '.vue', '.svelte', '.astro', '.svg')
CLAUDE_GATE_DESIGN_REVIEW_LIVE_DIRS = ('/templates/', '/static/', '/assets/', '/public/', '/views/',
                    '/frontend/', '/www/', '/webapp/')
CLAUDE_GATE_DESIGN_REVIEW_LIVE_DIR_NAMES = tuple(part.strip('/') for part in CLAUDE_GATE_DESIGN_REVIEW_LIVE_DIRS)
# Дерево на «вебовой ли проект» смотрим сверху: глубокий обход большого репозитория
# на каждом конце хода стоит дороже самой проверки.
CLAUDE_GATE_DESIGN_REVIEW_LIVE_WALK_DEPTH = 4
CLAUDE_GATE_DESIGN_REVIEW_LIVE_WALK_FILES = 3000                   # файлов на обход; дальше — не наш проект
CLAUDE_GATE_DESIGN_REVIEW_LIVE_WALK_SKIP = ('node_modules', '.git', 'dist', 'build', '.venv', 'venv',
                         '__pycache__', '.next', '.cache', 'vendor')
# Что считается кадром: настоящий снимок страницы, а не дамп DOM и не просмотр
# картинки, снятой до правки.
CLAUDE_GATE_DESIGN_REVIEW_LIVE_SHOT_TOOLS = ('browser_take_screenshot',)
#
# ⚠⚠ `shot=` без дефисов — не оплошность списка, а штатный способ: страницу за
# входом снимают из питона (`uvicorn_mirror` + `web_drive_eval(…, shot=…)`), и
# флага `--shot` в такой команде нет вовсе. Без этой приметы застава держала
# ход у того, кто кадр снял и в него посмотрел, — то есть наказывала за
# правильную работу и толкала снимать второй раз ради формы.
#
# ⚠ `uvicorn_mirror` в приметы НЕ входит, хотя кадр обычно снимают через него:
# зеркало можно поднять и ничего не снять, а примета, которую легко поставить
# не глядя, превращает заставу в формальность.
CLAUDE_GATE_DESIGN_REVIEW_LIVE_SHOT_COMMANDS = ('web_shot', 'web_shot_page',
                                                '--shot', 'shot=', 'shot =')
#
# ⚠⚠ Кадр, снятый Playwright-ом изнутри `Bash` (`g.screenshot(path='look.png')`),
# ни одной приметы выше не содержит: ни `--shot`, ни `shot=` — у питоновской функции
# аргумент называется `path=`. Застава не видела кадра и держала ход у того, кто
# кадр снял и открыл, — ложный стоп. Примета по вызову функции, а не по слову
# `screenshot`: слово встречается и в `ls *.png`, и в `cat кадр.png`.
CLAUDE_GATE_DESIGN_REVIEW_LIVE_SHOT_RE = re.compile(
    r'screenshot\s*\(|--screenshot\b|\bplaywright\s+screenshot\b', re.I)
# Файл кадра внутри той же команды: `path='look.png'`, `--out /tmp/k.png` — или путь
# на картинку, названный просто так. Имена нужны, чтобы сопоставить кадр с тем,
# что агент открыл; не сопоставилось имя — сойдёт любой открытый кадр (см. `_shot_of`).
CLAUDE_GATE_DESIGN_REVIEW_LIVE_IMAGE_RE = re.compile(r'[\w./~+-]*\.(?:png|jpe?g|webp)', re.I)
# Кадр принят, только его открыли глазами: `Read` на картинку (в DSH — `read_image`).
# Снять кадр и не посмотреть в него — это ровно то, о чём говорит правило приёма.
CLAUDE_GATE_DESIGN_REVIEW_LIVE_VIEW_TOOLS = ('Read',)
CLAUDE_GATE_DESIGN_REVIEW_LIVE_VIEW_NAMES = ('read_image',)
CLAUDE_GATE_DESIGN_REVIEW_LIVE_VIEW_SUFFIXES = ('.png', '.jpg', '.jpeg', '.webp')
CLAUDE_GATE_DESIGN_REVIEW_LIVE_EDIT_TOOLS = ('Write', 'Edit', 'MultiEdit', 'NotebookEdit')


def claude_gate_design_review_live(transcript_path, session_id, seen_path=None, now=None, root=None) -> dict:
    """Снять вердикт с транскрипта: отпущен ход или в нём правка без кадра.

    Args:
        transcript_path: путь к `.jsonl` из ввода хука.
        session_id: id сессии — по нему живёт счётчик придирок.
        seen_path: где лежит память про эпизод; пусто — `CLAUDE_GATE_DESIGN_REVIEW_LIVE_SEEN`.
        now: epoch «сейчас»; только для тестов.
        root: корень проекта (`cwd` из ввода хука) — внутри него ищутся
            каталоги-маркеры вёрстки. Пусто — маркеры не смотрим, остаются
            расширения; см. `_inside`.

    ⚠ Путь по умолчанию берётся **в момент вызова**, а не в момент объявления:
    привязанный аргументом файл нельзя подменить в тесте, и проверка натыкалась бы
    на живую память хозяина.

    Returns:
        dict: {'block': bool, 'found': [правки...], 'why': str}.
            Правки перечислены, когда они есть, — при `block` непустые всегда.
    """
    seen_path = claude_gate_spot(seen_path or CLAUDE_GATE_DESIGN_REVIEW_LIVE_SEEN)
    edits = claude_gate_design_review_live_edits(transcript_path, root=root)

    if not edits:
        claude_gate_forget(session_id, seen_path)

        return {'block': False, 'found': [], 'why': 'правок вёрстки после кадра нет'}

    asked = claude_gate_asked(session_id, seen_path, now=now)

    if asked >= CLAUDE_GATE_DESIGN_REVIEW_LIVE_ASKS:
        claude_gate_forget(session_id, seen_path)

        return {'block': False, 'found': edits,
                'why': f'придирок {CLAUDE_GATE_DESIGN_REVIEW_LIVE_ASKS} из {CLAUDE_GATE_DESIGN_REVIEW_LIVE_ASKS} — держать нечем'}

    claude_gate_remember(session_id, seen_path, now=now)

    if claude_gate_asked(session_id, seen_path, now=now) <= asked:
        # ⚠ Счётчик не сдвинулся — память не пишется. Держать ход без счёта нельзя:
        # `Stop` зовётся на каждый конец, возвращённый ход зовёт её снова, и там, где
        # харнес не поднимает `stop_hook_active` (мост DSH не поднимает), это замкнутый
        # круг. Без памяти застава отпускает и молчит — хуже лишнего вопроса.
        return {'block': False, 'found': edits, 'why': 'память заставы не пишется — считать придирки нечем'}

    return {'block': True, 'found': edits, 'why': 'правка вёрстки без снятого кадра'}


def claude_gate_design_review_live_edits(transcript_path, rows=None, root=None) -> list:
    """Файлы вёрстки, правленные после принятого кадра (пусто — подозрений нет).

    Кадр **принят**, когда он снят после последней правки и открыт глазами: правка
    ждёт в списке, пока какой-нибудь кадр не закроет её. Отсюда порядок решает всё:
    кадр, снятый до правки, её принять не может (список кадров гасится правкой), а
    правка, за которой кадр не открыли, остаётся держать ход.

    Args:
        transcript_path: `.jsonl` сессии.
        rows: готовые записи вместо чтения файла; для тестов и переиспользования.
        root: корень проекта, внутри которого ищутся каталоги-маркеры.

    Returns:
        list: пути правок в порядке транскрипта, без повторов.
    """
    rows = claude_hook_transcript_rows(transcript_path, CLAUDE_GATE_DESIGN_REVIEW_LIVE_ROWS) if rows is None else rows
    edits, shots = [], []

    for call in claude_hook_tool_calls(rows):
        frame = _shot_of(call)

        if frame is not None:
            shots.extend(frame or ('',))            # '' — кадр без имени, ему годится любой просмотр
            continue

        viewed = _view_of(call)

        if viewed:
            if any(not name or name == viewed for name in shots):
                del edits[:]                        # правки до кадра приняты: кадр снят после них и открыт
                del shots[:]

            continue

        path = _edited_path(call)

        if path and _is_layout(path, root) and path not in edits:
            edits.append(path)
            del shots[:]                            # кадр старше правки её принять не может

    return edits


def claude_gate_design_review_live_format(verdict) -> str:
    """Собрать замечание, которое агент прочитает вместо конца хода."""
    found = ', '.join(verdict['found'][:6])
    more = '' if len(verdict['found']) <= 6 else f' … и ещё {len(verdict["found"]) - 6}'

    return (
        f'СТОП: правка без снятого кадра — гипотеза, а не работа ({CLAUDE_GATE_DESIGN_REVIEW_LIVE_RULES}).'
        f' Трогнуто вёрстки: {found}{more}.'
        ' Не отпускаю ход: снять кадр этой страницы и посмотреть в него.'
        ' Кадр — снимок экрана страницы (`browser_take_screenshot`,'
        f' `{project_exec("web_.web_shot", "страница.html", "--out", "кадр.png")}`,'
        ' `screenshot(path=…)` из питона), дамп DOM кадром не считается.'
        ' Снят и не открыт — то же самое, что не снят: покажи файл кадра `Read`-ом,'
        ' иначе застава не знает, что ты в него смотрел.'
        ' Дальше по порядку приёма: числа из DOM, арифметика геометрии, кадр глазами,'
        ' before/after сравнены, консоль чистая, тронутый элемент пройдёт открытый'
        ' список аспектов § 10.'
        ' Страницы, которую нельзя запустить, это не касается — скажи прямо, и больше'
        ' я к этому ходу не вернусь.'
    )


def main() -> int:
    """Хук `Stop`: код 2 возвращает ход назад, 0 — отпускает его.

    ⚠ Разбор ввода, коды возврата и «при своей поломке пропускать» — в `claude_hook`;
    здесь только вопрос: правили ли вёрстку после последнего снятого кадра.

    ⚠ Клапан проверяется **здесь**, до чтения транскрипта: снятая застава не обязана
    ради молчания поднимать хвост `.jsonl`.
    """
    if claude_gate_off(CLAUDE_GATE_DESIGN_REVIEW_LIVE_PASS):
        return 0

    return claude_hook_stop_run(_look)


def _look(data) -> str:
    transcript = claude_hook_journal_path(data)         # путь DSH: в его вводе его нет
    session = str(data.get('session_id') or '')

    if not transcript or not session:
        return ''

    root = str(data.get('cwd') or os.getcwd())

    if not _web_project(root):
        return ''

    verdict = claude_gate_design_review_live(transcript, session, root=root)

    return claude_gate_design_review_live_format(verdict) if verdict['block'] else ''


def _edited_path(call) -> str:
    if not claude_hook_is_tool(call.get('name'), CLAUDE_GATE_DESIGN_REVIEW_LIVE_EDIT_TOOLS):
        return ''

    tool_input = call.get('input') or {}

    return str(tool_input.get('file_path') or tool_input.get('notebook_path') or '')


def _shot_of(call):
    """Имена файлов кадра, снятого этим вызовом; `None` — это не кадр.

    Пустой кортеж значит «кадр снят, но файл не назван»: кадр по умолчанию у
    `browser_take_screenshot`, страница у `web_shot` без `--out`. Такой кадр принимает
    любая открытая картинка — требовать точного имени там, где его нет, значит
    заставить агента снимать второй раз ради формы.
    """
    name = str(call.get('name') or '')

    if name.lower().endswith(CLAUDE_GATE_DESIGN_REVIEW_LIVE_SHOT_TOOLS):
        tool_input = call.get('input') or {}

        return tuple(filter(None, (_image_name(tool_input.get(one) or '')
                                   for one in ('filename', 'path', 'file_path'))))

    command = str((call.get('input') or {}).get('command') or '')

    if not command:
        return None

    if not any(marker in command for marker in CLAUDE_GATE_DESIGN_REVIEW_LIVE_SHOT_COMMANDS) \
            and not CLAUDE_GATE_DESIGN_REVIEW_LIVE_SHOT_RE.search(command):
        return None

    return tuple(_image_name(one) for one in CLAUDE_GATE_DESIGN_REVIEW_LIVE_IMAGE_RE.findall(command))


def _view_of(call) -> str:
    """Имя открытой картинки, если этот вызов — открыть файл глазами; иначе ''.

    ⚠ Открытием считается только то, что кладёт картинку в контекст: `Read`/
    `read_image`. `image_.image_show` из `Bash` картинку рисует человеку, а агент
    её не видел, — считать такой просмотр принятым кадром нельзя.
    """
    name = str(call.get('name') or '').lower()

    if not claude_hook_is_tool(name, CLAUDE_GATE_DESIGN_REVIEW_LIVE_VIEW_TOOLS) \
            and not name.endswith(CLAUDE_GATE_DESIGN_REVIEW_LIVE_VIEW_NAMES):
        return ''

    got = str((call.get('input') or {}).get('file_path') or (call.get('input') or {}).get('path') or '')

    return _image_name(got) if got.lower().endswith(CLAUDE_GATE_DESIGN_REVIEW_LIVE_VIEW_SUFFIXES) else ''


def _image_name(path) -> str:
    """Имя файла картинки без папок и регистра — им и сопоставляются кадр с просмотром."""
    return str(path or '').replace('\\', '/').rstrip('/').rsplit('/', 1)[-1].lower()


def _is_layout(path, root=None) -> bool:
    if any(marker in _inside(path, root) for marker in CLAUDE_GATE_DESIGN_REVIEW_LIVE_DIRS):
        return True

    return path.lower().endswith(CLAUDE_GATE_DESIGN_REVIEW_LIVE_SUFFIXES)


def _inside(path, root) -> str:
    """Путь внутри проекта: корень отрезан, ведущий слеш оставлен для маркеров.

    ⚠ Каталог-маркер ищется **только внутри проекта**, иначе имя предка решает
    судьбу всех файлов репозитория: проект в `/var/www/<имя>` — стандартный корень
    PHP-выкладки — целиком попадал под маркер `/www/`, и застава держала ход за
    правку `.php` и `.xml`. Корень не приставка пути (правка вне cwd) — маркеры не
    смотрим вовсе: лучше пропустить, чем держать всё.
    """
    if not root:
        return path

    root = str(root).rstrip('/')

    if not path.startswith(root + '/'):
        return ''

    return path[len(root):]


def _web_project(cwd, seen_path=CLAUDE_GATE_DESIGN_REVIEW_LIVE_WEB) -> bool:
    """Вебовой ли проект: в дереве есть статика вёрстки.

    Вердикт запоминается на сутки: обход дерева на каждом конце хода стоит дороже
    самой проверки, а состав проекта за сутки не меняется.

    Args:
        cwd: рабочий каталог сессии из ввода хука.
        seen_path: где лежит память о вердиктах (в тестах — подменный файл).

    Returns:
        bool: True — проект с вёрсткой; False — не веб, каталога нет или обход
            упёрся в потолок. Все три значат «застава отходит».
    """
    try:
        key = str(Path(cwd).resolve())
    except OSError:
        return False

    if not key or not Path(key).is_dir():
        return False

    known = claude_gate_noted(key, seen_path)

    if 'web' in known:
        return bool(known['web'])

    verdict = _walk_layout(Path(key))

    claude_gate_note(key, seen_path, {'web': bool(verdict)})

    return verdict


def _walk_layout(root) -> bool:
    """Есть ли в дереве вёрстка: глубина и число файлов ограничены, вниз не ходим.

    ⚠ Имя каталога-маркера (`www/`, `static/`) — это **находка**, а не преграда:
    свалить его в одну кучу с `node_modules` значит никогда не признать веб-проект,
    у которого вёрстка живёт в таком каталоге, а не россыпью по корню.
    """
    stack = [(root, 0)]
    files = 0

    while stack:
        spot, depth = stack.pop()

        try:
            entries = list(spot.iterdir())
        except OSError:
            continue

        for entry in entries:
            name = entry.name

            if entry.is_symlink():
                continue

            if entry.is_dir():
                if name in CLAUDE_GATE_DESIGN_REVIEW_LIVE_DIR_NAMES:
                    return True

                if name in CLAUDE_GATE_DESIGN_REVIEW_LIVE_WALK_SKIP or name.startswith('.'):
                    continue

                if depth + 1 < CLAUDE_GATE_DESIGN_REVIEW_LIVE_WALK_DEPTH:
                    stack.append((entry, depth + 1))
            elif _is_layout(name):
                return True

            files += 1

            if files >= CLAUDE_GATE_DESIGN_REVIEW_LIVE_WALK_FILES:
                return False

    return False


if __name__ == '__main__':
    sys.exit(main())
