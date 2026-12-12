"""Тесты хук-расширения DSH: снятие карточек, «спит ли сессия до ответа», поиск журнала.

Доска, метки ждунов и корень сессий подставлены: живого хоста и `~/.dsh` не трогаем.
Проверяется решение расширения — какие карточки сняты, когда сессию можно оставить
спать и какой файл журнала считать свежим.
"""
import os

import pytest

import claude_hook_ext_dsh as ext

CARD_A = 'continuous-aaaa1111-2222-3333-4444-555566667777'
CARD_B = 'continuous-bbbb1111-2222-3333-4444-555566667777'
UUID = 'e1b5b2cc-09f8-40e2-9295-fd8893da7643'


@pytest.fixture
def board(monkeypatch):
    """Карточки ожидания подставные: снятие, метки и дыры ждунов — какие захотим."""
    cards = {'pending': [CARD_A, CARD_B], 'cancelled': [], 'done': [], 'broken': set(), 'gaps': []}

    def cancel(card):
        if card in cards['broken']:
            raise RuntimeError('хост недоступен')
        cards['cancelled'].append(card)
        return {'state': 'cancelled'}

    monkeypatch.setattr(ext, 'dsh_board_cancel', cancel)
    monkeypatch.setattr(ext, 'dsh_wait_pending', lambda owner: list(cards['pending']) if owner else [])
    monkeypatch.setattr(ext, 'dsh_wait_done', lambda card: cards['done'].append(card))
    monkeypatch.setattr(ext, 'dsh_wait_waiter_gaps', lambda session, marks=None: list(cards['gaps']))
    cards['set'] = lambda *names: cards['broken'].update(names)
    return cards


# ————— пауза `g =` —————

def test_pause_cancels_waited_cards_and_clears_marks(board):
    assert ext.pause('sid-1') == [CARD_A, CARD_B]
    assert board['cancelled'] == [CARD_A, CARD_B]
    assert sorted(board['done']) == sorted([CARD_A, CARD_B])       # метки ждуна сняты — очередь не вернётся


def test_pause_survives_unreachable_card(board):
    """Одна недоступная карточка не держит остальные: её метка всё равно снята."""
    board['set'](CARD_A)
    assert ext.pause('sid-1') == [CARD_B]
    assert sorted(board['done']) == sorted([CARD_A, CARD_B])


def test_pause_without_a_session_detaches_nothing(board):
    assert ext.pause('') == [] and board['cancelled'] == []


# ————— Stop: спит ли сессия до ответа —————

def test_awaiting_true_when_marks_ride_live_waiters(board):
    assert ext.awaiting('sid-1')


def test_awaiting_false_without_marks(board):
    board['pending'] = []
    assert not ext.awaiting('sid-1')


def test_awaiting_false_when_a_waiter_died(board):
    """Ждун умер — ответ уйдёт в никуда: Stop обязан будить сессию, а не отпускать её спать."""
    board['gaps'] = [CARD_B]
    assert not ext.awaiting('sid-1')


# ————— журнал: файл по id сессии —————

@pytest.fixture
def seats(tmp_path, monkeypatch):
    """Корень сессий — временный каталог; живого `~/.dsh` не видим."""
    monkeypatch.setattr(ext, '_SESSIONS', tmp_path)
    return tmp_path


def _journal(base, project, name, version, seen=1_700_000_000) -> str:
    """Версия журнала на посадочном месте `<корень>/<проект>/<имя>/` с заданной отметкой."""
    path = base / project / name / f'session.v{version}.jsonl.zstd'
    path.parent.mkdir(parents=True)
    path.write_text('{}', encoding='utf-8')
    os.utime(path, (seen, seen))

    return str(path)


def test_journal_found_by_both_id_forms(seats):
    """Мост отдавал id и голым uuid, и именем каталога — обе формы в ходу."""
    wanted = _journal(seats, 'proj', f'session-{UUID}', 3)
    for session_id in (UUID, f'session-{UUID}'):
        assert ext.journal(session_id) == wanted, session_id


def test_journal_newest_version_wins(seats):
    old = _journal(seats, 'proj', UUID, 1, seen=1_000_000)
    fresh = _journal(seats, 'proj2', f'session-{UUID}', 2)
    assert ext.journal(UUID) == fresh


def test_journal_unsafe_or_unknown_id_is_silent(seats):
    """Спецсимволы сломали бы glob, чужой id — просто «сегодня без истории»."""
    for session_id in ('', None, f'../../etc/{UUID}', 'session-no-such', CARD_A):
        assert ext.journal(session_id) == '', session_id
