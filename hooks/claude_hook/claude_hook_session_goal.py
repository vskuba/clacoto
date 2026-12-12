"""
Префиксы `l ` и `g ` в сообщении человека — цель сессии, а не задача модели на один ход:
`l` — Loop (без конца), `g` — Goal (с концом; достигнута — круги кончаются).

Хук Claude Code на `UserPromptSubmit`. `g Ищи информацию про …` ставит цель
(`claude_session_goal_set`) — таблица сессий показывает «G», подсказка при наведении —
её текст, — и сообщение идёт к модели с указанием запустить `/loop` с текстом круга
(`claude_session_goal_loop`). `g -` снимает цель и велит остановить круги; `g +` —
поднять круги по сохранённой цели (после перезапуска Claude Code они не живут); `g =` —
пауза: цель остаётся, круги стоят до `g +`, а фоновые работы, которых ждёт сессия,
снимаются (точка расширения хука `pause`; у плагина субагентов — снятые задачи) —
иначе сессия стоит, а фон работает вхолостую.
Ключи — `session_id` из ввода хука и процесс `claude`, предок хука, как у префикса `t`.
Любое сообщение человека гасит тревогу по цели (`claude_session_goal_seen`). Ответ в окне
`AskUserQuestion` сообщением не считается — `UserPromptSubmit` не приходит, и тревога висела
бы после ответа. Поэтому тот же файл стоит и на `PostToolUse` с matcher `AskUserQuestion`:
там `prompt` нет, и хук только гасит тревогу.

    echo '{"prompt":"g Ищи новости про gr8","session_id":"x"}' | python3 hooks/claude_hook/claude_hook_session_goal.py
"""
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
import clacoto_path  # noqa: F401,E402  — сам раскладывает hooks/, scripts/ и tools/* по пути
clacoto_path.clacoto_path_demote(__file__)  # noqa: E402 — свой каталог ниже этажей: claude_hook.py не затеняет пакет

from claude_plugin import claude_plugin_ext  # noqa: E402
from claude_hook.claude_hook import claude_hook_claude_pid  # noqa: E402
from claude_.session.claude_session_goal import (  # noqa: E402
    claude_session_goal_get, claude_session_goal_hold, claude_session_goal_loop, claude_session_goal_loop_brief,
    claude_session_goal_seen, claude_session_goal_set)

# `l `/`g ` в начале, строчные: заглавные — обычное начало фразы. Цель — хоть в несколько строк.
# Знак (`-`, `+`, `=`) — и слитно: `l-` набирают так же часто, как `l -`; без него `l-` уходил
# модели обычным сообщением, круги та останавливала, а запись цели оставалась («Loop» в таблице).
CLAUDE_HOOK_SESSION_GOAL_RE = re.compile(
    r'^\s*(?P<letter>[lg])(?:\s+(?P<goal>\S.*?)|\s*(?P<sign>[-+=]))\s*$', re.DOTALL)
# Буква → вид цели.
CLAUDE_HOOK_SESSION_GOAL_KIND = {'l': 'loop', 'g': 'goal'}

# Снять цель: `g -`, `g стоп`, `g stop`.
CLAUDE_HOOK_SESSION_GOAL_OFF = ('-', 'стоп', 'stop')
# Поднять круги по сохранённой цели: `g +`.
CLAUDE_HOOK_SESSION_GOAL_RESUME = '+'
# Пауза: `g =` — цель остаётся, круги и фоновые работы сессии стоят до `g +`.
CLAUDE_HOOK_SESSION_GOAL_HOLD = '='

# Длиннее — уже не цель, а документ: пусть идёт обычным сообщением.
CLAUDE_HOOK_SESSION_GOAL_MAX = 2000


def claude_hook_session_goal_match(prompt: str):
    """Цель из сообщения `l|g <цель>`: `(текст, вид)`; `- ` — текст пустой (снять); не оно — None."""
    match = CLAUDE_HOOK_SESSION_GOAL_RE.match(prompt or '')
    if not match or len(match.group('goal') or '') > CLAUDE_HOOK_SESSION_GOAL_MAX:
        return None
    goal = match.group('goal') or match.group('sign')
    kind = CLAUDE_HOOK_SESSION_GOAL_KIND[match.group('letter')]
    return ('' if goal.lower() in CLAUDE_HOOK_SESSION_GOAL_OFF else goal), kind


def main() -> int:
    try:
        data = json.load(sys.stdin)
    except ValueError:
        return 0
    session_id = data.get('session_id') or ''
    pid = claude_hook_claude_pid()
    try:
        # Любое сообщение человека — тревога по цели увидена.
        claude_session_goal_seen(session_id, pid)
    except Exception as error:  # noqa: BLE001
        print(f'claude_hook_session_goal: {error}', file=sys.stderr)
    found = claude_hook_session_goal_match(data.get('prompt', ''))
    if found is None:
        return 0
    goal, kind = found
    if goal == CLAUDE_HOOK_SESSION_GOAL_HOLD:
        return _claude_hook_session_goal_hold(session_id, pid)
    try:
        if goal == CLAUDE_HOOK_SESSION_GOAL_RESUME:
            # Поднять — цель как была: и текст, и вид (буква `+` не важна).
            stored = claude_session_goal_get(session_id, f'pid:{pid}' if pid else '')
            goal, kind = stored.get('goal') or '', stored.get('kind') or 'loop'
            if not goal:
                print(json.dumps({'decision': 'block', 'reason': 'Цели у сессии нет — поднимать нечего'},
                                 ensure_ascii=False))
                return 0
            # Запись цели не переписывать: последний круг, тревоги и отметки остаются. Новый
            # id разговора (после `/resume`) — только тогда заводится запись и под ним.
            if not claude_session_goal_get(session_id):
                claude_session_goal_set(goal, session_id, pid, kind)
            claude_session_goal_hold(session_id, pid, held=False)
        else:
            claude_session_goal_set(goal, session_id, pid, kind)
    except Exception as error:  # хук при своей поломке пропускает, а не держит
        print(f'claude_hook_session_goal: {error}', file=sys.stderr)
        return 0
    if goal:
        context = (f'The message is the `{kind[0]}` command: the session {kind.upper()} is saved and shown in the '
                   'status table. Start working on it now: invoke the `loop` skill (dynamic mode, no interval) '
                   'with exactly this text as args:\n\n' + claude_session_goal_loop_brief(session_id, kind)
                   + '\n\nThen do the first round. The current rules (the same text `round` prints on GO):\n\n'
                   + claude_session_goal_loop(goal, session_id, kind))
    else:
        context = ('The message is `l -`/`g -`: the human removed the session loop/goal. If a /loop for it is '
                   'running, stop it now (ScheduleWakeup with stop: true). Reply in one short line.')
    print(json.dumps({'hookSpecificOutput': {'hookEventName': 'UserPromptSubmit', 'additionalContext': context}},
                     ensure_ascii=False))
    return 0



def _claude_hook_session_goal_hold(session_id: str, pid: int) -> int:
    # `g =`: отметка паузы, снять фоновые работы, ответа которых ждёт сессия, и велеть
    # модели остановить круги и фоновых ждунов.
    try:
        if not claude_session_goal_hold(session_id, pid):
            print(json.dumps({'decision': 'block', 'reason': 'Цели у сессии нет — ставить на паузу нечего'},
                             ensure_ascii=False))
            return 0
        detached = _claude_hook_session_goal_detached(session_id)
    except Exception as error:  # noqa: BLE001 — хук при своей поломке пропускает, а не держит
        print(f'claude_hook_session_goal: {error}', file=sys.stderr)
        detached = []
    context = ('The message is `g =`/`l =`: the human PAUSED the session goal/loop (it stays saved; `g +` '
               'resumes). Background work this session was waiting for is already detached: '
               + (', '.join(detached) or 'none') + '. Now: stop the /loop (ScheduleWakeup with stop: true), '
               'stop your background waiters and subagent tasks (TaskStop), start nothing new. On `g +` the '
               'handed-over steps are re-run with the SAME handover ids. Reply in one short line in Russian.')
    print(json.dumps({'hookSpecificOutput': {'hookEventName': 'UserPromptSubmit', 'additionalContext': context}},
                     ensure_ascii=False))
    return 0


def _claude_hook_session_goal_detached(session_id: str) -> list:
    # Что из фона сессии снято — у расширения харнеса (`pause`, docs/claude_plugin_ext.md):
    # у плагина субагентов — задачи, снятые со своих мест исполнения. Расширений нет —
    # снимать нечего.
    detached = []
    for names in claude_plugin_ext.claude_plugin_ext_call(claude_plugin_ext.CLAUDE_PLUGIN_EXT_HOOK, 'pause', session_id):
        detached += [str(name) for name in names or []]
    return detached


if __name__ == '__main__':
    sys.exit(main())
