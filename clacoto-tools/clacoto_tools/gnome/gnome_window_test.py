"""`gnome_window` tests: the gdbus command build, the verdict, the window list parsing and the CLI — offline.

There is no live GNOME here: `subprocess.run` is faked, the `gdbus` binary is not launched.
What is checked is what the module decides itself — the command arguments (the address, the path, the interface,
the method), reading the verdict `(true,)` and the JSON string with double escaping, the graceful
degradation when gdbus is absent or hangs, and the CLI exit codes.
"""
import json
import runpy
import subprocess
import sys

import pytest

import clacoto_tools.gnome.gnome_window as gw


# ————— the command build —————

def test_activate_passes_full_address_and_both_arguments(monkeypatch):
    """`Activate` — the address, the path, the interface and both arguments as is; an empty class is passed too."""
    fake = _fake_run('(false,)')
    monkeypatch.setattr(subprocess, 'run', fake)

    assert gw.gnome_window_activate('Term', 'gnome-terminal') is False

    [(argv, capture_output, text, timeout)] = fake.calls
    assert argv == ['gdbus', 'call', '--session', '--dest', gw.GNOME_WINDOW_DEST,
                    '--object-path', gw.GNOME_WINDOW_PATH, '--method',
                    gw.GNOME_WINDOW_IFACE + '.Activate', 'Term', 'gnome-terminal']
    assert capture_output and text and timeout == 5


def test_activate_passes_empty_wmclass_when_class_omitted(monkeypatch):
    """The class not named — an empty string goes on the bus, not a missing argument: otherwise the signature would not match."""
    fake = _fake_run('(true,)')
    monkeypatch.setattr(subprocess, 'run', fake)

    assert gw.gnome_window_activate('Term') is True

    [(argv, *_)] = fake.calls
    assert argv[-2:] == ['Term', '']


def test_list_calls_method_without_arguments(monkeypatch):
    """`List` is called by the full interface name and without its own arguments after the method."""
    fake = _fake_run(_gdbus_json([]))
    monkeypatch.setattr(subprocess, 'run', fake)

    assert gw.gnome_window_list() == []

    [(argv, *_)] = fake.calls
    assert argv == ['gdbus', 'call', '--session', '--dest', gw.GNOME_WINDOW_DEST,
                    '--object-path', gw.GNOME_WINDOW_PATH, '--method',
                    gw.GNOME_WINDOW_IFACE + '.List']


# ————— the activate verdict —————

@pytest.mark.parametrize('canned, expected', [
    ('(true,)', True),
    ('(true,)\n', True),       # gdbus prints the answer with a newline
    ('(false,)', False),
    ('', False),               # no extension — an empty answer
    ('(true)', False),         # not the promised verdict format
    ('()', False),
])
def test_activate_reads_gdbus_verdict(monkeypatch, canned, expected):
    """Raised — only exactly `(true,)`; everything else, including junk and emptiness, — False."""
    monkeypatch.setattr(subprocess, 'run', _fake_run(canned))
    assert gw.gnome_window_activate('anything') is expected


# ————— gdbus did not answer —————

def test_missing_gdbus_binary_degrades_quietly(monkeypatch):
    """No `gdbus` binary in PATH (OSError) — without an exception: False and an empty list."""
    def fail(*args, **kwargs):
        raise OSError(2, 'No such file or directory')

    monkeypatch.setattr(subprocess, 'run', fail)
    assert gw.gnome_window_activate('Term') is False
    assert gw.gnome_window_list() == []


def test_gdbus_timeout_degrades_quietly(monkeypatch):
    """The five-second protection against a bus hang: TimeoutExpired — again just an empty answer."""
    def fail(*args, **kwargs):
        raise subprocess.TimeoutExpired(args[0], 5)

    monkeypatch.setattr(subprocess, 'run', fail)
    assert gw.gnome_window_activate('Term') is False
    assert gw.gnome_window_list() == []


# ————— the window list parsing —————

def test_list_parses_window_rows(monkeypatch):
    """The `List` answer — a JSON string: the rows become a list of dicts, the order is kept."""
    windows = [{'title': 'Terminal', 'wmclass': 'gnome-terminal'},
               {'title': 'Firefox', 'wmclass': 'firefox'}]
    monkeypatch.setattr(subprocess, 'run', _fake_run(_gdbus_json(windows)))
    assert gw.gnome_window_list() == windows


def test_list_keeps_non_ascii_titles(monkeypatch):
    """gdbus prints non-ASCII as raw UTF-8: the unicode_escape→latin-1 detour must return the title as it was."""
    windows = [{'title': 'Café — Münster ☃', 'wmclass': 'firefox'}]
    monkeypatch.setattr(subprocess, 'run', _fake_run(_gdbus_json(windows)))
    assert gw.gnome_window_list() == windows


def test_list_unescapes_quotes_and_backslashes(monkeypatch):
    """The escaping is two-layered (a gdbus string over JSON): the slashes and quotes in the title must not be distorted."""
    title = "C:\\dev\\src it's \"ok\""
    monkeypatch.setattr(subprocess, 'run', _fake_run(_gdbus_json([{'title': title, 'wmclass': 'x'}])))
    assert gw.gnome_window_list() == [{'title': title, 'wmclass': 'x'}]


@pytest.mark.parametrize('canned', [
    '',                                # no extension
    'Error: GDBus.Error: no such interface',
    "([('Firefox', 'firefox')],)",      # not a string, but a tuple of pairs — not the promised format
    "('',)",                            # an empty string instead of JSON
])
def test_list_empty_on_unexpected_answer(monkeypatch, canned):
    """Everything that does not start with a quoted JSON string — an empty list, without an exception."""
    monkeypatch.setattr(subprocess, 'run', _fake_run(canned))
    assert gw.gnome_window_list() == []


def test_list_empty_on_broken_json(monkeypatch):
    """Formally a string, but broken JSON inside — empty, not a traceback."""
    monkeypatch.setattr(subprocess, 'run', _fake_run("('[{\"title\": broken',)"))
    assert gw.gnome_window_list() == []


# ————— the CLI —————

def test_cli_without_arguments_prints_manual_and_exits_2(monkeypatch, capsys):
    """Without arguments the CLI prints the docstring manual and exits with code 2."""
    monkeypatch.setattr(sys, 'argv', ['gnome_window'])
    with pytest.raises(SystemExit) as raised:
        _run_cli()
    assert raised.value.code == 2
    assert 'clacoto_tools.gnome.gnome_window activate' in capsys.readouterr().out


def test_cli_list_prints_aligned_columns(monkeypatch, capsys):
    """`list` prints the class in a fixed-width column, then the title."""
    monkeypatch.setattr(subprocess, 'run',
                        _fake_run(_gdbus_json([{'title': 'Firefox', 'wmclass': 'firefox'}])))
    monkeypatch.setattr(sys, 'argv', ['gnome_window', 'list'])
    _run_cli()
    assert 'firefox'.ljust(28) + ' Firefox' in capsys.readouterr().out.splitlines()


@pytest.mark.parametrize('canned, code', [('(true,)', 0), ('(false,)', 1)])
def test_cli_activate_exits_by_verdict(monkeypatch, canned, code):
    """`activate`: the window raised — code 0, not found — code 1."""
    monkeypatch.setattr(subprocess, 'run', _fake_run(canned))
    monkeypatch.setattr(sys, 'argv', ['gnome_window', 'activate', 'Term', 'gnome-terminal'])
    with pytest.raises(SystemExit) as raised:
        _run_cli()
    assert raised.value.code == code


# ————— the fakes —————


def _run_cli():
    """Run the module as `__main__` with a fresh copy: temporarily drop the cache entry from sys.modules."""
    saved = sys.modules.pop('clacoto_tools.gnome.gnome_window', None)
    try:
        return runpy.run_module('clacoto_tools.gnome.gnome_window', run_name='__main__', alter_sys=True)
    finally:
        sys.modules.pop('clacoto_tools.gnome.gnome_window', None)
        if saved is not None:
            sys.modules['clacoto_tools.gnome.gnome_window'] = saved


def _fake_run(canned=''):
    """A fake of `subprocess.run`: writes the calls into `calls` and gives `canned` as stdout."""
    calls = []

    def run(args, **kwargs):
        calls.append((args, kwargs.get('capture_output'), kwargs.get('text'), kwargs.get('timeout')))
        return subprocess.CompletedProcess(args, 0, stdout=canned, stderr='')

    run.calls = calls
    return run


def _gdbus_json(value) -> str:
    """How `gdbus call` prints a string from a `(s)` method: JSON in quotes, `\\` and `'` escaped, a newline at the end."""
    body = json.dumps(value, ensure_ascii=False)
    body = body.replace('\\', '\\\\').replace("'", "\\'")
    return f"('{body}',)\n"