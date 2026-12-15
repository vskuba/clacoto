"""Tests of `tool_find_steps`: step splitting, the soft check, voting, affinity, output — offline.

The search and the affinity table are substituted: steps are cut by rules, not by a live corpus. On
the real repository only the last test is a smoke one: the CLI cuts a query into steps and does not fall.
"""
import json
import re
import subprocess
import sys
from pathlib import Path

from clacoto.tool_.tool_find_steps import (TOOL_FIND_STEPS_PER_STEP, _log as tool_find_steps_log,
                                   tool_find_steps, tool_find_steps_split, tool_find_steps_text)

REPO = Path(__file__).resolve().parents[3]


# ————— splitting into steps —————

def test_hard_separators_always_split():
    """Every hard separator cuts, case does not matter, symbols either."""
    for sep in ('потом', '→', '->', ';', 'then', 'and then', 'ПОТОМ'):
        steps = tool_find_steps_split(f'открыть файл {sep} отправить в чат', search=_search())
        assert steps == ['открыть файл', 'отправить в чат'], sep
    # «после этого», «после чего», «а после» are phrases, they cut even without a comma;
    # «после», «затем», «далее» alone — only at a part boundary, here after a comma.
    for sep in ('после этого', 'после чего', 'а после', 'а после этого'):
        steps = tool_find_steps_split(f'открыть файл {sep} отправить в чат', search=_search())
        assert steps == ['открыть файл', 'отправить в чат'], sep
    for sep in ('после', 'затем', 'далее'):
        steps = tool_find_steps_split(f'открыть файл, {sep} отправить в чат', search=_search())
        assert steps == ['открыть файл', 'отправить в чат'], sep
    steps = tool_find_steps_split('собрать логи; после проверить ошибки', search=_search())
    assert steps == ['собрать логи', 'проверить ошибки']


def test_mid_clause_posle_zatem_dalee_stay_inside_step():
    """«после», «затем», «далее» in the middle of a part are step words, not a step boundary."""
    for query in ('отправить отчёт после выкладки',        # logs — after what? a word modifier
                  'разобрать список далее по алфавиту',   # «далее» is an adverb at the verb
                  'собрать архив затемнённых фото',       # all the more: this is not the word «затем»
                  'открыть файл затем отправить в чат'):  # without a comma «затем» is not a boundary
        steps = tool_find_steps_split(query, search=_search())
        assert steps == [query], query


def test_posle_inside_clause_is_not_a_step_separator():
    """A live miss 05.12.2026: «логи после выкладки» is a whole step, «выкладки» is not a step."""
    query = ('проверить логи сервиса после выкладки, потом сколько ошибок за ночь, '
             'потом написать комментарий в Jira')
    steps = tool_find_steps_split(query, search=_search())
    assert steps == ['проверить логи сервиса после выкладки',
                     'сколько ошибок за ночь',
                     'написать комментарий в Jira']


def test_without_separators_query_stays_whole():
    """One piece — a list with the original query, nothing cut off."""
    assert tool_find_steps_split('снять экран телефона', search=_search()) == \
        ['снять экран телефона']


def test_pictures_and_video_stay_one_step():
    """«картинки и видео» is one step: one word per part, the conjunction does not cut."""
    assert tool_find_steps_split('картинки и видео', search=_search()) == ['картинки и видео']


def test_soft_separator_not_cut_when_pieces_weak():
    """A comma and a conjunction cut only when both parts are searched confidently; weak ones — glued."""
    steps = tool_find_steps_split('собрать картинку и найти видео', search=_search(strong=False))
    assert steps == ['собрать картинку и найти видео']


def test_soft_separator_cuts_when_pieces_strong():
    """Two full tasks, each searched confidently, are two steps."""
    steps = tool_find_steps_split('собрать картинку и найти видео', search=_search())
    assert steps == ['собрать картинку', 'найти видео']


def test_comma_cuts_when_pieces_strong():
    """A comma is the same soft separator: confident parts diverge into steps."""
    steps = tool_find_steps_split('сделать отчёт, отправить в чат', search=_search())
    assert steps == ['сделать отчёт', 'отправить в чат']


def test_soft_split_parts_must_beat_whole_and_be_strong():
    """The soft cut: each part is searched confidently on its own (not below TOOL_FIND_STEPS_STRONG)
    and no worse than the whole piece. A live miss: «проверить процесс сборки и загрузки модели на сервере
    по ssh» — parts 0.62/0.50 against a whole 0.43 tear the first step from the server and ssh; but «подключиться
    к Chrome по CDP и прочитать страницу» — parts 1.0/0.95 against a whole 0.78 are cut."""
    hits = _search_by({
        'проверить процесс сборки и загрузки модели на сервере по ssh': [_rec('a_whole', coverage=0.43)],
        'проверить процесс сборки': [_rec('b_build', coverage=0.62)],
        'загрузки модели на сервере по ssh': [_rec('c_load', coverage=0.5)],
        'подключиться к chrome по cdp и прочитать страницу': [_rec('d_whole', coverage=0.78)],
        'подключиться к chrome по cdp': [_rec('e_cdp', coverage=1.0)],
        'прочитать страницу': [_rec('f_read', coverage=0.95)],
    })
    assert tool_find_steps_split('проверить процесс сборки и загрузки модели на сервере по ssh',
                                 search=hits) == \
        ['проверить процесс сборки и загрузки модели на сервере по ssh']
    assert tool_find_steps_split('подключиться к chrome по cdp и прочитать страницу',
                                 search=hits) == \
        ['подключиться к chrome по cdp', 'прочитать страницу']


def test_soft_split_rejects_part_weaker_than_whole():
    """A part is confident but worse than the whole — the cut is not taken: the whole query is searched better than the halves."""
    hits = _search_by({
        'собрать отчёт и отправить в чат': [_rec('a_whole', coverage=0.95)],
        'собрать отчёт': [_rec('b_part', coverage=0.8)],
        'отправить в чат': [_rec('c_part', coverage=0.85)],
    })
    assert tool_find_steps_split('собрать отчёт и отправить в чат', search=hits) == \
        ['собрать отчёт и отправить в чат']


def test_verb_parts_split_below_strong():
    """A part starting with an action is a task even at coverage below STRONG, as long as it is not weak
    and not worse than the whole. A live miss 06.12.2026 (a consumer dashboard): «войти в дашборд stage,
    найти транзакцию по uuid, снять скриншот для отчёта» was glued by the 0.75 rule, although the parts
    are three different actions. The numbers are from the project search over the dashboard modules."""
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
    """W34 under the new rule: «проверить процесс сборки и загрузки модели на сервере по ssh» is
    one step: the second part «загрузки…» starts not with an action (genitive case), and the cut
    would tear the first step from the server and ssh. Even with strong parts the verb loophole is closed
    by the non-verb start of the second part."""
    query = 'проверить процесс сборки и загрузки модели на сервере по ssh'
    strong = _search_by({
        query: [_rec('a_whole', coverage=0.43)],
        'проверить процесс сборки': [_rec('b_build', coverage=0.7)],
        'загрузки модели на сервере по ssh': [_rec('c_load', coverage=0.65)],
    })
    assert tool_find_steps_split(query, search=strong) == [query]
    live = _search_by({
        query: [_rec('a_whole', coverage=0.43)],
        'проверить процесс сборки': [_rec('b_build', coverage=0.62)],
        'загрузки модели на сервере по ssh': [_rec('c_load', coverage=0.5)],
    })
    assert tool_find_steps_split(query, search=live) == [query]


def test_verb_parts_stay_whole_when_weak():
    """A verb is a verb, but a part below TOOL_FIND_WEAK is not searched — the cut loses the whole query."""
    hits = _search_by({
        'войти в дашборд, найти транзакцию': [_rec('a_whole', coverage=0.2)],
        'войти в дашборд': [_rec('b_login', coverage=0.3)],
        'найти транзакцию': [_rec('c_find', coverage=0.45)],
    })
    assert tool_find_steps_split('войти в дашборд, найти транзакцию', search=hits) == \
        ['войти в дашборд, найти транзакцию']


def test_imperative_parts_split_below_strong():
    """The imperative is the same action as the infinitive: «запусти сборку и проверь логи» is two
    tasks even at part coverage below STRONG. The agent writes tasks in the second person, and before
    such a query was not cut at all."""
    query = 'запусти сборку и проверь логи'
    hits = _search_by({
        query: [_rec('a_whole', coverage=0.4)],
        'запусти сборку': [_rec('b_build', coverage=0.55)],
        'проверь логи': [_rec('c_logs', coverage=0.6)],
    })
    assert tool_find_steps_split(query, search=hits) == ['запусти сборку', 'проверь логи']
    # the same loophole works on the soft comma cut:
    query = 'прочитай заявку, сверь формулировки в договоре'
    hits = _search_by({
        query: [_rec('a_whole', coverage=0.4)],
        'прочитай заявку': [_rec('b_ticket', coverage=0.5)],
        'сверь формулировки в договоре': [_rec('c_terms', coverage=0.74)],
    })
    assert tool_find_steps_split(query, search=hits) == \
        ['прочитай заявку', 'сверь формулировки в договоре']


def test_imperative_reflexive_and_zhdi_split():
    """The reflexive («зарегистрируйся») and «жди» are also imperative: «…, и жди …» is a second step,
    not the first's tail; the rule looks only at the part's first word."""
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
    """The loophole must not cut through case and adjective starts: «новый пароль и старый
    логин» is one step («-ый» is an adjective ending, not an imperative one); «сводкой» is
    the instrumental case, not «открой»; «правки» is a noun, not a verb."""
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
    """«…, хоть через …» is a clarification («however»), not a second task: the tail is not torn off,
    even when the first part is now recognized as an action and the tail is strong on its own."""
    query = 'переведи задачу в Done, хоть через лишние статусы'
    hits = _search_by({
        query: [_rec('a_whole', coverage=0.48)],
        'переведи задачу в Done': [_rec('b_done', coverage=0.71)],
        'хоть через лишние статусы': [_rec('c_statuses', coverage=0.75)],
    })
    assert tool_find_steps_split(query, search=hits) == [query]


def test_leftover_punctuation_is_stripped():
    """Comma and semicolon tails at the step edges are stripped, there are no empty steps."""
    steps = tool_find_steps_split('сделать отчёт, потом отправить в чат;', search=_search())
    assert steps == ['сделать отчёт', 'отправить в чат']


def test_zayodno_and_poputno_split_anywhere():
    """«заодно» and «попутно» are a second task: they cut anywhere, leaving no word of their own."""
    for word in ('заодно', 'попутно'):
        for query in (f'открыть файл, {word} отправить в чат',
                      f'открыть файл {word} отправить в чат'):
            steps = tool_find_steps_split(query, search=_search())
            assert steps == ['открыть файл', 'отправить в чат'], query


def test_dangling_conjunction_and_comma_are_stripped():
    """After «, а потом» neither «а» nor the comma after it hangs at the step edge."""
    steps = tool_find_steps_split('собрать spec по транзакциям, а потом публикуй отчёт',
                                  search=_search())
    assert steps == ['собрать spec по транзакциям', 'публикуй отчёт']


# ————— voting and affinity —————

def test_weak_flag_and_empty_step():
    """A weak step output — coverage below the threshold and weight below 2.5 — is `weak`; an empty step is also `weak`."""
    result = tool_find_steps('шаг один, потом шаг два',
                             search=_search_by({'шаг один': [_rec('aa_one', coverage=0.2, weight=1.6)],
                                                'шаг два': []}))
    assert result['steps'][0]['weak'] is True
    assert result['steps'][1]['weak'] is True
    assert result['steps'][1]['found'] == []


def test_per_step_trims_found():
    """No more than `per_step` hits per step come out."""
    result = tool_find_steps('шаг один', per_step=1,
                             search=_search_by({'шаг один': [_rec('aa_one'), _rec('bb_two')]}))
    assert len(result['steps'][0]['found']) == 1


# ————— output —————


def test_variants_vote_seen_before_rank():
    """A candidate that surfaced in all wordings overtakes the first from one."""
    result = tool_find_steps(
        'одно | другое | третье',
        search=_search_by({'одно': [_rec('aa_lucky'), _rec('bb_steady')],
                           'другое': [_rec('cc_x'), _rec('bb_steady')],
                           'третье': [_rec('dd_y'), _rec('bb_steady')]}))
    step = result['steps'][0]
    assert step['variants'] == ['одно', 'другое', 'третье']
    assert step['found'][0]['name'] == 'bb_steady' and step['seen'] == 3


def test_variant_step_is_not_soft_split():
    """A comma inside wordings is wording words, not a step boundary."""
    assert tool_find_steps_split('собрать картинку, найти видео | другое', search=_search()) == \
        ['собрать картинку, найти видео | другое']


def test_affinity_picks_candidate_from_linked_area():
    """Two close step candidates: the one whose area is linked to the neighbouring step wins."""
    result = tool_find_steps(
        'разбудить телефон, потом снять экран',
        search=_search_by({'разбудить телефон': [_rec('adb_wake', where='adb_/adb_input.py')],
                           'снять экран': [_rec('board_ask', where='board_/board_cli.py'),
                                           _rec('adb_shot', where='adb_/adb_.py')]}),
        affinity=_table(adb___board_=0))
    second = result['steps'][1]
    assert second['found'][0]['name'] == 'adb_shot' and second['moved'] is True


def test_affinity_does_not_override_clear_winner():
    """A large vote lead is not overturned by affinity."""
    result = tool_find_steps(
        'первое | первое снова, потом второе',
        search=_search_by({'первое': [_rec('aa_one', where='aa_/aa.py')],
                           'первое снова': [_rec('aa_one', where='aa_/aa.py')],
                           'второе': [_rec('bb_win', where='bb_/bb.py'),
                                      _rec('aa_two', where='aa_/aa2.py')]}),
        affinity=_table(aa___bb_=0))
    # the second step has one wording: aa_two (rank 2) gets +1.0 for its area,
    # bb_win leads by 0.5 vote — affinity of weight 0.1×10 outweighs
    assert result['steps'][1]['found'][0]['name'] == 'aa_two'
    result = tool_find_steps(
        'первое, потом второе | второе иначе',
        search=_search_by({'первое': [_rec('aa_one', where='aa_/aa.py')],
                           'второе': [_rec('bb_win', where='bb_/bb.py'), _rec('aa_two', where='aa_/aa2.py')],
                           'второе иначе': [_rec('bb_win', where='bb_/bb.py')]}),
        affinity=_table(aa___bb_=0))
    assert result['steps'][1]['found'][0]['name'] == 'bb_win'   # 2 wordings out of 2 — cannot overturn


def test_choice_keeps_vote_order_within_one_area():
    """Affinity is equal — the chain does not rearrange: the one that surfaced in all wordings stays first."""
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
    """The affinity move does not throw the step's own hit out of the printed list: the moved one —
    at the peak, the original top — the first «ещё», the tail of own hits stays under them."""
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
        # the deploy_ ↔ web_ link is medium (5): deploy_precheck's area matches the area of
        # the first step's ssh_put (10), and affinity 0.1×10 covers its lag in votes —
        # the move happens, but the step's own hits stay in «ещё».
        affinity=_table(deploy___web_=5))
    second = result['steps'][1]
    assert second['moved'] is True
    names = [hit['name'] for hit in second['found']]
    assert names[0] == 'deploy_precheck'    # the moved peak — on top
    assert names[1] == 'web_drive_page'     # the step's original top — the first «ещё», not thrown out
    assert 'ssh_fleet_run' in names         # the move does not squeeze the tail of own hits out of the output
    assert len(names) == TOOL_FIND_STEPS_PER_STEP + 1


def test_affinity_move_own_top_visible_at_per_step_one():
    """Even at per_step=1 a step rearranged by affinity prints two: the peak and its own top."""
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
    """One record — one step: its own area's affinity is maximal, and without the rule a record of the
    neighbouring step from the same area would land on two steps at once, although the first step
    has its own stronger hit."""
    # pdf_report_build is the own №1 of the «в PDF» step (vote 1.0) and a candidate of the «отчёт простым
    # языком» step (vote 0.33); its own area links to itself at 10, and without the dedup rule the
    # chain would put pdf_report_build on both steps, pushing out text_humanize (vote 1.0).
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
    assert len(set(picks)) == len(picks), picks            # no record is on two steps
    assert picks == ['text_humanize', 'pdf_report_build', 'whatsapp_send']


def test_project_record_bonus_beats_layer_affinity():
    """A project hit (`project`) gets a bonus in the pick: its own namespace has no affinity of its own
    with the neighbouring steps, and without the bonus a layer area's affinity (up to 1.0) would take
    the step from the project tool at comparable votes."""
    result = tool_find_steps(
        'разовый запрос к базе, потом открыть консоль',
        search=_search_by({'разовый запрос к базе': [
            {**_rec('db_query', where='db_/db_query.py'), 'project': True},
            _rec('mysql_remote_sql', where='mysql_/mysql_remote.py')],
            'открыть консоль': [_rec('browser_tab_list', where='browser_/browser_tab.py')]}),
        affinity=_table(mysql__browser_=5))
    first = result['steps'][0]
    assert first['found'][0]['name'] == 'db_query' and first['moved'] is False

    # The bonus does not overturn a large vote lead: a hit that surfaced in both wordings
    # stays first, even when the project one follows.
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
    """The text: header, step hits with «ещё:», votes, the weak spot, an empty step, the affinity move."""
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
    """One step uses the singular — «Chain of 1 step», not «steps»."""
    assert 'Chain of 1 step:' in tool_find_steps_text(
        {'steps': [{'text': 'просто шаг', 'found': [], 'weak': True}]})


# ————— the lazy semantic top-up on steps —————


def _steps(*found_lists):
    """A result on substituted steps: for the top-up threshold only `found` matters."""
    return {'steps': [{'text': f'шаг {n}', 'variants': [f'шаг {n}'], 'seen': 1,
                       'found': list(hits), 'weak': False, 'moved': False}
                      for n, hits in enumerate(found_lists)]}


def test_text_skips_semantic_on_strong_steps_and_hints_once(monkeypatch):
    """The steps are confident: the top-up is not called once, the hint is one line for the whole chain."""
    import clacoto.tool_.tool_find_steps as steps_module
    asked = []
    monkeypatch.setattr(steps_module, 'tool_find_semantic_hits', lambda *a, **k: asked.append(1) or [])

    text = steps_module.tool_find_steps_text(
        _steps([_rec(f'a_{n}') for n in range(3)], [_rec(f'b_{n}') for n in range(4)]))

    assert asked == [] and text.count('by meaning — `--sem`') == 1


def test_text_calls_semantic_on_weak_step_even_amid_strong(monkeypatch):
    """One step is half-empty — the top-up is called on it; the hint stays: a confident step was skipped."""
    import clacoto.tool_.tool_find_steps as steps_module
    asked = []
    monkeypatch.setattr(steps_module, 'tool_find_semantic_hits', lambda *a, **k: asked.append(1) or [])

    text = steps_module.tool_find_steps_text(
        _steps([_rec(f'a_{n}') for n in range(3)], [_rec('b_only')]))

    assert len(asked) == 1 and 'by meaning — `--sem`' in text


def test_text_sem_flag_calls_completion_on_every_step(monkeypatch):
    """`sem=True` is the same call as `--sem` in the CLI: the top-up on every step, no hint."""
    import clacoto.tool_.tool_find_steps as steps_module
    asked = []
    monkeypatch.setattr(steps_module, 'tool_find_semantic_hits', lambda *a, **k: asked.append(1) or [])

    text = steps_module.tool_find_steps_text(
        _steps([_rec(f'a_{n}') for n in range(3)], [_rec(f'b_{n}') for n in range(4)]), sem=True)

    assert len(asked) == 2 and 'by meaning' not in text


# ————— the `tool_usage` journal —————


def test_log_lists_shown_pick_and_more_per_step(monkeypatch):
    """The chain journal: one event per step, `shown` holds the peak and «ещё:» as printed, and `hits` — still the modules."""
    import clacoto.tool_.tool_usage as usage_module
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
    assert events[1]['shown'] == ['shot_.capture:cap_one', 'shot_.capture:cap_two']  # the peak, then «ещё:»
    assert events[1]['hits'] == ['shot_.capture'] and events[1]['n'] == 2            # hits — not compressed


def test_log_writes_session_and_respects_off(tmp_path, monkeypatch):
    """The chain with the real logger: the session number comes from the console environment, `TOOL_USAGE_OFF` — not a line."""
    import clacoto.tool_.tool_find_steps as steps_module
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


# ————— the live repository —————

def test_cli_live_repo_gives_chain_of_steps():
    """Smoke: the CLI on the live layer cuts the query «…, потом …, потом …» into steps and does not fall."""
    proc = subprocess.run(
        [sys.executable, '-m', 'clacoto.tool_.tool_find_steps',
         'сделать отчёт человеческим языком, потом в PDF, потом отправить в WhatsApp'],
        cwd=REPO, env={'PYTHONPATH': str(REPO), 'TOOL_USAGE_OFF': '1'},  # otherwise the subprocess writes into the real journal
        capture_output=True, text=True, timeout=180)

    assert proc.returncode == 0, proc.stderr
    assert 'Chain of' in proc.stdout
    assert len(re.findall(r'^  \d+\. ', proc.stdout, re.MULTILINE)) >= 2


def test_cli_in_project_probes_through_project_find(tmp_path, monkeypatch, capsys):
    """Inside a project the steps are probed by the project search: its own module lifted by it — the step's
    pick — loses by weight in the shared layer. Without a project the probes stay common: the pick by weight."""
    import clacoto.project.project_tools as tools_module
    import clacoto.tool_.tool_find as find_module
    import clacoto.tool_.tool_find_project as project_module
    import clacoto.tool_.tool_find_steps as steps_module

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
    assert '→ site_shot_capture' in out                            # the lifted one — first, not by weight
    assert '→ browser_capture' not in out

    monkeypatch.setattr(find_module, '_auto_roots', lambda: [])    # outside the project
    steps_module._main()
    assert '→ browser_capture' in capsys.readouterr().out          # the probe is common: weight decides


# ————— substitutes —————


def _rec(name, where='', kind='func', coverage=0.9, weight=7.0):
    """A record of the `tool_find` record kind: the needed fields, without the rest of the inventory."""
    return {'kind': kind, 'where': where or f'ns_/{name}.py', 'name': name,
            'summary': '', 'text': '', 'cli': False, 'subs': (),
            'coverage': coverage, 'weight': weight}


def _search(strong=True):
    """A fake search: for any query one record with strong or weak coverage."""
    def search(query, limit=12, **_):
        return [_rec('ns_hit', coverage=0.9 if strong else 0.2)][:limit]
    return search


def _search_by(mapping):
    """A fake search by the «step text → hits» table; the rest — empty."""
    def search(query, limit=12, **_):
        return mapping.get(query, [])[:limit]
    return search


def _table(**pairs):
    """A substituted affinity table: `adb__image_=9` is a pair of areas and a score."""
    return {'pairs': {frozenset(k.split('__')): v for k, v in pairs.items()}}
