"""Tests for `pdf_toc` — offline: printing is swapped for a pypdf PDF with a hand-made text layer."""
import os
import re

import pytest

from clacoto_tools.pdf_.pdf_toc import _atomic_write, pdf_build_toc, pdf_toc_entries


def test_pdf_toc_entries_takes_text_from_the_neighbour_t_span(tmp_path):
    got = pdf_toc_entries(_html([('s-a', 'Alpha'), ('s-b', 'Beta Two')]))
    assert got == [{'id': 's-a', 'find': 'Alpha'}, {'id': 's-b', 'find': 'BetaTwo'}]


def test_pdf_toc_entries_data_find_overrides_t_span():
    html = ('<li><span class="t">Completely different</span>'
            '<span class="pg" data-for="x" data-find="Target">3</span></li>')
    assert pdf_toc_entries(html) == [{'id': 'x', 'find': 'Target'}]


def test_pdf_build_toc_numbers_entries_and_converges(tmp_path):
    entries = [('s-a', 'Alpha'), ('s-b', 'Beta'), ('s-c', 'Gamma')]
    html = tmp_path / 'doc.html'
    html.write_text(_html(entries), encoding='utf-8')
    # page 1 is the TOC (all headings at once), then a cover and the content
    plan = ['Alpha Beta Gamma', 'cover page'] + [t for _, t in entries]
    got = pdf_build_toc(str(html), str(tmp_path / 'doc.pdf'),
                        print_fn=_printer(plan))
    assert got['converged'] and got['rounds'] == 2 and not got['unresolved']
    assert got['pages'] == {'s-a': 3, 's-b': 4, 's-c': 5}
    assert re.search(r'data-for="s-a">3<', html.read_text(encoding='utf-8'))


def test_pdf_build_toc_does_not_take_the_contents_page_for_a_section(tmp_path):
    # the same heading in both the contents and the content — its page is
    # one, and it is not the one with more than half the lines
    entries = [('s-a', 'Alpha'), ('s-b', 'Beta'), ('s-c', 'Gamma')]
    html = tmp_path / 'doc.html'
    html.write_text(_html(entries), encoding='utf-8')
    plan = ['Alpha Beta Gamma', 'Alpha plus body'] + [t for _, t in entries[1:]]
    got = pdf_build_toc(str(html), str(tmp_path / 'doc.pdf'),
                        print_fn=_printer(plan))
    assert got['pages']['s-a'] == 2  # the content, not the contents


def test_pdf_build_toc_divergence_is_visible_in_unresolved(tmp_path):
    entries = [('s-a', 'Alpha'), ('s-z', 'Zeta')]
    html = tmp_path / 'doc.html'
    html.write_text(_html(entries), encoding='utf-8')
    plan = ['Alpha Zeta', 'Alpha body']  # 'Zeta' never turns up in the content
    got = pdf_build_toc(str(html), str(tmp_path / 'doc.pdf'),
                        print_fn=_printer(plan), rounds=2)
    assert got['unresolved'] == ['s-z'] and got['pages']['s-z'] is None
    assert 'data-for="s-z">?' in html.read_text(encoding='utf-8')


def test_pdf_build_toc_all_unresolved_writes_question_mark(tmp_path):
    """Even when no heading resolves, the source gets ? and the id stays unresolved."""
    entries = [('s-a', 'Alpha')]
    html = tmp_path / 'doc.html'
    html.write_text(_html(entries), encoding='utf-8')
    got = pdf_build_toc(str(html), str(tmp_path / 'doc.pdf'),
                        print_fn=_printer(['cover page']), rounds=2)
    assert got['pages'] == {'s-a': None} and got['unresolved'] == ['s-a']
    assert 'data-for="s-a">?' in html.read_text(encoding='utf-8')


def test_pdf_build_toc_flapping_hits_the_round_ceiling(tmp_path):
    # each next printer pass arranges the sections differently: the check never
    # matches — the loop must hit the rounds ceiling, not run printing forever
    entries = [('s-a', 'Alpha'), ('s-b', 'Beta')]
    html = tmp_path / 'doc.html'
    html.write_text(_html(entries), encoding='utf-8')
    plans = [['Alpha Beta', 'Alpha body', 'Beta body'],
             ['Alpha Beta', 'Beta body', 'Alpha body']]
    calls = []

    def print_fn(h, p):
        _printer(plans[len(calls) % 2])(h, p)
        calls.append(p)

    got = pdf_build_toc(str(html), str(tmp_path / 'd.pdf'), print_fn=print_fn, rounds=3)
    assert not got['converged'] and got['rounds'] == 3
    assert len(calls) == 4  # rounds of prints + the final one from the final HTML


def test_pdf_build_toc_zero_rounds_is_not_a_print(tmp_path):
    html = tmp_path / 'doc.html'
    html.write_text(_html([('s-a', 'Alpha')]), encoding='utf-8')
    with pytest.raises(ValueError):
        pdf_build_toc(str(html), str(tmp_path / 'd.pdf'),
                      print_fn=_printer(['Alpha']), rounds=0)


def test_atomic_edit_survives_a_crash_mid_replacement(tmp_path, monkeypatch):
    src = tmp_path / 'doc.html'
    src.write_text('full document', encoding='utf-8')

    def _boom(*a, **k):
        raise OSError('the disk died')

    monkeypatch.setattr(os, 'replace', _boom)
    with pytest.raises(OSError):
        _atomic_write(str(src), 'half-written')
    assert src.read_text(encoding='utf-8') == 'full document'  # the source is whole
    assert sorted(p.name for p in tmp_path.iterdir()) == ['doc.html']  # the temp is cleaned up


def test_atomic_edit_leaves_no_debris(tmp_path):
    src = tmp_path / 'doc.html'
    src.write_text('one', encoding='utf-8')
    _atomic_write(str(src), 'two')
    assert src.read_text(encoding='utf-8') == 'two'
    assert sorted(p.name for p in tmp_path.iterdir()) == ['doc.html']


@pytest.fixture(autouse=True, scope='module')
def _pypdf_modules():
    """pypdf (~30 MB RSS) at run time, not at collection: every xdist worker collects every
    file, so a collection-time import lands in all workers at once. With `--dist loadfile`
    only the worker that owns this file pays. _RES is built here too — it is a pypdf object."""
    global PdfWriter, DecodedStreamObject, DictionaryObject, NameObject, _RES
    from pypdf import PdfWriter
    from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject
    _RES = DictionaryObject({NameObject('/Font'): DictionaryObject(
        {NameObject('/F1'): DictionaryObject({
            NameObject('/Type'): NameObject('/Font'),
            NameObject('/BaseFont'): NameObject('/Helvetica')})})})
    yield


def _html(entries, filled=()):
    lis = ''.join(
        f'<li class="lvl2"><a href="#{k}"><span class="t">{t}</span></a>'
        f'<span class="dots"></span>'
        f'<span class="pg" data-for="{k}">'
        f'{filled[i] if i < len(filled) else ""}</span></li>'
        for i, (k, t) in enumerate(entries))
    return f'<html><body><ul class="toc">{lis}</ul></body></html>'


def _printer(plan):
    """print_fn: pages strictly per the plan, whatever in the HTML; the plan is a list of texts."""
    def print_fn(html_path, out_pdf):
        w = PdfWriter()
        for t in plan:
            p = w.add_blank_page(width=612, height=792)
            s = DecodedStreamObject()
            s.set_data(b'BT /F1 12 Tf 40 700 Td (' + t.encode() + b') Tj ET')
            p[NameObject('/Contents')] = s
            p[NameObject('/Resources')] = _RES
        with open(out_pdf, 'wb') as fh:
            w.write(fh)
    return print_fn
