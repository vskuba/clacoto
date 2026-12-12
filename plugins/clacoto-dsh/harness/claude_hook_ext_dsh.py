"""Точка расширения DSH для хуков Clacoto: снятие карточек и «спит ли сессия до ответа».

Контракт семьи `claude_hook_ext_*` — `docs/claude_ext.md`: Clacoto зовёт эти функции,
когда этот этаж стоит на `sys.path` (так делают запускатели этого плагина). Без него
хук паузы снимает «ничего», а Stop не отпускает ход лишь по своим основаниям.
"""
import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, _HERE)                                     # harness этого плагина
try:
    import clacoto_path  # noqa: F401,E402  — сам раскладывает этажи родительского слоя
except ImportError:
    # рабочая копия: корень Clacoto — на три уровня выше (`<корень>/plugins/<плагин>/harness/`).
    sys.path.insert(0, os.path.normpath(os.path.join(_HERE, *(['..'] * 3))))
    import clacoto_path  # noqa: F401,E402

from dsh_.dsh_board import dsh_board_cancel  # noqa: E402
from dsh_.dsh_wait import dsh_wait_done, dsh_wait_pending, dsh_wait_waiter_gaps  # noqa: E402


def pause(session_id: str) -> list:
    """Карточки, ответа которых ждёт сессия, сняты с моторов; возвращает их имена.

    Метки `dsh_wait` гасятся и у снятой карточки — очередь к ней не вернётся
    до `g +` (тогда круги перезапускают шаги с теми же out-dir).
    """
    cancelled = []
    for card in dsh_wait_pending(session_id) if session_id else []:
        try:
            dsh_board_cancel(card)
            cancelled.append(card)
        except Exception as error:  # noqa: BLE001 — одна карточка не держит остальные
            print(f'claude_hook_ext_dsh: {card}: {error}', file=sys.stderr)
        dsh_wait_done(card)
    return cancelled


def awaiting(session_id: str) -> bool:
    """Сессия ждёт карточки фоном, и под живым ждуном `dsh-board wait` — ход можно отпустить."""
    pending = dsh_wait_pending(session_id)
    return bool(pending) and not dsh_wait_waiter_gaps(session_id, pending)
