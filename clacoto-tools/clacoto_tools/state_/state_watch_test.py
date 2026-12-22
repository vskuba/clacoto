"""`state_watch` tests: the row value and the shell-safe probe — the query is replaced."""
import shlex

import pytest

from clacoto_tools.state_ import state_watch as mod


def test_empty_where_is_refused_before_the_query(monkeypatch):
    """No conditions — ValueError, not an invalid SQL query."""
    def never(*args, **kwargs):
        raise AssertionError('the query must not run with an empty where')

    monkeypatch.setattr(mod, 'mysql_query_run', never)

    with pytest.raises(ValueError, match='where'):
        mod.state_watch('photo_model', {}, 'status')


def test_probe_quotes_any_value_as_one_shell_argument(monkeypatch):
    """A value with quotes, `$` and backticks stays one SQL argument in the probe line."""
    seen = []

    def fake_query(sql, params):
        seen.append((sql, params))
        return {'rows': [{'status': 'ok'}]}

    monkeypatch.setattr(mod, 'mysql_query_run', fake_query)
    value = 'a" b$HOME`id`\\c'
    got = mod.state_watch('photo_model', {'name': value}, 'status')

    assert got['value_of'] == 'ok'
    assert seen == [
        ("SELECT `status` FROM `photo_model` WHERE `name` = %s LIMIT 1", (value,))]
    argv = shlex.split(got['probe'])
    assert argv[:4] == ['python', '-m', 'mysql_.mysql_query', 'sql']
    assert argv[4] == (
        "SELECT `status` FROM `photo_model` WHERE `name` = "
        f"'{value.replace(chr(39), chr(39) * 2)}' LIMIT 1")
    assert argv[5:] == ['--format', 'json']
