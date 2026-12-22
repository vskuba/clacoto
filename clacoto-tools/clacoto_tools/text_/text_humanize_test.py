"""Tests for `text_humanize` — offline: the model is substituted, the local model binary is never called."""
import pytest

from clacoto_tools.text_.text_humanize import (TEXT_HUMANIZE_DEFAULT_PACK, TEXT_HUMANIZE_PACKS, _guess_lang,
                                         _lost_meaning, _pack, text_humanize, text_humanize_file)

SRC = ('# Results\n\nIt is worth noting that 12 of 14 scenarios (PASS) passed, see https://a.io/x. '
       'The code `payCurrency` is intact.\n\n- item one\n- item two\n')


def test_placeholders_restored_and_url_period_kept():
    got = text_humanize(SRC, call=_cut)
    assert 'https://a.io/x. ' in got['text'] and '`payCurrency`' in got['text']
    assert 'It is worth noting' not in got['text'] and got['retried'] == []


def test_changed_number_retried_then_fails():
    with pytest.raises(RuntimeError, match='numbers'):
        text_humanize(SRC, call=lambda t, s: t.replace('12', '13'))


def test_lost_list_item_retried_once_then_ok():
    calls = []

    def flaky(text, system):
        calls.append(1)
        return text.replace('- item two', '') if len(calls) == 1 else text

    got = text_humanize(SRC, call=flaky)
    assert got['retried'] == [1] and '- item two' in got['text']


def test_keep_glossary_and_tone_reach_the_prompt():
    systems = []

    def model(text, system):
        systems.append(system)
        return text

    text_humanize(SRC, call=model, tone='warm and conversational', keep=('Acme Pay',),
                  glossary={'payCurrency': 'payment currency'})
    assert 'warm and conversational' in systems[0] and 'Acme Pay' in systems[0]
    assert 'payCurrency = payment currency' in systems[0]


def test_long_text_is_split_into_chunks(monkeypatch):
    from clacoto_tools.text_ import text_humanize as m
    monkeypatch.setattr(m, 'TEXT_HUMANIZE_CHUNK', 120)
    calls = []

    def model(text, system):
        calls.append(text)
        return text

    para = 'The report covers the payment flow and lists 12 scenarios with their results.'
    got = text_humanize(f'{para}\n\n{para}', call=model)
    assert got['chunks'] == 2 and len(calls) == 2


LONG = ('It is worth noting that the agents keep living and extend the payment further, '
        'and 12 scenarios still pass')
HTML = ('<html><body><nav><a href="#a">Contents</a></nav><h2>Heading</h2>'
        f'<p>{LONG} <b>key</b> <code>payCurrency</code>.</p><ul><li>{LONG} (PASS)</li></ul></body></html>')


def test_html_only_text_of_leaf_blocks_changes():
    got = text_humanize(HTML, call=_cut)
    assert got['fmt'] == 'html' and got['changed'] == 2 and got['kept'] == 0
    assert 'It is worth' not in got['text'] and '<nav><a href="#a">Contents</a></nav>' in got['text']
    assert '<b>key</b> <code>payCurrency</code>' in got['text']


def test_html_broken_item_kept_as_is_not_fatal():
    got = text_humanize(HTML, call=lambda t, s: t.replace('</b>', '').replace('12', '13'))
    assert got['kept'] == 2 and got['text'] == HTML


def test_html_missing_marker_retried_alone():
    calls = []

    def flaky(text, system):
        calls.append(text)
        return '' if len(calls) == 1 else _cut(text, system)

    got = text_humanize(HTML, call=flaky)
    assert got['changed'] == 2 and len(got['retried']) == 2


SRC_LONG = ('Sell to law firms for a lot of money — through their license and their responsibility, '
            'not to private individuals.')


def test_dropped_clause_flagged_and_retry_gets_feedback():
    systems = []

    def model(text, system):
        systems.append(system)
        if len(systems) == 1:   # the first attempt drops a clause
            return text.replace('@@0@@ ' + SRC_LONG, '@@0@@ Sell to law firms, not to private individuals.')
        return text

    html = f'<html><body><p>{SRC_LONG}</p></body></html>'
    got = text_humanize(html, call=model)
    assert len(systems) == 2 and 'rejected' in systems[1] and 'English snippets' in systems[1]
    assert got['kept'] == 0 and 'license' in got['text']


def test_still_dropped_after_retry_keeps_original():
    def cut(text, system):
        return '@@0@@ Sell to law firms, not to private individuals.'

    html = f'<html><body><p>{SRC_LONG}</p></body></html>'
    got = text_humanize(html, call=cut)
    assert got['kept'] == 1 and got['text'] == html


def test_filler_removal_is_not_a_loss():
    assert _lost_meaning('It is worth noting that the agents keep living and extend the payment further, '
                         'and 12 scenarios still pass.',
                         'The agents keep living and extend the payment further; 12 scenarios still pass.',
                         'en') == []


def test_file_is_written_next_to_the_source(tmp_path):
    src = tmp_path / 'report.md'
    src.write_text(SRC, encoding='utf-8')
    got = text_humanize_file(str(src), call=_cut)
    out = tmp_path / 'report.human.md'
    assert got['out'] == str(out) and got['fmt'] == 'md'
    assert out.read_text(encoding='utf-8') == got['text']


def test_html_file_ignores_explicit_fmt_without_duplicate(tmp_path, monkeypatch):
    """An explicit fmt on an .html file is not passed twice; the extension forces html."""
    import clacoto_tools.text_.text_humanize as humanize
    src = tmp_path / 'report.html'
    src.write_text('<p>hello</p>', encoding='utf-8')
    seen = {}

    def fake(text, fmt='auto', **kwargs):
        seen['fmt'] = fmt
        return {'text': text, 'fmt': fmt}

    monkeypatch.setattr(humanize, 'text_humanize', fake)
    got = humanize.text_humanize_file(str(src), fmt='md')

    assert seen['fmt'] == 'html'
    assert got['out'].endswith('report.human.html')


@pytest.mark.parametrize('text, lang', [('Стоит отметить результаты', 'ru'), ('Варто зазначити звіт', 'uk'),
                                        ('The report is ready', 'en'), ('123 456 — 2026', 'en')])
def test_guess_lang_by_script(text, lang):
    assert _guess_lang(text) == lang


def test_language_packs_carry_their_own_fillers_and_retry_wording():
    assert any(one.search('It is worth noting that the report is ready') for one in _pack('en')['fillers'])
    assert any(one.search('Стоит отметить, что отчёт готов') for one in _pack('ru')['fillers'])
    assert _pack('uk')['fillers'] == ()   # no data yet: every Ukrainian clause is checked, none exempted
    assert 'English snippets' in _pack('en')['retry_note']
    assert 'Russian snippets' in _pack('ru')['retry_note']
    assert 'Ukrainian snippets' in _pack('uk')['retry_note']


def test_unknown_language_falls_back_to_the_default_pack():
    assert _pack('de') is _pack(TEXT_HUMANIZE_DEFAULT_PACK) is _pack('')
    systems = []

    def model(text, system):
        systems.append(system)
        return text

    text_humanize(SRC, call=model, lang='de')
    assert 'Write in de' in systems[0] and set(TEXT_HUMANIZE_PACKS) == {'en', 'ru', 'uk'}


# The Russian fixtures below are data for the 'ru' pack; every other test is English.
def test_russian_text_uses_the_russian_pack():
    systems = []

    def model(text, system):
        systems.append(system)
        return text.replace('@@0@@ Стоит отметить, что ', '@@0@@ ')

    html = '<html><body><p>Стоит отметить, что 12 из 14 сценариев (PASS) прошли.</p></body></html>'
    got = text_humanize(html, call=model)
    assert 'Russian' in systems[0] and got['changed'] == 1 and got['kept'] == 0 and got['retried'] == []


def test_workers_same_result_as_sequential_and_order_kept(monkeypatch):
    import threading
    from clacoto_tools.text_ import text_humanize as m
    monkeypatch.setattr(m, 'TEXT_HUMANIZE_BATCH', 200)   # many small batches, so the threads have work
    html = '<html><body>' + ''.join(f'<p>{LONG} number {n}</p>' for n in range(20)) + '</body></html>'
    seen = set()

    def model(text, system):
        seen.add(threading.get_ident())
        return _cut(text, system)

    one = text_humanize(html, call=model, workers=1)
    many = text_humanize(html, call=model, workers=4)
    assert one['text'] == many['text'] and many['changed'] == 20 and len(seen) > 1


def _cut(text, system):
    """The smallest edit that still changes the text: the filler phrase is cut out."""
    return text.replace('It is worth noting that ', '')
