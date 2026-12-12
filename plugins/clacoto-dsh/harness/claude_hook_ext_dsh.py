"""Точка расширения DSH для хуков Clacoto: снятие карточек, «спит ли сессия до ответа», журнал.

Контракт семьи `claude_hook_ext_*` — `docs/claude_ext.md`: Clacoto зовёт эти функции,
когда этот этаж стоит на `sys.path` (так делают запускатели этого плагина). Без него
хук паузы снимает «ничего», Stop не отпускает ход лишь по своим основаниям, а журнал
сессии виден только тот, что прислан в самом вводе хука.
"""
import os
import sys
from pathlib import Path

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

# Журнал сессии DSH: `<корень>/sessions/<проект>/session-<id>/session.v*.jsonl.zstd`.
_SESSIONS = Path.home() / '.dsh' / 'sessions'
_JOURNAL = 'session.v*.jsonl.zstd'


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


def journal(session_id: str) -> str:
    """Файл журнала сессии DSH; пусто — файла нет.

    ⚠ `session_id` из ввода хука — это **уже** имя каталога: DSH называет сессию
    `session-<uuid>` и тем же id подписывает первую строку своего журнала. Ищем обеими
    формами — с префиксом и без: отдавал ли мост id голым uuid, зависит от сборки, а на
    одной из них заставка ослепла бы молча. Из версий берётся свежая.
    """
    key = str(session_id or '').removeprefix('session-')

    if not key or set(key.lower()) - set('0123456789abcdef-'):
        return ''                                    # id с спецсимволами сломал бы glob

    seats = []

    for name in (key, f'session-{key}'):
        try:
            seats += list(_SESSIONS.glob(f'*/{name}'))
        except OSError:                              # homes с правами на чтение
            continue

    newest = ''
    stamp = -1.0

    for seat in seats:
        for found in seat.glob(_JOURNAL):
            try:
                seen = found.stat().st_mtime
            except OSError:
                continue

            if seen > stamp:
                newest, stamp = str(found), seen

    return newest
