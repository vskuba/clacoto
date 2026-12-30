import subprocess
import os
import sys
from pathlib import Path

from clacoto.tool_.tool_run import TOOL_RUN_CRASH, tool_run, tool_run_last_error

ROOT = Path(__file__).resolve().parents[3]


def module(tmp_path, monkeypatch, body):
    """A file of its own for each case: bodies equal in size within one second share a .pyc."""
    pkg = tmp_path / 'zz_'
    pkg.mkdir(exist_ok=True)
    name = f'zz_mod{len(list(pkg.glob("zz_mod*.py")))}'
    (pkg / f'{name}.py').write_text(body)
    monkeypatch.syspath_prepend(str(tmp_path))
    return f'zz_.{name}'


def test_normal_exit_codes_pass_through(tmp_path, monkeypatch):
    assert tool_run(module(tmp_path, monkeypatch, 'print("ok")\n'), []) == 0
    assert tool_run(module(tmp_path, monkeypatch, 'raise SystemExit(1)\n'), []) == 1
    assert tool_run(module(tmp_path, monkeypatch, 'raise SystemExit(2)\n'), []) == 2


def test_string_exit_is_one_with_message(tmp_path, monkeypatch, capsys):
    assert tool_run(module(tmp_path, monkeypatch, 'raise SystemExit("error: no")\n'), []) == 1
    assert 'error: no' in capsys.readouterr().err


def test_uncaught_exception_is_crash_with_traceback(tmp_path, monkeypatch, capsys):
    assert tool_run(module(tmp_path, monkeypatch, 'raise KeyError("boom")\n'), []) == TOOL_RUN_CRASH
    assert 'Traceback' in capsys.readouterr().err


def test_crash_keeps_its_error_text_for_the_caller(tmp_path, monkeypatch, capsys):
    """A crash keeps type, masked message and the tool's own frame for the journal caller."""
    name = module(tmp_path, monkeypatch,
                  'raise ValueError("bad token=abc123 thing\\n  with   spaces")\n')
    assert tool_run(name, []) == TOOL_RUN_CRASH
    error = tool_run_last_error()
    assert error['type'] == 'ValueError'
    assert error['text'] == 'bad token=*** thing with spaces', error
    assert error['where'].endswith(f'{name.rsplit(".", 1)[-1]}.py:1'), error
    assert str(tmp_path) not in error['where']
    assert 'Traceback' in capsys.readouterr().err


def test_no_error_for_success_or_a_refusal(tmp_path, monkeypatch):
    """Success and an ordinary non-zero exit keep no error — a refusal is not a crash."""
    assert tool_run(module(tmp_path, monkeypatch, 'print("ok")\n'), []) == 0
    assert tool_run_last_error() is None
    assert tool_run(module(tmp_path, monkeypatch, 'raise SystemExit(1)\n'), []) == 1
    assert tool_run_last_error() is None
    assert tool_run(module(tmp_path, monkeypatch, 'raise SystemExit(2)\n'), []) == 2
    assert tool_run_last_error() is None


def test_a_previous_crash_does_not_leak_into_the_next_run(tmp_path, monkeypatch):
    """The kept error is cleared at every run, so a clean run after a crash reads as clean."""
    assert tool_run(module(tmp_path, monkeypatch, 'raise KeyError("boom")\n'), []) == TOOL_RUN_CRASH
    assert tool_run_last_error() is not None
    assert tool_run(module(tmp_path, monkeypatch, 'print("ok")\n'), []) == 0
    assert tool_run_last_error() is None


def test_missing_dependency_keeps_an_error_too(tmp_path, monkeypatch, capsys):
    """A missing dependency is a crash (70) with its own error, not just the one printed line."""
    assert tool_run(module(tmp_path, monkeypatch, 'import zzz_missing_dep\n'), []) == TOOL_RUN_CRASH
    error = tool_run_last_error()
    assert error['type'] == 'ModuleNotFoundError'
    assert 'zzz_missing_dep' in error['text']
    assert error['where'].endswith('.py:1') and str(tmp_path) not in error['where']


def test_recording_the_error_is_silent_when_it_fails(tmp_path, monkeypatch, capsys):
    """A broken error build does not change the traceback, the code, or raise."""
    import clacoto.tool_.tool_run as tr
    monkeypatch.setattr(tr, 'tool_crash_error',
                        lambda exc: (_ for _ in ()).throw(RuntimeError('no mask today')))
    assert tool_run(module(tmp_path, monkeypatch, 'raise KeyError("boom")\n'), []) == TOOL_RUN_CRASH
    assert tool_run_last_error() is None
    assert 'Traceback' in capsys.readouterr().err


def test_missing_dependency_is_one_line_not_traceback(tmp_path, monkeypatch, capsys):
    """A tool without an installed dependency fails with one line: the module name and the fix
    command; the code is the same as any other crash — `TOOL_RUN_CRASH`."""
    assert tool_run(module(tmp_path, monkeypatch, 'import zzz_missing_dep\n'), []) == TOOL_RUN_CRASH
    err = capsys.readouterr().err
    assert 'Traceback' not in err
    assert 'zzz_missing_dep' in err and 'pip install' in err and 'requirements.txt' in err


def test_module_sees_main_and_argv(tmp_path, monkeypatch, capsys):
    name = module(tmp_path, monkeypatch, 'import sys\nif __name__ == "__main__":\n    print(sys.argv[1:])\n')
    assert tool_run(name, ['--x', '1']) == 0
    assert "['--x', '1']" in capsys.readouterr().out


def test_cli_without_module_is_usage():
    env = {**os.environ, 'PYTHONPATH': str(ROOT)}    # the layer: PYTHONPATH, the rest — from the inherited ones
    done = subprocess.run([sys.executable, '-m', 'clacoto.tool_.tool_run'], cwd=ROOT, env=env,
                          capture_output=True, text=True)
    assert done.returncode == 2 and 'usage' in done.stderr


def test_missing_dependency_in_a_wheel_names_the_package(tmp_path, monkeypatch, capsys):
    """A wheel ships no requirements.txt: the fix command names the package, never a path
    into `lib/pythonX`."""
    import clacoto.tool_.tool_run as tr
    monkeypatch.setattr(tr, 'TOOL_RUN_REQUIREMENTS', None)
    assert tool_run(module(tmp_path, monkeypatch, 'import zzz_missing_dep\n'), []) == TOOL_RUN_CRASH
    err = capsys.readouterr().err
    assert 'pip install clacoto' in err
    assert ' -r ' not in err and 'lib/python' not in err


def test_requirements_constant_is_checkout_only():
    """The constant: `<checkout>/requirements.txt` in a checkout, None in a wheel."""
    import clacoto.tool_.tool_run as tr
    from clacoto_tools.config_.config_root import config_root_layer_checkout
    checkout = config_root_layer_checkout(tr.__file__)
    if checkout is None:
        assert tr.TOOL_RUN_REQUIREMENTS is None
    else:
        assert tr.TOOL_RUN_REQUIREMENTS == checkout / 'requirements.txt'


def test_help_prints_the_docs_page_line_after_output(tmp_path, monkeypatch, capsys):
    """`--help`/`-h` ends with the docs/tool line on stdout; the exit code stays the tool's."""
    name = module(tmp_path, monkeypatch, '''"""A documented demo.

Documentation: acme_page
"""
import sys
if '--help' in sys.argv:
    print('usage: demo')
    raise SystemExit(0)
''')
    assert tool_run(name, ['--help']) == 0
    out = capsys.readouterr()
    assert out.out.rstrip().splitlines()[-1] == '📄 docs/tool/acme_page.md'
    assert 'usage: demo' in out.out
    assert tool_run(name, ['-h']) == 0
    assert capsys.readouterr().out.rstrip().splitlines()[-1] == '📄 docs/tool/acme_page.md'


def test_error_prints_the_docs_page_line_on_stderr_only(tmp_path, monkeypatch, capsys):
    """A tool error keeps stdout untouched and appends the page line to stderr."""
    name = module(tmp_path, monkeypatch, '''"""A documented demo.

Documentation: acme_page
"""
import sys
print('worked on stdout')
if '--bad' in sys.argv:
    print('bad argument', file=sys.stderr)
    raise SystemExit(2)
''')
    assert tool_run(name, ['--bad']) == 2
    out = capsys.readouterr()
    assert out.out == 'worked on stdout\n'
    assert out.err.rstrip().splitlines()[-1] == '📄 docs/tool/acme_page.md'
    assert 'bad argument' in out.err
    assert tool_run(name, []) == 0
    out = capsys.readouterr()
    assert '📄 docs/tool/acme_page.md' not in out.out + out.err
