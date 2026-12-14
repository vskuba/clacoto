"""Tests of `code_wording`: where the name is still told in words — offline, on fixtures.

A stand-in git: names from the leaving diff are collected from pre-made diffs, the live
repository is not touched. Prose parsing is checked (docstring, comment, `.md`) and that a
code line does not enter the output.
"""
import textwrap

import clacoto.code_.code_wording as wording_mod
from clacoto.code_.code_wording import _prose, _python_prose, _short, code_wording

# ————— prose parsing by place —————

def test_code_wording_kinds_by_place(tmp_path):
    """One name lives in the doc, the docstring, and the comment; a code line is absent from the output."""
    _tree(tmp_path)
    got = code_wording(('send_every',), tmp_path)
    assert sorted((row['kind'], row['where'].split(':')[0]) for row in got) == [
        ('comment', 'pkg/mod.py'),
        ('doc', 'docs.md'),
        ('docstring', 'pkg/mod.py'),
        ('docstring', 'pkg/mod.py'),
    ]
    # the line `send_every = 60` is code, code_impact deals with it, it does not land here.
    assert not any('send_every = 60' in row['text'] for row in got)


def test_code_wording_where_carries_line_of_prose(tmp_path):
    """`where` — the file from the root and the line of the prose itself, not of the first mention of the name."""
    _tree(tmp_path)
    [row] = [one for one in code_wording(('pool_share',), tmp_path)
             if one['kind'] == 'comment']
    assert row['where'] == 'pkg/mod.py:6'
    assert 'pool_share' in row['text']


def test_code_wording_comment_after_code_counts(tmp_path):
    """The tail of the line after `#` — a comment: a name in it is found, even if the code is whole."""
    (tmp_path / 'pkg').mkdir()
    (tmp_path / 'pkg' / 'mod.py').write_text('send_every = 60  # send_every was hourly\n',
                                             encoding='utf-8')
    got = code_wording(('send_every',), tmp_path)
    assert [(row['kind'], row['where']) for row in got] == [('comment', 'pkg/mod.py:1')]


def test_code_wording_skips_foreign_dirs_and_other_ext(tmp_path):
    """`.venv` is not walked, `.txt` is not project prose: a name from there does not arrive."""
    (tmp_path / '.venv' / 'lib').mkdir(parents=True)
    (tmp_path / '.venv' / 'lib' / 'x.py').write_text('# about send_every\n', encoding='utf-8')
    (tmp_path / 'note.txt').write_text('send_every\n', encoding='utf-8')
    assert code_wording(('send_every',), tmp_path) == []


def test_code_wording_text_is_whole_stripped_line(tmp_path):
    """`text` — the whole prose line, trimmed at the edges; empty names — empty answer."""
    (tmp_path / 'doc.md').write_text('   about pool_share and the pool_share_ttl period   \n',
                                     encoding='utf-8')
    [row] = code_wording(('pool_share',), tmp_path)
    assert row['text'] == 'about pool_share and the pool_share_ttl period'
    assert code_wording(('nothing_here',), tmp_path) == []


def test_code_wording_long_line_cut_at_140(tmp_path):
    """A long prose line is cut to 140 characters — the output does not swell."""
    (tmp_path / 'doc.md').write_text('pool_share ' + 'y' * 300 + '\n', encoding='utf-8')
    [row] = code_wording(('pool_share',), tmp_path)
    assert len(row['text']) == 140


# ————— names from the leaving diff (stand-in git) —————

def test_code_wording_names_from_diff_when_not_named(tmp_path, monkeypatch):
    """Names not given — taken from the diff: we look for prose by them, and git is not called by us."""
    monkeypatch.setattr(wording_mod, 'code_wording_changed',
                        lambda root, base: {'send_every'})
    (tmp_path / 'doc.md').write_text('about send_every\n', encoding='utf-8')
    assert [row['name'] for row in code_wording(root=tmp_path)] == ['send_every']
    monkeypatch.setattr(wording_mod, 'code_wording_changed', lambda root, base: set())
    assert code_wording(root=tmp_path) == []


def test_code_wording_changed_parses_three_diff_views(monkeypatch):
    """Collect snake_case from three diffs; file headers and hunks are not code lines."""
    calls = _fake_git(monkeypatch, {
        'origin/master...HEAD': '+++ b/pkg/mod.py\n--- a/pkg/mod.py\n@@ -1,4 +1,5 @@\n'
                                '+send_every = 60\n-cache_key = 1\n ab_cd = 2\n',
    })
    assert wording_mod.code_wording_changed(root='x', base='origin/master') == \
        {'send_every', 'cache_key', 'ab_cd'}
    assert [call[-1] for call in calls] == ['origin/master...HEAD', 'HEAD', '--cached']


def test_code_wording_changed_filters_short_and_plain(monkeypatch):
    """Shorter than five letters and words without underscores are not subjects: we do not look for them in prose."""
    _fake_git(monkeypatch, {'--cached': '+a_b = 1\n+x_cd = 2\n+cache = 3\n+pool_ttl = 4\n'})
    assert wording_mod.code_wording_changed() == {'pool_ttl'}


def test_code_wording_changed_survives_failing_git(monkeypatch):
    """No base (board branch) — the command fails: skip it, empty answer, not an exception."""
    _fake_git(monkeypatch, {})
    assert wording_mod.code_wording_changed() == set()


# ————— parsing details —————

def test_prose_kind_by_input():
    """`.md` — the whole line is prose; a docstring line — docstring; the tail after `#` — comment."""
    assert _prose('any text line', None, 1) == ('any text line', 'doc')
    assert _prose('docstring body', {7: 'docstring'}, 7) == ('docstring body', 'docstring')
    assert _prose('x = 1  # note pool_share', {}, 3) == (' note pool_share', 'comment')
    assert _prose('x = send_every', {}, 3) == ('', '')


def test_python_prose_marks_docstring_lines(tmp_path):
    """Each docstring line (module, class, function) is marked; a broken file — empty."""
    path = tmp_path / 'mod.py'
    path.write_text(textwrap.dedent('''
        """Module.

        Continuation.
        """

        class C:
            """Class."""

        def f():
            """Function."""
            return 1
    '''), encoding='utf-8')
    spans = _python_prose(path)
    assert all(value == 'docstring' for value in spans.values())
    assert spans.get(2) and spans.get(4) and spans.get(8) and spans.get(11)
    assert 1 not in spans and 6 not in spans and 12 not in spans
    assert spans.get(5, 'docstring') == 'docstring'   # the quote closing is prose too

    broken = tmp_path / 'bad.py'
    broken.write_text('def (:\n', encoding='utf-8')
    assert _python_prose(broken) == {}


def test_short_stays_whole_outside_root(tmp_path):
    """A file outside the root cannot be expressed short: the path stays as is, without falling into an exception."""
    assert _short(tmp_path, tmp_path / 'a' / 'b.md') == 'a/b.md'
    far = tmp_path.parent.parent / 'elsewhere' / 'x.md'
    assert _short(tmp_path, far) == str(far)


# ————— details —————

def _tree(tmp_path):
    """Sample project: py with docstrings, a comment and code + a doc; names in prose and in code."""
    (tmp_path / 'pkg').mkdir()
    (tmp_path / 'pkg' / 'mod.py').write_text(textwrap.dedent('''
        """Module about send_every and pool_share."""

        def task_run():
            """Calls send_every on a timer."""
            # a shared lock for three pools: send_every and pool_share
            send_every = 60
            return send_every
    '''), encoding='utf-8')
    (tmp_path / 'docs.md').write_text('Mentions send_every here, and pool_share too.\n',
                                      encoding='utf-8')


def _fake_git(monkeypatch, outputs):
    """Git mock: `outputs` by comparison key; everything else — the command fails (rc 128)."""
    calls = []

    class FakeSubprocess:
        @staticmethod
        def run(args, **kw):
            calls.append(args)
            out = outputs.get(args[-1])
            result = type('R', (), {'returncode': 0 if out is not None else 128,
                                    'stdout': out or ''})()
            return result

    monkeypatch.setattr(wording_mod, 'subprocess', FakeSubprocess)
    return calls
