"""
Когда заставе молчать: память о придирках и спускной клапан — одним местом на все заставы.

Застава стоит на каждом ходе агента, и вопрос «что проверить» — её собственный.
Общий у всех заставы другой вопрос: **придираться ли сейчас вообще**. Ответ на него
складывается из трёх вещей, и все три одинаковы у любой заставы:

    снята клапаном      → молчать, выкладка бывает срочной
    бюджет исчерпан     → молчать, второй раз о том же не говорят
    эпизод закрыт       → забыть, чтобы завтра сказать снова

Предмет этого модуля — **политика прерывания**, а не проверка: что именно смотрят,
знают `tool_instead`, `deploy_precheck` и правила вёрстки, каждый у себя. Разбор ввода
хука и коды возврата — этажом ниже, в `hooks/claude_hook/claude_hook.py`.

## ⚠⚠ Это уже писали дважды, и копии разошлись

`claude_hook_gate_tool_exists_check` помнил `{путь: epoch}` — голое число, — а `claude_hook_gate_design_review_live`
`{сессия: {asks, at}}` — запись. Из-за числа счётчик придирок не помещался вовсе, а
чистка протухшего стояла у одного при записи, у другого при чтении. Здесь взята
запись: счётчик без отметки времени не гаснет никогда, и эпизод, один раз отпущенный,
оставался бы прощённым навсегда — даже после новых правок на следующий день.

Часы параметром (`now`) — оттуда же: без них проверить «назавтра придирка вернулась»
нечем, кроме как ждать сутки.

## Как этим пользуются

    if claude_hook_gate_off(CLAUDE_HOOK_GATE_TOOL_EXISTS_CHECK_PASS):
        return ''

    if claude_hook_gate_asked(path, CLAUDE_HOOK_GATE_TOOL_EXISTS_CHECK_SEEN) >= 1:
        return ''

    said = <своя проверка>

    if not said:
        claude_hook_gate_forget(path, CLAUDE_HOOK_GATE_TOOL_EXISTS_CHECK_SEEN)      # придираться не к чему

        return ''

    claude_hook_gate_remember(path, CLAUDE_HOOK_GATE_TOOL_EXISTS_CHECK_SEEN)

    return said

Ключ — то, что застава считает одним эпизодом: у одной это путь файла, у другой id
сессии. Бюджет придирок она тоже выбирает сама: раз на файл, две на эпизод.

## Помнить можно не только счётчик

Под счётчиком лежит общая пара, и застава вправе звать её напрямую:

    claude_hook_gate_note(корень, память, {'web': True})      # запомнить на сутки
    claude_hook_gate_noted(корень, память).get('web')         # вспомнить

Так застава дизайна помнит вердикт «вебовой ли это проект»: обход дерева на каждом
конце хода стоит дороже самой проверки, а состав проекта за сутки не меняется.
Протухание, чистка и проглоченная ошибка записи у обоих общие — в том и смысл.

⚠ Отметку времени ставит память, а не застава: поле `at` занято, остальные поля её.
"""
import json
import os
import time
from pathlib import Path

# Сколько живёт память о придирке. ⚠ Сутки: за сессию застава не должна мешать дважды,
# а через день сказать стоит снова — материал с тех пор изменился.
CLAUDE_HOOK_GATE_SEEN_FOR = 24 * 60 * 60


def claude_hook_gate_off(name) -> bool:
    """Снята ли застава переменной окружения — спускной клапан.

    Args:
        name: имя переменной, например `CLAUDE_HOOK_GATE_TOOL_EXISTS_CHECK_PASS`.

    ⚠ Имя переменной каждая застава называет **своё и длинное**: короткое однажды
    окажется выставленным в общем окружении, и застава замолчит навсегда, а заметить
    это нечем — молчащая застава выглядит как отсутствующая.
    """
    return bool(os.environ.get(str(name)))


# Свой каталог для памяти: место, где заставе можно писать, когда обычное закрыто.
# Имя длинное и явное — как у клапанов, см. `claude_hook_gate_off`.
CLAUDE_HOOK_GATE_SPOT_DIR = 'CLAUDE_GATE_SPOT_DIR'


def claude_hook_gate_spot(spot):
    """Где память заставы лежит на самом деле — первое записываемое место из трёх.

    Args:
        spot: куда её положил автор заставы, обычно `~/.cache/claude_hook_gate_*.json`.

    Порядок: каталог из `CLAUDE_HOOK_GATE_SPOT_DIR`, если назван; место автора; каталог
    застав внутри git-репозитория. Различаются они молчанием — ⚠ под песочницей
    харнеса запись в домашний каталог падает с `Errno 30`, `_dump` её глотает,
    счётчик вопросов не растёт и застава спрашивает на каждый вызов. Проверяется
    сам файл пробным открытием: `os.access` каталогу верит, а файлу в закрытой
    песочнице — нет.
    """
    spot = Path(spot)
    named = os.environ.get(CLAUDE_HOOK_GATE_SPOT_DIR)
    gitdir = _git_gate_dir()

    for place in ((Path(named) / spot.name) if named else None, spot,
                  (gitdir / spot.name) if gitdir else None):
        if place is not None and _writable(place):
            return place

    return spot


def claude_hook_gate_noted(key, seen_path, now=None) -> dict:
    """Что застава запомнила про этот ключ за сутки.

    Args:
        key: что застава считает одним эпизодом — путь файла, id сессии, корень проекта.
        seen_path: файл памяти; у каждой заставы свой.
        now: отметка времени вместо текущей — для тестов.

    Returns:
        dict: запомненное; пустой словарь — не помним или запись протухла. Поле `at`
            ставит сама память, остальные поля — дело заставы.
    """
    return dict(_load(seen_path, now=now).get(str(key)) or {})


def claude_hook_gate_note(key, seen_path, value, now=None) -> None:
    """Запомнить про этот ключ на сутки.

    Args:
        key: эпизод — тот же, что у `claude_hook_gate_noted`.
        seen_path: файл памяти; у каждой заставы свой.
        value: что помнить — словарь полей заставы (счётчик придирок, вердикт обхода).
        now: отметка времени вместо текущей — для тестов.

    ⚠⚠ Ошибка записи проглатывается: не суметь запомнить — значит придраться лишний
    раз, а упасть здесь значит отменить чужую работу без объяснения. Первое —
    неудобство, второе — поломка.

    ⚠ Отметку времени (`at`) ставит память, а не вызывающий: забудь он это сделать —
    и запись не протухнет никогда, то есть эпизод останется прощённым навсегда.
    """
    record = dict(value or {})
    record['at'] = float(time.time() if now is None else now)
    seen = _load(seen_path, now=now)
    seen[str(key)] = record

    _dump(seen_path, seen)


def claude_hook_gate_asked(key, seen_path, now=None) -> int:
    """Сколько раз застава уже придиралась по этому эпизоду за сутки.

    Args:
        key: эпизод — тот же, что у `claude_hook_gate_noted`.
        seen_path: файл памяти; у каждой заставы свой.
        now: отметка времени вместо текущей — для тестов.

    Returns:
        int: ноль, если не придиралась или придирка протухла.
    """
    return int(claude_hook_gate_noted(key, seen_path, now=now).get('asks') or 0)


def claude_hook_gate_remember(key, seen_path, now=None) -> None:
    """Запомнить, что застава придралась по этому эпизоду: счётчик на единицу вверх.

    Args:
        key: эпизод — тот же, что у `claude_hook_gate_noted`.
        seen_path: файл памяти; у каждой заставы свой.
        now: отметка времени вместо текущей — для тестов.

    ⚠ Прочие поля записи сохраняются: счётчик придирок и вердикт обхода живут под
    одним ключом, и наращивание первого не должно стирать второй.
    """
    record = claude_hook_gate_noted(key, seen_path, now=now)
    record['asks'] = int(record.get('asks') or 0) + 1

    claude_hook_gate_note(key, seen_path, record, now=now)


def claude_hook_gate_forget(key, seen_path) -> None:
    """Забыть эпизод: придираться стало не к чему, счётчик сброшен.

    Args:
        key: эпизод — тот же, что у `claude_hook_gate_asked`.
        seen_path: файл памяти; у каждой заставы свой.

    ⚠ Зовётся, когда **проверка ничего не нашла**, а не когда застава промолчала по
    бюджету: иначе исчерпанный бюджет сбрасывал бы сам себя и застава придиралась бы
    без конца.
    """
    seen = _load(seen_path)

    if seen.pop(str(key), None) is not None:
        _dump(seen_path, seen)


def _read_seen(spot):
    """Память из файла; `None` — файла нет или прочитать не вышло: память сочтётся пустой."""
    try:
        return json.loads(Path(spot).read_text(encoding='utf-8'))
    except (OSError, json.JSONDecodeError, ValueError):
        return None


def _seen_legacy(spot):
    """Один релиз: прежнее имя памяти `claude_gate_*_seen.json` для нового `claude_hook_gate_*`."""
    path = Path(spot)
    if not path.name.startswith('claude_hook_gate_'):
        return None
    return path.with_name(path.name.replace('claude_hook_gate_', 'claude_gate_', 1))


def _load(seen_path, now=None) -> dict:
    """Память о придирках: `{эпизод: {'asks': N, 'at': epoch}}`, протухшее выброшено.

    ⚠ Нет файла, битый файл, чужая форма — пустая память, а не исключение: застава
    стоит на каждом ходе, и упади она на своей памяти — работа встанет целиком.

    Один релиз на переименование: под новым именем `claude_hook_gate_*` памяти нет —
    читается старая `claude_gate_*`, чтобы сутки-одноразовая память переименования
    не потеряла; запись уже идёт под новым именем.
    """
    moment = float(time.time() if now is None else now)

    got = _read_seen(seen_path)
    if got is None:
        legacy = _seen_legacy(seen_path)
        if legacy is not None:
            got = _read_seen(legacy)

    if got is None or not isinstance(got, dict):
        return {}

    fresh = {}

    for key, value in got.items():
        if not isinstance(value, dict):
            continue

        try:
            if (moment - float(value.get('at') or 0)) < CLAUDE_HOOK_GATE_SEEN_FOR:
                fresh[key] = value
        except (TypeError, ValueError):
            continue

    return fresh


def _dump(seen_path, seen) -> None:
    """Записать память. ⚠ Ошибка проглатывается — см. ⚠⚠ в `claude_hook_gate_remember`.

    Место под неё выбирает `claude_hook_gate_spot`, а не автор заставы: проглоченная
    ошибка здесь потому и безопасна, что записываемое место заранее проверено.
    """
    spot = Path(seen_path)

    try:
        spot.parent.mkdir(parents=True, exist_ok=True)
        spot.write_text(json.dumps(seen), encoding='utf-8')
    except OSError:
        pass


def _writable(spot) -> bool:
    """Можно ли писать в этот файл — пробным открытием, содержимое не трогает.

    ⚠ `os.access` и проба новым файлом в каталоге не решают там, где закрыта сама
    файловая система: новый файл песочница создаёт охотнее, чем дать переписать
    существующий. Открытие в режиме добавления файл не меняет, а пустой память и
    так читает как пустую.
    """
    try:
        Path(spot).parent.mkdir(parents=True, exist_ok=True)
        with open(spot, 'a'):
            pass
        return True
    except OSError:
        return False


def _git_gate_dir():
    """Каталог застав внутри git-репозитория текущего каталога; не репозиторий — None.

    `.git` переживает и перезагрузку, и частные `/tmp` песочницы (у каждого вызова
    хука они свои), а в `git status` не попадает. Worktree указывает настоящий
    каталог строкой `gitdir:` — она и читается.
    """
    here = Path(os.getcwd())
    head = here / '.git'

    if head.is_dir():
        return head / 'claude_gate'
    try:
        raw = head.read_text(encoding='utf-8').strip()
    except OSError:
        return None
    if not raw.startswith('gitdir:'):
        return None

    return (here / raw.split(':', 1)[1].strip()).resolve() / 'claude_gate'
