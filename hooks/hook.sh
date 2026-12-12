#!/bin/sh
# Запускатель хуков плагина clacoto: выбрать интерпретатор и позвать логику.
# Строки в hooks.json — только про этот файл: пути кэша меняются с каждым обновлением
# плагина, адрес внутри — всегда собственный (${CLAUDE_PLUGIN_ROOT} сюда же подставлен).
#
# Интерпретатор: ответ userConfig `python` (CLAUDE_PLUGIN_OPTION_PYTHON) или устаревшие env
# (CLACOTO_PLUGIN_PYTHON, CLACOTO_PYTHON), затем .venv проекта (он под рукой в cwd),
# venv плагина в data-каталоге (из CLAUDE_PLUGIN_DATA, а без неё — glob-ом по имени
# каталога), иначе python3: логика запускателя
# (`scripts/claude_plugin/claude_plugin_hook.py`) — stdlib-овая, на ней держится и
# «в чужом проекте молчать», и «такой хук уже в settings.json — молчать».
#
# Хук не имеет права ломать сессию: не запустилось решительно ничего — 0 и тишина.
set -u
SELF=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
# запускатель лежит в `hooks/` рядом с hooks.json: корень — на этаж выше файла
ROOT=$(dirname -- "$SELF")

PY=""
# Явный интерпретатор: userConfig `python`, затем устаревшие env — первое исполняемое.
for cand in "${CLAUDE_PLUGIN_OPTION_PYTHON:-}" "${CLACOTO_PLUGIN_PYTHON:-}" "${CLACOTO_PYTHON:-}"; do
    [ -n "$cand" ] && [ -x "$cand" ] && PY="$cand" && break
done
[ -z "$PY" ] && [ -x "$PWD/.venv/bin/python" ] && PY="$PWD/.venv/bin/python"
if [ -z "$PY" ] && [ -n "${CLAUDE_PLUGIN_DATA:-}" ] && [ -x "$CLAUDE_PLUGIN_DATA/venv/bin/python" ]; then
    PY="$CLAUDE_PLUGIN_DATA/venv/bin/python"
fi
if [ -z "$PY" ]; then
    for c in "$HOME"/.claude/plugins/data/clacoto*/venv/bin/python; do
        case $c in *clacoto-dsh*) continue ;; esac   # venv соседа (clacoto-dsh) не наш
        [ -x "$c" ] && PY=$c && break
    done
fi
[ -n "$PY" ] || PY=python3

# Корень плагина в PYTHONPATH: логика зовётся файлом, а ей нужны пакеты этажей
# `hooks/` и `scripts/` (те же пути дальше подхватят дочерние хуки — PYTHONPATH наследуется).
export PYTHONPATH="$ROOT${PYTHONPATH:+:$PYTHONPATH}"
exec "$PY" "$ROOT/scripts/claude_plugin/claude_plugin_hook.py" "$@" || exit 0
