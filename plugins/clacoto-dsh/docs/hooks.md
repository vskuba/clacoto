# Хуки и заставы плагина clacoto-dsh

Инвентарь того, что этот плагин ставит на сессию Claude Code. Регистрация —
[`hooks/hooks.json`](../hooks/hooks.json), все команды идут через
[`scripts/hook.sh`](../scripts/hook.sh); группа молчит без своей переменной
(`CLACOTO_PLUGIN_DSH`, `CLACOTO_PLUGIN_DESIGN_REVIEW`) — выключатель в запускателе,
а не в json (договор проверяет `hooks/dsh_plugin_hooks_test.py`).

| Файл | Точка | Что делает |
|------|-------|------------|
| `harness/claude_dsh/hook/claude_hook_dsh_prefix.py` | `UserPromptSubmit` | Префикс `d ` в сообщении человека — задача субагенту DeepSeek Harness: хук добавляет модели инструкцию отдать её через `dsh-board` ([`dsh_board.md`](dsh_board.md) §6) и проверить ответ; ⚠ ничего не запускает и не блокирует — решает модель |
| `harness/claude_dsh/hook/claude_hook_dsh_mode.py` | `UserPromptSubmit` | Режим `high`/`free`/`off` по команде `/dsh <режим>`; в каждом ходе добавляет в контекст правило текущего режима ([`dsh_board.md`](dsh_board.md) §7) |
| `harness/claude_dsh/hook/claude_hook_dsh_nudge.py` | `PostToolUse` | Напоминание «отдай разведку субагенту» в режиме `free`; здесь же **общее правило чтения** (`claude_hook_dsh_nudge_is_read`) и счёт серии чтений — их зовёт и застава `claude_gate_dsh_delegate` ([`claude/hook/claude_gate_dsh_delegate.md`](claude/hook/claude_gate_dsh_delegate.md)); ⚠ правило судит по **каждому куску** составной команды, а не по началу строки; нить разведки (одна метка — uuid, trace id, ключ задачи — в двух чтениях подряд) счёта отмены не двигает, и это уже у заставы |
| `harness/claude_dsh/hook/claude_hook_dsh_wait.py` | `Stop` | Ход не кончен, пока карточки, заведённые этой сессией, не отдали ответы; ждёт с потолком, не держит вечно |
| `harness/claude_dsh/hook/claude_hook_dsh_rearm.py` | `SessionStart` | Перезапуск харнеса не теряет ответы субагентов: фоновый ждун `dsh-board wait` живёт, пока жив его процесс, — хук будит оркестратора и ставит ждун на место |
| `harness/claude_dsh/gate/claude_gate_dsh_delegate.py` | `PreToolUse` | Разведка в режиме `high`: серия чтений без `dsh-board` — отмена одного вызова с готовой командой; страница целиком — [`claude/hook/claude_gate_dsh_delegate.md`](claude/hook/claude_gate_dsh_delegate.md) |
| `harness/claude_dsh/gate/claude_gate_dsh_alive.py` | `PreToolUse` | У сессии работает карточка `dsh-board` — чтение кода отменено каждый вызов, режим не важен; страница — [`claude/hook/claude_gate_dsh_alive.md`](claude/hook/claude_gate_dsh_alive.md) |
| `harness/claude_dsh/gate/claude_gate_design_review_live.py` | `Stop` | Правка вёрстки без снятого кадра — гипотеза, а не работа; страница — [`claude/hook/claude_gate_design_review_live.md`](claude/hook/claude_gate_design_review_live.md) |

## CLI

`bin/dsh-board` — вход в доску: `sessions` / `new` / `ask [--wait]` / `fanout tasks.json` /
`history` / `board` / `add` / `edit` / `drop` / `motors МОДЕЛЬ N` / `mode` — полный список
в [`dsh_board.md`](dsh_board.md) §5. Clacoto ищется тем же порядком, что и в запускаторе
(`scripts/clacoto_root.sh`); в консоли при ненайденном clacoto вход ругается, а не молчит.
