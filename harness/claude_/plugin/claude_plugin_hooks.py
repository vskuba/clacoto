"""
hooks.json плагина — он же таблица `PROJECT_SETUP_HOOKS`: один источник, две выкладки.

`cct_setup --claude-hooks` пишет хуки в settings.json проекта, плагин — в
`hooks/hooks.json`. Разойтись двумя таблицами — значит получить разные наборы застав
на «plugin» и «submodule» установках, поэтому таблица одна: файл генерится отсюда, а
`claude_plugin_hooks_test` сверяет прочитанный `hooks/hooks.json` с перегенерированным
байт в байт. Правь таблицу — перегенерируй файл (`python3 -m claude_.plugin.claude_plugin_hooks`).

Отличие формата — команда: вместо абсолютных путей этой машины (как в settings.json)
`${CLAUDE_PLUGIN_ROOT}` и запускатель `scripts/hook.sh`; аргументом идёт
или имя группы диспетчера, или путь хука из таблицы, или `session`. Пути в плагине
меняются с каждым обновлением — путь в команде живёт только в этой переменной.

Форма записи — exec (`args`), а не shell: документация hooks рекомендует `args`
всегда, когда хук ссылается на плейсхолдер пути, — путь к запускателю может
содержать пробелы, и shell-строка с ними ломается. В exec-форме `command` —
только исполняемый файл, аргументы отдельно; кавычки и `sh` не нужны.

Плюс к таблице — хук, которого в setup-а нет: `SessionStart` (подсказка в контекст и
фоновая ставка venv) — его в settings.json `setup` не пишет.
"""
import json
import sys
from pathlib import Path

from project_.project_setup import PROJECT_SETUP_HOOKS

# Куда пишется файл (от корня слоя) и как зовут запускатель из команд.
CLAUDE_PLUGIN_HOOKS_FILE = Path('hooks/hooks.json')
CLAUDE_PLUGIN_HOOKS_LAUNCHER = 'scripts/hook.sh'

# Хук плагина, которого в таблице setup-а нет: начало сессии.
CLAUDE_PLUGIN_HOOKS_SESSION = {'event': 'SessionStart', 'matcher': '', 'arg': 'session',
                               'label': 'подсказка в начале сессии'}

def claude_plugin_hooks_build() -> dict:
    """Снимок hooks.json из таблицы: тот самый JSON, что лежит в репозитории.

    Порядок записей — порядок таблицы (проверки одного события идут в нём), группы
    одного события и matcher склеиваются в одну команду, пустой matcher не пишется
    (события без фильтра инструментов).

    Returns:
        dict: {'hooks': {событие: [{matcher?, hooks:[{type, command}]}]}}.
    """
    events: dict = {}
    for spec in list(PROJECT_SETUP_HOOKS) + [CLAUDE_PLUGIN_HOOKS_SESSION]:
        groups = events.setdefault(spec['event'], [])
        group = next((g for g in groups if g.get('matcher', '') == spec['matcher']), None)
        if group is None:
            group = ({'matcher': spec['matcher'], 'hooks': []} if spec['matcher']
                     else {'hooks': []})
            groups.append(group)
        # Exec-форма: `command` — путь запускателя (плейсхолдер), аргумент — в `args`.
        target = spec.get('group') or spec.get('arg') or spec['file']
        hook = {'type': 'command',
                'command': '${CLAUDE_PLUGIN_ROOT}/' + CLAUDE_PLUGIN_HOOKS_LAUNCHER,
                'args': [target]}
        if spec.get('timeout'):
            hook['timeout'] = spec['timeout']       # хозяин ждёт именно эти потолки
        if hook not in group['hooks']:
            group['hooks'].append(hook)
    return {'hooks': events}


def claude_plugin_hooks_text() -> str:
    """Текст hooks.json — стабильные отступы, без экранирования кириллицы."""
    return json.dumps(claude_plugin_hooks_build(), indent=2, ensure_ascii=False) + '\n'


def claude_plugin_hooks_write(root=None) -> Path:
    """Перегенерировать hooks.json в checkout (ручной вход после правки таблицы).

    Args:
        root: корень слоя; пусто — от этого модуля.

    Returns:
        Path: записанный файл.
    """
    file = Path(root or Path(__file__).resolve().parents[3]) / CLAUDE_PLUGIN_HOOKS_FILE
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(claude_plugin_hooks_text(), encoding='utf-8')
    return file


if __name__ == '__main__':
    print(claude_plugin_hooks_write())
    sys.exit(0)
