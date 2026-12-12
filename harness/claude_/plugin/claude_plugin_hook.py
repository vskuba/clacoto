"""
Точка входа каждого хука плагина: прочесть stdin, решить «звать ли», звать одним запуском.

Команду на каждое событие пишет `claude_plugin_hooks` в `hooks/hooks.json`; исполняет её
`scripts/hook.sh`, который доходит до этого файла. Дальше — один проход:

    stdin прочитан         → что бы ни решилось, трубу не бросаем
    не проект Clacoto      → молча 0 (заставы не должны шуметь в чужих проектах)
    такой же хук в настройках → молча 0 (плагин с settings.json не дедуплицируется)
    группа               → `claude_hook_dispatch.py <группа>` проектным/плагиновым venv
    файл хука            → сам файл, интерпретатор — любой (хук stdlib-овый)
    `session`            → `claude_plugin_session` (SessionStart)

Коды возврата: 2 настоящего block проходит как есть; любая собственная поломка
(не разобрался ввод, не поднялся python, хук упал не на block) — 0 и одна строка в
stderr. Хук плагина не имеет права ломать сессию: это чужая машина, где никто не ждёт
отказа от неизвестного плагина.

Своего stdin хук-получатель не увидит — мы читаем его целиком и передаём вторым
процессом как есть; разбор JSON в самом хуке от этого не меняется.
"""
import json
import os
import subprocess
import sys
from pathlib import Path

from claude_.plugin.claude_plugin_launcher import (CLAUDE_PLUGIN_ROOT,
                                                   claude_plugin_launcher_everywhere,
                                                   claude_plugin_launcher_project,
                                                   claude_plugin_launcher_python,
                                                   claude_plugin_launcher_registered)

# Группа — одна команда диспетчера вместо отдельных проверок той же группы.
_GROUP_TARGETS = {'pre-write': 'harness/claude_/hook/claude_hook_dispatch.py',
                  'pre-bash': 'harness/claude_/hook/claude_hook_dispatch.py',
                  'post-bash': 'harness/claude_/hook/claude_hook_dispatch.py'}

# Чем исполнять хуки: userConfig `python` (env `CLAUDE_PLUGIN_OPTION_PYTHON`); без неё
# выбирает `claude_plugin_launcher_python`, а он первым берёт .venv проекта — чужой .venv
# без зависимостей слоя молча выключал бы заставы. Прежний env — устаревшая поддержка.
CLAUDE_PLUGIN_HOOK_PYTHON_OPTION_ENV = 'CLAUDE_PLUGIN_OPTION_PYTHON'
CLAUDE_PLUGIN_HOOK_PYTHON_ENV = 'CLACOTO_PLUGIN_PYTHON'


def _option_env(*names: str) -> str:
    """Первое непустое значение из перечисленных env; порядок — от нового к старому."""
    for name in names:
        value = os.environ.get(name, '').strip()
        if value:
            return value
    return ''


def claude_plugin_hook_main(arg: str, stdin=None) -> int:
    """Один вызов хука плагина: разобрать ввод, позвать нужное, вернуть код.

    Args:
        arg: аргумент запускателя — имя группы диспетчера, путь хука из таблицы или `session`.
        stdin: поток с JSON-вводом хука; пусто — `sys.stdin.buffer`.

    Returns:
        int: 2 — настоящая отмена, 0 — пропуск (в том числе «сами не смогли»).
    """
    payload = stdin if isinstance(stdin, (bytes, bytearray)) else \
        (stdin or sys.stdin.buffer).read()
    try:
        return _route(arg, payload)
    except Exception as bad:                            # noqa: BLE001 — сессию не ломаем
        print(f'хук плагина clacoto пропущен из-за своей поломки: {bad}', file=sys.stderr)
        return 0


# ------------------------------------------------------------------ internals

def _route(arg: str, payload: bytes) -> int:
    """Маршрут без исключений на стороне вызывающего — всё ловит `claude_plugin_hook_main`."""
    if arg == 'session':
        from claude_.plugin.claude_plugin_session import claude_plugin_session_run
        return claude_plugin_session_run(payload)

    data = json.loads(payload.decode('utf-8', errors='replace') or '{}')
    cwd = str(data.get('cwd') or '') or None
    root = claude_plugin_launcher_project(cwd)
    if root is None:                                  # чужой проект — заставы молчат
        if not claude_plugin_launcher_everywhere():
            return 0                                  # …если хозяин не попросил везде
        root = Path(cwd or Path.cwd())
    if claude_plugin_launcher_registered(root, arg):  # хук уже зовётся из settings.json
        return 0

    group = arg if arg in _GROUP_TARGETS else ''
    target = str(CLAUDE_PLUGIN_ROOT / (_GROUP_TARGETS[arg] if group else arg))
    # Заставе без зависимостей делать нечего: импорт слоя и dotenv — условие запуска.
    own = _option_env(CLAUDE_PLUGIN_HOOK_PYTHON_OPTION_ENV, CLAUDE_PLUGIN_HOOK_PYTHON_ENV)
    py = own if own and os.access(own, os.X_OK) else \
        claude_plugin_launcher_python(root, need_deps=bool(group))
    if not py:                                          # venv-а нет — заставе нечем работать
        return 0
    code = subprocess.run([py, *([target, arg] if group else [target])],
                          input=payload).returncode
    if code == 2:
        return 2                                      # настоящий block — пройти как есть
    if code:
        print(f'хук clacoto отработал с ошибкой (код {code}), вызов пропущен', file=sys.stderr)
    return 0

if __name__ == '__main__':
    sys.exit(claude_plugin_hook_main(sys.argv[1] if len(sys.argv) > 1 else ''))
