# clacoto — общий слой библиотек

Подмодуль helper-модулей для любого проекта: сотни функций по namespace-ам
(`tool_`, `web_`, `mysql_`, `ai`, `adb_`…). Здесь нет приложения, точки входа
и обязательной установки: модули импортируются напрямую, а **поиск нужной
функции работает голым `python3`** — без pip, без venv, без конфигурации.

**Презентация для команды** — что умеет слой, как ищутся инструменты, рецепты,
заставы и замеры скорости: <https://vskuba.github.io/clacoto-slides/>

## Быстрый старт за минуту

```bash
cd <ваш-проект>
git submodule add https://github.com/vskuba/clacoto .clacoto/core
git commit -m "clacoto submodule"
git submodule update --init --recursive
```

Развернуть под ключ — одной командой: `.clacoto/core/tools/dev/project_/bin/cct_setup` заведёт
`.clacoto/` с точкой входа `.clacoto/bin/cct`, зарегистрирует хуки Claude Code
и покажет чеклист, что осталось доделать (`docs/project_tools.md`, §0). Слой живёт
в `.clacoto/core/` (git submodule), инструменты проекта — рядом, в `.clacoto/src/<тема>_/`:
в корне проекта больше ничего, кроме `.clacoto/`. Если слой уже лежит как `clacoto/`
или `py_modules/` — переезд одной командой: `.clacoto/bin/cct migrate` (`--apply`).

Сразу проверить, что живое (тот самый голый python3, ничего ставить не нужно):

```bash
PYTHONPATH=.clacoto/core python3 -m tool_.tool_find "отправить сообщение в telegram"
```

Ответ — кандидатов из общего слоя: путь к функции, описание и готовая строка
запуска. Из самого checkout clacoto достаточно точки в `PYTHONPATH` — она поднимает
`sitecustomize`, тот раскладывает этажи раскладки:

```bash
cd .clacoto/core && PYTHONPATH=. python3 -m tool_.tool_find "снять скриншот страницы"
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
  диспетчер `project_.project_tools`, `init`, layout `.clacoto/src/<ns>_/`, поиск и журнал.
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

## Как устроен репозиторий

```
clacoto/
├── bin/cct            точка входа: cct find / list / <модуль> --help из шелла
├── clacoto_path.py    адрес раскладки: где корень слоя и как зовётся модуль с любого этажа
├── sitecustomize.py   режим (a): стоит корню слоя попасть в PYTHONPATH — этажи сами на пути
├── conftest.py        свои тесты стартуют из чистого шелла тем же механизмом
├── plugin/            код Claude Code — его видит plugin.json
│   ├── hooks.json …   hooks/hooks.json + sh-запускатель: хуки зовутся файлами, PYTHONPATH не нужен
│   ├── claude_/       хуки, заставы (hook/gate/), диспетчер, статистика
│   ├── dsh_/          DeepSeek Harness: доска промптов, карточки, worktree
│   └── skills/        навыки: /clacoto:setup, /code-map и остальные
├── tools/             универсальные пакеты, разложены по шести темам:
│   ├── data/          базы и данные: mysql_, sql_, json_, journal_, redis_ …
│   ├── web/           веб: web_, browser_, page_, html_, uvicorn_ …
│   ├── media/         картинка, звук, видео: image_, pdf_, video_, translator_ …
│   ├── service/       обвязка сервисов: telegram_, github_, whatsapp_ …
│   ├── system/          среда: config, state, tmux_, docker_, adb_ …
│   └── dev/           разработка: tool_, project_, ai, commit_, tests_e2e …
├── docs/              документация: тема — файл, оглавление — docs/readme.md
└── .claude-plugin/    манифест плагина и маркетплейса
```

Импорты от переезда не поменялись: `from mysql_.mysql_query import …`,
`python -m tool_.tool_find`, `import config.config` работают везде, где корень слоя
попал на путь — переменной `PYTHONPATH` (режим a), строчкой `sys.path.insert` в
обвязке файла (режим b) или `pythonpath` в pytest-ini с одной строкой импорта
`clacoto_path` в conftest (режим c). Этажи `plugin/` и `tools/<тема>/` дописываются
после записи корня слоя, поэтому собственные пакеты проекта остаются главными:
`import config` в проекте находит проект `config`, а не слой.

## Для тех, кто правит слой

Правка здесь — правка всех проектов сразу: сигнатуры публичных функций не ломают,
знание о конкретном проекте сюда не попадает. Правила — `CLAUDE.md` и `docs/`;
сюита: `pytest -q -n 8` (в проекте — через `project_.project_worktree test`).
