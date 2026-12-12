"""Перенести сессию Claude Code в другой проект — в два клика, с историей.

Первый клик по «⚑» **взводит** перенос (значок краснеет), второй в течение
`CLAUDE_SESSION_PIN_WINDOW` секунд — переносит; второго клика нет — взвод гаснет сам
(тот же порядок, что у закрытия `claude_session_close`). Папку назначения подставляет
статусная строка того окна, где стоит значок: окно смотрит на проект X — значит, в X и
переносим.

Перенос — три шага, и каждый обязан удаться, иначе сессия осталась прежней:

* процесс сессии завершается как у кнопки ✖ (`claude_session_close_stop`) и ждём, пока
  pid действительно исчез — живой процесс дописал бы транскрипт в старую папку после переноса;
* транскрипт `<sessionId>.jsonl` и соседняя папка `<sessionId>/` (журналы субагентов)
  переезжают из `~/.claude/projects/<слаг(старой)>/` в `<слаг(новой)>/` — ничего не
  затираем: нашлась цель — отказ;
* сессия поднимается в новой папке с `--resume <sessionId>` тем же порядком, что подъём
  после перезагрузки (`claude_session_restore`): сессия tmux + вкладка IDE, где открыт
  новый проект.

⚠ Не удалось поднять — причина, но файлы уже на месте: человек поднимет сам
`claude --resume <sessionId>` в новом проекте. Полутранскриптов не бывает: перенос —
последнее необратимое действие, всё до него обратимо.
"""
import json
import os
import re
import shlex
import shutil
import time

from claude_.session.claude_session_close import claude_session_close_stop
from claude_.session.claude_session_goal import claude_session_goal_get
from claude_.session.claude_session_live import claude_session_live_find
from claude_.session.claude_session_transcript import CLAUDE_SESSION_TRANSCRIPT_ROOT, \
    claude_session_transcript_path
from jetbrains_.jetbrains_tab import jetbrains_tab_attach
from tmux_.tmux_ import tmux_session_new

# Сколько секунд взвод ждёт второго клика.
CLAUDE_SESSION_PIN_WINDOW = 10

# Взведённые переносы: {sessionId: когда взвели}.
CLAUDE_SESSION_PIN_ARMED = '~/.cache/claude-session-pin.json'

# Сколько ждать, пока процесс сессии действительно умрёт после остановки: живой pid
# дописал бы транскрипт в старую папку уже после переноса файла.
CLAUDE_SESSION_PIN_WAIT = 10.0


def claude_session_pin_click(session_id: str, cwd: str) -> str:
    """Клик по «⚑»: первый — взвести, второй в пределах окна — перенести сессию в проект `cwd`.

    Args:
        cwd: папка проекта того окна, где стоит значок, — её подставляет статусная строка.

    Returns:
        «armed» — взведено, ждёт второго клика; «pinned» — перенесена; иначе причина отказа.
    """
    row = claude_session_live_find(session_id)
    if not row:
        return f'сессии {session_id} нет среди живых'
    if not cwd or not os.path.isdir(cwd):
        return f'папки назначения «{cwd}» нет на диске — переносить некуда'
    if os.path.realpath(row['cwd']) == os.path.realpath(cwd):
        return 'сессия уже в этом проекте'
    if row.get('status') == 'busy':
        return 'сессия сейчас работает — перенос после конца хода'
    if _target_taken(session_id, cwd):
        return 'в проекте назначения уже есть файлы этой сессии — перенос отменён'
    armed = claude_session_pin_armed()
    if row['sessionId'] not in armed:
        armed[row['sessionId']] = time.time()
        _armed_save(armed)
        return 'armed'
    armed.pop(row['sessionId'], None)
    _armed_save(armed)
    return _session_move(row, cwd)


def claude_session_pin_armed() -> dict:
    """Взведённые и ещё не погасшие переносы: `{sessionId: когда взвели}`."""
    try:
        with open(os.path.expanduser(CLAUDE_SESSION_PIN_ARMED), encoding='utf-8') as handle:
            armed = json.load(handle)
    except (OSError, ValueError):
        return {}
    now = time.time()
    return {sid: at for sid, at in armed.items() if now - float(at) < CLAUDE_SESSION_PIN_WINDOW}


def _session_move(row: dict, cwd: str) -> str:
    """Остановить, дождаться смерти процесса, перенести транскрипт, поднять в новом проекте."""
    reason = claude_session_close_stop(row)
    if reason:
        return reason
    if not _pid_wait(row['pid']):
        return f'процесс {row["pid"]} не завершился за {int(CLAUDE_SESSION_PIN_WAIT)} с — переносить рано'
    reason = _transcript_move(row['sessionId'], row['cwd'], cwd)
    if reason:
        return reason
    reason = _session_reopen(row['sessionId'], cwd, row['pid'])
    return 'pinned' if not reason else reason


def _target_taken(session_id: str, new_cwd: str) -> bool:
    # есть ли в папке назначения файл или соседняя папка этого id — затираем никогда;
    # та же проверка продублирована перед самым переездом (на случай гонки).
    folder = _projects_dir(new_cwd)
    return (os.path.exists(os.path.join(folder, f'{session_id}.jsonl'))
            or os.path.isdir(os.path.join(folder, session_id)))


def _transcript_move(session_id: str, old_cwd: str, new_cwd: str) -> str:
    """Переезд транскрипта и соседней папки субагентов в папку проекта назначения."""
    src = claude_session_transcript_path(session_id, old_cwd)
    old_dir = os.path.dirname(src) if src else _projects_dir(old_cwd)
    src_sibling = os.path.join(old_dir, session_id)
    if not src and not os.path.isdir(src_sibling):
        return f'транскрипта сессии {session_id} не нашлось — переносить нечего'
    if _target_taken(session_id, new_cwd):
        return 'в проекте назначения уже есть файлы этой сессии — перенос отменён'
    new_dir = _projects_dir(new_cwd)
    dst = os.path.join(new_dir, f'{session_id}.jsonl')
    dst_sibling = os.path.join(new_dir, session_id)
    try:
        os.makedirs(new_dir, exist_ok=True)
        if src:
            shutil.move(src, dst)
        if os.path.isdir(src_sibling):
            shutil.move(src_sibling, dst_sibling)
    except OSError as error:
        return f'файл сессии не перенесён: {error}'
    return ''


def _session_reopen(session_id: str, cwd: str, pid: int) -> str:
    """Поднять сессию в новой папке с `--resume` — порядком подъёма после перезагрузки.

    Флаг `--` перед флагами `claude` обязателен (иначе claude-shell отвечает
    «unrecognized arguments», и сессия tmux закрывается молча); имя tmux-сессии с pid
    старой — чтобы повторный перенос не столкнулся с ещё живой.
    """
    # цель переживает перенос в своём файле, раунды (`/loop`) — нет: первая реплика
    # поднятой сессии — `g +` (приостановленную цель не будим), как у claude_session_restore_run.
    stored = claude_session_goal_get(session_id)
    resume = " 'g +'" if stored and not stored.get('held_at') else ''
    name = f'cc-pin-{pid}'
    command = ['bash', '-ic', f"exec claude-shell -- --resume {shlex.quote(session_id)}{resume}"]
    if not tmux_session_new(name, cwd, command):
        return (f'tmux не открыл сессию «{name}» — подними сам: '
                f'claude --resume {session_id} в новом проекте')
    # вкладка — только в IDE, где открыт новый проект; нет её — сессия «скрыта», клик выведет.
    jetbrains_tab_attach(cwd, name, strict_only=True)
    return ''


def _projects_dir(cwd: str) -> str:
    # папка проекта в `~/.claude/projects`: путь, где всё кроме латиницы и цифр — `-`
    # (то же правило, что у `claude_session_transcript_path`).
    return os.path.join(os.path.expanduser(CLAUDE_SESSION_TRANSCRIPT_ROOT),
                        re.sub(r'[^A-Za-z0-9]', '-', cwd))


def _pid_wait(pid: int, limit: float = CLAUDE_SESSION_PIN_WAIT) -> bool:
    """Дождался ли процесс смерти: `/proc/<pid>` исчез — умер; кончилось время — False."""
    until = time.time() + limit
    while os.path.exists(f'/proc/{pid}'):
        if time.time() >= until:
            return False
        time.sleep(0.2)
    return True


def _armed_save(armed: dict) -> None:
    path = os.path.expanduser(CLAUDE_SESSION_PIN_ARMED)
    tmp = f'{path}.{os.getpid()}.tmp'
    try:
        with open(tmp, 'w', encoding='utf-8') as handle:
            json.dump(armed, handle)
        os.replace(tmp, path)
    except OSError:
        pass
