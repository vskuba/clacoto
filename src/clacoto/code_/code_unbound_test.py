"""Tests for `code_unbound`: reading a local variable before its first assignment — offline, on fixtures.

The tool judges by AST, so everything is checked on sample sources placed in `tmp_path`:
no network, git, or live projects needed. Separate tests — the promises to stay silent
(comprehensions, lambdas, loops, `global`) and one finding per fork (`_branchy`).
"""
import sys
import textwrap
from pathlib import Path

import pytest

from clacoto.code_.code_unbound import CODE_UNBOUND_SKIP, code_unbound, main

# ————— main analysis: line order —————

def test_code_unbound_flags_read_before_bind(tmp_path):
    """A read of a local name above its first binding — a finding with both line numbers."""
    got = _scan(tmp_path, '''
        def collect(p):
            refs = pick(seed)
            seed = p['seed']
            return refs
    ''')
    [row] = got
    assert (row['func'], row['name']) == ('collect', 'seed')
    assert (row['read'], row['bound']) == (3, 4)
    assert row['file'].endswith('mod.py')


def test_code_unbound_clean_order_is_silent(tmp_path):
    """Bound, then read — the order is not broken, there are no findings."""
    assert _scan(tmp_path, '''
        def collect(p):
            seed = p['seed']
            return pick(seed)
    ''') == []


def test_code_unbound_params_bound_at_entry(tmp_path):
    """Parameters are bound by entering the function: any read of them below `def` is not a finding."""
    assert _scan(tmp_path, '''
        def f(a, /, b, *args, c=1, **kw):
            print(a, b, args, c, kw)
            b = 2
    ''') == []


def test_code_unbound_global_declared_is_silent(tmp_path):
    """`global` removes locality: the name is not ours, the line order is not judged."""
    assert _scan(tmp_path, '''
        seed = 0

        def f():
            global seed
            print(seed)
            seed = 1
    ''') == []


def test_code_unbound_binder_forms_count_as_bindings(tmp_path):
    """`for`/`with as`/`except as`/`import`/`:=`/`def` bind a name — a read below stays silent."""
    assert _scan(tmp_path, '''
        def f(items, path):
            import json
            for i in items:
                print(i)
            with open(path) as fh:
                print(fh)
            try:
                pass
            except OSError as err:
                print(err)
            if (n := len(items)) > 2:
                print('big')
            print(n, json)

        def later():
            pass
        print(later)
    ''') == []


def test_code_unbound_match_as_binds(tmp_path):
    """`match ... as` binds: a read above is a finding, below is silence."""
    assert _names(_scan(tmp_path, '''
        def f(cmd):
            print(target)
            match cmd:
                case [_, target]:
                    pass
    ''')) == ['target']
    assert _scan(tmp_path, '''
        def f(cmd):
            match cmd:
                case [_, target]:
                    pass
            print(target)
    ''') == []


def test_code_unbound_comprehension_has_own_scope(tmp_path):
    """Comprehension targets are not our names; reads inside are ours (the comprehension is the same line)."""
    assert _scan(tmp_path, '''
        def f(rows):
            return {k: v for k, v in rows.items()}

        def g(rows):
            return [max(t.height for t in r) for r in rows]
    ''') == []
    assert _names(_scan(tmp_path, '''
        def f(items):
            m = [seed for x in items]
            seed = 1
    ''')) == ['seed']


def test_code_unbound_nested_def_and_lambda_run_later(tmp_path):
    """A nested function and a lambda run LATER: outside we stay silent, inside we judge its own order."""
    assert _scan(tmp_path, '''
        def f():
            g = lambda: seed

            def inner():
                return seed

            seed = 1
            return g, inner
    ''') == []
    [row] = _scan(tmp_path, '''
        def outer():
            seed = 1

            def inner():
                print(seed)
                seed = 2
    ''')
    assert (row['func'], row['name'], row['read'], row['bound']) == ('inner', 'seed', 6, 7)


def test_code_unbound_class_body_runs_now(tmp_path):
    """The class body runs immediately: reads from it count; an assignment in the class is not ours."""
    assert _names(_scan(tmp_path, '''
        def f():
            class C:
                v = seed
            seed = 1
    ''')) == ['seed']
    assert _scan(tmp_path, '''
        def f():
            class C:
                seed = 1
            print(seed)
    ''') == []


# ————— second analysis: binding in one branch (_branchy) —————

def test_code_unbound_one_branch_bind_read_after_flagged(tmp_path):
    """Bound in one branch, read after the fork — a finding with `bound` = 0 (no binding)."""
    [row] = _scan(tmp_path, '''
        def f(c):
            if c:
                x = 1
            print(x)
    ''')
    assert (row['name'], row['read'], row['bound']) == ('x', 5, 0)


def test_code_unbound_both_branches_or_early_exit_are_silent(tmp_path):
    """if/else binds in both branches, and a branch with `return` does not come back here — we stay silent."""
    assert _scan(tmp_path, '''
        def f(c):
            if c:
                x = 1
            else:
                x = 2
            print(x)

        def g(c):
            if not c:
                return
            x = 1
            print(x)
    ''') == []


def test_code_unbound_inside_loop_stays_silent(tmp_path):
    """The loop body is walked with all its bindings at once (a documented limit)."""
    assert _scan(tmp_path, '''
        def f(items):
            prev = None
            for x in items:
                print(prev)
                prev = x

        def g(items):
            for ok in items:
                if ok:
                    mark = 1
                print(mark)
    ''') == []


def test_code_unbound_while_walrus_and_while_true(tmp_path):
    """A walrus in a `while` condition holds after the loop too; `while True` is left through `break`."""
    assert _scan(tmp_path, '''
        def f(fp):
            while chunk := fp.read(8):
                print(chunk)
            print(chunk)

        def g(fp):
            while True:
                data = fp.read(1)
                break
            print(data)

        def h(c):
            if (m := c):
                pass
            print(m)
    ''') == []


def test_code_unbound_same_condition_binds_and_reads(tmp_path):
    """Bound under `ok`, read under the same `ok` — the branch already ran, we stay silent (_under)."""
    assert _scan(tmp_path, '''
        def f(ok, data):
            if ok:
                free = data
            value = free if ok else None
            print(value)
    ''') == []


def test_code_unbound_try_handler_sees_try_binds(tmp_path):
    """`except` is entered from any place of the `try` — we hand the `try` bindings to the handler on purpose."""
    assert _scan(tmp_path, '''
        def f(fp):
            try:
                data = fp.read()
                boom()
            except OSError:
                print(data)
    ''') == []


def test_code_unbound_two_functions_each_judged(tmp_path):
    """Each function is judged on its own; the line order in one does not excuse another."""
    got = _scan(tmp_path, '''
        def a():
            print(q)
            q = 1

        def b():
            print(z)
            z = 2
    ''')
    assert [(row['func'], row['name']) for row in got] == [('a', 'q'), ('b', 'z')]


# ————— tree walk and CLI —————

def test_code_unbound_broken_file_reported_why(tmp_path):
    """An unparseable file — a row with `why` and a line number, not a crashed run."""
    (tmp_path / 'bad.py').write_text('def (:\n', encoding='utf-8')
    [row] = code_unbound(tmp_path)
    assert row['file'].endswith('bad.py')
    assert 'does not parse' in row['why'] and row['read'] == 1


def test_code_unbound_skips_vendor_dirs_and_skip_override(tmp_path):
    """`migrations` is not walked by default; a removed `skip` returns the directory to the analysis."""
    (tmp_path / 'migrations').mkdir()
    (tmp_path / 'migrations' / 'x.py').write_text('def f():\n    print(b)\n    b = 2\n',
                                                  encoding='utf-8')
    assert code_unbound(tmp_path) == []
    assert 'migrations' in CODE_UNBOUND_SKIP
    assert _names(code_unbound(tmp_path, skip=())) == ['b']


def test_code_unbound_cli_reports_and_exit_code(tmp_path, monkeypatch, capsys):
    """CLI: a finding — a print with the name and a counter, exit code 1; clean — 0 and no accusations."""
    _scan(tmp_path, 'def f():\n    print(seed)\n    seed = 1\n')
    monkeypatch.setattr(sys, 'argv', ['code_unbound', str(tmp_path)])
    assert main() == 1
    out = capsys.readouterr().out
    assert 'seed' in out and 'names before assignment: 1' in out

    (tmp_path / 'mod.py').write_text('def f():\n    seed = 1\n    print(seed)\n',
                                     encoding='utf-8')
    assert main() == 0


# ————— found defects of the tool (deliberately red) —————

def test_code_unbound_augmented_first_read_flagged(tmp_path):
    """`total += 1` before the first `total = ...` — the same read-before-binding, must be caught."""
    assert _names(_scan(tmp_path, '''
        def f(items):
            total += 1
            total = 0
    ''')) == ['total']


@pytest.mark.skipif(sys.version_info < (3, 11), reason='except* — syntax of 3.11+')
def test_code_unbound_except_star_binder_not_flagged(tmp_path):
    """`except* OSError as eg:` binds `eg` for its body: reading it there is legal."""
    assert _scan(tmp_path, '''
        def f(fp):
            try:
                pass
            except* OSError as eg:
                print(eg)
    ''') == []


# ————— details —————

def test_the_name_of_a_parent_folder_hides_nothing(tmp_path):
    """A checkout inside a folder named `build` is read; a `build` folder inside it is not."""
    root = tmp_path / 'build' / 'site'
    (root / 'build').mkdir(parents=True)
    text = 'def broken():\n    print(late)\n    late = 1\n'
    (root / 'own.py').write_text(text)
    (root / 'build' / 'made.py').write_text(text)
    assert [Path(one['file']).name for one in code_unbound(root)] == ['own.py']


def _scan(tmp_path, code, name='mod.py'):
    """Put the code into a file and run the tool over it; return the findings."""
    path = tmp_path / name
    path.write_text(textwrap.dedent(code), encoding='utf-8')
    return code_unbound(path)


def _names(found):
    return sorted(row['name'] for row in found if not row.get('why'))
