"""`mysql_snapshot_test`: table slices and their comparing — the database is substituted, we parse the output.

Offline strategy: three doors outside — the local base (`mysql_query_run`), a foreign
command (`subprocess.run`) and a file (`@path`); all substituted. Query assembly,
TSV parsing with base64, reference reduction and the shape inspection are the module's
pure logic, and we check them by result.
"""
import base64
import json
import sys
from pathlib import Path

# pytest slips the directory of this file into sys.path, and `import mysql_` stumbles
# over the neighbouring `mysql_.py`; we unfold the paths the same way the layer modules do.
_here = str(Path(__file__).resolve().parent)
sys.path[:] = [item for item in sys.path if item not in ('', '.', _here)]
sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
import clacoto_path  # noqa: F401,E402  — it lays out hooks/, scripts/ and src/ on the path

import pytest

import clacoto.mysql_.mysql_snapshot as mod


def _b64(value):
    return base64.b64encode(str(value).encode('utf-8')).decode()


# ————— the slice query —————


def test_key_or_refuse():
    """A slice without a key is meaningless: by auto-numbers a foreign base will not match a single row."""
    with pytest.raises(RuntimeError, match='a key is needed'):
        mod.mysql_snapshot_sql('steps', '  , ')

    assert mod._key_fields('workflow_id, position') == ['workflow_id', 'position']


def test_sql_carries_ids_out_of_body_and_key_in_char30():
    sql = mod.mysql_snapshot_sql('steps', 'name', where="state = 'ok'",
                                 columns=('id', 'name', 'metadata'))

    assert 'SET SESSION group_concat_max_len' in sql      # a silent truncation of the body is worse than a refusal
    assert 'CONCAT_WS(CHAR(30), IFNULL(CAST(`name` AS CHAR), CHAR(0)))' in sql
    assert "'name', `name`, 'metadata', `metadata`" in sql
    assert "'id', `id`" not in sql                       # an auto-number in the body — a difference in every row
    assert "WHERE state = 'ok'" in sql


def test_sql_names_come_from_own_schema(tmp_path, monkeypatch):
    seen = []

    def fake_run(sql, params=None):
        seen.append((sql, params))
        return {'rows': [{'nm': 'id'}, {'nm': 'title'}]}

    monkeypatch.setattr('clacoto.mysql_.mysql_query.mysql_query_run', fake_run)
    sql = mod.mysql_snapshot_sql('films', 'id')

    assert "'title', `title`" in sql and "'id', `id`" not in sql
    assert seen[0][1] == ('films',)                      # the name as a parameter, not as an argument


def test_sql_refuses_unknown_table(monkeypatch):
    monkeypatch.setattr('clacoto.mysql_.mysql_query.mysql_query_run',
                        lambda sql, params=None: {'rows': []})

    with pytest.raises(RuntimeError, match='does not know the table'):
        mod.mysql_snapshot_sql('no_such_table', 'id')


# ————— taking and parsing —————


def test_take_reads_own_db_rows_apart(monkeypatch):
    def fake_run(sql, params=None):
        assert sql == 'SELECT * FROM `steps` WHERE state = %s'.replace('%s', "'ok'")
        return {'rows': [{'id': 7, 'name': 'shag', 'meta': None}]}

    monkeypatch.setattr('clacoto.mysql_.mysql_query.mysql_query_run', fake_run)
    got = mod.mysql_snapshot_take('steps', 'name', where="state = 'ok'")

    assert got['rows'] == {'shag': {'name': 'shag', 'meta': None}}   # id outside the body — each base has its own
    assert got['ids'] == {7: 'shag'}


def test_take_from_preset_file(tmp_path):
    """`@file` — the safe path for a base behind seven doors; garbage in a line does not drop the slice."""
    body = _b64(json.dumps({'name': 'a', 'n': 1}, ensure_ascii=False))
    good = f"5\t{_b64('kluch')}\t{body}"
    wrapped_body = _b64(json.dumps({'z': 'long text'}, ensure_ascii=False))
    wrapped_body = wrapped_body[:20] + '\\n' + wrapped_body[20:]  # the TO_BASE64 line break as a literal
    wrapped = f"6\t{_b64('k1\x1ek2')}\t{wrapped_body}"
    file = tmp_path / 'slice.tsv'
    file.write_text('\n'.join([good, wrapped, 'junk-without-tabs', '9\t10']),
                    encoding='utf-8')

    got = mod.mysql_snapshot_take('steps', 'name', source=f'@{file}')

    assert got['rows']['kluch'] == {'name': 'a', 'n': 1}
    assert got['rows']['k1 / k2'] == {'z': 'long text'}   # the key separator is ` / `
    assert got['ids'] == {5: 'kluch', 6: 'k1 / k2'}           # broken lines are skipped, not raised


def test_take_broken_body_goes_under_service_key(tmp_path):
    file = tmp_path / 'slice.tsv'
    file.write_text(f"1\t{_b64('k')}\t{_b64('not json')}", encoding='utf-8')

    assert mod.mysql_snapshot_take('t', 'k', source=f'@{file}')['rows'] == \
        {'k': {'_raw': 'not json'}}


def test_take_silent_source_raises(monkeypatch):
    class Done:
        returncode, stdout, stderr = 1, '', 'ssh: port closed'

    monkeypatch.setattr(mod.subprocess, 'run', lambda *a, **kw: Done())

    with pytest.raises(RuntimeError, match='the source did not answer'):
        mod.mysql_snapshot_take('steps', 'name', source='ssh prod mysql -e ...')


def test_unb64_survives_both_wraps():
    """`TO_BASE64` breaks every 76 characters, and in TSV the break arrives as a literal `\n`."""
    payload = _b64('text ' * 30)
    assert mod._unb64('\n'.join(payload[i:i + 16] for i in range(0, len(payload), 16))) \
        == 'text ' * 30
    assert mod._unb64(payload[:20] + '\\n' + payload[20:]) == 'text ' * 30


# ————— comparing —————


def test_diff_missing_rows_and_changed_fields():
    left = {'rows': {'aa': {'x': 1}, 'bb': {'x': 1}}, 'ids': {}}
    right = {'rows': {'bb': {'x': '1'}, 'cc': {'x': 9}}, 'ids': {}}   # 1 against '1' — the same thing

    found = mod.mysql_snapshot_diff(left, right)

    assert [(one['key'], one['kind']) for one in found] == \
        [('aa', 'only_left'), ('cc', 'only_right')]        # the row 'bb' matched by meaning


def test_diff_changed_field_carries_both_values():
    left = {'rows': {'aa': {'title': 'one'}}, 'ids': {}}
    right = {'rows': {'aa': {'title': 'two'}}, 'ids': {}}

    assert mod.mysql_snapshot_diff(left, right) == \
        [{'key': 'aa', 'field': 'title', 'left': 'one', 'right': 'two', 'kind': 'changed'}]


def test_diff_resolves_refs_before_comparing():
    """Row numbers are each base's own: without reduction every reference would give a false difference."""
    left = {'rows': {'shag': {'data': 'link _11_result'}}, 'ids': {11: 'field'}}
    right = {'rows': {'shag': {'data': 'link _42_result'}}, 'ids': {42: 'field'}}

    assert mod.mysql_snapshot_diff(left, right, refs=('data',)) == []
    assert mod.mysql_snapshot_diff(left, right) != []      # without refs the same thing — a lie


def test_diff_unknown_id_marks_question():
    got = mod._refs_resolve({'rows': {'k': {'f': '_99_result'}}, 'ids': {1: 'i'}}, ('f',))

    assert '«?»' in got['k']['f']


# ————— the report in words —————


def test_format_equal_and_marked_difference():
    assert mod.mysql_snapshot_format([]) == 'they match completely'

    said = mod.mysql_snapshot_format(
        [{'key': 'step', 'field': '', 'left': '', 'right': None, 'kind': 'only_left'}])
    assert '── step' in said and 'only in "left"' in said
    assert 'rows with differences: 1' in said


def test_format_cuts_long_values_saying_the_size():
    long = 'x' * 90
    said = mod.mysql_snapshot_format(
        [{'key': 'k', 'field': 'f', 'left': long, 'right': None, 'kind': 'changed'}])

    assert f'… ({len(long)} chars)' in said
    assert long not in said
    assert long in mod.mysql_snapshot_format(
        [{'key': 'k', 'field': 'f', 'left': long, 'right': None, 'kind': 'changed'}],
        full=True)


# ————— the shape inspection —————


def _snap(*bodies):
    return {'rows': {f'k{i}': {'meta': b} for i, b in enumerate(bodies)}}


def test_shape_flags_type_conflict_not_absence():
    """The absence of a path is the norm of different steps, while a type mix of one path is a finding."""
    found = mod.mysql_snapshot_shape(
        _snap({'a': {'b': 1}}, {'a': {'b': 'text'}}, {'c': 1}))

    assert [(one['kind'], one['path']) for one in found] == [('conflict', '$.a.b')]
    assert found[0]['types'] == {'INTEGER': ['k0'], 'STRING': ['k1']}


def test_shape_marks_swallowed_strings_only():
    found = mod.mysql_snapshot_shape(
        _snap('{"blob": "{\\"k\\": 1}", "gluboko": {"x": {"y": 1}}}'))

    assert [one['path'] for one in found] == ['$.blob']   # a string, and JSON inside
    walked = mod.mysql_snapshot_shape(_snap({'gluboko': {'x': 'text'}}))
    assert walked == []                                   # one kind of a path — not a type mix


def test_shape_walk_respects_depth_limit():
    kinds = {}
    mod._shape_walk({'a': {'b': {'c': 1}}}, 'meta', '$', 'k0', 2, kinds, {})

    assert set(path for _, path in kinds) == {'$.a', '$.a.b'}   # $.a.b.c is already past the depth


def test_shape_format_names_suspicion():
    assert 'the shape is even' in mod.mysql_snapshot_shape_format([])

    said = mod.mysql_snapshot_shape_format(
        [{'kind': 'conflict', 'field': 'meta', 'path': '$.a.b',
          'types': {'INTEGER': ['k1', 'k2'], 'STRING': ['k3']}, 'keys': []},
         {'kind': 'swallowed', 'field': 'meta', 'path': '$.blob', 'types': {},
          'keys': ['k9']}])

    assert 'meta.a.b: value types do not agree' in said
    assert 'meta.blob: a string, and JSON inside' in said
    assert 'suspicious spots: 2' in said


def test_keys_show_counts_the_tail():
    assert mod._keys_show(['a', 'b', 'c'], ['a']) == 'a and 2 more'
    assert mod._keys_show(['a'], ['a']) == 'a'


# ————— value kinds —————


def test_json_kind_uses_mysql_words_and_bool_first():
    """The words are the same as `JSON_TYPE`'s, and bool is checked before int: it is int's subclass."""
    assert mod._json_kind(True) == 'BOOLEAN'
    assert mod._json_kind(1) == 'INTEGER'
    assert mod._json_kind(None) == 'NULL'
    assert mod._json_kind({'a': 1}) == 'OBJECT'
    assert mod._json_kind([1]) == 'ARRAY'
