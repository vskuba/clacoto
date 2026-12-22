#!/bin/sh
# Launcher of the clacoto plugin hooks: pick an interpreter and call the logic.
# Lines in hooks.json are only about this file: cache paths change with every plugin
# update, the address inside is always own (${CLAUDE_PLUGIN_ROOT} is substituted here too).
#
# Interpreter: the userConfig `python` answer (CLAUDE_PLUGIN_OPTION_PYTHON) or the legacy env
# (CLACOTO_PLUGIN_PYTHON, CLACOTO_PYTHON), then the project's .venv (at hand in cwd),
# the plugin venv in the data directory (from CLAUDE_PLUGIN_DATA, and without it — a glob by this
# plugin's own name read from the manifest), otherwise python3: the launcher's logic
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
if [ -z "$PY" ] && [ -n "${CLAUDE_PLUGIN_DATA:-}" ] \
   && [ -x "$CLAUDE_PLUGIN_DATA/venvs/current/bin/python" ]; then
    PY="$CLAUDE_PLUGIN_DATA/venvs/current/bin/python"
fi
if [ -z "$PY" ] && [ -n "${CLAUDE_PLUGIN_DATA:-}" ] && [ -x "$CLAUDE_PLUGIN_DATA/venv/bin/python" ]; then
    PY="$CLAUDE_PLUGIN_DATA/venv/bin/python"
fi
if [ -z "$PY" ]; then
    # This plugin's own name from the manifest (the first `"name"` value). The data directory
    # is named after the plugin id — `<plugin>@<marketplace>` lands on disk as
    # `<plugin>-<marketplace>` (legacy: just `<plugin>`) — so only this plugin's venv is ever
    # picked. The canonical `<name>-<name>` and bare `<name>` directories are tried first (exact,
    # no prefix collision with a neighbour whose name merely starts with ours), then a glob by
    # our own name for an exotic marketplace. A neighbour plugin's venv is never touched, and no
    # extension is named.
    NAME=$(sed -n 's/.*"name"[[:space:]]*:[[:space:]]*"\([^"]*\)".*/\1/p' \
        "$ROOT/.claude-plugin/plugin.json" 2>/dev/null | head -n 1)
    if [ -n "$NAME" ]; then
        for c in "$HOME/.claude/plugins/data/$NAME-$NAME/venvs/current/bin/python" \
                 "$HOME/.claude/plugins/data/$NAME/venvs/current/bin/python" \
                 "$HOME"/.claude/plugins/data/"$NAME"-*/venvs/current/bin/python \
                 "$HOME/.claude/plugins/data/$NAME-$NAME/venv/bin/python" \
                 "$HOME/.claude/plugins/data/$NAME/venv/bin/python" \
                 "$HOME"/.claude/plugins/data/"$NAME"-*/venv/bin/python; do
            [ -x "$c" ] && PY=$c && break
        done
    fi
fi
[ -n "$PY" ] || PY=python3

# The plugin root in PYTHONPATH: the logic is called by file, and it needs the floor packages
# `hooks/` and `scripts/` (the same paths are picked up by the child hooks later — PYTHONPATH is inherited).
# The tools bootstrap may come from an installed wheel; the base root is still this plugin checkout.
export CLACOTO_PATH_ROOT="$ROOT"
export PYTHONPATH="$ROOT/src:$ROOT/hooks:$ROOT/scripts:$ROOT${PYTHONPATH:+:$PYTHONPATH}"
exec "$PY" "$ROOT/scripts/claude_plugin/claude_plugin_hook.py" "$@" || exit 0
