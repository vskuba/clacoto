#!/bin/sh
# Launcher of the clacoto plugin hooks: pick an interpreter and call the logic.
# Lines in hooks.json are only about this file: cache paths change with every plugin
# update, the address inside is always own (${CLAUDE_PLUGIN_ROOT} is substituted here too).
#
# Interpreter: the userConfig `python` answer (CLAUDE_PLUGIN_OPTION_PYTHON) or the legacy env
# (CLACOTO_PLUGIN_PYTHON, CLACOTO_PYTHON), then the project's .venv (at hand in cwd),
# the plugin venv in the data directory (from CLAUDE_PLUGIN_DATA, and without it — a glob by directory
# name), otherwise python3: the launcher's logic
# (`scripts/claude_plugin/claude_plugin_hook.py`) is stdlib-only, and it upholds both
# "stay silent in a foreign project" and "such a hook is already in settings.json — stay silent".
#
# The hook has no right to break the session: absolutely nothing started — 0 and silence.
set -u
SELF=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
# the launcher sits in `hooks/` next to hooks.json: the root is one floor above the file
ROOT=$(dirname -- "$SELF")

PY=""
# Explicit interpreter: userConfig `python`, then the legacy env — the first executable one.
for cand in "${CLAUDE_PLUGIN_OPTION_PYTHON:-}" "${CLACOTO_PLUGIN_PYTHON:-}" "${CLACOTO_PYTHON:-}"; do
    [ -n "$cand" ] && [ -x "$cand" ] && PY="$cand" && break
done
[ -z "$PY" ] && [ -x "$PWD/.venv/bin/python" ] && PY="$PWD/.venv/bin/python"
if [ -z "$PY" ] && [ -n "${CLAUDE_PLUGIN_DATA:-}" ] && [ -x "$CLAUDE_PLUGIN_DATA/venv/bin/python" ]; then
    PY="$CLAUDE_PLUGIN_DATA/venv/bin/python"
fi
if [ -z "$PY" ]; then
    for c in "$HOME"/.claude/plugins/data/clacoto*/venv/bin/python; do
        case $c in *clacoto-dsh*) continue ;; esac   # the neighbour's venv (clacoto-dsh) is not ours
        [ -x "$c" ] && PY=$c && break
    done
fi
[ -n "$PY" ] || PY=python3

# The plugin root in PYTHONPATH: the logic is called by file, and it needs the floor packages
# `hooks/` and `scripts/` (the same paths are picked up by the child hooks later — PYTHONPATH is inherited).
export PYTHONPATH="$ROOT${PYTHONPATH:+:$PYTHONPATH}"
exec "$PY" "$ROOT/scripts/claude_plugin/claude_plugin_hook.py" "$@" || exit 0
