"""Checks for `code_cyrillic`: Cyrillic in names, byte and character offsets."""
import textwrap

from clacoto.code_.code_cyrillic import code_cyrillic, code_cyrillic_taken

MOD = '<module>'


def test_text_never_counted_identifiers_always(tmp_path):
    _file(tmp_path, 'a.py', '''
        лицо = 1                       # about the face in the comment
        slogan = 'лицо'
        куда = 'куда'
    ''')

    found = code_cyrillic(tmp_path)

    # strings and comments are invisible: only name bindings count.
    assert [(one['name'], one['kind']) for one in found] == [('лицо', 'name'), ('куда', 'name')]


def test_offsets_point_at_the_same_name_in_bytes_and_chars(tmp_path):
    _file(tmp_path, 'a.py', "def f(куда):\n    d = {}\n    d['ключ'] = лицо\n    return лицо, куда\n")

    found = code_cyrillic(tmp_path)

    lines = (tmp_path / 'a.py').read_text(encoding='utf-8').splitlines()
    assert [(one['name'], one['line'], one['func']) for one in found] == [
        ('куда', 1, 'f'), ('лицо', 3, 'f'), ('лицо', 4, 'f'), ('куда', 4, 'f')]
    for one in found:
        line = lines[one['line'] - 1]
        assert line[one['col_char']:one['end_char']] == one['name']
        assert one['col'] >= one['col_char']             # bytes are wider than characters
    hit = [one for one in found if one['line'] == 3][0]
    assert hit['col'] > hit['col_char']                  # Cyrillic before `hit` in the line


def test_definition_names_show_up_only_with_decls(tmp_path):
    _file(tmp_path, 'a.py', '''
        import os as ос


        def Перепиши(row):
            return row


        class Таблица:
            pass
    ''')

    assert code_cyrillic(tmp_path) == []

    found = code_cyrillic(tmp_path, decls=True)

    # the order is by kinds: first `def`, then classes, then imports
    assert [(one['name'], one['kind']) for one in found] == \
        [('Перепиши', 'def'), ('Таблица', 'class'), ('ос', 'import')]


def test_clause_names_are_caught_as_declaration_kinds(tmp_path):
    _file(tmp_path, 'a.py', '''
        x = 0


        def f():
            global глобальный
            глобальный = 1
            return глобальный


        def g(cmd):
            match cmd:
                case {'op': операция}:
                    pass
            try:
                return 1
            except ValueError as ошибка:
                return ошибка
    ''')

    found = code_cyrillic(tmp_path, decls=True)

    assert sorted({(one['name'], one['kind']) for one in found}) == sorted([
        ('глобальный', 'global'), ('глобальный', 'name'),
        ('операция', 'match'), ('ошибка', 'except'), ('ошибка', 'name')])


def test_yo_is_a_letter_too(tmp_path):
    _file(tmp_path, 'a.py', 'ёжик = 1\n')

    assert [(one['name'], one['func']) for one in code_cyrillic(tmp_path)] == [('ёжик', MOD)]


def test_broken_file_named_others_scanned(tmp_path):
    _file(tmp_path, 'ok.py', 'лицо = 1\n')
    (tmp_path / 'broken.py').write_text('def (:\n', encoding='utf-8')

    found = code_cyrillic(tmp_path)

    # the row about the broken file also arrives with the `name` field — empty
    assert [one['name'] for one in found if one.get('name')] == ['лицо']
    why = [one for one in found if 'why' in one]
    assert len(why) == 1 and why[0]['why'].startswith('file does not parse')
    assert why[0]['file'].endswith('broken.py')


def test_taken_reports_scope_occupancy(tmp_path):
    path = _file(tmp_path, 'a.py', '''
        helper = 1


        def f(куда):
            лицо = 1
            return лицо, куда


        def задача():
            return helper
    ''')

    assert code_cyrillic_taken(path, 'f', 'куда')          # the argument is taken
    assert code_cyrillic_taken(path, 'f', 'лицо')          # a name in the body — taken
    assert not code_cyrillic_taken(path, 'f', 'свободно')  # nowhere — free
    assert code_cyrillic_taken(path, 'задача', 'helper')   # declared above
    assert not code_cyrillic_taken(path, 'нет', 'свободно')


# ── implementation details ──

def _file(root, name: str, code: str):
    path = root / name
    path.write_text(textwrap.dedent(code).lstrip(), encoding='utf-8')
    return path
