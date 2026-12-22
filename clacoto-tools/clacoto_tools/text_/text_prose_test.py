"""`text_prose_test`: the prose splitter — docstrings, comments, markdown, pages, js; code is cut out.

Offline: every scene is a small corpus in `tmp_path`. What is checked is the extraction
itself — the addresses stay real, backticked code / fences / URLs leave the text, scripts
and styles are not prose, and the js quote guard does not mistake an address for a comment.
"""
import textwrap
from pathlib import Path

from clacoto_tools.config_.config_root import config_root_layer_up
from clacoto_tools.text_ import text_prose


def test_py_docstrings_and_comments_addressed(tmp_path):
    """Python docstrings and comments are prose with real addresses; a hash inside a literal is not."""
    _file(tmp_path, 'a.py', '''\
        """Module prose."""
        # a comment
        x = "hash # inside a literal"
        def f():
            """Func prose."""
            return 1
    ''')
    rows = text_prose.text_prose_rows(tmp_path)
    assert ('a.py', 1, 'Module prose.') in rows
    assert ('a.py', 2, ' a comment') in rows
    assert ('a.py', 4, 'Func prose.') in rows      # the def's line, as ast gives it
    assert not any('inside a literal' in text for _, _, text in rows)


def test_py_comments_are_what_python_calls_a_comment(tmp_path):
    """A hash inside any literal is not a comment; a comment after an apostrophe is one."""
    _file(tmp_path, 'a.py', "x = '# not a comment'\ny = \"don't\"  # a real one\nz = \"\"\"\n# text\n\"\"\"\n")
    assert text_prose.text_prose_rows(tmp_path) == [('a.py', 2, ' a real one')]


def test_md_cuts_inline_code_and_urls(tmp_path):
    """Markdown inline code and URLs leave the prose; the surrounding text keeps its address."""
    _file(tmp_path, 'docs/a.md', '''\
        First line
        `code stays out`
        Third line with https://example.com/x tail
    ''')
    rows = text_prose.text_prose_rows(tmp_path)
    assert ('docs/a.md', 1, 'First line') in rows
    assert not any('code stays out' in text for _, _, text in rows)
    third = next(text for where, line, text in rows if line == 3)
    assert 'Third line with' in third and 'https://example.com' not in third


def test_md_fenced_block_is_not_prose(tmp_path):
    """A fenced code block is cut out; the head and tail around it stay prose."""
    _file(tmp_path, 'docs/b.md', '''\
        Head
        ```
        code block
        ```
        Tail
    ''')
    rows = text_prose.text_prose_rows(tmp_path)
    assert not any('code block' in text for _, _, text in rows)
    assert any(text == 'Head' for _, _, text in rows)
    assert any(text == 'Tail' for _, _, text in rows)


def test_html_visible_text_keeps_line_numbers(tmp_path):
    """HTML visible text is prose with line numbers kept; scripts are not prose."""
    _file(tmp_path, 'p.html', '''\
        <html><body>
        <script>
        var secret = 1;
        </script>
        <p>Visible &amp; text</p>
        </body></html>
    ''')
    rows = text_prose.text_prose_rows(tmp_path)
    assert ('p.html', 5, ' Visible & text ') in rows
    assert not any('secret' in text for _, _, text in rows)


def test_js_comments_block_and_line(tmp_path):
    """JS block and line comments are prose, addressed by their real lines."""
    _file(tmp_path, 'p.mjs', '''\
        /* block
         * second line
         */
        const x = 1;  // real note
        // plain note
    ''')
    rows = text_prose.text_prose_rows(tmp_path)
    assert ('p.mjs', 1, 'block') in rows
    assert ('p.mjs', 2, 'second line') in rows
    assert ('p.mjs', 4, 'real note') in rows
    assert ('p.mjs', 5, 'plain note') in rows


def test_js_address_slash_is_not_a_comment(tmp_path):
    """A double slash inside a string literal (a URL) is not mistaken for a comment."""
    _file(tmp_path, 'u.mjs', 'const url = "http://x//y";\n')
    assert text_prose.text_prose_rows(tmp_path) == []


def test_lines_are_addressed_and_stripped(tmp_path):
    """The lines stream carries `file:line<TAB>text`, stripped, blank lines skipped."""
    _file(tmp_path, 'docs/a.md', 'First line\n\nThird line\n')
    assert text_prose.text_prose_lines(tmp_path) == 'docs/a.md:1\tFirst line\ndocs/a.md:3\tThird line'


def test_lines_split_multiline_docstrings(tmp_path):
    """A multi-line docstring becomes one addressed line per text line, all at the def's line."""
    _file(tmp_path, 'm.py', '"""One\nTwo\n"""\n')
    assert text_prose.text_prose_lines(tmp_path) == 'm.py:1\tOne\nm.py:1\tTwo'


def test_empty_root_gives_nothing(tmp_path):
    """An empty root yields no rows and an empty stream."""
    assert text_prose.text_prose_rows(tmp_path) == []
    assert text_prose.text_prose_lines(tmp_path) == ''


def test_default_root_is_the_layer_root():
    """The default scan root is the layer root by the tail rule, not the floors above site-packages."""
    root = text_prose.TEXT_PROSE_ROOT
    assert root == Path(text_prose.__file__).resolve().parents[
        config_root_layer_up(text_prose.__file__)]


def _file(root: Path, rel: str, text: str) -> None:
    spot = root / rel
    spot.parent.mkdir(parents=True, exist_ok=True)
    spot.write_text(textwrap.dedent(text), encoding='utf-8')
