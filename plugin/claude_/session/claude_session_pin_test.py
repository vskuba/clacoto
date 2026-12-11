"""Тесты `claude_session_pin`: перенос сессии в другой проект — в два клика, с историей.

Взвод, корень транскриптов, поиск живых сессий, остановка процесса, tmux и IDE — двойники;
файлы во временном каталоге. Проверяются свои решения: кого не переносим, что переезжает,
что поднятие идёт с `--resume` в новой папке и что неотменимость у последней ступени.
"""
import json
import time
from pathlib import Path

import pytest

import claude_.session.claude_session_pin as pin
import claude_.session.claude_session_transcript as transcript

_REAL_WAIT = pin._pid_wait  # настоящая: песочница подменяет её своей заглушкой


@pytest.fixture(autouse=True)
def sandbox(tmp_path, monkeypatch):
    """Файлы — во временном каталоге; окружение (живые, остановка, tmux, IDE) — заглушки."""
    projects = tmp_path / 'projects'
    projects.mkdir()
    old, new = tmp_path / 'old', tmp_path / 'new'
    old.mkdir(), new.mkdir()
    monkeypatch.setattr(pin, 'CLAUDE_SESSION_PIN_ARMED', str(tmp_path / 'claude-session-pin.json'))
    monkeypatch.setattr(pin, 'CLAUDE_SESSION_TRANSCRIPT_ROOT', str(projects))
    monkeypatch.setattr(transcript, 'CLAUDE_SESSION_TRANSCRIPT_ROOT', str(projects))
    calls = {'stop': [], 'tmux': [], 'tab': [], 'projects': projects, 'old': old, 'new': new}
    monkeypatch.setattr(pin, 'claude_session_close_stop', lambda row: calls['stop'].append(row['sessionId']) or '')
    monkeypatch.setattr(pin, '_pid_wait', lambda pid, limit=pin.CLAUDE_SESSION_PIN_WAIT: True)
    monkeypatch.setattr(pin, 'claude_session_goal_get', lambda *keys: {})
    monkeypatch.setattr(pin, 'tmux_session_new',
                        lambda name, cwd, command: calls['tmux'].append((name, cwd, command)) or True)
    monkeypatch.setattr(pin, 'jetbrains_tab_attach',
                        lambda cwd, session, strict_only=False: calls['tab'].append(cwd) or '')
    _find(monkeypatch, _row(old, new))
    return calls


def _find(monkeypatch, row):
    """Живая сессия, которую находит поиск, — строка таблицы `claude_session_live_list`."""
    monkeypatch.setattr(pin, 'claude_session_live_find', lambda session_id: dict(row or {}))


def _row(old, new, **fields):
    row = {'sessionId': 'sess-a', 'pid': 4242, 'pane': 'cc:0.1', 'cwd': str(old), 'status': 'idle'}
    row.update(fields)
    return row


def _transcript(calls, cwd, session_id='sess-a', sibling=False):
    """Файл транскрипта (и, по желанию, соседняя папка субагентов) в папке проекта `cwd`."""
    folder = Path(pin._projects_dir(str(cwd)))
    folder.mkdir(parents=True, exist_ok=True)
    file = folder / f'{session_id}.jsonl'
    file.write_text('{}\n', encoding='utf-8')
    if sibling:
        (folder / session_id).mkdir()
        (folder / session_id / 'agent.jsonl').write_text('{}\n', encoding='utf-8')
    return folder, file


def _pin_twice(sandbox, new):
    """Два клика подряд — путь обычный: взвод и перенос."""
    assert pin.claude_session_pin_click('sess-a', str(new)) == 'armed'
    return pin.claude_session_pin_click('sess-a', str(new))


# ————— два клика —————

def test_first_click_arms_and_second_moves(monkeypatch, sandbox):
    """Первый клик только взводит, второй в том же окне — переносит файл и соседнюю папку."""
    src_folder, src_file = _transcript(sandbox, sandbox['old'], sibling=True)
    assert pin.claude_session_pin_click('sess-a', str(sandbox['new'])) == 'armed'
    assert sandbox['stop'] == [], 'пока только взведение'
    assert json.loads(open(pin.CLAUDE_SESSION_PIN_ARMED, encoding='utf-8').read())['sess-a']
    assert pin.claude_session_pin_click('sess-a', str(sandbox['new'])) == 'pinned'
    dst_folder = Path(pin._projects_dir(str(sandbox["new"])))
    assert (dst_folder / 'sess-a.jsonl').exists() and (dst_folder / 'sess-a' / 'agent.jsonl').exists()
    assert not src_file.exists() and not (src_folder / 'sess-a').exists()


def test_second_click_after_window_arms_again(monkeypatch, sandbox):
    """Второй клик позже окна — это новый первый: взвод гаснет сам, переносить по нему нельзя."""
    _transcript(sandbox, sandbox['old'])
    assert pin.claude_session_pin_click('sess-a', str(sandbox['new'])) == 'armed'
    with open(pin.CLAUDE_SESSION_PIN_ARMED, 'w', encoding='utf-8') as handle:
        json.dump({'sess-a': time.time() - pin.CLAUDE_SESSION_PIN_WINDOW - 1}, handle)
    assert pin.claude_session_pin_click('sess-a', str(sandbox['new'])) == 'armed'
    assert sandbox['stop'] == []


def test_armed_drops_expired_entries(sandbox):
    """`claude_session_pin_armed` отдаёт только не погасшие — таблица не краснит зря."""
    with open(pin.CLAUDE_SESSION_PIN_ARMED, 'w', encoding='utf-8') as handle:
        json.dump({'gone': time.time() - pin.CLAUDE_SESSION_PIN_WINDOW - 1,
                   'live': time.time()}, handle)
    assert set(pin.claude_session_pin_armed()) == {'live'}


# ————— отказы —————

def test_dead_session_is_not_armed(monkeypatch, sandbox):
    _find(monkeypatch, None)
    assert pin.claude_session_pin_click('sess-gone', str(sandbox['new'])) == 'сессии sess-gone нет среди живых'


def test_missing_target_folder_is_refused(monkeypatch, sandbox):
    """Папки окна нет на диске — переносить некуда; взвод не ставим."""
    gone = str(sandbox['new'] / '-deleted-')
    assert pin.claude_session_pin_click('sess-a', gone).startswith('папки назначения')
    assert pin.claude_session_pin_armed() == {}


def test_same_project_is_refused(monkeypatch, sandbox):
    """Та же папка (с нормализацией пути) — сессия уже тут, переносить нечего."""
    assert pin.claude_session_pin_click('sess-a', str(sandbox['old']) + '/') == 'сессия уже в этом проекте'


def test_busy_session_is_refused(monkeypatch, sandbox):
    """Сессия работает — процесс ещё дописывает транскрипт, перенос после конца хода."""
    _find(monkeypatch, _row(sandbox['old'], sandbox['new'], status='busy'))
    assert pin.claude_session_pin_click('sess-a', str(sandbox['new'])) == \
        'сессия сейчас работает — перенос после конца хода'


def test_process_that_survives_blocks_the_move(monkeypatch, sandbox):
    """Pid жив по истечении ожидания — транскрипт не трогаем: живой дописал бы в старую папку."""
    src_folder, src_file = _transcript(sandbox, sandbox['old'])
    monkeypatch.setattr(pin, '_pid_wait', lambda pid, limit=pin.CLAUDE_SESSION_PIN_WAIT: False)
    assert 'не завершился' in _pin_twice(sandbox, sandbox['new'])
    assert src_file.exists() and not (Path(pin._projects_dir(str(sandbox["new"]))) / 'sess-a.jsonl').exists()


def test_failed_stop_blocks_the_move(monkeypatch, sandbox):
    """tmux не закрыл панель — до файлов и подавов дело не доходит."""
    _transcript(sandbox, sandbox['old'])
    monkeypatch.setattr(pin, 'claude_session_close_stop', lambda row: 'tmux не закрыл панель cc:0.1')
    assert _pin_twice(sandbox, sandbox['new']) == 'tmux не закрыл панель cc:0.1'
    assert sandbox['tmux'] == []


def test_existing_target_files_are_not_overwritten(monkeypatch, sandbox):
    """В проекте назначения уже есть транскрипт этого id — ничего не затираем, отказ."""
    _transcript(sandbox, sandbox['old'])
    src_folder, src_file = _transcript(sandbox, sandbox['old'])
    _, dst_file = _transcript(sandbox, sandbox['new'])
    assert 'уже есть файлы' in pin.claude_session_pin_click('sess-a', str(sandbox['new']))
    assert dst_file.read_text(encoding='utf-8') == '{}\n'
    assert src_file.exists() and sandbox['stop'] == [], 'отказ до остановки процесса'''


def test_without_transcript_there_is_nothing_to_move(sandbox):
    assert 'не нашлось' in _pin_twice(sandbox, sandbox['new'])


# ————— поднятие в новом проекте —————

def test_reopen_resumes_in_the_new_folder(sandbox):
    """Подъём — порядком restore: tmux-сессия с `--resume <id>` в новой папке + вкладка её IDE."""
    _transcript(sandbox, sandbox['old'])
    assert _pin_twice(sandbox, sandbox['new']) == 'pinned'
    name, cwd, command = sandbox['tmux'][0]
    assert name == 'cc-pin-4242' and cwd == str(sandbox['new'])
    joined = ' '.join(command)
    assert '-- --resume sess-a' in joined, 'флаги claude — после `--`, как у подъёма'
    assert sandbox['tab'] == [str(sandbox['new'])]


def test_reopen_wakes_goal_rounds(monkeypatch, sandbox):
    """Живая цель переживает перенос — первая реплика поднятой сессии `g +` (как в restore)."""
    _transcript(sandbox, sandbox['old'])
    monkeypatch.setattr(pin, 'claude_session_goal_get', lambda *keys: {'kind': 'goal'})
    assert _pin_twice(sandbox, sandbox['new']) == 'pinned'
    assert "'g +'" in ' '.join(sandbox['tmux'][0][2])


def test_paused_goal_is_not_woken(monkeypatch, sandbox):
    """Приостановленную человеком цель перенос не будим."""
    _transcript(sandbox, sandbox['old'])
    monkeypatch.setattr(pin, 'claude_session_goal_get', lambda *keys: {'kind': 'goal', 'held_at': 1})
    assert _pin_twice(sandbox, sandbox['new']) == 'pinned'
    assert "'g +'" not in ' '.join(sandbox['tmux'][0][2])


def test_failed_reopen_keeps_moved_files(monkeypatch, sandbox):
    """tmux не поднял — причина, но файлы уже в новом проекте: человек поднимет сам."""
    src_folder, src_file = _transcript(sandbox, sandbox['old'])
    monkeypatch.setattr(pin, 'tmux_session_new', lambda name, cwd, command: False)
    reason = _pin_twice(sandbox, sandbox['new'])
    assert 'claude --resume sess-a' in reason
    assert not src_file.exists() and (Path(pin._projects_dir(str(sandbox["new"]))) / 'sess-a.jsonl').exists()


# ————— ожидание смерти процесса —————

def test_pid_wait_gives_up_when_process_survives(monkeypatch):
    """`/proc/<pid>` не исчез за лимит — False; время в тесте идёт по шагам."""
    monkeypatch.setattr(pin.os.path, 'exists', lambda path: True)
    monkeypatch.setattr(pin.time, 'sleep', lambda seconds: None)
    clock = iter(range(1000))
    monkeypatch.setattr(pin.time, 'time', lambda: float(next(clock)))
    assert _REAL_WAIT(1, limit=3) is False


def test_pid_wait_sees_the_death(monkeypatch):
    monkeypatch.setattr(pin.os.path, 'exists', lambda path: False)
    assert _REAL_WAIT(1) is True
