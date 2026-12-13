"""Тесты `tool_find_steps`: нарезка шагов, мягкая проверка, голосование, связанность, выдача — офлайн.

Поиск и таблица связанности подставные: шаги режутся по правилам, а не по живому корпусу. На
настоящем репозитории только последний тест — дымовой: CLI режет запрос на шаги
и не падает.
"""
import json
import re
import subprocess
import sys
from pathlib import Path

from tool_.tool_find_steps import (TOOL_FIND_STEPS_PER_STEP, _log as tool_find_steps_log,
                                   tool_find_steps, tool_find_steps_split, tool_find_steps_text)

REPO = Path(__file__).resolve().parents[3]


# ————— нарезка на шаги —————

def test_hard_separators_always_split():
    """Каждый жёсткий разделитель режет, регистр не важен, символы тоже."""
    for sep in ('потом', '→', '->', ';', 'then', 'and then', 'ПОТОМ'):
        steps = tool_find_steps_split(f'открыть файл {sep} отправить в чат', search=_search())
        assert steps == ['открыть файл', 'отправить в чат'], sep
    # «после этого», «после чего», «а после» — обороты, они режут и без запятой;
    # «после», «затем», «далее» отдельно — только на границе части, здесь после запятой.
    for sep in ('после этого', 'после чего', 'а после', 'а после этого'):
        steps = tool_find_steps_split(f'открыть файл {sep} отправить в чат', search=_search())
        assert steps == ['открыть файл', 'отправить в чат'], sep
    for sep in ('после', 'затем', 'далее'):
        steps = tool_find_steps_split(f'открыть файл, {sep} отправить в чат', search=_search())
        assert steps == ['открыть файл', 'отправить в чат'], sep
    steps = tool_find_steps_split('собрать логи; после проверить ошибки', search=_search())
    assert steps == ['собрать логи', 'проверить ошибки']


def test_mid_clause_posle_zatem_dalee_stay_inside_step():
    """«после», «затем», «далее» в середине части — слова шага, а не граница шагов."""
    for query in ('отправить отчёт после выкладки',        # логи — после чего? модификатор слова
                  'разобрать список далее по алфавиту',   # «далее» — наречие при глаголе
                  'собрать архив затемнённых фото',       # и подавно: это не слово «затем»
                  'открыть файл затем отправить в чат'):  # без запятой «затем» не граница
        steps = tool_find_steps_split(query, search=_search())
        assert steps == [query], query


def test_posle_inside_clause_is_not_a_step_separator():
    """Живой промах 05.12.2026: «логи после выкладки» — шаг целиком, «выкладки» — не шаг."""
    query = ('проверить логи сервиса после выкладки, потом сколько ошибок за ночь, '
             'потом написать комментарий в Jira')
    steps = tool_find_steps_split(query, search=_search())
    assert steps == ['проверить логи сервиса после выкладки',
                     'сколько ошибок за ночь',
                     'написать комментарий в Jira']


def test_without_separators_query_stays_whole():
    """Один кусок — список с исходным запросом, ничего не прирезано."""
    assert tool_find_steps_split('снять экран телефона', search=_search()) == \
        ['снять экран телефона']


def test_pictures_and_video_stay_one_step():
    """«картинки и видео» — один шаг: по одному слову в части, союз не режет."""
    assert tool_find_steps_split('картинки и видео', search=_search()) == ['картинки и видео']


def test_soft_separator_not_cut_when_pieces_weak():
    """Запятая и союз режут лишь когда обе части ищутся уверенно; слабые — склейка."""
    steps = tool_find_steps_split('собрать картинку и найти видео', search=_search(strong=False))
    assert steps == ['собрать картинку и найти видео']


def test_soft_separator_cuts_when_pieces_strong():
    """Две полноценные задачи, уверенно ищущиеся каждая, — два шага."""
    steps = tool_find_steps_split('собрать картинку и найти видео', search=_search())
    assert steps == ['собрать картинку', 'найти видео']


def test_comma_cuts_when_pieces_strong():
    """Запятая — тот же мягкий разделитель: уверенные части расходятся по шагам."""
    steps = tool_find_steps_split('сделать отчёт, отправить в чат', search=_search())
    assert steps == ['сделать отчёт', 'отправить в чат']


def test_soft_split_parts_must_beat_whole_and_be_strong():
    """Мягкий рез: каждая часть ищется сама по себе уверенно (не ниже TOOL_FIND_STEPS_STRONG)
    и не хуже целого кусочка. Живой промах: «проверить процесс сборки и загрузки модели на gx10
    по ssh» — части 0.62/0.50 при целом 0.43 рвут первый шаг от gx10 и ssh; а «подключиться
    к Chrome по CDP и прочитать страницу» — части 1.0/0.95 при целом 0.78 режутся."""
    hits = _search_by({
        'проверить процесс сборки и загрузки модели на gx10 по ssh': [_rec('a_whole', coverage=0.43)],
        'проверить процесс сборки': [_rec('b_build', coverage=0.62)],
        'загрузки модели на gx10 по ssh': [_rec('c_load', coverage=0.5)],
        'подключиться к chrome по cdp и прочитать страницу': [_rec('d_whole', coverage=0.78)],
        'подключиться к chrome по cdp': [_rec('e_cdp', coverage=1.0)],
        'прочитать страницу': [_rec('f_read', coverage=0.95)],
    })
    assert tool_find_steps_split('проверить процесс сборки и загрузки модели на gx10 по ssh',
                                 search=hits) == \
        ['проверить процесс сборки и загрузки модели на gx10 по ssh']
    assert tool_find_steps_split('подключиться к chrome по cdp и прочитать страницу',
                                 search=hits) == \
        ['подключиться к chrome по cdp', 'прочитать страницу']


def test_soft_split_rejects_part_weaker_than_whole():
    """Часть уверенная, но хуже целого — рез не берётся: целый запрос ищется лучше, чем половины."""
    hits = _search_by({
        'собрать отчёт и отправить в чат': [_rec('a_whole', coverage=0.95)],
        'собрать отчёт': [_rec('b_part', coverage=0.8)],
        'отправить в чат': [_rec('c_part', coverage=0.85)],
    })
    assert tool_find_steps_split('собрать отчёт и отправить в чат', search=hits) == \
        ['собрать отчёт и отправить в чат']


def test_verb_parts_split_below_strong():
    """Часть, начинающаяся с действия, — задача и при покрытии ниже STRONG, лишь бы не слабая
    и не хуже целого. Живой промах 06.12.2026 (кассовый дашборд): «войти в дашборд stage,
    найти транзакцию по uuid, снять скриншот для отчёта» склеивался правилом 0.75, хотя
    части — три разных действия. Числа — из проектного поиска по модулям дашборда."""
    query = 'войти в дашборд stage, найти транзакцию по uuid, снять скриншот для отчёта'
    hits = _search_by({
        query: [_rec('a_whole', coverage=0.42)],
        'войти в дашборд stage': [_rec('dashboard_login', coverage=0.55)],
        'найти транзакцию по uuid': [_rec('dashboard_tx_find', coverage=0.5)],
        'снять скриншот для отчёта': [_rec('dashboard_report_shot', coverage=0.6)],
    })
    assert tool_find_steps_split(query, search=hits) == \
        ['войти в дашборд stage', 'найти транзакцию по uuid', 'снять скриншот для отчёта']


def test_verb_rule_keeps_noun_phrase_whole():
    """W34 под новым правилом: «проверить процесс сборки и загрузки модели на gx10 по ssh» —
    один шаг: вторая часть «загрузки…» начинается не с действия (родительный падеж), и рез
    оторвал бы первый шаг от gx10 и ssh. Даже с сильными частями глагольная лазейка закрыта
    неглагольным началом второй части."""
    query = 'проверить процесс сборки и загрузки модели на gx10 по ssh'
    strong = _search_by({
        query: [_rec('a_whole', coverage=0.43)],
        'проверить процесс сборки': [_rec('b_build', coverage=0.7)],
        'загрузки модели на gx10 по ssh': [_rec('c_load', coverage=0.65)],
    })
    assert tool_find_steps_split(query, search=strong) == [query]
    live = _search_by({
        query: [_rec('a_whole', coverage=0.43)],
        'проверить процесс сборки': [_rec('b_build', coverage=0.62)],
        'загрузки модели на gx10 по ssh': [_rec('c_load', coverage=0.5)],
    })
    assert tool_find_steps_split(query, search=live) == [query]


def test_verb_parts_stay_whole_when_weak():
    """Глагол глаголом, а часть ниже TOOL_FIND_WEAK не ищется — рез теряет запрос целиком."""
    hits = _search_by({
        'войти в дашборд, найти транзакцию': [_rec('a_whole', coverage=0.2)],
        'войти в дашборд': [_rec('b_login', coverage=0.3)],
        'найти транзакцию': [_rec('c_find', coverage=0.45)],
    })
    assert tool_find_steps_split('войти в дашборд, найти транзакцию', search=hits) == \
        ['войти в дашборд, найти транзакцию']


def test_imperative_parts_split_below_strong():
    """Повелительное — то же действие, что инфинитив: «запусти сборку и проверь логи» — две
    задачи и при покрытии частей ниже STRONG. Агент пишет задания вторым лицом, и раньше
    такой запрос не резался вовсе."""
    query = 'запусти сборку и проверь логи'
    hits = _search_by({
        query: [_rec('a_whole', coverage=0.4)],
        'запусти сборку': [_rec('b_build', coverage=0.55)],
        'проверь логи': [_rec('c_logs', coverage=0.6)],
    })
    assert tool_find_steps_split(query, search=hits) == ['запусти сборку', 'проверь логи']
    # та же лазейка работает на мягком резе по запятой:
    query = 'прочитай заявку, сверь формулировки в договоре'
    hits = _search_by({
        query: [_rec('a_whole', coverage=0.4)],
        'прочитай заявку': [_rec('b_ticket', coverage=0.5)],
        'сверь формулировки в договоре': [_rec('c_terms', coverage=0.74)],
    })
    assert tool_find_steps_split(query, search=hits) == \
        ['прочитай заявку', 'сверь формулировки в договоре']


def test_imperative_reflexive_and_zhdi_split():
    """Возвратное («зарегистрируйся») и «жди» — тоже повелительное: «…, и жди …» — второй шаг,
    а не хвост первого; правило смотрит только на первое слово части."""
    query = 'зарегистрируйся там и жди письмо'
    hits = _search_by({
        query: [_rec('a_whole', coverage=0.4)],
        'зарегистрируйся там': [_rec('b_signup', coverage=0.5)],
        'жди письмо': [_rec('c_mail', coverage=0.55)],
    })
    assert tool_find_steps_split(query, search=hits) == ['зарегистрируйся там', 'жди письмо']
    query = 'открой страницу и подожди надпись'
    hits = _search_by({
        query: [_rec('a_whole', coverage=0.4)],
        'открой страницу': [_rec('b_page', coverage=0.6)],
        'подожди надпись': [_rec('c_wait', coverage=0.55)],
    })
    assert tool_find_steps_split(query, search=hits) == ['открой страницу', 'подожди надпись']


def test_imperative_rule_keeps_noun_and_adjective_phrases_whole():
    """Лазейка не должна прорезать падежные и прилагательные начала: «новый пароль и старый
    логин» — один шаг («-ый» — окончание прилагательного, не повелительного); «сводкой» —
    творительный падеж, а не «открой»; «правки» — существительное, а не глагол."""
    query = 'новый пароль и старый логин'
    hits = _search_by({
        query: [_rec('a_whole', coverage=0.4)],
        'новый пароль': [_rec('b_pass', coverage=0.6)],
        'старый логин': [_rec('c_login', coverage=0.62)],
    })
    assert tool_find_steps_split(query, search=hits) == [query]
    query = 'пробей df на серверах разом и сводкой по хостам'
    hits = _search_by({
        query: [_rec('a_whole', coverage=0.4)],
        'пробей df на серверах разом': [_rec('b_df', coverage=0.6)],
        'сводкой по хостам': [_rec('c_summary', coverage=0.7)],
    })
    assert tool_find_steps_split(query, search=hits) == [query]
    query = 'найди лишние строки и правки настроек'
    hits = _search_by({
        query: [_rec('a_whole', coverage=0.4)],
        'найди лишние строки': [_rec('b_lines', coverage=0.6)],
        'правки настроек': [_rec('c_edits', coverage=0.7)],
    })
    assert tool_find_steps_split(query, search=hits) == [query]


def test_concessive_tail_stays_with_previous_step():
    """«…, хоть через …» — уточнение («как угодно»), а не вторая задача: хвост не отрывается,
    даже когда первая часть теперь узнаётся как действие, а хвост сам по себе силён."""
    query = 'переведи задачу в Done, хоть через лишние статусы'
    hits = _search_by({
        query: [_rec('a_whole', coverage=0.48)],
        'переведи задачу в Done': [_rec('b_done', coverage=0.71)],
        'хоть через лишние статусы': [_rec('c_statuses', coverage=0.75)],
    })
    assert tool_find_steps_split(query, search=hits) == [query]


def test_leftover_punctuation_is_stripped():
    """Хвосты запятых и точек с запятой с краёв шагов снимаются, пустых шагов нет."""
    steps = tool_find_steps_split('сделать отчёт, потом отправить в чат;', search=_search())
    assert steps == ['сделать отчёт', 'отправить в чат']


def test_zayodno_and_poputno_split_anywhere():
    """«заодно» и «попутно» — вторая задача: режут в любом месте, слова своего не оставляют."""
    for word in ('заодно', 'попутно'):
        for query in (f'открыть файл, {word} отправить в чат',
                      f'открыть файл {word} отправить в чат'):
            steps = tool_find_steps_split(query, search=_search())
            assert steps == ['открыть файл', 'отправить в чат'], query


def test_dangling_conjunction_and_comma_are_stripped():
    """После «, а потом» на краю шага не висит ни «а», ни запятая за ним."""
    steps = tool_find_steps_split('собрать spec по транзакциям, а потом публикуй отчёт',
                                  search=_search())
    assert steps == ['собрать spec по транзакциям', 'публикуй отчёт']


# ————— голосование и связанность —————

def test_weak_flag_and_empty_step():
    """Слабая выдача шага — покрытие ниже порога и вес ниже 2.5 — `weak`; пустой шаг — тоже `weak`."""
    result = tool_find_steps('шаг один, потом шаг два',
                             search=_search_by({'шаг один': [_rec('aa_one', coverage=0.2, weight=1.6)],
                                                'шаг два': []}))
    assert result['steps'][0]['weak'] is True
    assert result['steps'][1]['weak'] is True
    assert result['steps'][1]['found'] == []


def test_per_step_trims_found():
    """Больше `per_step` находок на шаг не вылезает."""
    result = tool_find_steps('шаг один', per_step=1,
                             search=_search_by({'шаг один': [_rec('aa_one'), _rec('bb_two')]}))
    assert len(result['steps'][0]['found']) == 1


# ————— выдача —————


def test_variants_vote_seen_before_rank():
    """Кандидат, всплывший во всех формулировках, обгоняет первого из одной."""
    result = tool_find_steps(
        'одно | другое | третье',
        search=_search_by({'одно': [_rec('aa_lucky'), _rec('bb_steady')],
                           'другое': [_rec('cc_x'), _rec('bb_steady')],
                           'третье': [_rec('dd_y'), _rec('bb_steady')]}))
    step = result['steps'][0]
    assert step['variants'] == ['одно', 'другое', 'третье']
    assert step['found'][0]['name'] == 'bb_steady' and step['seen'] == 3


def test_variant_step_is_not_soft_split():
    """Запятая внутри формулировок — слова формулировки, а не граница шагов."""
    assert tool_find_steps_split('собрать картинку, найти видео | другое', search=_search()) == \
        ['собрать картинку, найти видео | другое']


def test_affinity_picks_candidate_from_linked_area():
    """Два близких кандидата шага: побеждает тот, чья область связана с соседним шагом."""
    result = tool_find_steps(
        'разбудить телефон, потом снять экран',
        search=_search_by({'разбудить телефон': [_rec('adb_wake', where='adb_/adb_input.py')],
                           'снять экран': [_rec('board_ask', where='board_/board_cli.py'),
                                           _rec('adb_shot', where='adb_/adb_.py')]}),
        affinity=_table(adb___board_=0))
    second = result['steps'][1]
    assert second['found'][0]['name'] == 'adb_shot' and second['moved'] is True


def test_affinity_does_not_override_clear_winner():
    """Сильный отрыв по голосам связанность не переворачивает."""
    result = tool_find_steps(
        'первое | первое снова, потом второе',
        search=_search_by({'первое': [_rec('aa_one', where='aa_/aa.py')],
                           'первое снова': [_rec('aa_one', where='aa_/aa.py')],
                           'второе': [_rec('bb_win', where='bb_/bb.py'),
                                      _rec('aa_two', where='aa_/aa2.py')]}),
        affinity=_table(aa___bb_=0))
    # у второго шага одна формулировка: aa_two (ранг 2) получает +1.0 за свою область,
    # bb_win опережает на 0.5 голоса — связанность весом 0.1×10 перевешивает
    assert result['steps'][1]['found'][0]['name'] == 'aa_two'
    result = tool_find_steps(
        'первое, потом второе | второе иначе',
        search=_search_by({'первое': [_rec('aa_one', where='aa_/aa.py')],
                           'второе': [_rec('bb_win', where='bb_/bb.py'), _rec('aa_two', where='aa_/aa2.py')],
                           'второе иначе': [_rec('bb_win', where='bb_/bb.py')]}),
        affinity=_table(aa___bb_=0))
    assert result['steps'][1]['found'][0]['name'] == 'bb_win'   # 2 формулировки из 2 — не перевернуть


def test_choice_keeps_vote_order_within_one_area():
    """Связанность равна — цепочка не переставляет: всплывший во всех формулировках остаётся первым."""
    result = tool_find_steps(
        'разбудить | включить экран, потом снять',
        search=_search_by({'разбудить': [_rec('aa_info', where='aa_/aa_.py'),
                                         _rec('aa_wake', where='aa_/aa_input.py')],
                           'включить экран': [_rec('bb_x', where='bb_/bb.py'),
                                              _rec('bb_y', where='bb_/bb_y.py'),
                                              _rec('aa_wake', where='aa_/aa_input.py')],
                           'снять': [_rec('aa_shot', where='aa_/aa_shot.py')]}),
        affinity=_table(aa___bb_=0))
    first = result['steps'][0]
    assert first['found'][0]['name'] == 'aa_wake' and first['moved'] is False


def test_affinity_move_keeps_own_top_in_more():
    """Сдвиг по связи не выбрасывает свою находку шага из печатного списка: перенесённая —
    в пик, исходная верхняя — первое «ещё», хвост своих находок остаётся под ними."""
    result = tool_find_steps(
        'скинуть файл на прод, потом прогнать скрипт на всех узлах',
        search=_search_by({
            'скинуть файл на прод': [_rec('ssh_put', where='deploy_/ssh_put.py')],
            'прогнать скрипт на всех узлах': [
                _rec('web_drive_page', where='web_/web_page.py'),
                _rec('web_unit_run', where='web_/web_unit.py'),
                _rec('deploy_precheck', where='deploy_/deploy_pre.py'),
                _rec('project_submodule_bump', where='project_/project_sub.py'),
                _rec('ssh_fleet_run', where='deploy_/deploy_fleet.py')],
        }),
        # deploy_ ↔ web_ связь средняя (5): область deploy_precheck совпадает с областью
        # ssh_put первого шага (10), и связанность 0.1×10 покрывает его отставание по
        # голосам — сдвиг происходит, но свои находки шага остаются в «ещё».
        affinity=_table(deploy___web_=5))
    second = result['steps'][1]
    assert second['moved'] is True
    names = [hit['name'] for hit in second['found']]
    assert names[0] == 'deploy_precheck'    # перенесённый пик — сверху
    assert names[1] == 'web_drive_page'     # исходная верхняя шага — первое «ещё», не выброшена
    assert 'ssh_fleet_run' in names         # хвост своих находок сдвиг не теснит из выдачи
    assert len(names) == TOOL_FIND_STEPS_PER_STEP + 1


def test_affinity_move_own_top_visible_at_per_step_one():
    """Даже при per_step=1 переставленный по связи шаг печатает две: пик и свою верхнюю."""
    result = tool_find_steps(
        'скинуть файл на прод, потом прогнать скрипт на всех узлах',
        per_step=1,
        search=_search_by({
            'скинуть файл на прод': [_rec('ssh_put', where='deploy_/ssh_put.py')],
            'прогнать скрипт на всех узлах': [
                _rec('web_drive_page', where='web_/web_page.py'),
                _rec('deploy_precheck', where='deploy_/deploy_pre.py')],
        }),
        affinity=_table(deploy___web_=5))
    second = result['steps'][1]
    assert second['moved'] is True
    assert [hit['name'] for hit in second['found']] == ['deploy_precheck', 'web_drive_page']


def test_chain_does_not_take_same_record_for_two_steps():
    """Одна запись — один шаг: связанность своей области максимальна, и без правила
    запись соседнего шага из той же области вставала бы на два шага сразу, хотя у
    первого шага есть своя более сильная находка."""
    # pdf_report_build — своя №1 шага «в PDF» (голос 1.0) и кандидат шага «отчёт простым
    # языком» (голос 0.33); своя область с собой связана на 10, и без правила дедупликации
    # цепочка ставила бы pdf_report_build на оба шага, оттесняя text_humanize (голос 1.0).
    result = tool_find_steps(
        'отчёт простым языком, потом в PDF, потом отправить в WhatsApp',
        search=_search_by({
            'отчёт простым языком': [_rec('text_humanize', where='text_/text_humanize.py'),
                                     _rec('pdf_report_build', where='pdf_/pdf_report.py'),
                                     _rec('html_report', where='html_/html_report.py')],
            'в PDF': [_rec('pdf_report_build', where='pdf_/pdf_report.py'),
                      _rec('browser_api_page_pdf', where='browser_/browser_api_page.py')],
            'отправить в WhatsApp': [_rec('whatsapp_send', where='whatsapp_/whatsapp_send.py')],
        }),
        affinity=_table(),
    )
    picks = [s['found'][0]['name'] for s in result['steps']]
    assert len(set(picks)) == len(picks), picks            # ни одна запись не на двух шагах
    assert picks == ['text_humanize', 'pdf_report_build', 'whatsapp_send']


def test_project_record_bonus_beats_layer_affinity():
    """Проектная находка (`project`) получает надбавку в переборе: у своего namespace
    связанности с соседними шагами своей нет, и без надбавки связанность слойной области
    (до 1.0) забирала бы шаг у проектного инструмента при сравнимых голосах."""
    result = tool_find_steps(
        'разовый запрос к базе, потом открыть консоль',
        search=_search_by({'разовый запрос к базе': [
            {**_rec('db_query', where='db_/db_query.py'), 'project': True},
            _rec('mysql_remote_sql', where='mysql_/mysql_remote.py')],
            'открыть консоль': [_rec('browser_tab_list', where='browser_/browser_tab.py')]}),
        affinity=_table(mysql__browser_=5))
    first = result['steps'][0]
    assert first['found'][0]['name'] == 'db_query' and first['moved'] is False

    # Надбавка не переворачивает большой отрыв по голосам: находка, всплывшая в обеих
    # формулировках, остаётся первой, даже когда проектная идёт следом.
    result = tool_find_steps(
        'разовый запрос | запрос к базе, потом открыть консоль',
        search=_search_by({'разовый запрос': [_rec('aa_clear', where='aa_/aa.py'),
                                              {**_rec('db_project', where='db_/db_project.py'), 'project': True}],
                           'запрос к базе': [_rec('aa_clear', where='aa_/aa.py'),
                                             {**_rec('db_project', where='db_/db_project.py'), 'project': True}],
                           'открыть консоль': [_rec('browser_tab_list', where='browser_/browser_tab.py')]}),
        affinity=_table())
    first = result['steps'][0]
    assert first['found'][0]['name'] == 'aa_clear' and first['moved'] is False


def test_text_lists_steps_votes_weak_and_move():
    """Текст: заголовок, находки шагов с «ещё:», голоса, слабое место, пустой шаг, сдвиг связанностью."""
    result = {'steps': [
        {'text': 'отчёт | текст понятным', 'variants': ['отчёт', 'текст понятным'], 'seen': 2,
         'found': [_rec('text_humanize'),
                   _rec('text_humanize', where='docs/text_humanize.md', kind='topic')],
         'weak': False, 'moved': False},
        {'text': 'в PDF', 'variants': ['в PDF'], 'seen': 1,
         'found': [_rec('pdf_report_build', coverage=0.2)], 'weak': True, 'moved': True},
        {'text': 'отправить в мусорку', 'variants': ['отправить в мусорку'], 'found': [], 'weak': True},
    ]}
    text = tool_find_steps_text(result)

    assert 'Chain of 3 steps:' in text
    assert '→ text_humanize' in text and 'more: docs/text_humanize.md' in text
    assert 'in 2/2 wordings' in text
    assert '↺ by affinity with neighbouring steps' in text
    assert '⚠ weak — ask differently' in text
    assert '— nothing found' in text

def test_text_one_step_grammar():
    """Один шаг по-русски — «из 1 шага», не «из 1 шагов»."""
    assert 'Chain of 1 step:' in tool_find_steps_text(
        {'steps': [{'text': 'просто шаг', 'found': [], 'weak': True}]})


# ————— ленивый смысловой добор на шагах —————


def _steps(*found_lists):
    """Результат на подставных шагах: для порога добора важно только `found`."""
    return {'steps': [{'text': f'шаг {n}', 'variants': [f'шаг {n}'], 'seen': 1,
                       'found': list(hits), 'weak': False, 'moved': False}
                      for n, hits in enumerate(found_lists)]}


def test_text_skips_semantic_on_strong_steps_and_hints_once(monkeypatch):
    """Шаги уверенные: добор не позван ни разу, подсказка — одна строка на всю цепочку."""
    import tool_.tool_find_steps as steps_module
    asked = []
    monkeypatch.setattr(steps_module, 'tool_find_semantic_hits', lambda *a, **k: asked.append(1) or [])

    text = steps_module.tool_find_steps_text(
        _steps([_rec(f'a_{n}') for n in range(3)], [_rec(f'b_{n}') for n in range(4)]))

    assert asked == [] and text.count('by meaning — `--sem`') == 1


def test_text_calls_semantic_on_weak_step_even_amid_strong(monkeypatch):
    """Один шаг полупуст — добор позван на нём; подсказка остаётся: уверенный шаг и был пропущен."""
    import tool_.tool_find_steps as steps_module
    asked = []
    monkeypatch.setattr(steps_module, 'tool_find_semantic_hits', lambda *a, **k: asked.append(1) or [])

    text = steps_module.tool_find_steps_text(
        _steps([_rec(f'a_{n}') for n in range(3)], [_rec('b_only')]))

    assert len(asked) == 1 and 'by meaning — `--sem`' in text


def test_text_sem_flag_calls_completion_on_every_step(monkeypatch):
    """`sem=True` — тот же зов, что `--sem` в CLI: добор на каждый шаг, подсказки нет."""
    import tool_.tool_find_steps as steps_module
    asked = []
    monkeypatch.setattr(steps_module, 'tool_find_semantic_hits', lambda *a, **k: asked.append(1) or [])

    text = steps_module.tool_find_steps_text(
        _steps([_rec(f'a_{n}') for n in range(3)], [_rec(f'b_{n}') for n in range(4)]), sem=True)

    assert len(asked) == 2 and 'by meaning' not in text


# ————— журнал `tool_usage` —————


def test_log_lists_shown_pick_and_more_per_step(monkeypatch):
    """Журнал цепочки: на шаг событие, в `shown` — пик и «ещё:» как печатались, а `hits` — по-прежнему модули."""
    import tool_.tool_usage as usage_module
    events = []

    def fake(kind, project, path='', **fields):
        events.append(dict(kind=kind, project=project, **fields))
        return True

    monkeypatch.setattr(usage_module, 'tool_usage_log', fake)
    result = tool_find_steps('разбудить телефон, потом снять экран', affinity=_table(),
                             search=_search_by({'разбудить телефон': [_rec('wake_now')],
                                                'снять экран': [_rec('cap_one', where='shot_/capture.py'),
                                                                _rec('cap_two', where='shot_/capture.py')]}))
    tool_find_steps_log(result)

    assert [e['project'] for e in events] == ['tool_find_steps'] * 2
    assert events[0]['shown'] == ['ns_.wake_now:wake_now']
    assert events[1]['shown'] == ['shot_.capture:cap_one', 'shot_.capture:cap_two']  # пик, потом «ещё:»
    assert events[1]['hits'] == ['shot_.capture'] and events[1]['n'] == 2            # hits — без сжатия не были


def test_log_writes_session_and_respects_off(tmp_path, monkeypatch):
    """Цепочка настоящим логгером: номер сессии — из окружения консоли, `TOOL_USAGE_OFF` — ни строки."""
    import tool_.tool_find_steps as steps_module
    monkeypatch.delenv('TOOL_USAGE_OFF', raising=False)
    monkeypatch.delenv('CLAUDE_CODE_SESSION_ID', raising=False)
    monkeypatch.setenv('DSH_SESSION_ID', 'continuous-11111111-2222-3333-4444-555555555555')
    monkeypatch.setenv('TOOL_USAGE_FILE', str(tmp_path / 'u.jsonl'))
    result = tool_find_steps('снять экран телефона',
                             search=_search_by({'снять экран телефона': [_rec('cap_one')]}))
    steps_module._log(result)
    events = [json.loads(line) for line in (tmp_path / 'u.jsonl').read_text(encoding='utf-8').splitlines()]
    assert events[0]['session'] == 'continuous-11111111-2222-3333-4444-555555555555'
    assert events[0]['shown'] == ['ns_.cap_one:cap_one']
    monkeypatch.setenv('TOOL_USAGE_OFF', '1')
    steps_module._log(result)
    assert len(list((tmp_path / 'u.jsonl').read_text(encoding='utf-8').splitlines())) == 1


# ————— живой репозиторий —————

def test_cli_live_repo_gives_chain_of_steps():
    """Дым: CLI на живом слое режет запрос «…, потом …, потом …» на шаги и не падает."""
    proc = subprocess.run(
        [sys.executable, '-m', 'tool_.tool_find_steps',
         'сделать отчёт человеческим языком, потом в PDF, потом отправить в WhatsApp'],
        cwd=REPO, env={'PYTHONPATH': str(REPO), 'TOOL_USAGE_OFF': '1'},  # иначе подпроцесс пишет в настоящий журнал
        capture_output=True, text=True, timeout=180)

    assert proc.returncode == 0, proc.stderr
    assert 'Chain of' in proc.stdout
    assert len(re.findall(r'^  \d+\. ', proc.stdout, re.MULTILINE)) >= 2


def test_cli_in_project_probes_through_project_find(tmp_path, monkeypatch, capsys):
    """Внутри проекта шаги пробуются проектным поиском: поднятый им свой модуль — выбор
    шага — в общем слое проигрывает по весу. Без проекта пробы остаются общими: выбор весом."""
    import project_.project_tools as tools_module
    import tool_.tool_find as find_module
    import tool_.tool_find_project as project_module
    import tool_.tool_find_steps as steps_module

    src = tmp_path / 'proj' / 'src'
    (src / 'site_').mkdir(parents=True)
    (src / 'site_' / 'site_shot.py').write_text('def site_shot():\n    pass\n', encoding='utf-8')
    mine = {'name': 'site_shot', 'path': str(src / 'site_' / 'site_shot.py'),
            'summary': 'Скриншот главной страницы', 'score': 4.0}

    class Local(project_module.ToolFindProject):
        def roots(self):
            return [src]

        def entry(self):
            return 'bin/proj find'

        def local(self, query, limit):
            return [] if 'чат' in query else [dict(mine)]

    layer = {'снять кадр главной страницы':
             [_rec('browser_capture', 'browser_/browser_capture.py', weight=14.0),
              _rec('site_shot_capture', str(src / 'site_' / 'site_shot.py'), weight=5.0)],
             'отправить в чат': []}

    def fake(query, limit=12, roots=None, **_):
        return [dict(hit) for hit in layer.get(query, [])][:limit]

    monkeypatch.setattr(steps_module, 'tool_find_affinity', lambda *a, **k: _table())
    monkeypatch.setattr(project_module, 'tool_find', fake)
    monkeypatch.setattr(steps_module, 'tool_find', fake)
    monkeypatch.setattr(find_module, '_auto_roots', lambda: [src])
    monkeypatch.setattr(tools_module, 'project_tools_find_class', lambda root: Local())

    argv = ['снять', 'кадр', 'главной', 'страницы', 'потом', 'отправить', 'в', 'чат']
    monkeypatch.setattr(sys, 'argv', ['tool_find_steps', *argv])
    steps_module._main()
    out = capsys.readouterr().out
    assert '→ site_shot_capture' in out                            # поднятая — первой, не весом
    assert '→ browser_capture' not in out

    monkeypatch.setattr(find_module, '_auto_roots', lambda: [])    # вне проекта
    steps_module._main()
    assert '→ browser_capture' in capsys.readouterr().out          # проба общая: решает вес


# ————— подставные —————


def _rec(name, where='', kind='func', coverage=0.9, weight=7.0):
    """Запись вида записей `tool_find`: нужные поля, без остального опися."""
    return {'kind': kind, 'where': where or f'ns_/{name}.py', 'name': name,
            'summary': '', 'text': '', 'cli': False, 'subs': (),
            'coverage': coverage, 'weight': weight}


def _search(strong=True):
    """Поддельный поиск: на любой запрос одна запись с покрытием сильным или слабым."""
    def search(query, limit=12, **_):
        return [_rec('ns_hit', coverage=0.9 if strong else 0.2)][:limit]
    return search


def _search_by(mapping):
    """Поддельный поиск по таблице «текст шага → находки»; прочее — пусто."""
    def search(query, limit=12, **_):
        return mapping.get(query, [])[:limit]
    return search


def _table(**pairs):
    """Подставная таблица связанности: `adb__image_=9` — пара областей и оценка."""
    return {'pairs': {frozenset(k.split('__')): v for k, v in pairs.items()}}
