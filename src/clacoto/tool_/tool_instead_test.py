"""`tool_instead` tests: marks, namespace borders, candidate picking, the report — offline.

The catalog is a stand-in, the live `tool_catalog` is not scanned at all: the finds are
deterministic, the run is a fraction of a second, without the repository tree. But the word
matching is live: `_kinship` and `_tokens` from `tool_find` work as is — on the fake catalog it is
exactly their tie with the marks that is checked, not a mock.
"""
import io
import sys

import clacoto.tool_.tool_instead as instead
from clacoto.tool_.tool_instead import TOOL_INSTEAD_LIMIT, TOOL_INSTEAD_MARKS, tool_instead, tool_instead_format, tool_instead_marks


# ————— mark firing —————

def test_empty_code_finds_nothing():
    """Empty text (and None) — empty, and the catalog is not called for this."""
    for code in ('', '   \n\t ', None):
        assert tool_instead(code) == []


def test_mark_fires_and_names_candidates(monkeypatch):
    """`mysqldump … | gzip` — the dump mark, the candidate from `mysql_/` is named by path and name."""
    _catalog(monkeypatch, [_func('mysql_/mysql_dump.py', 'mysql_dump_run', 'Дамп: выгрузка таблиц на диск.')])
    found = tool_instead('mysqldump prod | gzip > /tmp/d.gz')
    assert [one['mark'] for one in found] == ['дамп выгрузка таблиц']
    [hit] = found
    assert hit['line'] == 'mysqldump prod | gzip > /tmp/d.gz'
    assert hit['tools'][0]['where'] == 'mysql_/mysql_dump.py'
    assert hit['tools'][0]['name'] == 'mysql_dump_run'


def test_namespace_border_holds_candidates(monkeypatch):
    """The word "tables" from the dump mark does not lead beyond `mysql_/sql_`: an adb-timeline is not a dumper."""
    adb = _func('adb_/adb_burst_timeline.py', 'adb_burst_timeline', 'Разложить серию кадров в таблицу метрик')
    _catalog(monkeypatch, [adb])
    assert tool_instead('mysqldump prod | gzip') == []          # one foreign line — the output is empty

    _catalog(monkeypatch, [adb, _func('mysql_/mysql_dump.py', 'mysql_dump_run', 'Дамп: выгрузка таблиц.')])
    found = tool_instead('mysqldump prod | gzip')
    assert [t['where'] for hit in found for t in hit['tools']] == ['mysql_/mysql_dump.py']


def test_topic_rows_are_not_candidates(monkeypatch):
    """A topic from `docs/` with the same words — not a function: it is not in the output."""
    _catalog(monkeypatch, [{'kind': 'topic', 'where': 'clacoto-tools/docs/tool/web_shot.md', 'name': 'web_shot.md',
                            'summary': 'страница скрипт снимок вход'}])
    assert tool_instead('page.goto(url)') == []


def test_unmarked_code_gets_nothing(monkeypatch):
    """Code without marks — empty, however full the catalog is."""
    _catalog(monkeypatch, [_func('mysql_/mysql_dump.py', 'mysql_dump_run', 'Дамп: выгрузка таблиц.')])
    assert tool_instead('echo hello') == []


def test_first_match_line_reported_stripped(monkeypatch):
    """The line is the first occurrence of the mark, trimmed at the edges; a repeat of the same mark does not duplicate."""
    _catalog(monkeypatch, [_func('mysql_/mysql_dump.py', 'mysql_dump_run', 'Дамп: выгрузка таблиц.')])
    found = tool_instead('mysqldump a | gzip\n  mysqldump b | gzip\n')
    assert [hit['line'] for hit in found] == ['mysqldump a | gzip']


def test_long_line_truncated_with_ellipsis(monkeypatch):
    """A long line is cut at 100 characters with an ellipsis — the report must not swell."""
    _catalog(monkeypatch, [_func('http_/http_client.py', 'http_client_request',
                                 'Общий транспорт: соединения переиспользует.')])
    [hit] = tool_instead('curl -X POST ' + 'x' * 150)
    assert hit['line'].startswith('curl -X POST')
    assert hit['line'].endswith('…') and len(hit['line']) == 101


def test_two_marks_reported_in_mark_order(monkeypatch):
    """Two marks — two hits in the marks-list order, not in the lines-of-code order."""
    _catalog(monkeypatch, [
        _func('ssh_/ssh_x.py', 'ssh_x_run', 'Скрипт на удалённом хосте в контейнере.'),
        _func('mysql_/mysql_dump.py', 'mysql_dump_run', 'Дамп: выгрузка таблиц.'),
    ])
    found = tool_instead('ssh host bash -s << "EOF"\nmysqldump db | gzip\n')
    assert [hit['mark'] for hit in found] == ['дамп выгрузка таблиц', 'скрипт на удалённом хосте контейнере']


# ————— candidate picking inside a mark —————

def test_pick_ranks_by_words_then_path():
    """The weight is the number of matched words; at equal weight the path decides; topics are not counted."""
    rows = [
        _func('web_/b_hi.py', 'web_b', 'страница скрипт снимок'),
        _func('web_/a_hi.py', 'web_a', 'скрипт страница вход'),
        _func('web_/c_1.py', 'web_c1', 'страница'),
        _func('web_/c_2.py', 'web_c2', 'вход'),
        _func('web_/c_3.py', 'web_c3', 'снимок'),
        {'kind': 'topic', 'where': 'docs/page.md', 'name': 'page.md', 'summary': 'страница скрипт снимок вход'},
    ]
    got = [one['name'] for one in instead._pick(rows, ('web_/',), 'страница скрипт снимок вход')]
    assert got == ['web_a', 'web_b', 'web_c1']          # the limit is 3 — the rest are cut, the topic too


def test_pick_without_namespace_searches_everywhere():
    """Where it is empty — search the whole layer, the namespace filter does not cut."""
    rows = [_func('adb_/adb_x.py', 'adb_x', 'Разложить кадры в таблицу')]
    assert [one['name'] for one in instead._pick(rows, (), 'таблиц')] == ['adb_x']


def test_pick_ignores_words_shorter_than_limit():
    """Words shorter than `TOOL_INSTEAD_MIN_WORD` are noise: a match only by them gives no weight."""
    rows = [_func('ns_/a.py', 'noise_only', 'на и из'), _func('ns_/b.py', 'real_hit', 'дамп')]
    got = [one['name'] for one in instead._pick(rows, ('ns_/',), 'на и из дамп')]
    assert got == ['real_hit']


def test_pick_skips_test_files_and_functions():
    """Tests are not candidates: neither `*_test.py`, nor pytest names `test_*.py`, nor a `test_*` function."""
    rows = [
        _func('ssh_/ssh_x.py', 'ssh_x_run', 'скрипт на удалённом хосте контейнере'),
        _func('ssh_/ssh_fleet_test.py', 'test_answers_are_keyed_by_targets',
              'скрипт на удалённом хосте контейнере — ответы по целям'),
        _func('ssh_/test_answers.py', 'check_answers', 'скрипт на удалённом хосте, ответы'),
        _func('ssh_/ssh_notes.py', 'test_helper_runs', 'скрипт на удалённом хосте, заметки'),
    ]
    got = [one['where'] for one in instead._pick(rows, ('ssh_/',), 'скрипт на удалённом хосте')]
    assert got == ['ssh_/ssh_x.py']


def test_ssh_mark_never_reports_test_candidate(monkeypatch):
    """The main real-life case: `subprocess.run(['ssh', 'h'])` — the candidate is the tool,
    not its check from `ssh_fleet_test.py`."""
    _catalog(monkeypatch, [
        _func('ssh_/ssh_x.py', 'ssh_x_run', 'скрипт на удалённом хосте контейнере.'),
        _func('ssh_/ssh_fleet_test.py', 'test_answers_are_keyed_by_targets',
              'скрипт на удалённом хосте контейнере — ответы по целям.'),
    ])
    found = tool_instead("subprocess.run(['ssh', 'h'])")
    assert found, 'the mark must fire'
    assert [t['where'] for hit in found for t in hit['tools']] == ['ssh_/ssh_x.py']


# ————— report —————

def test_format_empty_points_to_tool_find():
    """The empty output must explain: it is not "there is nothing ready", but "the mark is not in the list"."""
    text = tool_instead_format([])
    assert 'tool_find' in text and 'does not mean' in text


def test_format_lists_candidates_and_warning():
    """A hit: the code line, `→ path:name`, the docstring and the "candidates, not a verdict" mark."""
    found = [{'mark': 'дамп выгрузка таблиц', 'line': 'mysqldump db | gzip',
              'tools': [{'where': 'mysql_/mysql_dump.py', 'name': 'mysql_dump_run',
                         'summary': 'Выгрузить дампы таблиц.'}]}]
    text = tool_instead_format(found)
    assert 'Looks like this is already done:' in text
    assert 'mysqldump db | gzip' in text
    assert '→ mysql_/mysql_dump.py:mysql_dump_run' in text
    assert 'Выгрузить дампы таблиц.' in text
    assert 'candidates, not a verdict' in text


def test_marks_lists_best_per_mark(monkeypatch):
    """--marks: exactly one line per mark; the described one gets `path:name`, the deaf one is empty."""
    _catalog(monkeypatch, [_func('mysql_/mysql_dump.py', 'mysql_dump_run', 'Дамп: выгрузка таблиц.')])
    rows = tool_instead_marks()
    assert len(rows) == len(TOOL_INSTEAD_MARKS)
    assert rows[0] == {'mark': 'дамп выгрузка таблиц', 'tool': 'mysql_/mysql_dump.py:mysql_dump_run'}
    assert any(one['tool'] == '' for one in rows[1:])


# ————— CLI —————

def test_cli_file_reports_candidates(tmp_path, monkeypatch, capsys):
    """The file as an argument: the hit is printed, exit code 0."""
    _catalog(monkeypatch, [_func('web_/web_shot.py', 'web_shot', 'Снимок: страница скрипт снимок вход.')])
    path = tmp_path / 'script.py'
    path.write_text('page.goto(url)\n', encoding='utf-8')
    monkeypatch.setattr(sys, 'argv', ['tool_instead', str(path)])
    assert instead.main() == 0
    out = capsys.readouterr().out
    assert 'Looks like this is already done:' in out and 'web_/web_shot.py:web_shot' in out


def test_cli_stdin_uses_text(monkeypatch, capsys):
    """Without a file we read stdin; no marks — the same explaining text as format has."""
    _catalog(monkeypatch, [])
    monkeypatch.setattr(sys, 'argv', ['tool_instead'])
    monkeypatch.setattr(sys, 'stdin', io.StringIO('echo hello'))
    assert instead.main() == 0
    assert 'No marks found' in capsys.readouterr().out


def test_cli_missing_file_returns_1(monkeypatch, capsys):
    """No file — named and code 1, not a silent zero."""
    monkeypatch.setattr(sys, 'argv', ['tool_instead', '/nonexistent/tool_instead_zz.py'])
    assert instead.main() == 1
    assert 'No file' in capsys.readouterr().out


def test_cli_marks_prints_table(monkeypatch, capsys):
    """--marks: a line for each mark, the described one gets an arrow with the candidate."""
    _catalog(monkeypatch, [_func('mysql_/mysql_dump.py', 'mysql_dump_run', 'Дамп: выгрузка таблиц.')])
    monkeypatch.setattr(sys, 'argv', ['tool_instead', '--marks'])
    assert instead.main() == 0
    lines = capsys.readouterr().out.splitlines()
    assert len(lines) == len(TOOL_INSTEAD_MARKS)
    assert '→ mysql_/mysql_dump.py:mysql_dump_run' in lines[0]


# ── implementation details ──

def _catalog(monkeypatch, rows) -> None:
    """A fake catalog: the live layer is not scanned at all."""
    monkeypatch.setattr(instead, 'tool_catalog', lambda root=None: rows)


def _func(where: str, name: str, summary: str) -> dict:
    """A `func`-shaped catalog record — exactly the fields `_pick` reads."""
    return {'kind': 'func', 'where': where, 'name': name, 'summary': summary, 'text': summary}
