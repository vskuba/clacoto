"""Тесты хука `PostToolUse` на Bash: пересказ recipe-поиска в `systemMessage` + журнал показов.

Фикстуры — живые выдачи, снятые 08.12.2026 без журнала (`TOOL_USAGE_OFF=1`):

* `bin/cai find "проверить выкладку на проде, потом посмотреть ошибки в логах и написать
  комментарий в Jira"` в /var/www/acme-service-ai — цепочка из трёх шагов с реранкером
  (шаги 1 и 3 подтверждены, шаг 2 зовёт другое и переставлен по связи);
* `PYTHONPATH=. python -m tool_.tool_find_steps "снять скриншот страницы, потом сделать из
  него PDF"` в py_modules — цепочка без строк реранкера;
* `bin/cai find --flat "разовый запрос к базе на stage"` — плоская выдача: сообщения нет.

Блок рецептов — по формату `tool_/recipe/tool_recipe_block.py` (живого сохранённого
рецепта в мерках не было). Сети, моделей и реального `tool_find` тесты не зовут; журнал
показов в тестах — под `tmp_path`, домашний не пишется вовсе.
"""
import json
import os
import subprocess
import sys
import time

import pytest

from claude_.hook import claude_hook_recipe_show as gate

CAI_FIND_OUTPUT = '''
Корни поиска: [acme-service-ai/src], [py_modules]

Цепочка из 3 шагов:
  ⚠ Цепочка приблизительная, не обязательна к исполнению: шаги нарезаны по словам запроса, инструмент шага — ближайшее совпадение, а не обязательно самый подходящий. Прочти докстринг и «ещё:»; не то — ищи шаг отдельно.
  1. «проверить выкладку на проде» → logs_rollout  [CLI]  (вес 39.7)
       запуск: bin/cai logs_.logs_rollout
       wraps: circleci_/circleci_release.py:circleci_release_deploy_times
       ещё: circleci_/circleci_release.py:circleci_release_deploy_times
       ещё: release_/release_prod.py:release_prod_ship
       ещё: deploy_/deploy_precheck.py:deploy_precheck
  по смыслу:
      🔧 db_query  [src]  0.69  — Выполнить один запрос в базе сервиса.
      🔧 doctor_check  [src]  0.65  — Проверить каждый кред из `.env.local`, каким ходят инструменты; вернуть строки о
      🔧 provider_status  [src]  0.62  — Готов ли провайдер принимать платежи здесь и сейчас — одна строка вывода по кажд
      🔧 pdf_report_check  [py_modules]  0.69  — Проверить готовый PDF на вранье вёрстки; вернуть список проблем (пусто — чисто).
      🔧 deploy_wait_format  [py_modules]  0.65  — Исход словами: что с выкладкой и что на проде.
  лучшее (реранкер): logs_/logs_rollout.py:logs_rollout  (оценка 1.00)  = совпадает с первой строкой
  2. «посмотреть ошибки в логах» → logs_count  (вес 3.9)  ↺ по связи с соседними шагами
       запуск: bin/cai logs_.logs_
       wraps: opensearch_/opensearch_logwatch.py:opensearch_logwatch
       ещё: systemd_/systemd_journal.py:systemd_journal_tail
       ещё: opensearch_/opensearch_logwatch.py:opensearch_logwatch
       ещё: logs_/logs_errors.py
       ещё: rabbit_/rabbit_.py:rabbit_peek
  по смыслу:
      🔧 logs_hits  [src]  0.62  — Записи логов среды по запросу (kw — как у `opensearch_hits`).
      🔧 doctor_check  [src]  0.57  — Проверить каждый кред из `.env.local`, каким ходят инструменты; вернуть строки о
      🔧 consumer_watch_show  [src]  0.57  — Человекочитаемый отчёт: дельты очередей, рестарты daemon'ов, ошибки, битые круги
      🔧 browser_login_check  [py_modules]  0.69  — Проверить вход на сайтах: срок cookie и итог захода на закрытую страницу.
      🔧 code_map  [py_modules]  0.66  — Построить по папке с кодом HTML-страницу, где логика кода видна схемами для чело
  лучшее (реранкер): logs_/logs_errors.py:logs_errors  (оценка 1.00)
  3. «написать комментарий в Jira» → jira_api_comment  [CLI: comment]  (вес 24.4)
       ещё: jira_/jira_api.py:jira_api_comment_append
       ещё: jira_/jira_api.py:jira_api_adf_text
       ещё: jira_/jira_api.py:jira_api_comment_update
  по смыслу:
      🔧 report_check  [src]  0.63  — Проверить отчёт перед публикацией в Jira: креды, ссылки, секреты, обязательные к
      🔧 report_publish  [src]  0.62  — Собрать отчёт и — только с `post=True` — опубликовать его в Jira; иначе это сухо
      🔧 release_prod_verify  [src]  0.61  — После апрува: ждать до конца → сверить поды → (только CLEAN) комментарии в Jira.
      🔧 jira_api_issue_describe  [py_modules]  0.61  — Заменить описание задачи; строки `!имя файла!` — картинки из вложений задачи.
      🔧 jira_api_issue_create  [py_modules]  0.57  — Завести задачу; вернёт `{'id', 'key', 'self'}` созданной.
  лучшее (реранкер): jira_/jira_api.py:jira_api_comment  (оценка 1.00)  = совпадает с первой строкой

Одним ранжированным списком — `bin/cai find --flat`; там слова соседних шагов смешивают ранжирование.'''

STEPS_OUTPUT = '''
Цепочка из 2 шагов:
  ⚠ Цепочка приблизительная, не обязательна к исполнению: шаги нарезаны по словам запроса, инструмент шага — ближайшее совпадение, а не обязательно самый подходящий. Прочти докстринг и «ещё:»; не то — ищи шаг отдельно.
  1. «снять скриншот страницы» → browser_capture_shot  (вес 24.6)
       ещё: adb_/adb_.py:adb_capture
       ещё: adb_/adb_cdp.py:adb_cdp_capture_all
       ещё: web_/web_shot.py:web_shot_capture
  по смыслу:
      🔧 jira_api_issue_describe  [py_modules]  0.74  — Заменить описание задачи; строки `!имя файла!` — картинки из вложений задачи.
      🔧 image_diff_zones  [py_modules]  0.70  — Сравнить два кадра зона-к-зоне: один ли тон там, где сверяют окно замера.
      🔧 web_fingerprint  [py_modules]  0.68  — Снять отпечаток сайта: движок и версия, точки входа, признаки утечек.
  2. «сделать из него PDF» → pdf_report_build  [CLI]  (вес 7.2)
       ещё: pdf_/pdf_report.py:pdf_report_check
       ещё: pdf_/pdf_sheet.py:pdf_contact_sheet
       ещё: browser_/browser_api_page.py:browser_api_page_pdf
  по смыслу:
      🔧 browser_capture_pdf  [py_modules]  0.66  — Страница как PDF — строкой `data:application/pdf;base64,…`.
      🔧 pdf_build_toc  [py_modules]  0.63  — Довести HTML до PDF с верными номерами оглавления; вернуть {'pages','rounds','un
      🔧 pdf_print_html  [py_modules]  0.62  — Напечатать HTML-страницу в PDF тем же движком (Skia), каким браузер'''

FLAT_OUTPUT = '''
Корни поиска: [acme-service-ai/src], [py_modules]

⚠ общий поиск не видит докстрингов модулей — местный индекс добавляет первыми:
  qa_e2e_stage         Замер e2e на stage: что натестировали, что осталось в базах, до/после — одним прогоном.

  🔧 db_/db_query.py:db_query  [CLI]  [acme-service-ai/src]  (вес 25.5)
      запуск: bin/cai db_.db_query
      Выполнить один запрос в базе сервиса.
  📄 docs/mysql_remote.md  [py_modules]  (вес 6.8)
      Разовый запрос к базе прода через ssh: учётки читаются на той машине, SQL идёт через stdin, разведка схемы (`tables`/`columns`/`find`) тем же ходом; ⚠ голое имя для `.` POSIX ищет по PATH — `.env.prod` не тот, чем кажется
  📄 docs/project_runtime.md  [py_modules]  (вес 6.1)
      Разовое действие в проекте: корень и интерпретатор, прогон кода, запрос к базе без пароля в командной строке, команда контейнеру (`compose_x`), питон внутри контейнера с JSON-ответом (`docker_compose_python`), рестарт с проверкой, что поднялся (`docker_compose_restart_wait`), «дошло ли до контейнера» числами (`docker_echo`), строка базы под сторож с готовой пробой (`state_watch`)
  🔧 mysql_/mysql_remote.py:mysql_remote_sql  [CLI]  [py_modules]  (вес 6.1)
      Один запрос к базе прод-стека; учётки читаются на том хосте.
  🔧 provider_/provider_list.py:provider_list  [CLI]  [acme-service-ai/src]  (вес 4.8)
      запуск: bin/cai provider_.provider_list
      Экземпляры клиреров с настоящим процессором и брендом — одной таблицей по двум базам.
  🔧 provider_/provider_exchange.py:provider_exchange_shot  [CLI]  [acme-service-ai/src]  (вес 3.8)
      запуск: bin/cai provider_.provider_exchange
      Кадр «запрос → ответ» одного обмена — PNG в тикет, без входа в дашборд.
  🔧 brand_/brand_.py:brand_ids  [CLI]  [acme-service-ai/src]  (вес 2.8)
      запуск: bin/cai brand_.brand_
      Числовой id бренда в базе каждого сервиса — без него любой запрос к чужой базе пустой.
  🔧 tool_/tool_find_steps.py:tool_find_steps_split  [CLI]  [py_modules]  (вес 2.5)
      Разбить запрос на шаги: «сделай А, потом Б» — два отдельных вопроса к поиску.
  🔧 mysql_/migration/mysql_migration_pending.py:mysql_migration_pending  [CLI]  [py_modules]  (вес 2.4)
      Миграции, которые применятся на базе, и что они с ней сделают.
  🔧 logs_/logs_errors.py:logs_errors_report  [CLI]  [acme-service-ai/src]  (вес 2.3)
      запуск: bin/cai logs_.logs_errors
      Один замер по всем средам и сервисам: каждой среды — свой запрос, ответ — блоки по средам.
  🔧 http_/http_pool.py:http_pool_client  [py_modules]  (вес 2.1)
      Разовый клиент поверх общего пула — собранный здесь, а не у вызывающего.
  🔧 env_/env_.py:env_envs  [acme-service-ai/src]  (вес 2.0)
      запуск: bin/cai env_.env_
      Среды из аргумента CLI: `prod`, `dev,stage` или списка — канонические имена.

  по смыслу:
      🔧 logs_hits  [src]  0.60  — Записи логов среды по запросу (kw — как у `opensearch_hits`).
      🔧 dashboard_entity_probe  [src]  0.56  — Самопроверка сущности дашборда на stage: создать, увидеть в списке, удалить; сос
      🔧 dashboard_tx_find_many  [src]  0.56  — Найти сразу несколько транзакций пакетом: бренд и страница каждой, один запрос н
      🔧 mysql_watch_note  [py_modules]  0.65  — Записать один прогон запроса.
      🔧 browser_scenario_net_start  [py_modules]  0.63  — Начинает писать запросы страницы. Возвращает строку для трассы шага.
  лучшее (реранкер): docs/mysql_remote.md:mysql_remote  (оценка 0.99)'''

RECIPE_AND_CHAIN = '''
рецепты (реранкер):
  ℞ скриншот-страницы-в-телеграм  (оценка 0.42) — сделать скриншот страницы и отправить в телеграм
    1. снять скриншот страницы → web_/web_shot.py:web_shot_capture
    2. отправить результат боту → telegram_/telegram_ask.py:telegram_ask_send ⚠ шаг устарел
    заметка: скриншот — jpeg, бот отвечает текстом

Цепочка из 2 шагов:
  ⚠ Цепочка приблизительная, не обязательна к исполнению: шаги нарезаны по словам запроса, инструмент шага — ближайшее совпадение, а не обязательно самый подходящий. Прочти докстринг и «ещё:»; не то — ищи шаг отдельно.
  1. «снять скриншот страницы» → browser_capture_shot  (вес 24.6)
       ещё: adb_/adb_.py:adb_capture
       ещё: adb_/adb_cdp.py:adb_cdp_capture_all
       ещё: web_/web_shot.py:web_shot_capture
  по смыслу:
      🔧 jira_api_issue_describe  [py_modules]  0.74  — Заменить описание задачи; строки `!имя файла!` — картинки из вложений задачи.
      🔧 image_diff_zones  [py_modules]  0.70  — Сравнить два кадра зона-к-зоне: один ли тон там, где сверяют окно замера.
      🔧 web_fingerprint  [py_modules]  0.68  — Снять отпечаток сайта: движок и версия, точки входа, признаки утечек.
  2. «сделать из него PDF» → pdf_report_build  [CLI]  (вес 7.2)
       ещё: pdf_/pdf_report.py:pdf_report_check
       ещё: pdf_/pdf_sheet.py:pdf_contact_sheet
       ещё: browser_/browser_api_page.py:browser_api_page_pdf
  по смыслу:
      🔧 browser_capture_pdf  [py_modules]  0.66  — Страница как PDF — строкой `data:application/pdf;base64,…`.
      🔧 pdf_build_toc  [py_modules]  0.63  — Довести HTML до PDF с верными номерами оглавления; вернуть {'pages','rounds','un
      🔧 pdf_print_html  [py_modules]  0.62  — Напечатать HTML-страницу в PDF тем же движком (Skia), каким браузер'''

CAI_COMMAND = ('cd /var/www/acme-service-ai && bin/cai find '
               '"проверить выкладку на проде, потом посмотреть ошибки в логах '
               'и написать комментарий в Jira"')
STEPS_COMMAND = ('PYTHONPATH=. .venv/bin/python -m tool_.tool_find_steps '
                 '"снять скриншот страницы, потом сделать из него PDF"')


@pytest.fixture(autouse=True)
def _journal_to_tmp(tmp_path, monkeypatch):
    """Журнал показов — под tmp_path: домашнего кэша тесты не касаются вовсе."""
    monkeypatch.setattr(gate, 'JOURNAL_PATH', str(tmp_path / 'recipes.jsonl'))
    monkeypatch.delenv('TOOL_USAGE_OFF', raising=False)
    return tmp_path / 'recipes.jsonl'


def _data(command, stdout, tool='Bash'):
    return {'tool_name': tool, 'session_id': 's-1', 'cwd': '/srv/app',
            'tool_input': {'command': command},
            'tool_response': {'stdout': stdout, 'stderr': ''}}


def test_chain_shows_steps_reranker_confirm_and_differ():
    """Живая выдача `cai find`: три шага; шаг 2 — реранкер зовёт другое (↻), шаг сдвинут (↺)."""
    said = gate.claude_hook_recipe_show_text(_data(CAI_COMMAND, CAI_FIND_OUTPUT))
    lines = said.splitlines()

    assert lines[0] == ('Рецепт: «проверить выкладку на проде, потом посмотреть ошибки в логах '
                        'и написать комментарий в Jira»')
    assert lines[1] == '1. «проверить выкладку на проде» → logs_rollout ✓ (1.00)'
    assert lines[2] == '2. «посмотреть ошибки в логах» → logs_count ↺ ✓ → logs_errors ✓ (1.00)'
    assert lines[3] == '3. «написать комментарий в Jira» → jira_api_comment ✓ (1.00)'
    assert len(lines) <= 15
    assert 'ещё:' not in said and 'по смыслу:' not in said      # списки альтернатив не повторяем


def test_chain_without_reranker_shows_steps_only():
    """`tool_find_steps` без реранкера: заголовок и два шага, строк реранкера нет."""
    said = gate.claude_hook_recipe_show_text(_data(STEPS_COMMAND, STEPS_OUTPUT))

    assert said.splitlines() == [
        'Рецепт: «снять скриншот страницы, потом сделать из него PDF»',
        '1. «снять скриншот страницы» → browser_capture_shot ✓',
        '2. «сделать из него PDF» → pdf_report_build ✓',
    ]


def test_saved_recipe_block_shown_with_score_and_steps():
    """Блок сохранённых рецептов сверху выдачи — строка 📒 и шаги, мёртвый шаг помечен."""
    said = gate.claude_hook_recipe_show_text(
        _data('bin/cai find "сделать скриншот страницы и отправить в телеграм"', RECIPE_AND_CHAIN))

    assert ('📒 найден сохранённый рецепт: сделать скриншот страницы и отправить в телеграм '
            '(сходство 0.42)') in said
    assert '  1. снять скриншот страницы → web_/web_shot.py:web_shot_capture' in said
    assert ('  2. отправить результат боту → telegram_/telegram_ask.py:telegram_ask_send '
            '⚠ устарел') in said
    assert '1. «снять скриншот страницы» → browser_capture_shot ✓' in said   # и цепочка под ним


def test_flat_output_is_silent():
    """Плоская выдача без цепочки и рецептов — человеку показывать нечего."""
    assert gate.claude_hook_recipe_show_text(
        _data('bin/cai find --flat "разовый запрос к базе на stage"', FLAT_OUTPUT)) == ''


def test_unrelated_command_is_silent():
    """Команда без поиска — ни строк, ни JSON-конверта: хук не мешает."""
    assert gate.claude_hook_recipe_show_text(
        _data('ls -la && grep -rn step src/', 'src/a.py\nsrc/b.py\n')) == ''
    assert gate.claude_hook_recipe_show_text({}) == ''


def test_other_tools_are_skipped():
    """Не Bash — не наш вызов; строчное `bash` из DSH — наш."""
    data = _data(STEPS_COMMAND, STEPS_OUTPUT, tool='Read')
    assert not gate.claude_hook_wanted(data, ('Bash', 'bash'))
    assert gate.claude_hook_wanted(_data(STEPS_COMMAND, STEPS_OUTPUT, tool='bash'), ('Bash', 'bash'))


def test_truncated_output_still_shows_what_was_parsed():
    """Вывод обрезан посреди шага 2 — показывается заголовок и разобранный шаг 1."""
    cut = CAI_FIND_OUTPUT.split('2. «')[0] + '     ещё: systemd_/systemd_journal.py:systemd_journal_'
    said = gate.claude_hook_recipe_show_text(_data(CAI_COMMAND, cut))
    lines = said.splitlines()

    assert lines[0].startswith('Рецепт: «проверить выкладку')
    assert len(lines) == 2 and lines[1].startswith('1. «проверить выкладку на проде»')


def test_headline_falls_back_to_step_texts():
    """Запрос без кавычек не вырезать — под заголовком тексты шагов."""
    said = gate.claude_hook_recipe_show_text(
        _data('bin/cai find снять скриншот страницы, потом сделать из него PDF', STEPS_OUTPUT))

    assert said.splitlines()[0] == 'Рецепт: «снять скриншот страницы | сделать из него PDF»'


def test_message_is_capped_at_fifteen_lines():
    """Длинный рецепт с кучей шагов — не больше 15 строк, хвост многоточием."""
    steps = '\n'.join(f'    {i}. шаг {i} → ns_/ns_mod.py:fn_{i}' for i in range(1, 40))
    block = f'рецепты (без реранкера):\n  ℞ длинный-рецепт  (lex + sem) — сделать всё\n{steps}'

    lines = gate.claude_hook_recipe_show_text(_data('cai find "сделать всё"', block)).splitlines()

    assert len(lines) <= 15
    assert lines[-1] == '…'
    assert 'сходство' not in lines[0]      # RRF-ветка: оценки нет — есть только название


def test_flattened_response_from_dsh_bridge_is_parsed():
    """Мост DSH даёт `tool_response` сплюснутым текстом — разбор тот же."""
    said = gate.claude_hook_recipe_show_text(
        {'tool_name': 'bash', 'tool_input': {'command': STEPS_COMMAND}, 'tool_response': STEPS_OUTPUT})

    assert said.splitlines()[1] == '1. «снять скриншот страницы» → browser_capture_shot ✓'


def test_malformed_stdin_exits_zero_without_output(tmp_path):
    """Битой stdin — молчаливый ноль: хук-показ не имеет права шуметь и держать ход."""
    hook = os.path.dirname(os.path.abspath(gate.__file__))

    for raw in (b'{not json', b'', b'[1,2]', b'\x00\xff'):
        got = subprocess.run([sys.executable, os.path.join(hook, 'claude_hook_recipe_show.py')],
                             input=raw, capture_output=True, timeout=10, check=False,
                             env={**os.environ, 'HOME': str(tmp_path), 'CLAUDE_RECIPE_SHOW_COLOR': '0'})
        assert got.returncode == 0 and got.stdout == b'' and got.stderr == b''


def test_json_envelope_carries_the_message(capsys, monkeypatch):
    """Наружу — одна строка JSON с полем `systemMessage`; код возврата нулевой."""
    monkeypatch.setenv(gate.RECIPE_SHOW_COLOR_ENV, '0')
    code = gate.claude_hook_recipe_show_say(_data(STEPS_COMMAND, STEPS_OUTPUT))
    payload = json.loads(capsys.readouterr().out)

    assert code == 0
    assert payload['systemMessage'].lstrip('\n').splitlines()[0] == (
        'Рецепт: «снять скриншот страницы, потом сделать из него PDF»')


def test_shown_recipe_lands_in_journal(_journal_to_tmp, capsys):
    """Показанный рецепт — строкой в журнал: время, сессия, команда, шаги с реранкером."""
    assert gate.claude_hook_recipe_show_say(_data(CAI_COMMAND, CAI_FIND_OUTPUT)) == 0
    assert capsys.readouterr().out                       # показ был — значит есть и запись

    rows = gate.claude_hook_recipe_show_load()
    assert len(rows) == 1
    record = rows[0]

    assert abs(record['t'] - time.time()) < 60
    assert record['session'] == 's-1' and record['cwd'] == '/srv/app'
    assert record['command'] == CAI_COMMAND
    assert record['query'] == ('проверить выкладку на проде, потом посмотреть ошибки в логах '
                               'и написать комментарий в Jira')
    assert record['saved_recipe'] is None
    first, second, third = record['steps']
    assert first == {'text': 'проверить выкладку на проде', 'lexical': 'logs_rollout',
                     'reranker': 'logs_rollout', 'reranker_score': 1.0, 'reranker_none': False, 'affinity_moved': False}
    assert second == {'text': 'посмотреть ошибки в логах', 'lexical': 'logs_count',
                      'reranker': 'logs_errors', 'reranker_score': 1.0, 'reranker_none': False, 'affinity_moved': True}
    assert third['reranker'] == 'jira_api_comment'      # подтверждён — тот же знак ✓ в показе


def test_journal_holds_saved_recipe_hit(_journal_to_tmp):
    """Верхний сохранённый рецепт — в журнал заголовком и сходством; RRF-ветка — без оценки."""
    gate.claude_hook_recipe_show_say(
        _data('bin/cai find "сделать скриншот страницы и отправить в телеграм"', RECIPE_AND_CHAIN))

    assert gate.claude_hook_recipe_show_load()[0]['saved_recipe'] == {
        'title': 'сделать скриншот страницы и отправить в телеграм', 'similarity': 0.42}

    block = 'рецепты (без реранкера):\n  ℞ rrf-рецепт  (lex + sem) — сделать всё'
    gate.claude_hook_recipe_show_say(_data('cai find "сделать всё"', block))

    assert gate.claude_hook_recipe_show_load()[-1]['saved_recipe'] == {
        'title': 'сделать всё', 'similarity': None}


def test_journal_skipped_when_tool_usage_off(_journal_to_tmp, capsys, monkeypatch):
    """Замер (`TOOL_USAGE_OFF=1`): показ на месте, журнал — не тронут, лишнего молчание."""
    monkeypatch.setenv('TOOL_USAGE_OFF', '1')

    assert gate.claude_hook_recipe_show_say(_data(STEPS_COMMAND, STEPS_OUTPUT)) == 0
    assert capsys.readouterr().out
    assert not _journal_to_tmp.exists()


def test_journal_failure_is_silent(_journal_to_tmp, capsys, tmp_path):
    """Журнал недоступен (путь под обычным файлом) — показ и нулевой возврат как ни в чём не бывало."""
    (tmp_path / 'blocker').write_text('x', encoding='utf-8')
    gate.JOURNAL_PATH = str(tmp_path / 'blocker' / 'recipes.jsonl')

    assert gate.claude_hook_recipe_show_say(_data(STEPS_COMMAND, STEPS_OUTPUT)) == 0
    assert 'Рецепт:' in json.loads(capsys.readouterr().out)['systemMessage']


def test_journal_command_is_truncated_to_three_hundred(_journal_to_tmp):
    """Команда в журнале — до 300 знаков: смысл в начале, хвост только место занимал бы."""
    gate.claude_hook_recipe_show_say(_data('cai find "снять скриншот страницы, потом '
                                           'сделать из него PDF" ' + ';' * 400, STEPS_OUTPUT))

    record = gate.claude_hook_recipe_show_load()[0]
    assert len(record['command']) == 300
    assert record['query'] == 'снять скриншот страницы, потом сделать из него PDF'


def test_load_reads_the_journal_and_filters_by_session(tmp_path, capsys):
    """Читатель: битые строки мимо, `session` — фильтр, файла нет — пусто."""
    rows = [{'t': 1.0, 'session': 'A', 'query': 'раз'}, {'t': 2.0, 'session': 'B', 'query': 'два'}]
    (tmp_path / 'recipes.jsonl').write_text(
        '\n'.join(json.dumps(r) for r in rows) + '\n{битая строка\n', encoding='utf-8')
    path = tmp_path / 'recipes.jsonl'

    assert [r['query'] for r in gate.claude_hook_recipe_show_load(path)] == ['раз', 'два']
    assert [r['query'] for r in gate.claude_hook_recipe_show_load(path, session='B')] == ['два']
    assert gate.claude_hook_recipe_show_load(tmp_path / 'нет-такого.jsonl') == []


def test_end_to_end_subprocess_shows_and_journals(tmp_path):
    """Живым процессом с HOME во временном дому: показ наружу, журнал — по домашнему пути."""
    hook = os.path.join(os.path.dirname(os.path.abspath(gate.__file__)),
                        'claude_hook_recipe_show.py')
    got = subprocess.run([sys.executable, hook],
                         input=json.dumps(_data(CAI_COMMAND, CAI_FIND_OUTPUT)).encode(),
                         capture_output=True, timeout=10, check=False,
                         env={**os.environ, 'HOME': str(tmp_path), 'CLAUDE_RECIPE_SHOW_COLOR': '0'})
    journal = tmp_path / '.cache' / 'claude_recipe_show' / 'recipes.jsonl'

    assert got.returncode == 0
    assert json.loads(got.stdout.decode())['systemMessage'].startswith('\nРецепт: «проверить')
    record = json.loads(journal.read_text(encoding='utf-8'))
    assert record['session'] == 's-1' and len(record['steps']) == 3


def test_paint_blue_per_line_and_switch_off(monkeypatch):
    """Показ синий построчно; `CLAUDE_RECIPE_SHOW_COLOR=0` — текст как есть."""
    from claude_.hook import claude_hook_recipe_show as mod
    monkeypatch.delenv(mod.RECIPE_SHOW_COLOR_ENV, raising=False)
    painted = mod._paint('a\nb')
    assert painted == f'{mod.RECIPE_SHOW_BLUE}a{mod.RECIPE_SHOW_RESET}\n{mod.RECIPE_SHOW_BLUE}b{mod.RECIPE_SHOW_RESET}'
    monkeypatch.setenv(mod.RECIPE_SHOW_COLOR_ENV, '0')
    assert mod._paint('a\nb') == 'a\nb'


def test_headline_prefers_the_search_argument_in_a_compound_command():
    """Составная команда: заголовок — запрос поиска, а не первая строка в кавычках."""
    data = {'tool_input': {'command': 'python3 -c "import json; print(1)"; cd x && bin/cai find "снять скриншот, потом PDF"'}}
    assert gate._headline(data, [], []) == 'снять скриншот, потом PDF'
    data = {'tool_input': {'command': 'PYTHONPATH=. python -m tool_.tool_find_steps "шаг один | шаг два"'}}
    assert gate._headline(data, [], []) == 'шаг один | шаг два'


def test_paint_colors_arrow_orange_first_check_yellow_final_green(monkeypatch):
    """Цвет знаков: → оранжевая, сменённый реранкером выбор — жёлтая ✓, окончательный — зелёная ✓."""
    monkeypatch.delenv(gate.RECIPE_SHOW_COLOR_ENV, raising=False)
    painted = gate._paint(f'a {gate._ARROW} b {gate._CHECK_FIRST} {gate._ARROW} c {gate._CHECK_FINAL}')
    assert f'{gate.RECIPE_SHOW_ORANGE}→{gate.RECIPE_SHOW_BLUE}' in painted
    assert f'{gate.RECIPE_SHOW_YELLOW}✓{gate.RECIPE_SHOW_BLUE}' in painted
    assert f'{gate.RECIPE_SHOW_GREEN}✓{gate.RECIPE_SHOW_BLUE}' in painted
    assert gate._plain(f'b {gate._CHECK_FIRST} {gate._ARROW} c {gate._CHECK_FINAL}') == 'b ✓ → c ✓'


def test_reranker_found_nothing_is_shown_and_journaled():
    """Реранкер не выбрал никого: «→ lex ✓ → нет подходящего инструмента (0.05)», в журнале reranker_none."""
    out = ('Цепочка из 1 шагов:\n'
           '  1. «найти платёж в базе» → provider_list  [CLI]  (вес 11.6)\n'
           '  лучшее (реранкер): нет подходящего инструмента  (лучшая оценка 0.05)\n')
    data = _data('bin/cai find "найти платёж в базе"', out)
    assert gate.claude_hook_recipe_show_text(data).splitlines()[1] == (
        '1. «найти платёж в базе» → provider_list ✓ → нет подходящего инструмента (0.05)')
    steps, _recipes = gate._parse(data)
    row = gate._journal_step(steps[0])
    assert row['reranker'] is None and row['reranker_none'] is True and row['reranker_score'] == 0.05


def test_tool_names_painted_orange(monkeypatch):
    """Имя инструмента — оранжевым и обратно в синий; без цвета — голое имя."""
    monkeypatch.delenv(gate.RECIPE_SHOW_COLOR_ENV, raising=False)
    assert gate._paint(f'a {gate._tool("db_query")} b') == (
        f'{gate.RECIPE_SHOW_BLUE}a {gate.RECIPE_SHOW_ORANGE}db_query{gate.RECIPE_SHOW_BLUE} b{gate.RECIPE_SHOW_RESET}')
    assert gate._plain(f'a {gate._tool("db_query")} b') == 'a db_query b'


def test_rejected_first_tool_is_yellow_final_is_green(monkeypatch):
    """Отвергнутый реранкером первый инструмент — жёлтым; окончательный (и подтверждённый) — зелёным."""
    monkeypatch.delenv(gate.RECIPE_SHOW_COLOR_ENV, raising=False)
    out = ('Цепочка из 2 шагов:\n'
           '  1. «посмотреть логи» → systemd_journal_tail  [CLI]  (вес 12.2)\n'
           '  лучшее (реранкер): logs_/logs_.py:logs_hits  (оценка 0.95)\n'
           '  2. «найти платёж» → db_query  (вес 3)\n'
           '  лучшее (реранкер): db_/db_query.py:db_query  (оценка 0.90)  = совпадает с первой строкой\n')
    steps, recipes = gate._parse(_data('bin/cai find "q w e"', out))
    painted = gate._paint('\n'.join(gate._message(_data('bin/cai find "q w e"', out), steps, recipes)))
    assert f'{gate.RECIPE_SHOW_YELLOW}systemd_journal_tail{gate.RECIPE_SHOW_BLUE}' in painted
    assert f'{gate.RECIPE_SHOW_GREEN}logs_hits{gate.RECIPE_SHOW_BLUE}' in painted
    assert f'{gate.RECIPE_SHOW_GREEN}db_query{gate.RECIPE_SHOW_BLUE}' in painted
