"""
SessionStart плагина: одна подсказка в контекст сессии, без единой лишней секунды.

Хук обязан уложиться в секунду — он стоит в начале каждой сессии на любой машине.
Поэтому здесь ровно три расхода: разобрать stdin, найти признаки проекта и (только
когда нужно) одна короткая проба импорта. Ничего долгого — только фоном.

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
* **нет ни одного пригодного интерпретатора со зависимостями** — одна строка, что
  окружение ставится в фоне в data-каталог плагина (лог там же), со ссылкой на лог.
  Ставка идёт отдельным процессом с lock-файлом: одновременных сессий много, venv
  должен завестись один раз.

⚠ `CLAUDE.md` плагина Claude Code не грузит — это и есть канал коротких инструкций
вместе с навыками `/clacoto:find`, `/clacoto:setup`, `/clacoto:tool-new`.
"""
import json
import os
import subprocess
import sys
import time
from pathlib import Path

from claude_.plugin.claude_plugin_launcher import (CLAUDE_PLUGIN_ROOT,
                                                   claude_plugin_launcher_data_dir,
                                                   claude_plugin_launcher_project,
                                                   claude_plugin_launcher_python,
                                                   claude_plugin_launcher_python_ready)

# Маркер секции инструментов в CLAUDE.md — тот же, что у `project_tools` (сверяется
# подстрокой, чтобы не тянуть тяжёлый модуль ради одной константы).
CLAUDE_PLUGIN_SESSION_CLAUDE_MARK = 'clacoto:begin'

# Age lock-файла, после которого ставка считается брошенной (сессия умерла в середине).
CLAUDE_PLUGIN_SESSION_LOCK_STALE = 4 * 3600

# Сколько ждать ответа уже установленного интерпретатора; timeout — «не готов».
CLAUDE_PLUGIN_SESSION_PROBE_TIMEOUT = 2

# Напоминание для проектов без Clacoto: коротко и по делу.
CLAUDE_PLUGIN_SESSION_REMINDER = (
    'Плагин clacoto: этот проект к общему слою не подключён — заставы тут молчат.\n'
    'Быстрое из любого каталога: `cct find "<что нужно>"` — поиск по слою, `cct list` — список.\n'
    'Подключить слой к проекту — `/clacoto:setup` (git submodule + `.clacoto/bin/cct`).')

# Блок для проектов Clacoto (когда в CLAUDE.md нет своей секции).
CLAUDE_PLUGIN_SESSION_CONTEXT = (
    'Плагин clacoto — общий слой инструментов; порядок тот же, что в CLAUDE.md слоя:\n'
    '1. Перед правкой кода и вместо новых хелперов: `cct find "<что нужно>"` (в проекте '
    '— `.clacoto/bin/cct find`, если он есть); `cct list` — весь список.\n'
    '2. Инструменты проекта — `.clacoto/src/<тема>_/`, универсальные — submodule '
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
    root = claude_plugin_launcher_project(cwd)
    if root is None:
        if os.environ.get('CLACOTO_PLUGIN_EVERYWHERE', '') == '1':   # заставы включены везде
            return CLAUDE_PLUGIN_SESSION_REMINDER.replace('заставы тут молчат', 'но заставы работают и тут')
        return CLAUDE_PLUGIN_SESSION_REMINDER
    parts = []
    if not _has_claude_section(root):
        parts.append(CLAUDE_PLUGIN_SESSION_CONTEXT)
    venv_line = _ensure_venv(root)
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


def _ensure_venv(root: Path) -> str:
    """Строка о фоновой ставке venv (или ''), если пригодного интерпретатора нет.

    Годным считается тот, что импортирует слой и dotenv: на голом python3 заставы
    молчат, а инструменты с зависимостями падают. Ставка — один процесс на машину:
    lock-файл в data-каталоге, бросившийся старше `..._LOCK_STALE` — брошенная ставка.
    """
    py = claude_plugin_launcher_python(root)
    if py and claude_plugin_launcher_python_ready(py, timeout=CLAUDE_PLUGIN_SESSION_PROBE_TIMEOUT):
        return ''
    data = claude_plugin_launcher_data_dir()
    try:
        data.mkdir(parents=True, exist_ok=True)
    except OSError:
        return ''
    lock = data / 'venv-install.lock'
    log = data / 'venv-install.log'
    if not _acquire_lock(lock):
        return f'Слой clacoto: окружение уже ставится в фоне — {log}.'
    script = (f'trap "rm -f {lock}" EXIT; {sys.executable} -m venv {data}/venv && '
              f'{data}/venv/bin/pip install -q -r {CLAUDE_PLUGIN_ROOT}/requirements-tools.txt')
    with open(log, 'ab') as log_file:
        subprocess.Popen(['/bin/sh', '-c', script], stdout=log_file, stderr=log_file,
                         stdin=subprocess.DEVNULL, start_new_session=True,
                         env={**os.environ, 'HOME': str(Path.home())})
    return (f'Слой clacoto: venv с зависимостями ставится в фоне в {data}/venv '
            f'(лог {log.name}, ~минута); до этого `cct find` работает на голом python3.')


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
