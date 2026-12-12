# clacoto-dsh — плагин DeepSeek Harness над слоем clacoto

Необязательная надстройка над [плагином `clacoto`](../../README.md) для тех, кто водит
агентов на DeepSeek Harness (хост с доской промптов, моторами и субагентами). Без
включённого `clacoto` плагин молчит и ломать сессию не вправе; без хоста DSH его хуки
тоже молчат — проверки деградируют, а не падают.

Ставится вместе с `clacoto` из того же репозитория, по умолчанию **выключен**
(`defaultEnabled: false`) — людям без DSH он не нужен совсем.

```
/plugin marketplace add vskuba/clacoto
/plugin install clacoto-dsh@clacoto
```

## Что даёт

| Этаж | Что внутри |
|------|------------|
| `harness/claude_dsh/hook/` | хуки Claude Code: режим `high/free/off`, префикс `d ` (задача субагенту из чата), напоминание «отдай разведку субагенту», ожидание ответов на `Stop` |
| `harness/claude_dsh/gate/` | заставы: разведка (`dsh_delegate`), ожидание живой карточки (`dsh_alive`), приёмка вёрстки кадром (`design_review_live`) |
| `harness/dsh_/` | сам слой DSH: API хоста, карточки, доска промптов, ожидания, экономия, worktree |
| `bin/dsh-board` | CLI: задачи, доска, режим, моторы, статистика; тонкая обёртка над `dsh_.dsh_board_cli` |
| `skills/dsh/` | навык `/dsh high\|free\|off` — сменить или показать режим сессии |
| `scripts/` | запускатель хуков и поиск корня clacoto |
| `docs/` | документация плагина: доска, API, заставы, мост, колонка субагентов |

## Зависимость от clacoto

Своей логики маршрута нет: хуки идут через запускатель родительского слоя
(`harness/claude_/plugin/claude_plugin_hook.py`), которому `scripts/hook.sh` передаёт
абсолютный путь своего хук-файла — отсюда тот же маршрут, то же «в чужом проекте молчать»
и та же дедупликация с проектными хуками. Корень clacoto ищется сверху вниз
(`scripts/clacoto_root.sh`): `CLACOTO_ROOT` → `installed_plugins.json` (ключ
`clacoto@clacoto`) → соседний каталог двумя этажами выше (рабочая копия и установочный клон
маркетплейса). Не нашло — молчаливый `0`; `bin/dsh-board` в консоли, наоборот, ругается.

`PYTHONPATH` запускатель собирает из трёх корней: clacoto, его `harness/` (пакеты
`claude_`, `project_`) и свой `harness/` (пакеты `claude_dsh`, `dsh_`).

## Хуки и их выключатели

`hooks/hooks.json` перечисляет все восемь записей всегда; молчание группы держит
`scripts/hook.sh` — без переменной окружения он не поднимает даже интерпретатор:

| Переменная | Что включает |
|------------|--------------|
| `CLACOTO_PLUGIN_DSH=1` | хуки и заставы режима DSH (`claude_hook_dsh_*`, `claude_gate_dsh_*`) |
| `CLACOTO_PLUGIN_DESIGN_REVIEW=1` | заставу приёмки вёрстки кадром (`claude_gate_design_review_live`) |

Строки — в `env` самого человека (`~/.claude/settings.json` или оболочка). Матчеры
перечисляют имена инструментов в обоих регистрах: DSH пишет их строчными.

## Наблюдение

`dsh-board board` — доска промптов и моторы; `dsh-board sessions` — карточки этой сессии;
таблица `cct sessions` (из clacoto) показывает колонку субагентов по той же доске.
Кто хозяин карточки — `~/.dsh/dsh-board.owners.json`; колонка и её подводные камни —
[`docs/claude_session_switch.md`](docs/claude_session_switch.md).

## Документация

* [`docs/dsh_board.md`](docs/dsh_board.md) — агенты harness'а субагентами: карточки,
  промпт, доска, моторы, режимы, экономия.
* [`docs/dsh_api.md`](docs/dsh_api.md) — метод хоста harness'а из-за его пределов.
* [`docs/hooks.md`](docs/hooks.md) — инвентарь хуков и застав этого плагина.
* [`docs/bridge.md`](docs/bridge.md) — мост `@deepseek-ai/dsh-hooks-claude-code`: заставы
  clacoto под DSH, журнал харнеса, грабли.
* [`docs/claude_session_switch.md`](docs/claude_session_switch.md) — колонка субагентов в
  таблице сессий clacoto: бейджи моторов, хозяева карточек, очередь.

## Тесты

`pytest plugins/clacoto-dsh` — из корня репозитория (там же `conftest.py`, поднимающий
этажи); договор факультативных групп проверяет `hooks/dsh_plugin_hooks_test.py`.
