# clacoto — общий слой библиотек

Подмодуль helper-модулей для любого проекта: сотни функций по namespace-ам
(`tool_`, `web_`, `mysql_`, `ai/`, `adb_/`…). Здесь нет приложения, точки входа
и обязательной установки: модули импортируются напрямую, а **поиск нужной
функции работает голым `python3`** — без pip, без venv, без конфигурации.

**Презентация для команды** — что умеет слой, как ищутся инструменты, рецепты,
заставы и замеры скорости: <https://vskuba.github.io/py-modules-slides/>

## Быстрый старт за минуту

```bash
cd <ваш-проект>
git submodule add https://github.com/vskuba/clacoto .clacoto/core
git commit -m "clacoto submodule"
git submodule update --init --recursive
```

Развернуть под ключ — одной командой: `.clacoto/core/project_/bin/cct_setup` заведёт
`.clacoto/` с точкой входа `.clacoto/bin/cct`, зарегистрирует хуки Claude Code
и покажет чеклист, что осталось доделать (`docs/project_tools.md`, §0). Слой живёт
в `.clacoto/core/` (git submodule), инструменты проекта — рядом, в `.clacoto/<тема>_/`:
в корне проекта больше ничего, кроме `.clacoto/`. Если слой уже лежит как `clacoto/`
или `py_modules/` — переезд одной командой: `.clacoto/bin/cct migrate` (`--apply`).

Сразу проверить, что живое (тот самый голый python3, ничего ставить не нужно):

```bash
PYTHONPATH=.clacoto/core python3 -m tool_.tool_find "отправить сообщение в telegram"
```

Ответ — кандидатов из общего слоя: путь к функции, описание и готовая строка
запуска. Из самого checkout clacoto `PYTHONPATH` не нужен вовсе:

```bash
cd .clacoto/core && python3 -m tool_.tool_find "снять скриншот страницы"
```

Не нашлось — `python3 -m tool_.tool_find --map` покажет карту namespace-ов:
что где лежит и какими словами описано.

## Без submodule — как плагин Claude Code

Тот же репозиторий ставится и плагином Claude Code — один раз на машину (10 с), без
`git submodule add`:

```
/plugin marketplace add vskuba/clacoto
/plugin install clacoto@clacoto
```

Поиск `cct find` из любого каталога и заставы «сначала поиск» работают с первой
сессии; инструменты конкретного проекта по-прежнему приносит submodule — подключает
их в проекте `/clacoto:setup` (90 с). Подробно — [`docs/plugin.md`](docs/plugin.md).

## Куда дальше

- [`docs/getting_started.md`](docs/getting_started.md) — полный путь: поиск по своим
  модулям (`ToolFindProject` + точка входа `.clacoto/bin/`), свои инструменты рядом,
  рецепты, статистика, хуки Claude Code, реранкер и смысловой поиск.
- [`docs/project_tools.md`](docs/project_tools.md) — механика точки входа `.clacoto/bin/cct`:
  диспетчер `project_.project_tools`, `init`, layout `.clacoto/<ns>_/`, поиск и журнал.
- [`docs/plugin.md`](docs/plugin.md) — установка плагином Claude Code: `cct` в PATH,
  заставы на все проекты, обновление и защита от двойных хуков.
- [`docs/tool_find.md`](docs/tool_find.md) — как устроен сам поиск: корни, слои,
  метки.
- [`docs/presentation/`](docs/presentation/) — слайды и пост о слое: установка, поиск,
  рецепты, хуки, замеры реранка и скорости на живых headless-сессиях.
- [`docs/readme.md`](docs/readme.md) — оглавление всей документации.
- [`CLAUDE.md`](CLAUDE.md) — правила для тех, кто правит сам слой.

## Два необязательных апгрейда поиска

Поиск лексический и работает всегда. Поверх него — два добора, каждый выключается
сам при отсутствии всего нужного:

- **Реранкер** — перестановка кандидатов локальной моделью (llama.cpp с
  `--reranking`): `pip install -r .clacoto/core/requirements-rerank.txt`, сервер —
  одной командой, адрес — в `.env` проекта. Настройка — в
  [`docs/getting_started.md`](docs/getting_started.md), раздел «Реранкер».
- **Смысловой добор** — `onnxruntime` + `tokenizers` + модель bge-m3 (int8, CPU,
  ~560 МБ из кэша huggingface); ловит синонимы, которых нет в докстрингах.

## Для тех, кто правит слой

Правка здесь — правка всех проектов сразу: сигнатуры публичных функций не ломают,
знание о конкретном проекте сюда не попадает. Правила — `CLAUDE.md` и `docs/`;
сюита: `pytest -q -n 8` (в проекте — через `project_.project_worktree test`).
