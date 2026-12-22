"""Tests for `text_charset`: it judges the file's role, not any byte above 0x7F — offline, on tmp_path.

The file tree is built in `tmp_path`, the live repository is never scanned:
the module header's rules get checked — which letters are a violation in which
file, the masks (docstrings, SQL literals, code in markdown), the skips
(vendor, submodules).
"""
import pytest

from clacoto_tools.text_.text_charset import text_charset

CJK = '\u6f22'          # an ordinary CJK ideograph (U+6F22)


# ————— .py: strings judged, comments and docstrings — by CJK only —————

def test_text_charset_py_flags_cyrillic_string_outside_docstring(tmp_path):
    """Cyrillic in `raise` is a violation; the same Cyrillic in a docstring is normal."""
    _write(tmp_path, 'm.py', '"""Документ — по-русски, это норма."""\n'
                            "raise ValueError('нет данных')\n")
    hits = text_charset(str(tmp_path))
    assert _kinds(hits) == ['cyrillic-string']
    assert hits[0]['line'] == 2 and 'нет данн' in hits[0]['snippet']


def test_text_charset_py_cyrillic_in_docstring_and_comment_is_norm(tmp_path):
    """Comments and docstrings are Russian: zero findings in a clean file."""
    _write(tmp_path, 'm.py', '"""Документ — как люди."""\n'
                             '# комментарий тоже по-русски\n'
                             "x = 'plain english'\n")
    assert text_charset(str(tmp_path)) == []


def test_text_charset_py_cjk_in_docstring_and_comment_flagged(tmp_path):
    f"""A CJK character is a trace in docstrings and comments alike: {CJK} found in both."""
    _write(tmp_path, 'm.py', f'"""Документ {CJK} приехал."""\n'
                             "x = 'ok'\n"
                             f"# заметка {CJK}\n")
    hits = [h for h in text_charset(str(tmp_path)) if h['kind'] == 'cjk']
    assert sorted(h['line'] for h in hits) == [1, 3]


def test_text_charset_py_letter_class_literal_is_not_a_finding(tmp_path):
    """A letter-class string (regex ranges) is a definition, not text reaching the eye."""
    _write(tmp_path, 'm.py', f"RE = '[\u3040-\u30ff{CJK}]'\n")
    assert text_charset(str(tmp_path)) == []


def test_text_charset_py_strings_ascii_false_keeps_only_cjk(tmp_path):
    """Project with Russian text: strings not judged, CJK judged."""
    _write(tmp_path, 'm.py', f"x = 'Привет'\ny = 'see {CJK} here'\n")
    assert _kinds(text_charset(str(tmp_path))) == ['cjk', 'cyrillic-string']
    assert _kinds(text_charset(str(tmp_path), strings_ascii=False)) == ['cjk']


def test_text_charset_py_one_finding_per_literal(tmp_path):
    """The finding is about the string, not the letter: two Cyrillics in one literal — one entry."""
    _write(tmp_path, 'm.py', "x = 'один и два'\n")
    assert len([h for h in text_charset(str(tmp_path)) if h['kind'] == 'cyrillic-string']) == 1


def test_text_charset_py_syntax_error_silent(tmp_path):
    """A file that does not parse is judged by another module: silence, not a crash."""
    _write(tmp_path, 'broken.py', 'def (:\n')
    assert text_charset(str(tmp_path)) == []


# ————— .html and typography —————

def test_text_charset_html_flags_both_alphabets_by_line(tmp_path):
    """HTML is judged in full: Cyrillic and CJK both found, lines correct."""
    _write(tmp_path, 'p.html', '<p>plain</p>\n<p>тест</p>\n<p>' + CJK + '</p>\n')
    hits = text_charset(str(tmp_path))
    assert {(h['line'], h['kind']) for h in hits} == {(2, 'cyrillic'), (3, 'cjk')}


def test_text_charset_typography_is_not_a_foreign_alphabet(tmp_path):
    """Dashes, quotes, `°`, `×` — not language: zero findings in English prose."""
    _write(tmp_path, 'p.html', '<p>Wait — “quoted” ° × done</p>\n')
    assert text_charset(str(tmp_path)) == []


# ————— .sql: syntax judged, data not —————

def test_text_charset_sql_cyrillic_in_string_or_comment_not_judged(tmp_path):
    """Cyrillic in an SQL literal or comment is data, not foreign syntax."""
    _write(tmp_path, 'm.sql', "INSERT INTO t VALUES ('привет');\n-- комментарий\n")
    assert text_charset(str(tmp_path)) == []


def test_text_charset_sql_cyrillic_in_identifier_flagged(tmp_path):
    """Cyrillic outside strings and comments is a table name: a `cyrillic` finding."""
    _write(tmp_path, 'm.sql', 'INSERT INTO тб VALUES (1);\n')
    hits = text_charset(str(tmp_path))
    assert _kinds(hits) == ['cyrillic'] and hits[0]['line'] == 1


# ————— .md and flat files: CJK only —————

def test_text_charset_md_cyrillic_ok_cjk_flagged(tmp_path):
    """Russian prose in markdown is normal; a CJK character in prose is a paste trace."""
    _write(tmp_path, 'r.md', f'Проза по-русски {CJK} нет.\n')
    assert _kinds(text_charset(str(tmp_path))) == ['cjk']


def test_text_charset_md_inline_code_masked(tmp_path):
    """Backticked `code` is a quote: a CJK character inside it is not a violation."""
    _write(tmp_path, 'r.md', 'Проза `' + CJK + '` continue.\n')
    assert text_charset(str(tmp_path)) == []


def test_text_charset_flat_files_judge_cjk_only(tmp_path):
    """js/json/yml: Cyrillic not judged, a CJK character is a finding."""
    _write(tmp_path, 'a.js', 'var x = "тест";\n')
    _write(tmp_path, 'b.json', '{"k": "see ' + CJK + '"}\n')
    hits = text_charset(str(tmp_path))
    js_hits = [h for h in hits if h['file'].name == 'a.js']
    json_hits = [h for h in hits if h['file'].name == 'b.json']
    assert js_hits == [] and _kinds(json_hits) == ['cjk']


# ————— skips —————

def test_text_charset_skips_minified_and_binary(tmp_path):
    """Minified vendor and a binary file: silently passed, no crash."""
    _write(tmp_path, 'lib.min.js', 'var a = "' + CJK + '";\n')
    (tmp_path / 'blob.json').write_bytes(b'\xff\xfe\x00\x01')
    assert text_charset(str(tmp_path)) == []


def test_text_charset_skips_submodules_and_node_modules(tmp_path):
    """A submodule from `.gitmodules` and `node_modules` — foreign code, judged at its own home."""
    _write(tmp_path, '.gitmodules', '[submodule "v"]\n\tpath = vendor_things\n')
    _write(tmp_path, 'vendor_things/a.py', 's = "see ' + CJK + ' ok"\n')
    _write(tmp_path, 'node_modules/b.json', '{"x": "' + CJK + '"}\n')
    _write(tmp_path, 'app.py', 's = "see ' + CJK + ' ok"\n')
    hits = text_charset(str(tmp_path))
    assert [h['file'].name for h in hits] == ['app.py']


# ————— found bugs: the column and files without a newline —————

def test_text_charset_raw_column_points_at_the_letter(tmp_path):
    """The finding's column in HTML — the character's position in the line, not garbage."""
    _write(tmp_path, 'p.html', '<p>plain</p>\n<p>тест</p>\n')
    [hit] = text_charset(str(tmp_path))
    assert hit['line'] == 2 and hit['col'] == 3


def test_text_charset_single_line_file_without_newline(tmp_path):
    """A one-line html without `\n` is judged the same way: a list of findings, not a crash."""
    _write(tmp_path, 'one.html', '<p>' + CJK + ' ok</p>')
    assert isinstance(text_charset(str(tmp_path)), list)


def _write(root, name, text):
    (root / name).parent.mkdir(parents=True, exist_ok=True)
    (root / name).write_text(text, encoding='utf-8')


def _kinds(findings):
    return sorted(f['kind'] for f in findings)
