"""Checks for docs_page: the parts of a page come back as written."""
from clacoto.docs_.docs_page import docs_page, docs_page_parse

_TEXT = '''# Pdf tooling — read and split PDF files

> Text first, pictures only
> when there is no text.

Search: read pdf, pdf text

## 1. Commands

See [the rule](../rule/pattern_docs.md) and `[not a link](x.md)`.

```bash
# not a heading
cct pdf_.pdf_extract file.pdf
```

### 1.1 Traps
<!-- pattern_lint: allow command — a sample name -->

## Plain

<!-- docs_lint:synced — written by docs_lint, do not edit
page          91d0aa42
pdf_extract   3fa9c1e0  unverified
-->
'''


def test_docs_page_parse_reads_the_head():
    """Title, explanation, main point and phrases are split apart."""
    page = docs_page_parse(_TEXT)
    assert (page['title'], page['about']) == ('Pdf tooling', 'read and split PDF files')
    assert page['summary'] == 'Text first, pictures only when there is no text.'
    assert page['search'] == ['read pdf', 'pdf text']


def test_docs_page_parse_reads_sections_outside_code():
    """A comment in a code block is not taken for a heading; a missing number stays empty."""
    sections = docs_page_parse(_TEXT)['sections']
    assert [(one['level'], one['number'], one['title']) for one in sections] == [
        (2, '1', 'Commands'), (3, '1.1', 'Traps'), (2, '', 'Plain')]


def test_docs_page_parse_reads_links_code_and_exceptions():
    """Links in inline code are skipped, code lines and exceptions are kept with their place."""
    page = docs_page_parse(_TEXT)
    assert [one['target'] for one in page['links']] == ['../rule/pattern_docs.md']
    assert page['code'][-1]['text'] == 'cct pdf_.pdf_extract file.pdf'
    assert [(one['rule'], one['why']) for one in page['allows']] == [('command', 'a sample name')]


def test_docs_page_parse_takes_the_fingerprints_out_of_the_body():
    """The body does not change when only the fingerprint block does."""
    page = docs_page_parse(_TEXT)
    assert page['synced'] == ['page          91d0aa42', 'pdf_extract   3fa9c1e0  unverified']
    assert page['body'] == docs_page_parse(_TEXT.replace('91d0aa42', '00000000'))['body']
    assert page['body'] == docs_page_parse(page['body'])['body']


def test_docs_page_parse_leaves_a_sample_block_in_the_text():
    """A fingerprint block shown as an example is not the page's own block."""
    text = '# T — x\n\n```markdown\n<!-- docs_lint:synced — sample\npage  91d0aa42\n-->\n```\n\nEnd.\n'
    page = docs_page_parse(text)
    assert (page['synced'], page['body']) == ([], text)


def test_docs_page_parse_leaves_missing_parts_empty():
    """An empty page is a page without parts, not an error."""
    page = docs_page_parse('')
    assert (page['title'], page['search'], page['sections'], page['lines']) == ('', [], [], 0)


def test_docs_page_parse_reads_the_generated_mark():
    """A generated page names the command that renders it."""
    text = '# T — x\n<!-- docs_lint: generated — cct a_.b --docs -->\n'
    assert docs_page_parse(text)['generated'] == 'cct a_.b --docs'


def test_docs_page_reads_a_file(tmp_path):
    """The name and the folder come from the path."""
    spot = tmp_path / 'tool'
    spot.mkdir()
    (spot / 'pdf_tooling.md').write_text(_TEXT, encoding='utf-8')
    page = docs_page(spot / 'pdf_tooling.md')
    assert (page['name'], page['folder'], page['title']) == ('pdf_tooling', 'tool', 'Pdf tooling')
