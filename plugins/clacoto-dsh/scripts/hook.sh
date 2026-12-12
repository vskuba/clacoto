#!/bin/sh
# Запускатель хуков плагина clacoto-dsh: найти clacoto, выбрать интерпретатор, позвать логику.
# Две дороги: относительный путь — установка маркетплейса, хук идёт через запускатель
# родительского слоя (`claude_plugin_hook.py`) — тот же маршрут, то же «в чужом проекте
# молчать» и та же дедупликация в settings.json; абсолютный — мост DSH (`hooks-sync`),
# прямой запуск, как до разделения плагинов: мост обязан идти в любой сессии.
# Clacoto не нашло — молчаливый 0: без него этот плагин ничего не делает и ломать сессию не вправе.
set -u
SELF=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
# запускатель лежит на этаж ниже корня плагина: <clacoto-dsh>/scripts/
ROOT=$(dirname -- "$SELF")

# Выключатели — здесь, в sh, а не в json: без них не поднимаем даже интерпретатор,
# а hooks.json перечисляет все записи всегда. Хуки dsh больше не спрашивают env —
# включённость плагина и есть их выключатель; по-прежнему факультативна только
# застава дизайна: её включает userConfig `design_review` (или устаревший env).
case "${1:-}" in
    */claude_gate_design_review_live.py)
        opt=$(printf '%s' "${CLAUDE_PLUGIN_OPTION_DESIGN_REVIEW:-${CLACOTO_PLUGIN_DESIGN_REVIEW:-}}" \
              | tr 'A-Z' 'a-z')
        case $opt in 1|true|yes|on) ;; *) exit 0 ;; esac ;;
esac

CLACOTO_DSH_ROOT=$ROOT
. "$SELF/clacoto_root.sh"
CLACOTO=$(clacoto_root) || exit 0

# Интерпретатор — тем же порядком, что у clacoto: ответ userConfig `python`
# (CLAUDE_PLUGIN_OPTION_PYTHON) или устаревшие env (CLACOTO_PLUGIN_PYTHON, CLACOTO_PYTHON),
# .venv проекта (он под рукой в cwd), venv clacoto в data-каталоге (из CLAUDE_PLUGIN_DATA —
# для хука этого плагина она указывает на каталог clacoto-dsh, поэтому плюс glob по имени),
# иначе python3.
PY=""
for cand in "${CLAUDE_PLUGIN_OPTION_PYTHON:-}" "${CLACOTO_PLUGIN_PYTHON:-}" "${CLACOTO_PYTHON:-}"; do
    [ -n "$cand" ] && [ -x "$cand" ] && PY="$cand" && break
done
[ -z "$PY" ] && [ -x "$PWD/.venv/bin/python" ] && PY="$PWD/.venv/bin/python"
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
case $TARGET in
    # абсолютный путь — мост DSH: напрямую, решение за самим хуком
    /*) exec "$PY" "$TARGET" "$@" || exit 0 ;;
esac
exec "$PY" "$CLACOTO/harness/claude_/plugin/claude_plugin_hook.py" "$TARGET" "$@" || exit 0
