# py_modules — общий слой библиотек

Подмодуль helper-модулей для любого проекта: сотни функций по namespace-ам
(`tool_`, `web_`, `mysql_`, `ai/`, `adb_/`…). Здесь нет приложения, точки входа
и обязательной установки: модули импортируются напрямую, а **поиск нужной
функции работает голым `python3`** — без pip, без venv, без конфигурации.

**Презентация для команды** — что умеет слой, как ищутся инструменты, рецепты,
заставы и замеры A/B: <https://vskuba.github.io/py-modules-slides/>

## Быстрый старт за минуту

```bash
cd <ваш-проект>
git submodule add https://github.com/vskuba/py_modules py_modules
git commit -m "py_modules submodule"
```

Развернуть под ключ — одной командой: `py_modules/project_/bin/project_ai_setup` заведёт
`project_ai/` с точкой входа `project_ai/bin/project_ai`, зарегистрирует хуки Claude Code
и покажет чеклист, что осталось доделать (`docs/project_tools.md`, §0).

Сразу проверить, что живое (тот самый голый python3, ничего ставить не нужно):

```bash
PYTHONPATH=py_modules python3 -m tool_.tool_find "отправить сообщение в telegram"
```

Ответ — кандидатов из общего слоя: путь к функции, описание и готовая строка
запуска. Из самого checkout py_modules `PYTHONPATH` не нужен вовсе:

```bash
cd py_modules && python3 -m tool_.tool_find "снять скриншот страницы"
```

Не нашлось — `python3 -m tool_.tool_find --map` покажет карту namespace-ов:
что где лежит и какими словами описано.

## Куда дальше

- [`docs/getting_started.md`](docs/getting_started.md) — полный путь: поиск по своим
  модулям (`ToolFindProject` + точка входа `project_ai/bin/`), свои инструменты рядом,
  рецепты, статистика, хуки Claude Code, реранкер и смысловой поиск.
- [`docs/project_tools.md`](docs/project_tools.md) — механика точки входа `project_ai/bin/project_ai`:
  диспетчер `project_.project_tools`, `init`, layout `project_ai/<ns>_/`, поиск и журнал.
- [`docs/tool_find.md`](docs/tool_find.md) — как устроен сам поиск: корни, слои,
  метки.
- [`docs/presentation/`](docs/presentation/) — слайды и пост о слое: установка, поиск,
  рецепты, хуки, замеры реранка и A/B на живых headless-сессиях.
- [`docs/readme.md`](docs/readme.md) — оглавление всей документации.
- [`CLAUDE.md`](CLAUDE.md) — правила для тех, кто правит сам слой.

## Два необязательных апгрейда поиска

Поиск лексический и работает всегда. Поверх него — два добора, каждый выключается
сам при отсутствии всего нужного:

- **Реранкер** — перестановка кандидатов локальной моделью (llama.cpp с
  `--reranking`): `pip install -r py_modules/requirements-rerank.txt`, сервер —
  одной командой, адрес — в `.env` проекта. Настройка — в
  [`docs/getting_started.md`](docs/getting_started.md), раздел «Реранкер».
- **Смысловой добор** — `onnxruntime` + `tokenizers` + модель bge-m3 (int8, CPU,
  ~560 МБ из кэша huggingface); ловит синонимы, которых нет в докстрингах.

## Для тех, кто правит слой

Правка здесь — правка всех проектов сразу: сигнатуры публичных функций не ломают,
знание о конкретном проекте сюда не попадает. Правила — `CLAUDE.md` и `docs/`;
сюита: `pytest -q -n 8` (в проекте — через `project_.project_worktree test`).
