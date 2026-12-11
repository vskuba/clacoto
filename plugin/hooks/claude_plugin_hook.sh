#!/bin/sh
# Запускатель хуков плагина clacoto: выбрать интерпретатор и позвать логику.
# Строки в hooks.json — только про этот файл: пути кэша меняются с каждым обновлением
# плагина, адрес внутри — всегда собственный (${CLAUDE_PLUGIN_ROOT} сюда же подставлен).
#
# Интерпретатор: .venv проекта (он под рукой в cwd), venv плагина в data-каталоге
# (из CLAUDE_PLUGIN_DATA, а без неё — glob-ом по имени каталога), иначе python3:
# логика запускателя (`plugin/claude_/plugin/claude_plugin_hook.py`) — stdlib-овая, на ней
# держится и «в чужом проекте молчать», и «такой хук уже в settings.json — молчать».
#
# Хук не имеет права ломать сессию: не запустилось решительно ничего — 0 и тишина.
set -u
SELF=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
# запускатель лежит на два этажа ниже корня: <core>/plugin/hooks/
ROOT=$(dirname -- "$(dirname -- "$SELF")")

# Факультативные хуки (таблица CLAUDE_PLUGIN_HOOKS_OPTIONAL): пока переменная не
# выставлена в 1 — молча 0, ещё до выбора интерпретатора. Имена проверяет тест.
case "${1:-}" in
    */claude_gate_design_review_live.py)
        [ "${CLACOTO_PLUGIN_DESIGN_REVIEW:-}" = "1" ] || exit 0 ;;
    */claude_gate_dsh_*|*/claude_hook_dsh_*)
        [ "${CLACOTO_PLUGIN_DSH:-}" = "1" ] || exit 0 ;;
esac

PY=""
[ -x "$PWD/.venv/bin/python" ] && PY="$PWD/.venv/bin/python"
if [ -z "$PY" ] && [ -n "${CLAUDE_PLUGIN_DATA:-}" ] && [ -x "$CLAUDE_PLUGIN_DATA/venv/bin/python" ]; then
    PY="$CLAUDE_PLUGIN_DATA/venv/bin/python"
fi
if [ -z "$PY" ]; then
    for c in "$HOME"/.claude/plugins/data/clacoto*/venv/bin/python; do
        [ -x "$c" ] && PY=$c && break
    done
fi
[ -n "$PY" ] || PY=python3

# Корень плагина в PYTHONPATH: логика зовётся файлом, а ей нужен пакет `claude_`
# (те же пути дальше подхватят дочерние хуки — PYTHONPATH наследуется).
export PYTHONPATH="$ROOT${PYTHONPATH:+:$PYTHONPATH}"
exec "$PY" "$ROOT/plugin/claude_/plugin/claude_plugin_hook.py" "$@" || exit 0
