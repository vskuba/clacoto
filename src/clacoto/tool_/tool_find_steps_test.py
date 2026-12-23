"""Tests of `tool_find_steps`: step splitting, the soft check, voting, affinity, output — offline.

The search and the affinity table are substituted: steps are cut by rules, not by a live corpus.
The examples are English — the target language of the split; the Cyrillic block is the journal
fallback and its fixtures are DATA, kept minimal on purpose. On the real repository only the last
tests are smoke ones: the CLI cuts a query into steps and does not fall.
"""
import json
import os
import re
import subprocess
import sys
from datetime import datetime
from pathlib import Path

import clacoto.tool_.recipe.tool_recipe_store as store_mod
from clacoto.tool_.recipe.tool_recipe_block import _tool_recipe_lines
from clacoto.tool_.recipe.tool_recipe_candidates import tool_recipe_candidates_id
from clacoto.tool_.tool_find_journal import tool_find_journal_chain, tool_find_journal_load
from clacoto.tool_.tool_find_steps import (_log as tool_find_steps_log, _starts_with_action,
                                           TOOL_FIND_STEPS_INSTRUCTION,
                                           TOOL_FIND_STEPS_PER_STEP, tool_find_steps,
                                           tool_find_steps_from_items, tool_find_steps_split,
                                           tool_find_steps_text)
from clacoto.tool_.tool_missing import tool_missing_load
from clacoto.tool_.tool_stats_recipes import tool_stats_recipes_collect

REPO = Path(__file__).resolve().parents[3]


# ————— splitting into steps: English first —————

def test_hard_separators_always_split():
    """Every hard English separator cuts, case does not matter, symbols either."""
    for sep in ('then', 'and then', 'after that', 'after which', ';', '->', '→'):
        steps = tool_find_steps_split(f'open the file {sep} send it to chat', search=_search())
        assert steps == ['open the file', 'send it to chat'], sep
    for sep in ('Next', 'FINALLY'):   # at a part boundary, case does not matter
        steps = tool_find_steps_split(f'close the tab, {sep} send it to chat', search=_search())
        assert steps == ['close the tab', 'send it to chat'], sep


def test_fallback_branch_words_split():
    """The branch markers of "first try A, failing that — B" are step boundaries, always."""
    for sep in ('otherwise', 'or else', 'if not'):
        steps = tool_find_steps_split(f'run the script {sep} restart the worker', search=_search())
        assert steps == ['run the script', 'restart the worker'], sep
    steps = tool_find_steps_split('run the script, else restart the worker', search=_search())
    assert steps == ['run the script', 'restart the worker']


def test_pipe_otherwise_is_a_second_step():
    """`do A | otherwise B` — the shape the find-first gate shows — reads as two steps:
    the `|` is a branch marker here, not a wording, and leaves no tail in the step label."""
    steps = tool_find_steps_split('probe the port | otherwise restart the worker', search=_search())
    assert steps == ['probe the port', 'restart the worker']


def test_pipe_still_means_wordings():
    """Without a branch word the `|` stays what it was: one step, two wordings."""
    steps = tool_find_steps_split('wake the screen | turn on the display', search=_search())
    assert steps == ['wake the screen | turn on the display']


def test_boundary_words_only_at_clause_start():
    """"next", "finally", "afterwards" cut at a part boundary; mid-part they are ordinary words."""
    for query in ('scroll to the next item',           # 'next' is a word modifier
                  'run it next to the config file',    # 'next to' is never a boundary
                  'the whole queue finally drains',    # 'finally' mid-part is not an order
                  'the page afterwards reloads fine'): # 'afterwards' mid-part neither
        steps = tool_find_steps_split(query, search=_search())
        assert steps == [query], query


def test_after_mid_clause_is_not_a_separator():
    """A live miss of 05.12.2026, inherited by English: "logs — after what?" is a word
    modifier; a cut on a bare "after" yields a junk step."""
    query = 'check the service logs after the rollout'
    steps = tool_find_steps_split(query, search=_search())
    assert steps == [query]


def test_branch_word_after_a_pronoun_stays_inside_step():
    """"else" after "anything/someone/where" belongs to the phrase, not to a fallback branch."""
    for query in ('open the inbox and archive anything else',
                  'read the thread, keep everything else for later'):
        steps = tool_find_steps_split(query, search=_search(strong=False))
        assert steps == [query], query


def test_while_you_are_at_it_cuts_anywhere():
    """The English twin of «заодно/попутно»: a second task glued with "while you're at it"
    cuts anywhere, without looking at the weight of the halves."""
    steps = tool_find_steps_split('check the errors while you are at it, collect the logs',
                                  search=_search(strong=False))
    assert steps == ['check the errors', 'collect the logs']


def test_without_separators_query_stays_whole():
    """One piece — a list with the original query, nothing cut off."""
    assert tool_find_steps_split('capture the phone screen', search=_search()) == \
        ['capture the phone screen']


def test_pictures_and_video_stay_one_step():
    """"images and videos" is one step: one word per part, the conjunction does not cut."""
    assert tool_find_steps_split('images and videos', search=_search()) == ['images and videos']


def test_soft_separator_not_cut_when_pieces_weak():
    """A comma and a conjunction cut only when both parts are searched confidently; weak ones — glued."""
    steps = tool_find_steps_split('build an image and find a video', search=_search(strong=False))
    assert steps == ['build an image and find a video']


def test_soft_separator_cuts_when_pieces_strong():
    """Two full tasks, each searched confidently, are two steps."""
    steps = tool_find_steps_split('build an image and find a video', search=_search())
    assert steps == ['build an image', 'find a video']


def test_comma_cuts_when_pieces_strong():
    """A comma is the same soft separator: confident parts diverge into steps."""
    steps = tool_find_steps_split('make the report, send it to chat', search=_search())
    assert steps == ['make the report', 'send it to chat']


def test_soft_split_parts_must_beat_whole_and_be_strong():
    """The soft cut: each part is searched confidently on its own (not below TOOL_FIND_STEPS_STRONG)
    and no worse than the whole piece. A live miss: "check the build and model loading process on
    the server by ssh" — parts 0.62/0.50 against a whole 0.43 tear the first step from the server and ssh;
    but "connect to Chrome over CDP and read the page" — parts 1.0/0.95 against a whole 0.78 are cut."""
    hits = _search_by({
        'check the build and model loading process on the server by ssh': [_rec('a_whole', coverage=0.43)],
        'check the build': [_rec('b_build', coverage=0.62)],
        'model loading process on the server by ssh': [_rec('c_load', coverage=0.5)],
        'connect to chrome over cdp and read the page': [_rec('d_whole', coverage=0.78)],
        'connect to chrome over cdp': [_rec('e_cdp', coverage=1.0)],
        'read the page': [_rec('f_read', coverage=0.95)],
    })
    assert tool_find_steps_split('check the build and model loading process on the server by ssh',
                                 search=hits) == \
        ['check the build and model loading process on the server by ssh']
    assert tool_find_steps_split('connect to chrome over cdp and read the page', search=hits) == \
        ['connect to chrome over cdp', 'read the page']


def test_soft_split_rejects_part_weaker_than_whole():
    """A part is confident but worse than the whole — the cut is not taken: the whole query is searched better than the halves."""
    hits = _search_by({
        'collect the report and send it to chat': [_rec('a_whole', coverage=0.95)],
        'collect the report': [_rec('b_part', coverage=0.8)],
        'send it to chat': [_rec('c_part', coverage=0.85)],
    })
    assert tool_find_steps_split('collect the report and send it to chat', search=hits) == \
        ['collect the report and send it to chat']


def test_verb_parts_split_below_strong():
    """A part starting with an action is a task even at coverage below STRONG, as long as it is not weak
    and not worse than the whole. A live miss 06.12.2026 (a consumer dashboard): "log in to the
    stage dashboard, find the transaction by uuid, take a screenshot for the report" was glued by
    the 0.75 rule, although the parts are three different actions."""
    query = 'log in to the dashboard, find the transaction by uuid, take a screenshot for the report'
    hits = _search_by({
        query: [_rec('a_whole', coverage=0.42)],
        'log in to the dashboard': [_rec('dashboard_login', coverage=0.55)],
        'find the transaction by uuid': [_rec('dashboard_tx_find', coverage=0.5)],
        'take a screenshot for the report': [_rec('dashboard_report_shot', coverage=0.6)],
    })
    assert tool_find_steps_split(query, search=hits) == \
        ['log in to the dashboard', 'find the transaction by uuid',
         'take a screenshot for the report']


def test_gerund_parts_split_below_strong():
    """The `-ing` form at the part start is the same action: "waking the device and checking the
    logs" is two tasks even at part coverage below STRONG."""
    query = 'waking the device and checking the logs'
    hits = _search_by({
        query: [_rec('a_whole', coverage=0.4)],
        'waking the device': [_rec('b_wake', coverage=0.55)],
        'checking the logs': [_rec('c_logs', coverage=0.6)],
    })
    assert tool_find_steps_split(query, search=hits) == ['waking the device', 'checking the logs']


def test_filler_adverbs_are_stepped_over():
    """"close the tab and just check the console": the adverb stands before the action,
    the rule steps over it and sees the verb."""
    hits = _search_by({
        'close the tab and just check the console': [_rec('a_whole', coverage=0.42)],
        'close the tab': [_rec('b_tab', coverage=0.55)],
        'just check the console': [_rec('c_console', coverage=0.5)],
    })
    steps = tool_find_steps_split('close the tab and just check the console', search=hits)
    assert steps == ['close the tab', 'just check the console']


def test_verb_rules_english():
    """The form rules of `_starts_with_action`: the base verb, `-ing` and `re-` fold;
    3rd-person `-s` does not (at a part start it is usually a plural noun);
    a noun, an article or an unknown word never pass."""
    assert _starts_with_action('restart the worker')
    assert _starts_with_action('restarting the worker')           # -ing of a lexicon verb
    assert _starts_with_action('reopen the file')                 # re- twin
    assert _starts_with_action('just take a screenshot')          # the filler stepped over
    assert not _starts_with_action('edits of settings')           # a plural noun, not "edits!"
    assert not _starts_with_action('old settings')                # an adjective
    assert not _starts_with_action('the loading screen')          # an article first
    assert not _starts_with_action('unfrobnicate the widget')     # not a lexicon word


def test_verb_parts_stay_whole_when_weak():
    """A verb is a verb, but a part below TOOL_FIND_STEPS_ACTION is not searched — the cut loses the whole query."""
    hits = _search_by({
        'log in to the dashboard, find the transaction': [_rec('a_whole', coverage=0.2)],
        'log in to the dashboard': [_rec('b_login', coverage=0.3)],
        'find the transaction': [_rec('c_find', coverage=0.45)],
    })
    assert tool_find_steps_split('log in to the dashboard, find the transaction', search=hits) == \
        ['log in to the dashboard, find the transaction']


def test_verb_rule_keeps_noun_phrase_whole():
    """W34 under the verb rule: "check the build process and model loading on the server by ssh" is
    one step: the second part starts with a noun, not with an action, and the cut would tear
    the first step from the server and ssh. Even with strong parts the loophole is closed by the
    non-verb start of the second part."""
    query = 'check the build process and model loading on the server by ssh'
    strong = _search_by({
        query: [_rec('a_whole', coverage=0.43)],
        'check the build process': [_rec('b_build', coverage=0.7)],
        'model loading on the server by ssh': [_rec('c_load', coverage=0.65)],
    })
    assert tool_find_steps_split(query, search=strong) == [query]
    live = _search_by({
        query: [_rec('a_whole', coverage=0.43)],
        'check the build process': [_rec('b_build', coverage=0.62)],
        'model loading on the server by ssh': [_rec('c_load', coverage=0.5)],
    })
    assert tool_find_steps_split(query, search=live) == [query]


def test_verb_rule_keeps_noun_and_adjective_phrases_whole():
    """The loophole must not cut through adjective and noun starts: "new password and old
    login" is one step; "settings edits" is a noun, not a verb — the `-s` form is not folded."""
    query = 'new password and old login'
    hits = _search_by({
        query: [_rec('a_whole', coverage=0.4)],
        'new password': [_rec('b_pass', coverage=0.6)],
        'old login': [_rec('c_login', coverage=0.62)],
    })
    assert tool_find_steps_split(query, search=hits) == [query]
    query = 'find the extra lines and settings edits'
    hits = _search_by({
        query: [_rec('a_whole', coverage=0.4)],
        'find the extra lines': [_rec('b_lines', coverage=0.6)],
        'settings edits': [_rec('c_edits', coverage=0.7)],
    })
    assert tool_find_steps_split(query, search=hits) == [query]


def test_leftover_punctuation_is_stripped():
    """Comma and semicolon tails at the step edges are stripped, there are no empty steps."""
    steps = tool_find_steps_split('make the report, then send it to chat;', search=_search())
    assert steps == ['make the report', 'send it to chat']


def test_dangling_conjunction_and_comma_are_stripped():
    """After ", and then" neither "and" nor the comma after it hangs at the step edge."""
    steps = tool_find_steps_split('collect the spec by transactions, and then publish the report',
                                  search=_search())
    assert steps == ['collect the spec by transactions', 'publish the report']


# ————— Cyrillic fallback: connector words and the ru→en dictionary, no morphology —————
# ⚠ The block below is Cyrillic DATA (the journal corpus), kept minimal on purpose:
# no endings, no morphology — connectors as words and verbs through `tool_find_ru_en`.

def test_cyrillic_connectors_still_cut():
    """"потом" cuts anywhere; "после" and "затем" — at a part boundary; "после этого" cuts
    even without a comma; "иначе" is a branch."""
    steps = tool_find_steps_split('открыть файл, потом отправить в чат', search=_search())
    assert steps == ['открыть файл', 'отправить в чат']
    steps = tool_find_steps_split('открыть файл, после отправить в чат', search=_search())
    assert steps == ['открыть файл', 'отправить в чат']
    steps = tool_find_steps_split('открыть файл после этого отправить в чат', search=_search())
    assert steps == ['открыть файл', 'отправить в чат']
    steps = tool_find_steps_split('собрать логи; после проверить ошибки', search=_search())
    assert steps == ['собрать логи', 'проверить ошибки']
    steps = tool_find_steps_split('перезапустить сервис, иначе включить debug', search=_search())
    assert steps == ['перезапустить сервис', 'включить debug']
    steps = tool_find_steps_split('проверить кэш, если нет — собрать заново', search=_search())
    assert steps == ['проверить кэш', 'собрать заново']
    for word in ('заодно', 'попутно'):
        steps = tool_find_steps_split(f'открыть файл {word} отправить в чат', search=_search())
        assert steps == ['открыть файл', 'отправить в чат'], word


def test_cyrillic_mid_clause_words_stay_inside_step():
    """Mid-part "после"/"затем" are step words, not a step boundary."""
    for query in ('отправить отчёт после выкладки',        # logs — after what? a word modifier
                  'собрать архив затемнённых фото',        # not the word «затем» at all
                  'открыть файл затем отправить в чат'):  # without a comma — not a boundary
        steps = tool_find_steps_split(query, search=_search())
        assert steps == [query], query


def test_cyrillic_posle_live_miss_stays():
    """The live miss of 05.12.2026: «логи после выкладки» is one step, «выкладки» is not a step."""
    query = ('проверить логи сервиса после выкладки, потом сколько ошибок за ночь, '
             'потом написать комментарий в Jira')
    steps = tool_find_steps_split(query, search=_search())
    assert steps == ['проверить логи сервиса после выкладки',
                     'сколько ошибок за ночь',
                     'написать комментарий в Jira']


def test_cyrillic_action_comes_from_the_dictionary():
    """The WEAK exception for a Cyrillic part works through the ru→en dictionary read of
    `_starts_with_action` — endings are not looked at: «открыть»→open, «найти»→find."""
    query = 'открыть дашборд, найти транзакцию по uuid'
    # cyrillic-key: Russian query phrases — test data for the Cyrillic fallback
    hits = _search_by({
        query: [_rec('a_whole', coverage=0.42)],
        'открыть дашборд': [_rec('dashboard_login', coverage=0.55)],
        'найти транзакцию по uuid': [_rec('dashboard_tx_find', coverage=0.5)],
    })
    assert tool_find_steps_split(query, search=hits) == \
        ['открыть дашборд', 'найти транзакцию по uuid']


def test_cyrillic_noun_part_stays_whole():
    """«правки настроек» is a noun, not an action: with weak coverage the conjunction does not
    cut — the stop list of the old engine is not needed for that."""
    query = 'найди лишние строки и правки настроек'
    # cyrillic-key: Russian query phrases — test data for the Cyrillic fallback
    hits = _search_by({
        query: [_rec('a_whole', coverage=0.4)],
        'найди лишние строки': [_rec('b_lines', coverage=0.6)],
        'правки настроек': [_rec('c_edits', coverage=0.7)],
    })
    assert tool_find_steps_split(query, search=hits) == [query]


def test_cyrillic_concessive_tail_stays_with_previous_step():
    """«…, хоть через …» is a clarification ("however"), not a second task: the tail is not
    torn off, however strong it looks on its own."""
    query = 'переведи задачу в Done, хоть через лишние статусы'
    # cyrillic-key: Russian query phrases — test data for the Cyrillic fallback
    hits = _search_by({
        query: [_rec('a_whole', coverage=0.48)],
        'переведи задачу в Done': [_rec('b_done', coverage=0.71)],
        'хоть через лишние статусы': [_rec('c_statuses', coverage=0.75)],
    })
    assert tool_find_steps_split(query, search=hits) == [query]


# ————— voting and affinity —————

def test_weak_flag_and_empty_step():
    """A weak step output — below the shared confidence floor/coverage rules — is `weak`; an empty step is also `weak`."""
    result = tool_find_steps('step one, then step two',
                             search=_search_by({'step one': [_rec('aa_one', coverage=0.2, weight=1.6)],
                                                'step two': []}))
    assert result['steps'][0]['weak'] is True
    assert result['steps'][1]['weak'] is True
    assert result['steps'][1]['found'] == []


def test_per_step_trims_found():
    """No more than `per_step` hits per step come out."""
    result = tool_find_steps('step one', per_step=1,
                             search=_search_by({'step one': [_rec('aa_one'), _rec('bb_two')]}))
    assert len(result['steps'][0]['found']) == 1


def test_variants_vote_seen_before_rank():
    """A candidate that surfaced in all wordings overtakes the first from one."""
    result = tool_find_steps(
        'one | another | third',
        search=_search_by({'one': [_rec('aa_lucky'), _rec('bb_steady')],
                           'another': [_rec('cc_x'), _rec('bb_steady')],
                           'third': [_rec('dd_y'), _rec('bb_steady')]}))
    step = result['steps'][0]
    assert step['variants'] == ['one', 'another', 'third']
    assert step['found'][0]['name'] == 'bb_steady' and step['seen'] == 3


def test_variant_step_is_not_soft_split():
    """A comma inside wordings is wording words, not a step boundary."""
    assert tool_find_steps_split('build an image, find a video | something else', search=_search()) == \
        ['build an image, find a video | something else']


def test_affinity_picks_candidate_from_linked_area():
    """Two close step candidates: the one whose area is linked to the neighbouring step wins."""
    result = tool_find_steps(
        'wake the phone, then take a screen shot',
        search=_search_by({'wake the phone': [_rec('adb_wake', where='adb_/adb_input.py')],
                           'take a screen shot': [_rec('board_ask', where='board_/board_cli.py'),
                                                  _rec('adb_shot', where='adb_/adb_.py')]}),
        affinity=_table(adb___board_=0))
    second = result['steps'][1]
    assert second['found'][0]['name'] == 'adb_shot' and second['moved'] is True


def test_affinity_does_not_override_clear_winner():
    """A large vote lead is not overturned by affinity."""
    result = tool_find_steps(
        'first | first again, then second',
        search=_search_by({'first': [_rec('aa_one', where='aa_/aa.py')],
                           'first again': [_rec('aa_one', where='aa_/aa.py')],
                           'second': [_rec('bb_win', where='bb_/bb.py'),
                                      _rec('aa_two', where='aa_/aa2.py')]}),
        affinity=_table(aa___bb_=0))
    # the second step has one wording: aa_two (rank 2) gets +1.0 for its area,
    # bb_win leads by 0.5 vote — affinity of weight 0.1×10 outweighs
    assert result['steps'][1]['found'][0]['name'] == 'aa_two'
    result = tool_find_steps(
        'first, then second | second again',
        search=_search_by({'first': [_rec('aa_one', where='aa_/aa.py')],
                           'second': [_rec('bb_win', where='bb_/bb.py'),
                                      _rec('aa_two', where='aa_/aa2.py')],
                           'second again': [_rec('bb_win', where='bb_/bb.py')]}),
        affinity=_table(aa___bb_=0))
    assert result['steps'][1]['found'][0]['name'] == 'bb_win'   # 2 wordings out of 2 — cannot overturn


def test_choice_keeps_vote_order_within_one_area():
    """Affinity is equal — the chain does not rearrange: the one that surfaced in all wordings stays first."""
    result = tool_find_steps(
        'wake up | turn on the screen, then take a shot',
        search=_search_by({'wake up': [_rec('aa_info', where='aa_/aa_.py'),
                                       _rec('aa_wake', where='aa_/aa_input.py')],
                           'turn on the screen': [_rec('bb_x', where='bb_/bb.py'),
                                                  _rec('bb_y', where='bb_/bb_y.py'),
                                                  _rec('aa_wake', where='aa_/aa_input.py')],
                           'take a shot': [_rec('aa_shot', where='aa_/aa_shot.py')]}),
        affinity=_table(aa___bb_=0))
    first = result['steps'][0]
    assert first['found'][0]['name'] == 'aa_wake' and first['moved'] is False


def test_affinity_move_keeps_own_top_in_more():
    """The affinity move does not throw the step's own hit out of the printed list: the moved one —
    at the peak, the original top — the first "more:", the tail of own hits stays under them."""
    result = tool_find_steps(
        'push the file to prod, then run the script on all nodes',
        search=_search_by({
            'push the file to prod': [_rec('ssh_put', where='deploy_/ssh_put.py')],
            'run the script on all nodes': [
                _rec('web_drive_page', where='web_/web_page.py'),
                _rec('web_unit_run', where='web_/web_unit.py'),
                _rec('deploy_precheck', where='deploy_/deploy_pre.py'),
                _rec('project_submodule_bump', where='project_/project_sub.py'),
                _rec('ssh_fleet_run', where='deploy_/deploy_fleet.py')],
        }),
        # the deploy_ ↔ web_ link is medium (5): deploy_precheck's area matches the area of
        # the first step's ssh_put (10), and affinity 0.1×10 covers its lag in votes —
        # the move happens, but the step's own hits stay in "more:".
        affinity=_table(deploy___web_=5))
    second = result['steps'][1]
    assert second['moved'] is True
    names = [hit['name'] for hit in second['found']]
    assert names[0] == 'deploy_precheck'    # the moved peak — on top
    assert names[1] == 'web_drive_page'     # the step's original top — the first "more:", not thrown out
    assert 'ssh_fleet_run' in names         # the move does not squeeze the tail of own hits out of the output
    assert len(names) == TOOL_FIND_STEPS_PER_STEP + 1


def test_affinity_move_own_top_visible_at_per_step_one():
    """Even at per_step=1 a step rearranged by affinity prints two: the peak and its own top."""
    result = tool_find_steps(
        'push the file to prod, then run the script on all nodes',
        per_step=1,
        search=_search_by({
            'push the file to prod': [_rec('ssh_put', where='deploy_/ssh_put.py')],
            'run the script on all nodes': [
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
    # pdf_report_build is the own №1 of the "as a PDF" step (vote 1.0) and a candidate of the
    # "plain words" step (vote 0.33); its own area links to itself at 10, and without the dedup
    # rule the chain would put pdf_report_build on both steps, pushing out text_humanize (vote 1.0).
    result = tool_find_steps(
        'report in plain words, then as a PDF, then send it to WhatsApp',
        search=_search_by({
            'report in plain words': [_rec('text_humanize', where='text_/text_humanize.py'),
                                      _rec('pdf_report_build', where='pdf_/pdf_report.py'),
                                      _rec('image_sheet', where='image_/image_sheet.py')],
            'as a PDF': [_rec('pdf_report_build', where='pdf_/pdf_report.py'),
                         _rec('browser_api_page_pdf', where='browser_/browser_api_page.py')],
            'send it to WhatsApp': [_rec('whatsapp_send', where='whatsapp_/whatsapp_send.py')],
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
        'a one-off query to the database, then open the console',
        search=_search_by({'a one-off query to the database': [
            {**_rec('db_query', where='db_/db_query.py'), 'project': True},
            _rec('mysql_remote_sql', where='mysql_/mysql_remote.py')],
            'open the console': [_rec('browser_tab_list', where='browser_/browser_tab.py')]}),
        affinity=_table(mysql__browser_=5))
    first = result['steps'][0]
    assert first['found'][0]['name'] == 'db_query' and first['moved'] is False

    # The bonus does not overturn a large vote lead: a hit that surfaced in both wordings
    # stays first, even when the project one follows.
    result = tool_find_steps(
        'a one-off query | a query to the database, then open the console',
        search=_search_by({'a one-off query': [_rec('aa_clear', where='aa_/aa.py'),
                                               {**_rec('db_project', where='db_/db_project.py'),
                                                'project': True}],
                           'a query to the database': [_rec('aa_clear', where='aa_/aa.py'),
                                                       {**_rec('db_project', where='db_/db_project.py'),
                                                        'project': True}],
                           'open the console': [_rec('browser_tab_list', where='browser_/browser_tab.py')]}),
        affinity=_table())
    first = result['steps'][0]
    assert first['found'][0]['name'] == 'aa_clear' and first['moved'] is False


# ————— output —————

def test_text_lists_steps_votes_weak_and_move():
    """The text: header, step hits with "more:", votes, the weak spot, an empty step, the affinity move."""
    result = {'steps': [
        {'text': 'a report | plain words', 'variants': ['a report', 'plain words'], 'seen': 2,
         'found': [_rec('text_humanize'),
                   _rec('text_humanize', where='clacoto-tools/docs/tool/text_humanize.md', kind='topic')],
         'weak': False, 'moved': False},
        {'text': 'as a PDF', 'variants': ['as a PDF'], 'seen': 1,
         'found': [_rec('pdf_report_build', coverage=0.2)], 'weak': True, 'moved': True},
        {'text': 'send it to the bin', 'variants': ['send it to the bin'], 'found': [], 'weak': True},
    ]}
    text = tool_find_steps_text(result)

    assert 'Chain of 3 steps:' in text
    assert '→ text_humanize' in text and 'more: clacoto-tools/docs/tool/text_humanize.md' in text
    assert 'in 2/2 wordings' in text
    assert '↺ by affinity with neighbouring steps' in text
    assert '? (100%)' in text
    assert 'pick one of these and run it, or reply that none fits' in text
    assert '— nothing found' in text
    assert '(weight ' not in text


def test_text_one_step_grammar():
    """One step uses the singular — "Chain of 1 step", not "steps"."""
    assert 'Chain of 1 step:' in tool_find_steps_text(
        {'steps': [{'text': 'just one step', 'found': [], 'weak': True}]})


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
    """The chain journal: one event per step, `shown` holds the peak and "more:" as printed, and `hits` — still the modules."""
    import clacoto.tool_.tool_usage as usage_module
    events = []

    def fake(kind, project, path='', **fields):
        events.append(dict(kind=kind, project=project, **fields))
        return True

    monkeypatch.setattr(usage_module, 'tool_usage_log', fake)
    result = tool_find_steps('wake the phone, then take a screen shot', affinity=_table(),
                             search=_search_by({'wake the phone': [_rec('wake_now')],
                                                'take a screen shot': [_rec('cap_one', where='shot_/capture.py'),
                                                                       _rec('cap_two', where='shot_/capture.py')]}))
    tool_find_steps_log(result)

    assert [e['project'] for e in events] == ['tool_find_steps'] * 2
    assert events[0]['shown'] == ['ns_.wake_now:wake_now']
    assert events[1]['shown'] == ['shot_.capture:cap_one', 'shot_.capture:cap_two']  # the peak, then "more:"
    assert events[1]['hits'] == ['shot_.capture'] and events[1]['n'] == 2            # hits — not compressed


def test_log_writes_session_and_respects_off(tmp_path, monkeypatch):
    """The chain with the real logger: the session number comes from the console environment, `TOOL_USAGE_OFF` — not a line."""
    import clacoto.tool_.tool_find_steps as steps_module
    monkeypatch.delenv('TOOL_USAGE_OFF', raising=False)
    monkeypatch.delenv('CLAUDE_CODE_SESSION_ID', raising=False)
    monkeypatch.setenv('DSH_SESSION_ID', 'continuous-11111111-2222-3333-4444-555555555555')
    monkeypatch.setenv('TOOL_USAGE_FILE', str(tmp_path / 'u.jsonl'))
    result = tool_find_steps('take a phone screen shot',
                             search=_search_by({'take a phone screen shot': [_rec('cap_one')]}))
    steps_module._log(result)
    events = [json.loads(line) for line in (tmp_path / 'u.jsonl').read_text(encoding='utf-8').splitlines()]
    assert events[0]['session'] == 'continuous-11111111-2222-3333-4444-555555555555'
    assert events[0]['shown'] == ['ns_.cap_one:cap_one']
    monkeypatch.setenv('TOOL_USAGE_OFF', '1')
    steps_module._log(result)
    assert len(list((tmp_path / 'u.jsonl').read_text(encoding='utf-8').splitlines())) == 1


# ————— the live repository —————

def test_cli_live_repo_gives_chain_of_steps():
    """Smoke: the CLI on the live layer cuts the query "…, then …, then …" into steps and does not fall."""
    proc = subprocess.run(
        [sys.executable, '-m', 'clacoto.tool_.tool_find_steps',
         'make the report in plain words, then a PDF, then send it to WhatsApp'],
        # The smoke checks the step cut with recipes PRESENT: the inherited environment carries the
        # isolation plugin's `CLACOTO_TESTS_NO_REAL_MODEL=1` switch (and the temporary home), so the
        # subprocess cannot warm the live bge-m3 encoder (~1 GB) for incidental recipes — no per-test
        # `TOOL_RECIPE=0` workaround needed. `TOOL_FIND_MEMORY=0` stays: it isolates the real learned
        # memory corpus, a separate concern from the encoder.
        cwd=REPO, env={**os.environ, 'PYTHONPATH': str(REPO), 'TOOL_USAGE_OFF': '1',
                       'TOOL_FIND_MEMORY': '0'},
        capture_output=True, text=True, timeout=180)

    assert proc.returncode == 0, proc.stderr
    assert 'Chain of' in proc.stdout
    assert len(re.findall(r'^  \d+\. ', proc.stdout, re.MULTILINE)) >= 2


def test_cli_in_project_probes_through_project_find(tmp_path, monkeypatch, capsys):
    """Inside a project the steps are probed by the project search: its own module joins the step's
    list by its scored weight, under the layer's top — the pick is by weight, the same pick as
    outside the project: one scorer law for both views."""
    import clacoto.project.project_files as files_module
    import clacoto.tool_.tool_find as find_module
    import clacoto.tool_.tool_find_project as project_module
    import clacoto.tool_.tool_find_steps as steps_module

    src = tmp_path / 'proj' / 'src'
    (src / 'site_').mkdir(parents=True)
    (src / 'site_' / 'site_shot.py').write_text('def site_shot():\n    pass\n', encoding='utf-8')
    mine = {'name': 'site_shot', 'path': str(src / 'site_' / 'site_shot.py'),
            'summary': 'Screenshot of the home page', 'score': 4.0}

    class Local(project_module.ToolFindProject):
        def roots(self):
            return [src]

        def entry(self):
            return 'bin/proj find'

        def local(self, query, limit):
            return [] if 'chat' in query else [dict(mine)]

    layer = {'take a shot of the home page':
             [_rec('browser_capture', 'browser_/browser_capture.py', weight=14.0),
              _rec('site_shot_capture', str(src / 'site_' / 'site_shot.py'), weight=5.0)],
             'send it to chat': []}

    def fake(query, limit=12, roots=None, **_):
        return [dict(hit) for hit in layer.get(query, [])][:limit]

    monkeypatch.setattr(steps_module, 'tool_find_affinity', lambda *a, **k: _table())
    monkeypatch.setattr(project_module, 'tool_find', fake)
    monkeypatch.setattr(steps_module, 'tool_find', fake)
    monkeypatch.setattr(find_module, '_auto_roots', lambda: [src])
    monkeypatch.setattr(files_module, 'project_files_class_find', lambda root: Local())

    argv = ['take', 'a', 'shot', 'of', 'the', 'home', 'page', 'then', 'send', 'it', 'to', 'chat']
    monkeypatch.setattr(sys, 'argv', ['tool_find_steps', *argv])
    steps_module._main()
    out = capsys.readouterr().out
    assert '→ browser_capture' in out                              # inside the project: the pick is by weight too,
    assert '→ site_shot' not in out                                # the own module no longer closes the step by force

    monkeypatch.setattr(find_module, '_auto_roots', lambda: [])    # outside the project
    steps_module._main()
    assert '→ browser_capture' in capsys.readouterr().out          # the same pick — one scorer law for both views


# ————— explicit atomic steps: the agent splits —————


def test_explicit_items_keep_agent_work_and_only_search_tool_steps():
    """Three explicit steps: two searched in order, one agent-work kept but never searched."""
    calls = []

    def search(text, limit):
        calls.append(text)
        return [_hit('pay_show')] if 'payment' in text else []

    result = tool_find_steps_from_items(
        ['read the payment by uuid', 'agent: edit the report generator',
         'render the payment PDF'], search=search)
    assert result['split_by'] == 'agent' and result['chain_id']
    assert [step['index'] for step in result['steps']] == [1, 2, 3]
    assert [step['agent'] for step in result['steps']] == [False, True, False]
    assert result['steps'][1]['text'] == 'edit the report generator'
    assert result['steps'][1]['found'] == []
    assert calls == ['read the payment by uuid', 'render the payment PDF']
    assert 'atomic actions' in TOOL_FIND_STEPS_INSTRUCTION


def test_chain_journal_and_misses_carry_step_identity(tmp_path, monkeypatch):
    """The chain row carries chain_id/step index/agent; misses bind per searched step only."""
    monkeypatch.delenv('TOOL_USAGE_OFF', raising=False)
    monkeypatch.delenv('CLACOTO_USAGE_PROBE', raising=False)
    monkeypatch.delenv('TOOL_USAGE_SYNTHETIC', raising=False)
    monkeypatch.setenv('CLAUDE_CODE_SESSION_ID', 'atomic-test-session')
    journal = tmp_path / 'recipes.jsonl'
    missing = tmp_path / 'missing.jsonl'
    monkeypatch.setenv('TOOL_FIND_JOURNAL_FILE', str(journal))
    monkeypatch.setenv('TOOL_MISSING_FILE', str(missing))

    result = tool_find_steps_from_items(
        ['read the payment by uuid', 'agent: edit the report generator',
         'render the payment PDF'], search=lambda text, limit: [])
    result['saved_recipe'] = {}
    assert tool_find_journal_chain('three actions', result, path=str(journal))
    rows = tool_find_journal_load(path=str(journal))
    record = rows[-1]
    assert record['chain_id'] == result['chain_id']
    assert record['split_by'] == 'agent' and record['pre_split'] is True
    assert [(step['text'], step['step_index'], step['agent'], step['verdict'])
            for step in record['steps']] == [
        ('read the payment by uuid', 1, False, 'none'),
        ('edit the report generator', 2, True, 'agent'),
        ('render the payment PDF', 3, False, 'none')]
    misses = tool_missing_load(path=str(missing))
    assert [(row['step'], row['step_index'], row['chain_id']) for row in misses] == [
        ('read the payment by uuid', 1, result['chain_id']),
        ('render the payment PDF', 3, result['chain_id'])]
    assert all('agent' not in row for row in misses)


def test_solved_explicit_chain_becomes_a_recipe_candidate_with_agent_step():
    """A pre-split chain whose searched steps are solved is offered through the existing scan."""
    now = 1_700_000_000.0
    day = datetime.fromtimestamp(now).strftime('%Y-%m-%d')
    steps = [
        {'text': 'read the payment by uuid', 'lexical': 'pay_show',
         'where': 'web_/pay.py', 'verdict': 'confident'},
        {'text': 'edit the report generator', 'agent': True, 'verdict': 'agent'},
        {'text': 'render the payment PDF', 'lexical': 'pay_render',
         'where': 'web_/pay.py', 'verdict': 'confident'},
    ]
    row = {'t': now, 'session': 's1', 'cwd': '/home/x/proj', 'kind': 'chain',
           'query': 'three actions', 'split_by': 'agent', 'steps': steps}
    data, items = tool_stats_recipes_collect([], [row], '/home/x/proj', now)
    assert items['split']['pre_split'] == 1
    assert data[day]['proj']['pre_split'] == 1
    candidate = next(iter(items['executed'].values()))
    assert candidate['id'] == tool_recipe_candidates_id(['pay_show', 'pay_render'])
    assert candidate['steps'] == [
        {'text': 'read the payment by uuid', 'fn': 'web_/pay.py:pay_show'},
        {'text': 'edit the report generator', 'agent': True},
        {'text': 'render the payment PDF', 'fn': 'web_/pay.py:pay_render'}]


def test_saved_recipe_keeps_agent_work_and_liveness(tmp_path, monkeypatch):
    """A recipe with an agent-work step saves, reads back with that step, and renders it as words."""
    tools = tmp_path / '.clacoto' / 'tools'
    for where, name in (('web_/web_shot.py', 'web_shot_capture'),
                        ('telegram_/telegram_ask.py', 'telegram_ask_send')):
        path = tools / where
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f'def {name}():\n    """Do the step."""\n', encoding='utf-8')
    monkeypatch.delenv('TOOL_RECIPE_DIR', raising=False)
    monkeypatch.setattr(store_mod, '_ROOT_CACHE', None)
    monkeypatch.setattr(store_mod, '_VIEW_MODMAP_CACHE', {})
    monkeypatch.chdir(tmp_path)
    recipe = {
        'id': 'atomic-recipe', 'task': 'atomic recipe', 'phrases': [],
        'steps': [
            {'text': 'capture the page', 'fn': 'web_/web_shot.py:web_shot_capture'},
            {'text': 'edit the report', 'agent': True},
            {'text': 'send it', 'fn': 'telegram_/telegram_ask.py:telegram_ask_send'}],
        'why': 'order', 'why_text': 'the order matters for this chain', 'added': '2026-12-22'}
    saved = store_mod.tool_recipe_store_save(recipe)
    assert saved.exists()
    views = store_mod.tool_recipe_store_saved(tmp_path)
    view = next(one for one in views if one.get('id') == 'atomic-recipe')
    assert [step.get('agent', False) for step in view['steps']] == [False, True, False]
    local = json.loads((tmp_path / '.clacoto' / 'memory' / 'local'
                        / f'{saved.stem}.json').read_text(encoding='utf-8'))
    assert local['recipe']['steps'][1] == {'text': 'edit the report', 'agent': True}
    lines = _tool_recipe_lines([view])
    assert any('edit the report — agent work' in line for line in lines)


def test_repeated_wording_is_searched_once_in_a_chain():
    """The same wording in two steps costs one probe at the vote limit, not two."""
    calls = []

    def counting(query, limit=12, **_):
        calls.append((query, limit))
        return [_rec('ns_hit', coverage=0.9)][:limit]

    tool_find_steps_from_items(['open the file', 'open the file'],
                               search=counting, affinity=_table())
    assert calls.count(('open the file', 5)) == 1


# ————— the lazy semantic top-up on steps —————


def _steps(*found_lists):
    """A result on substituted steps: for the top-up threshold only `found` matters."""
    return {'steps': [{'text': f'step {n}', 'variants': [f'step {n}'], 'seen': 1,
                       'found': list(hits), 'weak': False, 'moved': False}
                      for n, hits in enumerate(found_lists)]}


# ————— substitutes —————


def _rec(name, where='', kind='func', coverage=0.9, weight=30.0):
    """A record of the `tool_find` record kind: the needed fields, without the rest of the inventory."""
    return {'kind': kind, 'where': where or f'ns_/{name}.py', 'name': name,
            'summary': '', 'text': '', 'cli': False, 'subs': (),
            'coverage': coverage, 'weight': weight, 'confidence': 100.0}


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


def _hit(name, where='web_/pay.py'):
    return {'kind': 'func', 'where': where, 'name': name, 'weight': 9.0,
            'coverage': 0.9}
