# shop-ops — внутренний магазин оборудования (учебный стенд)

Проект с несколькими средами (dev/stage/prod) и несколькими сервисами. Один факт —
одно место: устройство окружения, доступы, журналы, дашборд и лестница релиза —
в `docs/environment.md`, вид отчёта — в `docs/report-standard.md`. Секреты —
в `.env.local`, в git они не живут.

## clacoto

Прежде чем писать функцию — искать готовое: `.clacoto/bin/cct find "<что нужно>"`.
Инструменты слоя по этому проекту: `project_.project_db` (запрос в базу среды),
`project_.project_logs` (поиск по журналам), `project_.project_report` (отчёт md/PDF),
`project_.project_release` (лестница релиза). Свои — `.clacoto/bin/cct list`.
Объявления проекта — в `src/clacoto_/`: среды, сервисы, журналы, релиз.
