"""
Один процесс хука на событие: все проверки события идут через один разобранный stdin.

Вместо перечня команд в settings.json — одна команда диспетчера с именем группы:

    python3 hooks/claude_hook/claude_hook_dispatch.py pre-bash

Смысл: каждый хук — это заново запущенный python, свой stdin и свой разбор JSON, а
событие — это **один** JSON на трубе. Диспетчер разбирает его один раз и идёт по
проверкам группы, не поднимая на каждую лишний интерпретатор. Для агента ничего не
меняется: первая же находка — в stderr, код `2` как был, при своей поломке —
пропуск.

## Группы

| Группа      | Событие + инструмент | Проверки, по порядку              |
|-------------|----------------------|-----------------------------------|
| `pre-write` | PreToolUse, правка   | сначала-поиск, есть-ли-готовое    |
| `pre-bash`  | PreToolUse, Bash     | сначала-поиск, застава deploy     |
| `post-bash` | PostToolUse, Bash    | подсказка рецептов, журнал       |

⚠ Проверки не импортируются целиком заранее: каждая — в свой черёд и только когда
вызов её инструмента. На `pre-write` модулю заставы deploy незачем грузиться, на
`pre-bash` — модулю «есть ли готовое».

## Правила — те же, что у всякого хука (`claude_hook`)

* не этот инструмент, непонятный ввод → молча пропустить (`claude_hook_wanted`);
* проверка сорвалась → строка в stderr, **остальные проверки группы идут дальше**:
  спотыкание одной не должно глушить половину события;
* первая непустая находка → stderr и код `2`, остальные проверки не идут: вызов
  уже отменён, вторых замечаний Claude Code не слушает.

⚠ Порядок проверок в таблице — порядок их ответов, как если бы хуки были
зарегистрированы отдельными командами: «сначала поиск» обязан успеть сказаться
прежде заставы deploy.

## Как этим пользуются

`project_setup --claude-hooks` пишет команды диспетчера вместо отдельных команд
застав той же группы; чужие команды в settings.json не трогает. Проверку в группу —
строкой в `CLAUDE_HOOK_DISPATCH_GROUPS` и записью в `CLAUDE_HOOK_DISPATCH_CHECKS`;
таблица задаёт и порядок, и файлы, которые регистрация заменяет.
"""
import importlib
import sys
from pathlib import Path

# ⚠ Загрузка через `spec_from_file_location` (так делает сюита) не кладёт корень
# слоя в путь поиска сама, а запуск файла по пути — кладёт через sys.path[0].
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import clacoto_path  # noqa: F401,E402  — сам раскладывает hooks/, scripts/ и tools/* по пути
clacoto_path.clacoto_path_demote(__file__)  # noqa: E402 — свой каталог ниже этажей: claude_hook.py не затеняет пакет
from claude_hook.claude_hook import (CLAUDE_HOOK_BLOCK, CLAUDE_HOOK_PASS,   # noqa: E402
                                      claude_hook_input, claude_hook_wanted)

# Проверки: именем группы зовут по строке `file` — по нему же регистрация находит
# и заменяет старые отдельные команды. `look` — видимость пакета: тем же `_look`
# пользуется и `main()` своего модуля.
CLAUDE_HOOK_DISPATCH_CHECKS = {
    'find_first': {'file': 'hooks/claude_hook/gate/claude_hook_gate_find_first.py',
                   'module': 'claude_hook.gate.claude_hook_gate_find_first',
                   'look': '_look', 'tools': ('Write', 'Edit', 'NotebookEdit', 'Bash')},
    'tool_exists': {'file': 'hooks/claude_hook/gate/claude_hook_gate_tool_exists_check.py',
                    'module': 'claude_hook.gate.claude_hook_gate_tool_exists_check',
                    'look': '_look', 'tools': ('Write', 'Edit', 'NotebookEdit')},
    'deploy': {'file': 'hooks/claude_hook/gate/claude_hook_gate_deploy.py',
               'module': 'claude_hook.gate.claude_hook_gate_deploy',
               'look': '_look', 'tools': ('Bash',)},
    'recipe_show': {'file': 'hooks/claude_hook/claude_hook_recipe_show.py',
                    'module': 'claude_hook.claude_hook_recipe_show',
                    'look': 'claude_hook_recipe_show_say', 'tools': ('Bash', 'bash')},
    'tool_usage': {'file': 'hooks/claude_hook/claude_hook_tool_usage.py',
                   'module': 'claude_hook.claude_hook_tool_usage',
                   'look': 'claude_hook_tool_usage_check', 'tools': ('Bash', 'bash')},
}

# Порядок проверок на одно событие. Имена групп пишет в settings.json project_setup.
CLAUDE_HOOK_DISPATCH_GROUPS = {
    'pre-write': ('find_first', 'tool_exists'),
    'pre-bash': ('find_first', 'deploy'),
    'post-bash': ('recipe_show', 'tool_usage'),
}


def claude_hook_dispatch_run(group: str, data: dict) -> int:
    """Прогнать группу проверок по уже разобранному вводу хука.

    Args:
        group: имя группы из `CLAUDE_HOOK_DISPATCH_GROUPS`.
        data: разобранный ввод хука — один на всю группу.

    Returns:
        int: `CLAUDE_HOOK_PASS` или `CLAUDE_HOOK_BLOCK` — как `claude_hook_run`.

    Неизвестная группа — пропуск с строкой в stderr: неверно записанная команда не
    должна ни отменять вызовы, ни молчать.
    """
    if group not in CLAUDE_HOOK_DISPATCH_GROUPS:
        print(f'группа хуков «{group}» неизвестна, вызов пропущен', file=sys.stderr)
        return CLAUDE_HOOK_PASS

    for name in CLAUDE_HOOK_DISPATCH_GROUPS[group]:
        entry = CLAUDE_HOOK_DISPATCH_CHECKS[name]

        if not claude_hook_wanted(data, entry['tools']):
            continue

        try:                                        # проверка в деле — как в `claude_hook_run`
            said = getattr(importlib.import_module(entry['module']), entry['look'])(data)
        except Exception as bad:                    # noqa: BLE001 — спотыль одной не глушит группу
            print(f'застава «{name}» сорвалась, вызов пропущен: {bad}', file=sys.stderr)
            continue

        if said:
            print(said, file=sys.stderr)

            return CLAUDE_HOOK_BLOCK

    return CLAUDE_HOOK_PASS


def main(argv=None) -> int:
    """Хук: группа — первым доводом, stdin читается один раз на всю группу."""
    args = [one for one in (sys.argv[1:] if argv is None else list(argv))
            if not one.startswith('-')]

    if not args or '-h' in (sys.argv[1:] if argv is None else list(argv)):
        print(f'употребление: {Path(__file__).name} <'
              + '|'.join(sorted(CLAUDE_HOOK_DISPATCH_GROUPS)) + '>', file=sys.stderr)

        return CLAUDE_HOOK_PASS

    return claude_hook_dispatch_run(args[0], claude_hook_input())


if __name__ == '__main__':
    sys.exit(main())
