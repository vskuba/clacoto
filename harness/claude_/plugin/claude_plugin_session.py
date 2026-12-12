"""
SessionStart плагина: одна подсказка в контекст сессии, без единой лишней секунды.

Хук обязан уложиться в секунду — он стоит в начале каждой сессии на любой машине.
Поэтому здесь ровно два расхода: разобрать stdin и найти признаки проекта; всё
дорогое — фоном, отдельным процессом.

Что попадает в `additionalContext`:

* **проект без Clacoto** (нет `.clacoto/`, `project_ai/`, `clacoto/`, `py_modules/`) —
  две-три строки напоминания, что плагин здесь молчит, а `cct find` доступен и так;
  заставы в таких проектах не пишутся и не срабатывают (`claude_plugin_hook`), чтобы
  установка плагина в пользовательский scope не начала вдруг блокировать запись кода
  повсюду;
* **проект Clacoto** — 5–8 строк: где искать (`cct find`), где лежат проектные и
  универсальные инструменты и куда их коммитить (копия плагина — read-only кэш).
  Если в `CLAUDE.md` уже есть секция `clacoto:begin` (её раскладывает `cct_setup`),
  повторять нечего — блок пропускается;
* **venv data-каталога ещё не свежий** (хеш требований не совпал или не записан) —
  одна строка, что окружение ставится в фоне в data-каталог плагина (лог там же),
  со ссылкой на лог; переустановка — только при смене хеша требований, venv
  переиспользуется. Ставка идёт отдельным процессом с lock-файлом: одновременных
  сессий много, venv должен завестись один раз.

⚠ `CLAUDE.md` плагина Claude Code не грузит — это и есть канал коротких инструкций
вместе с навыками `/clacoto:find`, `/clacoto:setup`, `/clacoto:tool-new`.
"""
import hashlib
import json
import os
import subprocess
import sys
import time
from pathlib import Path

from claude_.plugin.claude_plugin_launcher import (CLAUDE_PLUGIN_ROOT,
                                                   claude_plugin_launcher_data_dir,
                                                   claude_plugin_launcher_everywhere,
                                                   claude_plugin_launcher_project)

# Маркер секции инструментов в CLAUDE.md — тот же, что у `project_tools` (сверяется
# подстрокой, чтобы не тянуть тяжёлый модуль ради одной константы).
CLAUDE_PLUGIN_SESSION_CLAUDE_MARK = 'clacoto:begin'

# Age lock-файла, после которого ставка считается брошенной (сессия умерла в середине).
CLAUDE_PLUGIN_SESSION_LOCK_STALE = 4 * 3600

# Файл в data-каталоге: sha256 требований, под которые поставлен venv. Не совпал —
# фоновая переустановка (venv переиспользуется, pip доставляет недостающее).
CLAUDE_PLUGIN_SESSION_HASH_FILE = 'venv-requirements.sha256'

# Файлы требований, под которые ставится venv плагина (docs подключается `-r` из tools).
CLAUDE_PLUGIN_SESSION_REQUIREMENTS = ('requirements-tools.txt', 'requirements-doc.txt')

# Напоминание для проектов без Clacoto: коротко и по делу.
CLAUDE_PLUGIN_SESSION_REMINDER = (
    'Плагин clacoto: этот проект к общему слою не подключён — заставы тут молчат.\n'
    'Быстрое из любого каталога: `cct find "<что нужно>"` — поиск по слою, `cct list` — список.\n'
    'Подключить слой к проекту — `/clacoto:setup` (git submodule + `cct`).')

# Блок для проектов Clacoto (когда в CLAUDE.md нет своей секции).
CLAUDE_PLUGIN_SESSION_CONTEXT = (
    'Плагин clacoto — общий слой инструментов; порядок тот же, что в CLAUDE.md слоя:\n'
    '1. Перед правкой кода и вместо новых хелперов: `cct find "<что нужно>"` (в проекте '
    '— `cct find`, если он есть); `cct list` — весь список.\n'
    '2. Инструменты проекта — `.clacoto/tools/<тема>_/`, универсальные — submodule '
    '`.clacoto/core/` '
    '(установленный плагин — его read-only кэш: правки только в git-копию слоя).\n'
    '3. Новый инструмент — `/clacoto:tool-new`, развернуть слой в проект — `/clacoto:setup`.')


def claude_plugin_session_run(payload: bytes) -> int:
    """Один вызов SessionStart: напечатать additionalContext, запустить ставку venv.

    Args:
        payload: stdin хука — JSON с `cwd` и `source`.

    Returns:
        int: всегда 0; собственные поломки — тихо, сессия не виновата.
    """
    try:
        data = json.loads(payload.decode('utf-8', errors='replace') or '{}')
        lines = claude_plugin_session_say(str(data.get('cwd') or '') or None)
        if lines:
            print(json.dumps({'hookSpecificOutput': {'hookEventName': 'SessionStart',
                                                     'additionalContext': lines}},
                             ensure_ascii=False))
    except Exception:                                   # noqa: BLE001 — молча и 0
        pass
    return 0


def claude_plugin_session_say(cwd=None) -> str:
    """Что сказать в начале сессии: '' — молчать (в том числе «всё уже сказано в CLAUDE.md»).

    Args:
        cwd: каталог сессии из ввода хука.

    Returns:
        str: текст `additionalContext` (пусто — выводить нечего).
    """
    # venv data-каталога заводится в любой сессии — хуки и `cct` берут его из любого проекта.
    venv_line = _ensure_venv()
    root = claude_plugin_launcher_project(cwd)
    if root is None:
        if claude_plugin_launcher_everywhere():       # заставы включены везде
            reminder = CLAUDE_PLUGIN_SESSION_REMINDER.replace(
                'заставы тут молчат', 'но заставы работают и тут')
        else:
            reminder = CLAUDE_PLUGIN_SESSION_REMINDER
        return '\n'.join(part for part in (reminder, venv_line) if part)
    parts = []
    if not _has_claude_section(root):
        parts.append(CLAUDE_PLUGIN_SESSION_CONTEXT)
    if venv_line:
        parts.append(venv_line)
    return '\n'.join(parts)


# ------------------------------------------------------------------ internals

def _has_claude_section(root: Path) -> bool:
    """Есть ли в CLAUDE.md секция инструментов слоя (тогда повторять нечего)."""
    try:
        return CLAUDE_PLUGIN_SESSION_CLAUDE_MARK in (root / 'CLAUDE.md').read_text(
            encoding='utf-8', errors='replace')
    except OSError:
        return False


def _ensure_venv() -> str:
    """Строка о фоновой ставке venv (или ''), если ставку пора запустить.

    venv data-каталога заводится всегда:requirements ставятся под его хеш, хеш лежит
    рядом — совпал, venv свежий и молчим; не совпал (требования поменялись) — фоновая
    переустановка, venv переиспользуется. Ставка — один процесс на машину: lock-файл
    в data-каталоге, бросившийся старше `..._LOCK_STALE` — брошенная ставка.
    """
    data = claude_plugin_launcher_data_dir()
    try:
        data.mkdir(parents=True, exist_ok=True)
    except OSError:
        return ''
    want = _venv_requirements_hash()
    if want and _venv_hash_stored(data) == want:
        return ''                                    # venv свежий — строка не нужна
    lock = data / 'venv-install.lock'
    log = data / 'venv-install.log'
    if not _acquire_lock(lock):
        return f'Слой clacoto: окружение уже ставится в фоне — {log}.'
    script = (f'trap "rm -f {lock}" EXIT; {sys.executable} -m venv {data}/venv && '
              f'{data}/venv/bin/pip install -q -r {CLAUDE_PLUGIN_ROOT}/requirements-tools.txt && '
              f"printf %s '{want}' > {data}/{CLAUDE_PLUGIN_SESSION_HASH_FILE}")
    with open(log, 'ab') as log_file:
        subprocess.Popen(['/bin/sh', '-c', script], stdout=log_file, stderr=log_file,
                         stdin=subprocess.DEVNULL, start_new_session=True,
                         env={**os.environ, 'HOME': str(Path.home())})
    return (f'Слой clacoto: venv с зависимостями ставится в фоне в {data}/venv '
            f'(лог {log.name}, ~минута); до этого `cct find` работает на голом python3.')


def _venv_requirements_hash() -> str:
    """sha256 файлов требований (tools и подключаемый им docs); пусто — читать нечего."""
    parts = []
    for name in CLAUDE_PLUGIN_SESSION_REQUIREMENTS:
        try:
            parts.append((CLAUDE_PLUGIN_ROOT / name).read_bytes())
        except OSError:
            continue
    return hashlib.sha256(b'\n'.join(parts)).hexdigest() if parts else ''


def _venv_hash_stored(data: Path) -> str:
    """Какой хеш требований записан рядом с venv (пусто — не записан или не читается)."""
    try:
        return (data / CLAUDE_PLUGIN_SESSION_HASH_FILE).read_text(encoding='utf-8').strip()
    except OSError:
        return ''


def _acquire_lock(lock: Path) -> bool:
    """Взять lock-файл ставки: O_EXCL, с зачисткой брошенной ставки."""
    try:
        if lock.exists() and time.time() - lock.stat().st_mtime > CLAUDE_PLUGIN_SESSION_LOCK_STALE:
            lock.unlink(missing_ok=True)
        fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        os.write(fd, str(os.getpid()).encode())
        os.close(fd)
        return True
    except OSError:
        return False
