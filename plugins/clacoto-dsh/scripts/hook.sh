#!/bin/sh
# Запускатель хуков плагина clacoto-dsh: найти clacoto, выбрать интерпретатор, позвать логику.
# Своей логики у этого плагина нет: хуки идут через запускатель родительского слоя
# (`claude_plugin_hook.py`), которому передаём АБСОЛЮТНЫЙ путь своего хук-файла — отсюда
# тот же маршрут, то же «в чужом проекте молчать» и та же дедупликация в settings.json.
# Clacoto не нашло — молчаливый 0: без него этот плагин ничего не делает и ломать сессию не вправе.
set -u
SELF=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
# запускатель лежит на этаж ниже корня плагина: <clacoto-dsh>/scripts/
ROOT=$(dirname -- "$SELF")

# Факультативные группы: выключатель — здесь, в sh, а не в json — без переменной
# не поднимаем даже интерпретатор, а hooks.json перечисляет все записи всегда.
case "${1:-}" in
    */claude_gate_design_review_live.py)
        [ "${CLACOTO_PLUGIN_DESIGN_REVIEW:-}" = "1" ] || exit 0 ;;
    */claude_gate_dsh_*|*/claude_hook_dsh_*)
        [ "${CLACOTO_PLUGIN_DSH:-}" = "1" ] || exit 0 ;;
esac

CLACOTO_DSH_ROOT=$ROOT
. "$SELF/clacoto_root.sh"
CLACOTO=$(clacoto_root) || exit 0

# Интерпретатор — тем же порядком, что у clacoto: .venv проекта (он под рукой в cwd),
# venv clacoto в data-каталоге (из CLAUDE_PLUGIN_DATA — для хука этого плагина она
# указывает на каталог clacoto-dsh, поэтому плюс glob по имени), иначе python3.
PY=""
[ -x "$PWD/.venv/bin/python" ] && PY="$PWD/.venv/bin/python"
if [ -z "$PY" ]; then
    for c in "$HOME"/.claude/plugins/data/clacoto*/venv/bin/python; do
        case $c in *clacoto-dsh*) continue ;; esac   # venv соседа (clacoto-dsh) не наш
        [ -x "$c" ] && PY=$c && break
    done
fi
[ -n "$PY" ] || PY=python3

# PYTHONPATH: корень clacoto (пакеты `claude_`/`project_`, sitecustomize сама раскладывает
# этажи), его harness и свой harness (пакет `claude_dsh`).
export PYTHONPATH="$CLACOTO:$CLACOTO/harness:$ROOT/harness${PYTHONPATH:+:$PYTHONPATH}"

case ${1:-} in
    /*) TARGET=$1 ;;
    *)  TARGET=$ROOT/$1 ;;
esac
shift
exec "$PY" "$CLACOTO/harness/claude_/plugin/claude_plugin_hook.py" "$TARGET" "$@" || exit 0
