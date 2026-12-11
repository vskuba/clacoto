# Atlassian Cloud — Jira и Confluence из терминала

> Задача, JQL-поиск, комментарий, ветки задачи из панели «Development»
> (`tools/service/jira_/jira_api.py`); страница, дерево, выгрузка пространства, CQL
> (`tools/service/confluence_/confluence_api.py`). Один сайт, один токен, один запросчик —
> `jira_api_request(..., product=…)`.

## Ключи

`.env.local` проекта (или окружение процесса):

| Ключ | Что |
|---|---|
| `JIRA_URL` | `https://<сайт>.atlassian.net` — общий для Jira и Confluence |
| `JIRA_EMAIL`, `JIRA_API_TOKEN` | basic auth; токен — id.atlassian.com → Security → API tokens |
| `JIRA_KEY_ALIASES` | `CORE:CORE2,…` — префикс ключа в ветках → в Jira (знание проекта, в слое его нет) |
| `JIRA_FORWARD_STATUSES` | `Code Review,Developer Verification,…` — порядок «вперёд» для `move`, когда рёбра workflow не читаются |

## Команды

```bash
python3 -m jira_.jira_api issue CORE-1637
python3 -m jira_.jira_api issue-text CORE-1637        # шапка, описание, комментарии читаемым текстом
python3 -m jira_.jira_api branches CORE-1632 --owner AcmeCorp --prefix acme-
python3 -m jira_.jira_api branches CORE-1632 --gaps  # дошло до dev/staging, но ещё не в master
python3 -m jira_.jira_api search 'assignee = currentUser() AND statusCategory != Done'
python3 -m jira_.jira_api comment KEY-1 'текст'            # публикация — только по просьбе
python3 -m jira_.jira_api comment KEY-1 'Отчёт: [^report.pdf]' --append 256359 --attach report.pdf
#   дописать абзацы в конец комментария 256359, его тело (картинки, списки) не трогая;
#   `[^файл]` — ссылка на скачивание приложенного файла, `--edit ID` — наоборот,
#   заменить текст целиком (флаги взаимоисключающие)
python3 -m jira_.jira_api prod-pushed APP-1 APP-2         # «@QA I pushed to Prod» по задачам релиза (публикация!)
python3 -m jira_.jira_api prod-pushed APP-1 --dry         # кого упомянет и что опубликует, не публикуя
python3 -m jira_.jira_api prod-pushed APP-1 --mention ID  # кого упомянуть, если QA не нашёлся
python3 -m jira_.jira_api transitions APP-1761             # текущий статус и доступные переходы (имя → цель)
python3 -m jira_.jira_api move APP-1761 "Ready for QA" --field "Deployment plan=No" --field Migrations=No --time-spent 4h
#   перевод в статус — соседний или через промежуточные (публикация!)
python3 -m confluence_.confluence_api page <ссылка или id>
python3 -m confluence_.confluence_api tree ABC
python3 -m confluence_.confluence_api export ABC /tmp/abc  # <id>.md + index.tsv
python3 -m confluence_.confluence_api search 'space = ABC AND text ~ "payout"'
```

## Грабли

- ⚠⚠ **Scoped-токен на прямом адресе — `401 Client must be authenticated`**,
  будто неверен пароль. Работает только шлюз `api.atlassian.com/ex/<product>/<cloudId>`;
  `jira_api_request` уходит туда сам на 401. `scope does not match` — токен
  верен, не выданы scopes продукта.
- ⚠ Нет задачи и нет прав — **один и тот же 404**. Сначала ключ (`JIRA_KEY_ALIASES`).
- Jira-поиск — `POST rest/api/3/search/jql` (старый `/search` — 410), курсор `nextPageToken`.
- Тексты Jira — ADF (JSON-дерево), Confluence — storage XHTML с макросами `ac:`;
  оба модуля переводят в текст сами.
- **`comment --edit` переписывает комментарий целиком** — ADF строится с нуля, прежнее
  тело (картинки, списки) теряется. Дописать — `--append`: GET `…/comment/<id>`, к узлам
  дописываются абзацы, обратно PUT; с `--attach` файл крепится, а `[^файл]` в тексте —
  ссылка на его URL скачивания (`content` ответа attach), `!файл!` — картинка.
- Confluence: пространство в API — числовой id, не ключ; CQL только в v1 `rest/api/search`.
- **`prod-pushed` без упоминания не публикует**: QA — автор последнего перевода в
  «QA Verified» из `…/changelog`, у части записей смены статуса `author` нет — их
  пропускать, а не читать напрямую (ad-hoc скрипт падал KeyError'ом); иначе репортёр,
  если он не владелец токена. У одного ключа из релиза QA не нашёлся — не опубликован
  ни один, перезапуск с `--mention <accountId>`.
- **Ветки задачи (`branches`) —dev-status API, а не поля задачи**: id из
  `rest/api/3/issue/<key>?fields=summary`, дальше `rest/dev-status/latest/issue/summary`
  и `…/detail`. `applicationType` **не** «GitHub» — его берёт из summary
  (`pullrequest.byInstanceType`), у Acme это `oAuth-com.github.integration.production`,
  а с plain «GitHub» панель пустая. Ветка могла дойти до dev/staging служебным PR'ом
  `<name>-dev`/`<name>-staging` — он считается той же веткой задачи (CORE2-1632);
  `--gaps` ищет то, что слили в dev/staging, но ещё не в master.
- **В нужный статус путь бывает не соседний** (APP-1761: Task из In Progress в Ready
  for QA — только через Code Review → Developer Verification; Bug — прямо). `move`
  строит путь сам: рёбра из `workflow/search` (нужен Read workflow, без него — жадный
  ход вперёд по `JIRA_FORWARD_STATUSES`/категории статуса), откатные статусы (Backlog,
  Ready for Dev, Dev Paused, Reopened) не пересекает. Перед каждым POST обязательные
  поля перехода сверяются с `transitions?expand=transitions.fields` — не хватает,
  у вас `RuntimeError` со списком «Имя» (customfield_…), а не `400 Field … is
  required` от Jira; простая строка в ADF-текстовое поле оборачивается сама.
