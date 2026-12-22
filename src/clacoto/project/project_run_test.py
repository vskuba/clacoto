"""`project_run_test`: the command assembly and the contract — a substituted subprocess, no real processes.

What live runs get wrong is what is checked here: exactly one source of code, `-u` before the
command, `argv` as strings, a relative path from the project root, the `asyncio.run` wrapper for
`--async`, and a timeout break returning code 124, as `timeout(1)` does.
"""
import subprocess
from pathlib import Path

import pytest

import clacoto.project.project_run as mod


# ————— the source of code —————

def test_requires_exactly_one_source(tmp_path, monkeypatch):
    calls, _ = _fake(monkeypatch, tmp_path)
    with pytest.raises(ValueError):
        mod.project_run_python()                              # not a single one
    with pytest.raises(ValueError):
        mod.project_run_python(source='print(1)', module='pytest')   # two at once
    assert not calls                                          # and without starting a process


def test_module_and_argv_reach_the_command(tmp_path, monkeypatch):
    calls, _ = _fake(monkeypatch, tmp_path)
    assert mod.project_run_python(module='pytest', argv=['tests/', '-k', 'x']) == 0
    argv, kwargs = calls[0]
    assert argv == ['/proj/python', '-u', '-m', 'pytest', 'tests/', '-k', 'x']
    assert kwargs['cwd'] == str(tmp_path)                     # the directory is the project root
    assert kwargs['env'] == {'X': '1'}
    assert kwargs['timeout'] is None                          # 0 means no limit


def test_argv_items_are_coerced_to_strings(tmp_path, monkeypatch):
    calls, _ = _fake(monkeypatch, tmp_path)
    mod.project_run_python(source='print(1)', argv=['x', 2])
    assert calls[0][0][-2:] == ['x', '2']


def test_relative_path_resolves_from_project_root(tmp_path, monkeypatch):
    calls, _ = _fake(monkeypatch, tmp_path)
    mod.project_run_python(path='scripts/x.py')
    assert calls[0][0][2:] == [str(tmp_path / 'scripts/x.py')]


def test_absolute_path_is_kept_whole(tmp_path, monkeypatch):
    calls, _ = _fake(monkeypatch, tmp_path)
    mod.project_run_python(path='/elsewhere/x.py')
    assert calls[0][0][2:] == ['/elsewhere/x.py']


# ————— the wrapper for an asynchronous body —————

def test_async_wrap_indents_body_and_runs_main():
    wrapped = mod._async_wrap('a = 1\nb = 2')
    assert wrapped == ('import asyncio\n\n\nasync def _main():\n    a = 1\n    b = 2'
                       '\n\n\nasyncio.run(_main())\n')


def test_async_wrap_of_empty_body_is_pass():
    assert '    pass' in mod._async_wrap('')


def test_is_async_wraps_the_source_sent_to_python(tmp_path, monkeypatch):
    calls, _ = _fake(monkeypatch, tmp_path)
    mod.project_run_python(source='x = await f()', is_async=True)
    sent = calls[0][0][3]
    assert 'async def _main():\n    x = await f()' in sent
    assert 'asyncio.run(_main())' in sent


def test_without_is_async_source_goes_as_is(tmp_path, monkeypatch):
    calls, _ = _fake(monkeypatch, tmp_path)
    mod.project_run_python(source='x = await f()')           # the flag is not raised — so no wrapping
    assert calls[0][0][2:] == ['-c', 'x = await f()']


# ————— the timeout and the environment —————

def test_timeout_expired_returns_124(tmp_path, monkeypatch, capsys):
    _fake(monkeypatch, tmp_path,
          raises=subprocess.TimeoutExpired(cmd='python', timeout=5))
    assert mod.project_run_python(source='pass', timeout=5) == 124
    assert '5' in capsys.readouterr().err                     # the word about the break goes to stderr


def test_strip_reaches_the_environment(tmp_path, monkeypatch):
    _, strips = _fake(monkeypatch, tmp_path)
    mod.project_run_python(source='pass', strip=('AGENT_*',))
    assert strips == [('AGENT_*',)]


def test_cli_strip_reaches_the_run(tmp_path, monkeypatch):
    """`--strip NAME,PREFIX*` is parsed at the CLI and passed as the tuple `project_env` expects."""
    _, strips = _fake(monkeypatch, tmp_path)
    assert mod.project_run_main(['-c', 'pass', '--strip', 'AGENT_*,FOO']) == 0
    assert strips == [('AGENT_*', 'FOO')]


@pytest.mark.parametrize('argv', [
    ['-c', 'pass', '-a', 'pass'],
    ['-c', 'pass', '-'],
    ['-a', 'pass', '-'],
    ['-m', 'pytest', '-c', 'pass'],
    ['-m', 'pytest', '-a', 'pass'],
    ['-m', 'pytest', '-'],
])
def test_cli_conflicting_sources_are_a_parser_error(argv, capsys):
    """More than one source is argparse's refusal: exit 2 and the reason on stderr."""
    with pytest.raises(SystemExit) as caught:
        mod.project_run_main(argv)
    assert caught.value.code == 2
    assert 'exactly one source' in capsys.readouterr().err


def test_cli_code_keeps_positional_words_as_program_arguments(tmp_path, monkeypatch):
    """`-c code arg` stays one source: the positional word is argv, not a script file."""
    calls, _ = _fake(monkeypatch, tmp_path)
    assert mod.project_run_main(['-c', 'print(1)', 'x', 'y']) == 0
    assert calls[0][0][-2:] == ['x', 'y']


def _fake(monkeypatch, tmp_path, rc=0, raises=None):
    """`subprocess.run`, `config_root_project_root`, `project_python`, `project_env` are stand-ins; the return value is `calls`."""
    calls, strips = [], []

    def run(argv, *args, **kwargs):
        if raises is not None:
            raise raises
        calls.append(([str(item) for item in argv], kwargs))
        return subprocess.CompletedProcess(argv, rc, '', '')

    def project_env(extra=None, strip=()):
        strips.append(strip)
        return {'X': '1'}

    monkeypatch.setattr(mod.subprocess, 'run', run)
    monkeypatch.setattr(mod, 'config_root_project_root', lambda: tmp_path)
    monkeypatch.setattr(mod, 'project_python', lambda: Path('/proj/python'))
    monkeypatch.setattr(mod, 'project_env', project_env)
    return calls, strips
