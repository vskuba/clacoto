#!/bin/sh
# clacoto_root.sh — поиск корня clacoto: общий у запускателя хуков и у bin-входа.
# Ожидает CLACOTO_DSH_ROOT — корень этого плагина; зовёт `clacoto_root`, та печатает
# путь корня clacoto или молчит и возвращает 1. Порядок сверху вниз:
#   1. CLACOTO_ROOT — явный указатель (работы в worktree, отладки);
#   2. то, что поставил Claude Code: ~/.claude/plugins/installed_plugins.json,
#      ключ «clacoto@clacoto», поле installPath;
#   3. соседний каталог двумя этажами выше — рабочая копия (<корень>/plugins/clacoto-dsh)
#      и её же установочный клон маркетплейса.
# Примета корня — запускатель логики на своём месте; имя в `.claude-plugin/plugin.json`
# проверяет соседский шаг: два этажа выше может лежать что угодно.

# Примета: запускатель логики clacoto на своём месте.
clacoto_is_root() {
    [ -f "$1/harness/claude_/plugin/claude_plugin_hook.py" ]
}

clacoto_root() {
    if [ -n "${CLACOTO_ROOT:-}" ] && clacoto_is_root "$CLACOTO_ROOT"; then
        printf '%s\n' "$CLACOTO_ROOT"
        return 0
    fi
    if command -v python3 >/dev/null 2>&1; then
        installed=$(python3 - "$HOME" <<'PY' 2>/dev/null
# installed_plugins.json: формат знает только Claude Code, поэтому ищем ключ
# рекурсивно и берём любое installPath/path у карточки «clacoto@clacoto».
import json, os, sys
try:
    with open(os.path.join(sys.argv[1], '.claude', 'plugins', 'installed_plugins.json')) as fh:
        data = json.load(fh)
except Exception:
    sys.exit(1)

def walk(node):
    if isinstance(node, dict):
        for key, val in node.items():
            if key == 'clacoto@clacoto':
                # Карточка — словарь или список установок по областям (user, project…).
                for card in (val if isinstance(val, list) else [val]):
                    path = isinstance(card, dict) and (card.get('installPath') or card.get('path'))
                    if path and os.path.isdir(path):
                        print(path)
                        sys.exit(0)
            walk(val)
    elif isinstance(node, list):
        for val in node:
            walk(val)

walk(data)
sys.exit(1)
PY
) && clacoto_is_root "$installed" && { printf '%s\n' "$installed"; return 0; }
    fi
    # Кэш Claude Code: <кэш>/<маркетплейс>/clacoto-dsh/<версия> рядом с <кэш>/<маркетплейс>/clacoto/<версия>.
    cached=$(CDPATH= cd -- "$CLACOTO_DSH_ROOT/../../clacoto/$(basename "$CLACOTO_DSH_ROOT")" 2>/dev/null && pwd) || cached=''
    if [ -n "$cached" ] && clacoto_is_root "$cached"; then
        printf '%s\n' "$cached"
        return 0
    fi
    sibling=$(CDPATH= cd -- "$CLACOTO_DSH_ROOT/../.." 2>/dev/null && pwd) || sibling=''
    if [ -n "$sibling" ] && grep -qs '"name": *"clacoto"' "$sibling/.claude-plugin/plugin.json" \
            && clacoto_is_root "$sibling"; then
        printf '%s\n' "$sibling"
        return 0
    fi
    return 1
}
