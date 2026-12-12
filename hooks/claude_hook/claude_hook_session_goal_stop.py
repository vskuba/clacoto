"""
Goal сессии не останавливается сама собой: ход не закрывается, пока цель не достигнута.

Хук Claude Code на `Stop`. У сессии стоит Goal (`g …`, `claude_session_goal`, вид `goal`) —
закончить ход модели можно, только если:

* цель достигнута (`done`) или снята;
* висит вопрос человеку (`ask`) — ответ придёт следующим сообщением; или по плану
  (`claude_session_goal_plan_next` → `wait`) все открытые шаги ждут ответов на узлах;
* модель **ждёт фоновые работы** — расширение харнеса говорит «да» на `awaiting`
  (например, у сессии есть метки «ждём ответ», и все они под живыми ждунами — ждун
  разбудит её с ответами). ⚠ команду, которая ждёт ответы, надо запускать фоном
  (`run_in_background`), а не ждать в ходе: ход занят — ответ человека модель
  прочтёт лишь после фона;
* модель **сама взяла паузу** — назначила следующий круг (`ScheduleWakeup`, время в
  будущем; ждёт сборку, внешнее событие): Goal технически — Loop до полного достижения;
* сработал предохранитель по расходу подписки (`round` → `PAUSE`): круги `/loop` поднимут
  работу после сброса окна.

Иначе — модель остановилась, не назначив себе круга, — ход не отпускается, и модель
получает указание продолжать. Loop (`l …`) хук не держит: тот работает кругами с паузами. Поломка хука ход отпускает (`claude_hook_stop_run`).

    echo '{"session_id":"s"}' | python3 hooks/claude_hook/claude_hook_session_goal_stop.py
"""
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
import clacoto_path  # noqa: F401,E402  — сам раскладывает hooks/, scripts/ и tools/* по пути
clacoto_path.clacoto_path_demote(__file__)  # noqa: E402 — свой каталог ниже этажей: claude_hook.py не затеняет пакет

from claude_plugin import claude_plugin_ext  # noqa: E402
from claude_hook.claude_hook import claude_hook_claude_pid, claude_hook_stop_run  # noqa: E402
from claude_.session.claude_session_goal_plan import claude_session_goal_plan_next  # noqa: E402
from claude_.session.claude_session_tokens import claude_session_tokens  # noqa: E402
from claude_.session.claude_session_goal import (  # noqa: E402
    CLAUDE_SESSION_GOAL_PYPATH, claude_session_goal_get, claude_session_goal_round)

CLAUDE_HOOK_SESSION_GOAL_STOP_TEXT = (
    'The session GOAL is not achieved yet — do not end the turn, keep working on it: {goal}\n'
    'Take the next step of the plan: {plan} next {sid}\n'
    'End the turn only after one of:\n'
    '  achieved — {module} done {sid} "<what was achieved>"\n'
    '  every open step waits for the human — {plan} ask {sid} <step> "<question>" on each, then the '
    'AskUserQuestion tool (never plain text in the chat)\n'
    '  background work is running — the command waiting for its answers runs with '
    'run_in_background: true, never in the foreground\n'
    '  a pause makes sense (waiting for a build or an external event) — schedule the next round '
    'with ScheduleWakeup first')


def claude_hook_session_goal_stop_check(data: dict) -> str:
    """Замечание для ввода хука `Stop`: Goal не достигнута — продолжать; пусто — ход отпущен."""
    session_id = data.get('session_id') or ''
    pid = claude_hook_claude_pid()
    goal = claude_session_goal_get(session_id, f'pid:{pid}' if pid else '')
    if not goal or (goal.get('kind') or 'loop') != 'goal':
        return ''
    sid = goal.get('sid') or session_id
    if claude_session_goal_round(sid)['state'] != 'go':
        return ''
    if claude_session_goal_plan_next(sid)['state'] == 'wait':
        return ''
    # Фон работает и ждун на месте — пусть спит до их ответа (`awaiting`, docs/claude_plugin_ext.md).
    if claude_plugin_ext.claude_plugin_ext_any(claude_plugin_ext.CLAUDE_PLUGIN_EXT_HOOK, 'awaiting', session_id):
        return ''
    # Пауза на усмотрение модели: следующий круг уже назначен — пусть спит до него.
    wakeup = claude_session_tokens([{'sessionId': session_id, 'cwd': data.get('cwd') or ''}]).get(
        session_id, {}).get('wakeup') or {}
    if not wakeup.get('stop') and float(wakeup.get('at') or 0) > time.time():
        return ''
    module = f'PYTHONPATH={CLAUDE_SESSION_GOAL_PYPATH} python3 -m claude_.session.claude_session_goal'
    return CLAUDE_HOOK_SESSION_GOAL_STOP_TEXT.format(goal=goal['goal'], module=module, sid=sid,
                                                     plan=module + '_plan')


if __name__ == '__main__':
    sys.exit(claude_hook_stop_run(claude_hook_session_goal_stop_check))
