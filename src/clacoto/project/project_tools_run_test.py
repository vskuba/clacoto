from clacoto.project.project_tools import project_tools_run
from clacoto.tool_.tool_run import TOOL_RUN_CRASH


def module(tmp_path, monkeypatch, body):
    """A file of its own for each case: bodies equal in size within one second share a .pyc."""
    pkg = tmp_path / 'zz_'
    pkg.mkdir(exist_ok=True)
    name = f'zz_mod{len(list(pkg.glob("zz_mod*.py")))}'
    (pkg / f'{name}.py').write_text(body)
    monkeypatch.syspath_prepend(str(tmp_path))
    return f'zz_.{name}'


def capture(monkeypatch):
    """The journal writer as a list of (kind, project, fields) — no real journal file."""
    calls = []

    def log(kind, project, path='', **fields):
        calls.append((kind, project, fields))
        return True

    monkeypatch.setattr('clacoto.tool_.tool_usage.tool_usage_log', log)
    return calls


def test_crash_run_writes_the_error_into_the_journal(tmp_path, monkeypatch, capsys):
    """A 70 run writes `error` with the exception's class, masked text and own frame."""
    calls = capture(monkeypatch)
    name = module(tmp_path, monkeypatch,
                  'raise ValueError("bad token=abc123 thing")\n')
    assert project_tools_run(name, [], 'demo') == TOOL_RUN_CRASH
    assert len(calls) == 1
    kind, project, fields = calls[0]
    assert (kind, project, fields['name'], fields['rc']) == ('run', 'demo', name, TOOL_RUN_CRASH)
    error = fields['error']
    assert error['type'] == 'ValueError'
    assert error['text'] == 'bad token=*** thing'
    assert error['where'].endswith(f'{name.rsplit(".", 1)[-1]}.py:1')
    assert str(tmp_path) not in error['where']
    # The terminal is untouched by the journaling: the traceback still prints.
    assert 'Traceback' in capsys.readouterr().err


def test_success_and_refusal_runs_write_no_error(tmp_path, monkeypatch):
    """A normal run and an ordinary non-zero exit get no `error` field at all."""
    calls = capture(monkeypatch)
    assert project_tools_run(module(tmp_path, monkeypatch, 'print("ok")\n'), [], 'demo') == 0
    assert project_tools_run(
        module(tmp_path, monkeypatch, 'raise SystemExit(1)\n'), [], 'demo') == 1
    assert len(calls) == 2
    assert 'error' not in calls[0][2] and 'error' not in calls[1][2]


def test_crash_without_a_kept_error_still_logs(tmp_path, monkeypatch):
    """If the runner kept no error, the run still logs — just without the field."""
    import clacoto.tool_.tool_run as tr
    monkeypatch.setattr(tr, 'tool_run_last_error', lambda: (_ for _ in ()).throw(RuntimeError('lost')))
    calls = capture(monkeypatch)
    assert project_tools_run(module(tmp_path, monkeypatch, 'raise KeyError("boom")\n'),
                             [], 'demo') == TOOL_RUN_CRASH
    assert len(calls) == 1 and 'error' not in calls[0][2]
