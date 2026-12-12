"""Точка расширения DSH для панелей Clacoto: фоновые карточки, калибровка, значки.

Контракт семьи `claude_session_ext_*` — `docs/claude_ext.md`: Clacoto зовёт эти функции,
когда этот этаж стоит на `sys.path` (так делают запускатели этого плагина). Без него
панели остаются нейтральными: колонка «фон» пустая, проценты — по прайсу.

Само имя модуля — единственное, что о нас знает Clacoto: он перебирает `sys.path`
в поисках `claude_session_ext_*` и зовёт, что найдёт; реестра плагинов он не держит.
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

# ⚠ Зовём Clacoto (направление разрешённое: плагин про базу знает, база про плагин — нет):
# общий префикс «хозяина неизвестен», чтобы строка «ничей» внизу таблицы не разъехалась.
from claude_.session.claude_session_live import CLAUDE_SESSION_LIVE_NO_OWNER  # noqa: E402
from dsh_.dsh_board import dsh_board_motors_busy  # noqa: E402
from dsh_.dsh_motor_badge import dsh_motor_badge, dsh_motor_badge_ask  # noqa: E402
from dsh_.dsh_saving import DSH_SAVING_WEIGHTS, dsh_saving_calibrate, dsh_saving_owner_of  # noqa: E402
from dsh_.dsh_session import dsh_session_asking  # noqa: E402
from dsh_.dsh_wait import dsh_wait_owner_of  # noqa: E402

# Как называть DSH в подписях и подсказках таблиц (`harness_label`).
DSH_EXT_LABEL = 'DSH'


def agents_working():
    """Занятые карточки и очередь — {хозяин: [{motor, question, name, session, title, queued}]}.

    Хозяин карточки — сессия Claude Code, что её завела; хост `dsh` лёг — None
    (не «карточек нет»): таблица тогда возьмёт прошлый удачный ответ из кэша.
    """
    try:
        busy = dsh_board_motors_busy()
        working = busy['working']
        asking = dsh_session_asking([item.get('session') or '' for item in working])
    except Exception:
        return None
    agents = {}
    for item in working:
        # Хозяин — кто сейчас ждёт ответа (последним дал задание), иначе — кто завёл карточку.
        owner = dsh_wait_owner_of(item.get('session') or '') or dsh_saving_owner_of(item.get('session') or '')
        # ⚠ Хозяин неизвестен (карточку завели не из Claude Code или без записи хозяина —
        # так бывает у проверок `verify`): карточка не теряется, а идёт серой строкой
        # «ничей» внизу таблицы — иначе сводка над таблицей, а в колонке только два значка.
        owner = owner or f"{CLAUDE_SESSION_LIVE_NO_OWNER}{item.get('session') or ''}"
        if owner:
            agents.setdefault(owner, []).append({
                'motor': item.get('motor'),
                'question': asking.get(item.get('session') or '', ''),
                'name': item.get('goal') or item.get('title') or item.get('session'),
                'session': item.get('session') or '', 'title': item.get('title') or ''})
    # Очередь моторов — тем же списком с пометкой `queued` (мотора ещё нет): «+N» в колонке.
    for item in busy.get('waiting') or []:
        owner = dsh_wait_owner_of(item.get('session') or '') or dsh_saving_owner_of(item.get('session') or '')
        if owner:
            agents.setdefault(owner, []).append({'motor': None, 'question': '', 'queued': True,
                                                 'name': item.get('goal') or item.get('session'),
                                                 'session': item.get('session') or ''})
    return agents


def calibrate(session_id: str) -> dict:
    """Калибровка окна подписки аккаунта сессии (цена 1% окна) — `dsh_saving`."""
    return dsh_saving_calibrate(session_id)


def savings_weights() -> dict:
    """Веса корзины `units` — те же цены прайса, что считает `dsh_saving`."""
    return dict(DSH_SAVING_WEIGHTS)


def harness_label() -> str:
    """Имя харнеса в подписях таблиц."""
    return DSH_EXT_LABEL


def agent_badge(agent: dict) -> str:
    """Значок карточки в колонке «фон»: цветная плашка мотора, вопрос — доплашкой."""
    return dsh_motor_badge(agent.get('motor')) + (
        ' ' + dsh_motor_badge_ask() if agent.get('question') else '')


def agent_tip(agent: dict) -> str:
    """Подсказка на значке: мотор, карточка и её вопрос — тот же текст, что был общий."""
    # Знак многоточия и ширину режет clacoto-подсказка; зовём её прямо, чтобы не разъезжалось.
    from claude_.session.claude_session_switch import (  # noqa: PLC0415 — только при живом вызове
        CLAUDE_SESSION_SWITCH_AGENT_TIP, _claude_session_switch_short)
    import html

    text = f'<html><b>Мотор {html.escape(str(agent.get("motor") or "?"))}</b>'
    if agent.get('session'):
        text += f" · {html.escape(agent['session'])}"
    text += '<br>' + html.escape(_claude_session_switch_short(agent.get('name') or '',
                                                              CLAUDE_SESSION_SWITCH_AGENT_TIP))
    if agent.get('question'):
        text += ('<br><b><font color="#ff8700">Ждёт ответа</font></b>: '
                 + html.escape(_claude_session_switch_short(agent['question'],
                                                            CLAUDE_SESSION_SWITCH_AGENT_TIP)))
    return text + '</html>'
