import subprocess
import os
import sys
from pathlib import Path

from clacoto.tool_.tool_run import TOOL_RUN_CRASH, tool_run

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
