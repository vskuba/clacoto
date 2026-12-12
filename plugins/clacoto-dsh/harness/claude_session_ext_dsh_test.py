"""Точка расширения DSH для панелей Clacoto: карточки, значки, подсказки, калибровка.

Хост `dsh`, карточки и очереди — двойниками; проверяется переехавший из
`claude_session_live` разбор занятых моторов и обещания контракта
(`docs/claude_ext.md`, семья `claude_session_ext_*`).

    python3 plugins/clacoto-dsh/harness/claude_session_ext_dsh_test.py
"""
import sys

import pytest

import claude_session_ext_dsh as ext
from dsh_.dsh_motor_badge import dsh_motor_badge, dsh_motor_badge_ask
from dsh_.dsh_saving import DSH_SAVING_WEIGHTS


def _patch_board(monkeypatch, working=(), waiting=(), owners=None, asking=None):
    """Хост DSH: занятые моторы, очередь, хозяева карточек и вопросы человеку."""
    monkeypatch.setattr(ext, 'dsh_board_motors_busy',
                        lambda: {'working': [dict(row) for row in working],
                                 'waiting': [dict(row) for row in waiting]})
    monkeypatch.setattr(ext, 'dsh_session_asking', lambda sessions: dict(asking or {}))
    monkeypatch.setattr(ext, 'dsh_wait_owner_of', lambda session: (owners or {}).get(session, ''))
    monkeypatch.setattr(ext, 'dsh_saving_owner_of', lambda session: '')


# ————— карточки в работе —————

def test_agents_grouped_by_owner_who_waits_wins_over_founder(monkeypatch):
    """Карточки раскладываются по хозяевам: кто сейчас ждёт ответа, тот и хозяин."""
    _patch_board(monkeypatch,
                 working=[{'session': 'card-1', 'motor': 1, 'goal': 'Разобрать лог'},
                          {'session': 'card-2', 'motor': 2, 'title': 'Проверить правки'}],
                 owners={'card-1': 'sess-founder', 'card-2': 'sess-waiter'},
                 asking={'card-2': 'Продолжать?'})
    agents = ext.agents_working()
    assert agents['sess-founder'] == [{'motor': 1, 'question': '', 'name': 'Разобрать лог',
                                       'session': 'card-1', 'title': ''}]
    assert agents['sess-waiter'][0]['question'] == 'Продолжать?'
    assert agents['sess-waiter'][0]['name'] == 'Проверить правки', 'цели нет — подпись из заголовка'


def test_agents_waiting_queue_goes_to_known_owner_flagged(monkeypatch):
    """Очередь — те же карточки без мотора и с пометкой `queued`; без хозяина — не считается."""
    _patch_board(monkeypatch, working=[],
                 waiting=[{'session': 'card-3', 'goal': 'Дождаться отчёта'}, {'session': 'card-x'}],
                 owners={'card-3': 'sess-owner'})
    agents = ext.agents_working()
    assert list(agents) == ['sess-owner']
    assert agents['sess-owner'] == [{'motor': None, 'question': '', 'queued': True,
                                     'name': 'Дождаться отчёта', 'session': 'card-3'}]


def test_agents_of_unowned_card_get_gray_key_and_task_name(monkeypatch):
    """Карточку завели не из Claude Code — она не теряется: ключ `card:…`, подпись — задача."""
    _patch_board(monkeypatch, working=[{'session': 'card-9', 'motor': 3, 'title': 'Проверка заставы'}])
    agents = ext.agents_working()
    assert agents['card:card-9'][0]['motor'] == 3
    assert agents['card:card-9'][0]['name'] == 'Проверка заставы'


def test_agents_none_when_host_unreachable(monkeypatch):
    """Хост DSH лёг — None, а не пустой словарь: панель возьмёт прошлый удачный ответ."""
    def down():
        raise ConnectionError('host down')

    monkeypatch.setattr(ext, 'dsh_board_motors_busy', down)
    assert ext.agents_working() is None


# ————— остальной контракт —————

def test_badge_is_motor_plate_and_question_rides_along():
    assert ext.agent_badge({'motor': 2}) == dsh_motor_badge(2)
    assert ext.agent_badge({'motor': 2, 'question': 'да?'}) == \
        dsh_motor_badge(2) + ' ' + dsh_motor_badge_ask()


def test_tip_is_card_card_with_question_of_the_motor():
    tip = ext.agent_tip({'motor': 2, 'session': 'card-2', 'name': 'Проверить правки'})
    assert tip == '<html><b>Мотор 2</b> · card-2<br>Проверить правки</html>'
    tip = ext.agent_tip({'motor': 2, 'name': 'Карточка', 'question': 'Продолжать?'})
    assert tip == ('<html><b>Мотор 2</b><br>Карточка'
                   '<br><b><font color="#ff8700">Ждёт ответа</font></b>: Продолжать?</html>')


def test_label_and_weights_match_dsh_internals(monkeypatch):
    assert ext.harness_label() == 'DSH'
    assert ext.savings_weights() == DSH_SAVING_WEIGHTS
    monkeypatch.setattr(ext, 'dsh_saving_calibrate', lambda owner: {'marker': owner})
    assert ext.calibrate('sess-1') == {'marker': 'sess-1'}


if __name__ == '__main__':
    sys.exit(pytest.main([__file__, '-q']))
