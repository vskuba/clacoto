"""`html_report` tests — a pure generator, offline without a browser or printing."""
import re

from clacoto_tools.html_.html_report import html_report
from clacoto_tools.pdf_.pdf_toc import pdf_toc_entries

SPEC = {'title': 'QA "Draft" 26.11', 'meta': 'Acme · v2',
        'lead': '<p>Why</p>', 'legend': '<table><tr><td>y</td></tr></table>',
        'parts': [{'id': 'p1', 'num': 'I', 'title': 'Current state', 'sub': 'what there is',
                   'sections': [{'id': 's-a', 'num': '1', 'title': 'Numbers',
                                 'body': '<p>1</p>', 'page': True},
                                {'id': 's-b', 'num': '2', 'title': 'Gaps',
                                 'body': '<p>2</p>'}]}]}


def test_html_report_draws_empty_toc_page_numbers():
    html = html_report(SPEC)
    assert '<span class="pg" data-for="p1"></span>' in html
    assert '<span class="pg" data-for="s-b"></span>' in html


def test_html_report_toc_matches_pdf_toc_contract():
    entries = pdf_toc_entries(html_report(SPEC))
    assert [e['id'] for e in entries] == ['p1', 's-a', 's-b']
    assert entries[1]['find'] == '1.Numbers'  # the same text as in the section's h3


def test_html_report_section_with_page_starts_a_new_page():
    html = html_report(SPEC)
    assert '<div class="page"><section id="s-a">' in html
    assert '<section id="s-b">' in html and '<div class="page"><section id="s-b"' not in html


def test_html_report_title_in_running_head_is_escaped():
    html = html_report(SPEC)
    assert 'content:"QA \\"Draft\\" 26.11"' in html


def test_html_report_toc_anchors_lead_to_existing_ids():
    # a broken link in the contents — a PDF with a number leading nowhere
    html = html_report(SPEC)
    hrefs = set(re.findall(r'href="#([^"]+)"', html))
    ids = set(re.findall(r'\bid="([^"]+)"', html))
    assert hrefs == {'p1', 's-a', 's-b'} and hrefs <= ids
