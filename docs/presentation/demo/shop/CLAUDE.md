# Удалой — учебный интернет-магазин

Учебный проект: сайт магазина (`site/`), база заказов в MySQL, журнал приложения (`logs/shop.log`).

## Как устроено

- `site/index.html` — главная страница сайта; локально отдаётся `python3 -m http.server 8090 -d site`.
- База заказов — MySQL в docker: `docker compose up -d`, база `shop`,
  схема и данные — `sql/schema.sql`, `sql/seed.sql`; доступ `127.0.0.1:3398`,
  ключи `SHOP_DEV_MYSQL_*` в `.env.local`.
- `logs/shop.log` — журнал приложения; ошибки выгрузки корзины помечены
  `ERROR`, рядом номер заказа.
- `reports/` — отчёты: markdown-источник, PDF на выдаче.
- `api/mock.py` — учебный HTTP-эхо (`python3 api/mock.py 8091`): отвечает 503
  в первую половину попыток, 200 — дальше.

## py_modules

Прежде чем писать функцию — искать готовое: `project_ai/bin/project_ai find "<что нужно>"`.
Не нашлось — писать своё в `project_ai/<ns>_/` с докстрингом, который поиск прочтёт.
Правила слоя — `py_modules/docs/`.

## Инструменты: сначала поиск

Прежде чем писать функцию, искать готовое: `project_ai/bin/project_ai find "<что нужно>"` — первыми
свои инструменты из `project_ai/`, ниже общий слой py_modules. Не нашлось — писать своё в
`project_ai/<ns>_/`: одна тема — один namespace, файл `<ns>_<дело>.py`, первая строка
докстринга модуля — по ней поиск и находит. Универсальное относится к py_modules,
привязанное к этому проекту — сюда.

- Запуск: `project_ai/bin/project_ai <имя-файла> [args…]` (дефис равен подчёркиванию) или полным
  `ns_.module`; список — `project_ai/bin/project_ai list`, статистика — `project_ai/bin/project_ai usage`.
- Тесты — рядом с модулем, `ИМЯ_test.py`; прогон: `pytest project_ai`.
- Ключи: `.env` (в git) и `.env.local` (не в git), читает `config.config_get`.
- Рецепты личных цепочек команд: `.recipe/` (не в git).

Устройство и перенос скрипта в инструмент — `py_modules/docs/project_tools.md`.
