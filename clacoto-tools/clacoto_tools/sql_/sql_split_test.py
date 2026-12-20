"""Tests for `sql_split`: breaking a SQL file into statements and masking the content.

The parse is pure text, no network, no database: statement boundaries are checked
(`;` inside strings, names and comments), the `\\'` escape pair, dropping comments
and preserving line numbers in the mask.
"""
from clacoto_tools.sql_.sql_split import sql_split_masked, sql_split_statements


# ————— splitting into statements —————

def test_plain_statements_split_on_semicolon():
    """Ordinary `;` cut; a statement without the trailing `;` is returned too."""
    assert sql_split_statements('SELECT 1; SELECT 2') == ['SELECT 1', 'SELECT 2']
    assert sql_split_statements('SELECT 1; SELECT 2;') == ['SELECT 1', 'SELECT 2']
    assert sql_split_statements('  SELECT   1 ;\n SELECT 2') == ['SELECT   1', 'SELECT 2']


def test_empty_and_separator_only_input_yield_nothing():
    """Empty, `None` and bare `;` — an empty list, no junk statements."""
    assert sql_split_statements('') == []
    assert sql_split_statements(None) == []
    assert sql_split_statements(';;;') == []
    assert sql_split_statements('  ; \n ;') == []


def test_semicolon_inside_string_value_is_not_a_separator():
    """A `;` inside a literal is value text: one statement, the literal intact."""
    sql = "INSERT INTO t VALUES ('a;b; c'); SELECT 2"
    assert sql_split_statements(sql) == ["INSERT INTO t VALUES ('a;b; c')", 'SELECT 2']


def test_semicolon_inside_identifier_and_double_quotes_is_not_a_separator():
    """Backticks and `"` are pieces too: a `;` inside them is not a boundary."""
    assert sql_split_statements('SELECT `a;b` FROM t; SELECT 2') == \
        ['SELECT `a;b` FROM t', 'SELECT 2']
    assert sql_split_statements('SELECT "a;b" AS x; SELECT 2') == \
        ['SELECT "a;b" AS x', 'SELECT 2']


def test_escaped_quote_does_not_close_string():
    """The `\'` pair is an escaped sign, the string stays open further: a `;` inside it is text."""
    out = sql_split_statements(r"INSERT INTO t VALUES ('it\'s; hot'); SELECT 2")
    assert out == [r"INSERT INTO t VALUES ('it\'s; hot')", 'SELECT 2']
    out = sql_split_statements(r'SELECT "a\"b;c"; SELECT 2')
    assert out == [r'SELECT "a\"b;c"', 'SELECT 2']


def test_escaped_backslash_closes_string_on_schedule():
    """`\\` eats itself: the next quote closes the string, not opens it."""
    sql = r"SELECT 'a\\'; SELECT 2"
    assert sql_split_statements(sql) == [r"SELECT 'a\\'", 'SELECT 2']


def test_line_comment_is_dropped_not_glued_to_statement():
    """A `--` header is neither a statement nor part of one: a `;` inside it is not a separator."""
    assert sql_split_statements('-- seed; export makes it\nSELECT 1;') == ['SELECT 1']
    assert sql_split_statements('SELECT a -- note;\nFROM t;') == ['SELECT a \nFROM t']


def test_hash_comment_to_end_of_line():
    """A `#` is a comment to the line break; a `;` after it is a real boundary."""
    assert sql_split_statements('SELECT 1 # tag; x\n; SELECT 2') == ['SELECT 1', 'SELECT 2']


def test_comment_only_input_returns_no_commands():
    """A file of one header — zero statements, not one empty."""
    assert sql_split_statements('-- just a header, nothing useful') == []
    assert sql_split_statements('-- a\n# b\n;') == []


def test_dashes_inside_string_do_not_start_comment():
    """A `--` inside a literal is prompt text, not a comment: the line is visible whole."""
    assert sql_split_statements("SELECT '--not;comment'; SELECT 2") == \
        ["SELECT '--not;comment'", 'SELECT 2']


def test_trailing_comment_after_last_semicolon_adds_nothing():
    """A comment after the final `;` does not spawn a tail "statement"."""
    assert sql_split_statements('SELECT 1; -- done') == ['SELECT 1']


# ————— masking —————

def test_masked_preserves_length_and_line_numbers():
    """The mask must preserve length and line breaks — else the line numbers lie."""
    sql = "SELECT 'a\nb' FROM t; -- header\nSELECT 2;\n"
    masked = sql_split_masked(sql)
    assert len(masked) == len(sql)
    assert masked.count('\n') == sql.count('\n')


def test_masked_blinds_string_body_but_keeps_semicolon_outside():
    """Syntax remains outside: the `;` separator is visible, the literal body is `X`."""
    masked = sql_split_masked("INSERT INTO t VALUES ('a;b'); SELECT 2")
    assert masked == "INSERT INTO t VALUES ('XXX'); SELECT 2"
    assert masked.count(';') == 1


def test_masked_blinds_comment_but_not_the_newline():
    """The comment is blinded whole, including `--` and the prose apostrophes; the line stays put."""
    sql = "-- it's fine; ok\nSELECT 1; SELECT 2"
    masked = sql_split_masked(sql)
    assert masked == 'X' * len('-- it\'s fine; ok') + '\nSELECT 1; SELECT 2'
    assert masked.count('\n') == 1


def test_dashes_inside_string_do_not_blind_the_tail():
    """A `--` inside prompt text is not a comment: the `;` after the literal must light up."""
    masked = sql_split_masked("INSERT INTO t VALUES ('--fake;'); SELECT 2")
    assert '; SELECT 2' in masked
    assert masked.count(';') == 1


def test_masked_keeps_escaped_pair_blinded_and_quote_later_real():
    """The `\'` pair is blinded with two `X`, and the closing quote stays a quote."""
    masked = sql_split_masked(r"SELECT 'a\'b; c' FROM t; SELECT 2")
    assert masked == r"SELECT 'XXXXXXX' FROM t; SELECT 2"
    assert masked.count(';') == 1


def test_backslash_continuation_inside_string_keeps_line_count():
    """A string continuation (backslash + break) inside a literal does not lose the line."""
    sql = "SELECT 'abc" + '\\' + "\ndef' FROM t; SELECT 2"
    masked = sql_split_masked(sql)
    assert masked == "SELECT 'XXXX\nXXX' FROM t; SELECT 2"
    assert masked.count('\n') == sql.count('\n')
