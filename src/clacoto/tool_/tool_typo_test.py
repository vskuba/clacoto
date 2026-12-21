"""Tests of `tool_typo`: traces of an unclean edit — swapped letters, glue, repeats, CJK — offline.

Each test writes its own little repository into `tmp_path` and calls the tool with
that root: the live repository is not scanned, network and neighbouring trees untouched.
The dictionary-free mechanics are checked — what must be caught reliably: alphabet
mixing, noise from code (code, URLs, inline literals) and silence on clean text.
"""
import sys
import textwrap
from pathlib import Path

import pytest

import clacoto.tool_.tool_typo as typo
from clacoto.tool_.tool_typo import tool_typo, tool_typo_cyrillic, tool_typo_prose


# ————— alphabet mixing —————

def test_swapped_letter_found_in_docstring(tmp_path):
    """`косинуc` with a Latin `c` — invisible to the eye, caught exactly without a dictionary.

    The docstring address is the owner line (`def`), not a line inside the text:
    the finding points at the function, not at an arbitrary wrap.
    """
    _file(tmp_path, 'a.py', '''
        def f():
            """Ставим косинуc в список."""
    ''')
    found = tool_typo(tmp_path)
    assert [(one['kind'], one['where'], one['line']) for one in found] == [('mixed', 'a.py', 1)]
    assert 'косинуc' in found[0]['word']
    assert found[0]['hint'] == 'a letter swapped or words glued together'


def test_glued_words_found_in_comment(tmp_path):
    """`вcwd` — a Cyrillic paste glued onto Latin: one token, two alphabets."""
    _file(tmp_path, 'b.py', 'x = 1  # проверить вcwd\n')
    found = tool_typo(tmp_path)
    assert [one['word'] for one in found] == ['вcwd']
    assert found[0]['line'] == 1


def test_jargon_with_russian_ending_ignored(tmp_path):
    """`JOINы`, `switchать` — working jargon, not an edit: the check must stay silent."""
    _file(tmp_path, 'c.py', '''
        def f():
            """Пишем JOINы, потом switchать."""
    ''')
    assert tool_typo(tmp_path) == []


def test_clean_text_is_silent(tmp_path):
    """Normal Russian text with correct Latin in code — zero findings."""
    _file(tmp_path, 'd.py', '''
        def load(name: str) -> dict:
            """Читаем файл целиком, name — путь к нему."""
            return open(name).read()
    ''')
    assert tool_typo(tmp_path) == []


# ————— a word repeated in a row —————

def test_doubled_word_in_line_found(tmp_path):
    """`логи логи` in a line — an insert trace; `where` — a path relative to the root."""
    _file(tmp_path, 'docs/x.md', 'Сначала собрать логи логи за ночь.\n')
    found = tool_typo(tmp_path)
    assert [(one['kind'], one['where'], one['word']) for one in found] == \
        [('doubled', 'docs/x.md', 'логи логи')]


def test_doubled_word_across_adjacent_lines_found(tmp_path):
    """A repeat across adjacent lines is an edit trace too (one newline between)."""
    _file(tmp_path, 'e.py', '''
        def f():
            """Раньше была сюита
            Сюита теперь главная."""
    ''')
    found = [one for one in tool_typo(tmp_path) if one['kind'] == 'doubled']
    assert len(found) == 1 and found[0]['line'] == 1      # the address is the `def` line, the docstring's owner


def test_blank_line_between_repeat_is_normal(tmp_path):
    """A heading and the first word of a paragraph over a blank line — document norm, not a repeat."""
    _file(tmp_path, 'f.py', '''
        def f():
            """Когда есть сюита.

            Сюита проверяет дальше."""
    ''')
    assert tool_typo(tmp_path) == []


# ————— hieroglyphs and foreign inserts —————

def test_cjk_insert_found(tmp_path):
    """A Kanji in Cyrillic prose — a trace of an insert from another source."""
    _file(tmp_path, 'g.py', '''
        def f():
            """Форма берёт данные 直 напрямую."""
    ''')
    found = [one for one in tool_typo(tmp_path) if one['kind'] == 'cjk']
    assert len(found) == 1 and '直' in found[0]['word']


def test_code_and_urls_ignored_every_way(tmp_path):
    """Fences, inline code and URLs are cleaned before the check: there the alphabets mix legally."""
    _file(tmp_path, 'h.py', '''
        def f():
            """Текст без следов.

            ```bash
            echo "вwd склеен"
            ```

            См. `page.goto` и https://example.com/データ — там чужое.
            """
    ''')
    assert tool_typo(tmp_path) == []


def test_py_comment_scanned_but_url_inside_silent(tmp_path):
    """A comment is prose: a swap is caught; a URL inside it is not."""
    _file(tmp_path, 'i.py', 'x = 1  # здесь mixed вword\n')
    assert [one['word'] for one in tool_typo(tmp_path)] == ['вword']
    _file(tmp_path, 'j.py', 'y = 1  # см. https://site/данныеデータ — там ссылка\n')
    assert tool_typo(tmp_path)[-1]['kind'] == 'mixed'      # from i.py; j.py — silent
    assert len(tool_typo(tmp_path)) == 1


# ————— html and js —————

def test_html_script_hidden_lines_kept(tmp_path):
    """JS inside `<script>` is code, not prose; lines after the block do not shift."""
    _file(tmp_path, 'page.html', '''
        <html>
        <script>
        const a = 'данные данные';
        </script>
        <p>&amp;текст текст тут</p>
        </html>
    ''')
    found = tool_typo(tmp_path)
    assert [(one['kind'], one['where'], one['line']) for one in found] == [('doubled', 'page.html', 5)]


def test_html_entity_unescaped_before_check(tmp_path):
    """Entities are unescaped: `&lt;` stops being tag text."""
    _file(tmp_path, 'e.html', '<p>Данные данные &lt;b&gt; тут</p>\n')
    found = tool_typo(tmp_path)
    assert [one['kind'] for one in found] == ['doubled']


def test_js_block_comment_scanned(tmp_path):
    """JSDoc is prose: a repeat is caught, the check-star does not enter the word."""
    _file(tmp_path, 'mod.mjs', '''
        /**
         * Готовим данные данные к отправке
         */
        const x = 1;
    ''')
    found = tool_typo(tmp_path)
    assert [(one['kind'], one['word'], one['line']) for one in found] == [('doubled', 'данные данные', 2)]


def test_js_string_never_becomes_comment(tmp_path):
    """`//` inside a literal and an `https://` address are not comments: the line stays silent."""
    _file(tmp_path, 'a.js', '''
        const url = 'https://host/данные данные путь';  // просто комментарий
        console.log('смотреть // тут текст текст вmixed');
    ''')
    assert tool_typo(tmp_path) == []


def test_js_line_comment_after_balanced_quotes_scanned(tmp_path):
    """The line tail past a closed quote is a comment: a swap in it is visible."""
    _file(tmp_path, 'b.js', "const x = call('data');  // ставим косинуc\n")
    assert [one['word'] for one in tool_typo(tmp_path)] == ['косинуc']


# ————— the walk and prose —————

def test_broken_syntax_file_skipped(tmp_path):
    """A syntax-broken file is skipped silently, the neighbour is checked as usual."""
    _file(tmp_path, 'bad.py', 'def broken(:\n    x = 1  # вword\n')
    _file(tmp_path, 'ok.py', 'y = 1  # вword\n')
    assert [(one['where'], one['line']) for one in tool_typo(tmp_path)] == [('ok.py', 1)]


def test_prose_lines_are_addressed(tmp_path):
    """--prose: `path:line\\ttext`, blank lines are not printed.

    Pins the deprecated `tool_typo_prose` door; the stream itself is tested by
    `text_prose_test.py`.
    """
    _file(tmp_path, 'docs/a.md', 'Первая строка\n\nТретья строка\n')
    assert tool_typo_prose(tmp_path) == 'docs/a.md:1\tПервая строка\ndocs/a.md:3\tТретья строка'


# ————— the `--cyrillic` mode —————

CYRILLIC_FILE = '''
    def полезная_функция(параметр):
        """Пусто."""
        значение = 1
        таблица = {'ключ': 1, 'другой': 2}
        v = таблица['ещё']
        u = таблица.get('ссылка')
        return значение


    class Класс:
        pass
'''


def test_cyrillic_names_and_keys_found(tmp_path):
    """Names and keys: each on its own line with its own explanation, no noise."""
    _file(tmp_path, 'pkg/a.py', CYRILLIC_FILE)
    rows = {(one['word'], one['line']): one['hint'] for one in tool_typo_cyrillic(tmp_path)}
    assert set(rows) == {
        ('полезная_функция', 1), ('параметр', 1), ('значение', 3), ('таблица', 4),
        ('ключ', 4), ('другой', 4), ('ещё', 5), ('ссылка', 6), ('Класс', 10),
    }
    assert rows[('полезная_функция', 1)] == 'function name — Latin only by the rule'
    assert rows[('параметр', 1)] == 'parameter name — Latin only by the rule'
    assert rows[('таблица', 4)] == 'variable name — Latin only by the rule'
    assert rows[('ключ', 4)] == 'Cyrillic dict key'
    assert rows[('ещё', 5)] == 'Cyrillic dict key'
    assert rows[('ссылка', 6)] == 'Cyrillic dict key'
    assert rows[('Класс', 10)] == 'class name — Latin only by the rule'


def test_cyrillic_mixed_name_found(tmp_path):
    """A Latin start does not save it: `test_metadata_строкой` is a Cyrillic name."""
    _file(tmp_path, 'b.py', 'def test_metadata_строкой():\n    pass\n')
    found = tool_typo_cyrillic(tmp_path)
    assert [(one['word'], one['hint']) for one in found] == \
        [('test_metadata_строкой', 'function name — Latin only by the rule')]


def test_single_letter_translation_key_ok(tmp_path):
    """`{'а': 'a'}` — a key-letter of a translation dictionary, not a name: the rule forgives it."""
    _file(tmp_path, 'c.py', "TRANS = {'а': 'a', 'б': 'b', 'ё': 'e'}\n")
    assert tool_typo_cyrillic(tmp_path) == []


def test_key_allow_note_with_reason_suppresses(tmp_path):
    """A link with the reason «the key is foreign» — not a finding: ownership is named."""
    _file(tmp_path, 'd.py',
         "link = row.get('ссылка')  # cyrillic-key: шаг extract чужого сценария\n"
         "v = row['путь']  # cyrillic-key: протокол на той стороне\n")
    assert tool_typo_cyrillic(tmp_path) == []


def test_key_allow_note_without_reason_still_finds(tmp_path):
    """A mark without a reason is "shut up", not ownership: the finding stays, the hint names the reason."""
    _file(tmp_path, 'e.py', "link = row.get('путь')  # cyrillic-key:\n")
    found = tool_typo_cyrillic(tmp_path)
    assert [one['word'] for one in found] == ['путь']
    assert 'without a reason' in found[0]['hint']


def test_note_above_dict_covers_whole_table(tmp_path):
    """One mark above the open brace forgives the whole table; without it keys sit on their own lines."""
    _file(tmp_path, 'f.py', "# cyrillic-key: схема на той стороне\nTABLE = {\n    'альфа': 1,\n    'бета': 2,\n}\n")
    assert tool_typo_cyrillic(tmp_path) == []
    _file(tmp_path, 'g.py', "TABLE = {\n    'альфа': 1,\n    'бета': 2,\n}\n")
    assert [(one['word'], one['line']) for one in tool_typo_cyrillic(tmp_path)] == \
        [('альфа', 2), ('бета', 3)]          # keys on their own lines, not on the dictionary's line


def test_cyrillic_broken_file_skipped(tmp_path):
    """Unparsable — silently skipped; the neighbour is checked as usual."""
    _file(tmp_path, 'bad.py', 'def broken(:\n    ключ = 1\n')
    _file(tmp_path, 'ok.py', 'ключ = 1\n')
    assert [(one['where'], one['word']) for one in tool_typo_cyrillic(tmp_path)] == [('ok.py', 'ключ')]


def test_cyrillic_sorted_by_place_and_line(tmp_path):
    """The output is stable: path, then line — a run is compared with a run by it."""
    _file(tmp_path, 'z.py', "x = row['бета']\n")
    _file(tmp_path, 'a.py', "x = row['альфа']\ny = 2  # просто\n")
    rows = tool_typo_cyrillic(tmp_path)
    assert [(one['where'], one['word']) for one in rows] == [('a.py', 'альфа'), ('z.py', 'бета')]


# ————— CLI —————

def test_cli_clean_reports_silence(monkeypatch, capsys):
    """No findings — a quiet line with a reminder about --prose, code 0."""
    monkeypatch.setattr(typo, 'tool_typo', lambda root=None: [])
    monkeypatch.setattr(sys, 'argv', ['tool_typo'])
    assert typo._main() == 0
    assert 'no mechanical edit traces' in capsys.readouterr().out


def test_cli_return_is_find_count_capped_at_125(monkeypatch, capsys):
    """The exit code is the number of findings, but no more than 125 (an exit code is a byte)."""
    rows = [{'kind': 'mixed', 'word': 'x', 'where': 'a.py', 'line': n, 'hint': 'h'}
            for n in range(200)]
    monkeypatch.setattr(typo, 'tool_typo', lambda root=None: rows)
    monkeypatch.setattr(sys, 'argv', ['tool_typo'])
    assert typo._main() == 125
    assert 'GLUED WORDS — 200' in capsys.readouterr().out


def test_cli_kind_filter_selects_one_block(monkeypatch, capsys):
    """--kind doubled: only the repeat is printed, the counter counts what is left."""
    rows = [{'kind': 'mixed', 'word': 'вword', 'where': 'a.py', 'line': 1, 'hint': 'h'},
            {'kind': 'doubled', 'word': 'логи логи', 'where': 'a.md', 'line': 2, 'hint': 'h'}]
    monkeypatch.setattr(typo, 'tool_typo', lambda root=None: rows)
    monkeypatch.setattr(sys, 'argv', ['tool_typo', '--kind', 'doubled'])
    assert typo._main() == 1
    out = capsys.readouterr().out
    assert 'WORD REPEATED TWICE' in out and 'LETTERS FROM DIFFERENT' not in out


def test_cli_cyrillic_mode_counts_names(monkeypatch, capsys):
    """--cyrillic: a counter title and the address of every row, the code is the number of findings."""
    rows = [{'kind': 'cyrillic', 'word': 'ключ', 'where': 'a.py', 'line': 5,
             'hint': 'Cyrillic dict key'}]
    monkeypatch.setattr(typo, 'tool_typo_cyrillic', lambda root=None: rows)
    monkeypatch.setattr(sys, 'argv', ['tool_typo', '--cyrillic'])
    assert typo._main() == 1
    out = capsys.readouterr().out
    assert 'NAMES AND KEYS IN CYRILLIC — 1' in out
    assert 'a.py:5' in out and '«ключ»' in out


def test_cli_prose_mode_prints_lines(monkeypatch, capsys):
    """--prose: a stream of `path:line\\ttext` lines without titles, code 0."""
    monkeypatch.setattr(typo, 'text_prose_lines', lambda root=None: 'a.md:1\tтекст')
    monkeypatch.setattr(sys, 'argv', ['tool_typo', '--prose'])
    assert typo._main() == 0
    assert capsys.readouterr().out == 'a.md:1\tтекст\n'


def test_typo_root_is_the_layer_root_not_the_floors_above():
    """The scan root: the checkout root in a checkout, the package directory in a wheel —
    never the floors above `site-packages`."""
    from clacoto_tools.config_.config_root import config_root_layer_up
    root = typo.TOOL_TYPO_ROOT
    assert root == Path(typo.__file__).resolve().parents[config_root_layer_up(typo.__file__)]
    assert (root / 'src' / 'clacoto' / 'tool_' / 'tool_typo.py').is_file() \
        or (root / 'tool_' / 'tool_typo.py').is_file()


# ── implementation details ──

def _file(root: Path, rel: str, text: str) -> None:
    """A file of the future repository in `tmp_path`; indents are dedented — the root stays clean."""
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(textwrap.dedent(text.lstrip('\n')), encoding='utf-8')
