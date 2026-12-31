"""tool_usage_bash_test: which Bash commands count as tool runs, and how the journal records them."""
import json
from pathlib import Path

import pytest

from clacoto.tool_ import tool_usage_bash
from clacoto.tool_.tool_usage_bash import tool_usage_bash_log, tool_usage_bash_runs

ROOT = Path(tool_usage_bash.__file__).resolve().parents[3]


def test_module_cli_of_shared_layer_is_a_run():
    """`python -m` of a layer module is a run of the layer tool, named with its `clacoto.` prefix."""
    runs = tool_usage_bash_runs('cd x && PYTHONPATH=clacoto python3 -m code_.code_import a.py', [ROOT])
    assert _keys(runs) == [('clacoto.code_.code_import', '', 'cli')]
    assert runs[0]['project'] == 'clacoto'


def test_imports_in_heredoc_give_module_and_functions():
    """Imports inside a heredoc script are runs too: the module, and each imported function of it."""
    command = ("cd /p && .venv/bin/python - <<EOF\n"
               "from web_.web_shot import web_shot_capture, web_shot_serve as serve\n"
               "import json\nfrom PIL import Image\nEOF")
    assert _keys(tool_usage_bash_runs(command, [ROOT])) == [
        ('clacoto_tools.web_.web_shot', 'web_shot_capture', 'import'), ('clacoto_tools.web_.web_shot', 'web_shot_serve', 'import')]


def test_stdlib_pytest_and_unknown_modules_are_not_tools():
    command = 'python -m pytest -q && python -m json.tool x && python -m no_such_.thing'
    assert tool_usage_bash_runs(command, [ROOT]) == []


def test_bin_app_and_find_are_skipped_they_log_themselves():
    command = 'bin/app db_query prod x "SELECT 1"; python -m tool_.tool_find "something"'
    assert tool_usage_bash_runs(command, [ROOT]) == []


def test_bin_entry_line_is_skipped_it_logs_itself(tmp_path):
    """A line with an entry point is out of the count whole: the dispatcher writes the journal
    itself, with rc. The entries: the former `bin/project_ai`, `.clacoto/bin/cct` and the current `cct`.
    """
    for entry in ('bin/project_ai', '.clacoto/bin/cct', 'cct'):
        proj = tmp_path / 'proj'
        (proj / entry).parent.mkdir(parents=True, exist_ok=True)
        (proj / entry).write_text('#!/usr/bin/env bash\n'
                                  'exec python3 -m project_.project_tools --root . "$@"\n')
        (proj / 'src' / 'db_').mkdir(parents=True, exist_ok=True)
        (proj / 'src' / 'db_' / 'db_query.py').write_text('')
        command = (f'cd {proj} && {entry} db_query prod && '
                   'PYTHONPATH=src python -m db_.db_query x')

        assert tool_usage_bash_runs(command, [ROOT]) == [], entry


def test_project_src_module_gets_project_name(tmp_path):
    (tmp_path / 'proj' / 'src' / 'db_').mkdir(parents=True)
    (tmp_path / 'proj' / 'src' / 'db_' / 'db_query.py').write_text('')
    runs = tool_usage_bash_runs(f'cd {tmp_path}/proj && PYTHONPATH=src python -m db_.db_query', [ROOT])
    assert [(run['name'], run['project']) for run in runs] == [('db_.db_query', 'proj')]


def test_console_script_from_a_venv_names_its_project(tmp_path, monkeypatch):
    venv_bin = tmp_path / 'board-tools' / '.venv' / 'bin'
    venv_bin.mkdir(parents=True)
    script = venv_bin / 'board-cli'
    script.write_text(f'#!{venv_bin}/python3\nfrom src.board.board_cli import main\n')
    monkeypatch.setattr(tool_usage_bash.shutil, 'which', lambda word: str(script) if word == 'board-cli' else None)
    runs = tool_usage_bash_runs('board-cli new /tmp "x" --ask "y" --wait | tail -3', [ROOT])
    assert [(run['name'], run['project'], run['via']) for run in runs] == [('board-cli', 'board-tools', 'script')]


def test_posix_sh_console_relay_in_a_venv_is_recorded_too(tmp_path, monkeypatch):
    """Data bug 4: a plugin install that replaces its venv console script with a `#!/bin/sh`
    relay (the 16.12 `toy-board` → the installed plugin's bin) is still the same tool: the
    python-shebang-only rule stopped seeing it and the board runs left the journal silently."""
    venv_bin = tmp_path / 'shell-entry' / '.venv' / 'bin'
    venv_bin.mkdir(parents=True)
    script = venv_bin / 'toy-board'
    script.write_text('#!/bin/sh\nP=$(python3 -c "import json")\nexec "$P/bin/toy-board" "$@"\n')
    monkeypatch.setattr(tool_usage_bash.shutil, 'which',
                        lambda word: str(script) if word == 'toy-board' else None)
    runs = tool_usage_bash_runs('toy-board wait card-7 --timeout 600', [ROOT])
    assert [(run['name'], run['project'], run['via']) for run in runs] == [
        ('toy-board', 'shell-entry', 'script')]


def test_declared_plugin_console_script_is_a_plugin_run(monkeypatch):
    """Data bug (20.12): a plugin CLI installed outside every venv — the machine resolver copy
    in `~/.local/bin` — left the journal entirely: no `.venv` in the path for the script rule,
    and the hook's PATH is not the human's, so `which` missed it too. The declaration at the
    extension point (the registration's/sidecar's `console_scripts`) names the owner: the call
    is a tool run of the plugin, with the plugin as the run's project."""
    monkeypatch.setattr(tool_usage_bash, '_tool_usage_bash_declared',
                        lambda: {'toy-board': 'toy-plugin'})
    runs = tool_usage_bash_runs('toy-board wait card-7 --timeout 600', [ROOT])
    assert [(run['name'], run['project'], run['via']) for run in runs] == [
        ('toy-board', 'toy-plugin', 'script')]


def test_declared_console_name_in_a_pipe_is_a_run_once(monkeypatch):
    """Each pipeline segment's command is seen; the same name twice in one command is one run."""
    monkeypatch.setattr(tool_usage_bash, '_tool_usage_bash_declared',
                        lambda: {'toy-board': 'toy-plugin'})
    runs = tool_usage_bash_runs('toy-board new card "x" | toy-board wait --last | tail -3', [ROOT])
    assert [(run['name'], run['project'], run['via']) for run in runs] == [
        ('toy-board', 'toy-plugin', 'script')]


def test_declared_console_script_called_by_full_path_is_a_plugin_run(tmp_path, monkeypatch):
    """The resolver entry is often called by its full path (the `~/.local/bin` rule of the
    owner's notes): the basename is declared and a runnable file stands there — the plugin's run."""
    monkeypatch.setattr(tool_usage_bash, '_tool_usage_bash_declared',
                        lambda: {'toy-board': 'toy-plugin'})
    entry = tmp_path / 'local' / 'bin' / 'toy-board'
    entry.parent.mkdir(parents=True)
    entry.write_text('#!/bin/sh\necho hi\n')
    entry.chmod(0o755)
    runs = tool_usage_bash_runs(f'{entry} wait card-7', [ROOT])
    assert [(run['name'], run['project'], run['via']) for run in runs] == [
        ('toy-board', 'toy-plugin', 'script')]


def test_undeclared_command_with_a_similar_name_is_not_a_plugin_run(tmp_path, monkeypatch):
    """The seam matches names, not prefixes: a neighbouring script stays invisible to it."""
    monkeypatch.setattr(tool_usage_bash, '_tool_usage_bash_declared',
                        lambda: {'toy-board': 'toy-plugin'})
    other = tmp_path / 'toy-board.extra'
    other.write_text('#!/bin/sh\necho hi\n')
    other.chmod(0o755)
    assert tool_usage_bash_runs(f'{other} wait', [ROOT]) == []
    assert tool_usage_bash_runs('toy-board-clone wait', [ROOT]) == []


def test_declared_name_beats_the_venv_rule_for_the_plugin(tmp_path, monkeypatch):
    """Where both rules could answer — a declared name that also stands in a venv — the
    declaration wins: the owner is the plugin that declared it, and the run counts once."""
    monkeypatch.setattr(tool_usage_bash, '_tool_usage_bash_declared',
                        lambda: {'toy-board': 'toy-plugin'})
    venv_bin = tmp_path / 'other-tools' / '.venv' / 'bin'
    venv_bin.mkdir(parents=True)
    script = venv_bin / 'toy-board'
    script.write_text(f'#!{venv_bin}/python3\nfrom src.toy.toy_board import main\n')
    monkeypatch.setattr(tool_usage_bash.shutil, 'which',
                        lambda word: str(script) if word == 'toy-board' else None)
    runs = tool_usage_bash_runs('toy-board wait card-7', [ROOT])
    assert [(run['name'], run['project'], run['via']) for run in runs] == [
        ('toy-board', 'toy-plugin', 'script')]


def test_venv_bin_sh_that_launches_nothing_is_not_a_run(tmp_path, monkeypatch):
    """An ordinary shell helper in a venv bin (no python, no exec) names no console tool."""
    venv_bin = tmp_path / 'tools' / '.venv' / 'bin'
    venv_bin.mkdir(parents=True)
    script = venv_bin / 'echoer'
    script.write_text('#!/bin/sh\necho hi\n')
    monkeypatch.setattr(tool_usage_bash.shutil, 'which',
                        lambda word: str(script) if word == 'echoer' else None)
    assert tool_usage_bash_runs('echoer x', [ROOT]) == []


def test_heredoc_written_to_a_file_is_not_a_run():
    """`cat > x.py <<EOF … from code_.code_import import …` — writing a file, not a run."""
    command = "cat > t_test.py <<'EOF'\nfrom code_.code_import import code_import\nEOF\npython -m pytest -q"
    assert tool_usage_bash_runs(command, [ROOT]) == []


def test_from_package_import_module_names_the_module():
    """`from <package> import <module>` names the module itself, not the package."""
    command = "python3 - <<EOF\nfrom claude_.session import claude_session_transcript as transcript\nEOF"
    assert _keys(tool_usage_bash_runs(command, [ROOT])) == [
        ('clacoto.claude_.session.claude_session_transcript', '', 'import')]


def test_same_tool_twice_in_one_command_counts_once():
    command = 'python -m code_.code_import a.py; python -m code_.code_import b.py'
    assert len(tool_usage_bash_runs(command, [ROOT])) == 1


def test_service_modules_of_search_are_not_runs():
    """Service modules of search and diagnostics are not runs on the writing side either: only
    a foreign module stays in the journal (the hook skips `tool_.tool_find` anyway — it writes itself)."""
    command = ('python -m tool_.tool_find "something" && python -m tool_.recipe.tool_recipe_store && '
               'python -m web_.web_shot a.png')
    assert _keys(tool_usage_bash_runs(command, [ROOT])) == [('clacoto_tools.web_.web_shot', '', 'cli')]


def test_log_writes_runs_with_session_of_the_hook(tmp_path, monkeypatch):
    monkeypatch.delenv('TOOL_USAGE_OFF', raising=False)
    journal = tmp_path / 'usage.jsonl'
    data = {'session_id': 's-1', 'cwd': str(tmp_path), 'tool_name': 'Bash',
            'tool_input': {'command': 'python -m code_.code_import a.py'}}
    assert tool_usage_bash_log(data, path=str(journal)) == 1
    event = json.loads(journal.read_text())
    assert (event['kind'], event['name'], event['session'], event['via']) == ('run', 'clacoto.code_.code_import', 's-1', 'cli')
    assert 'command' not in event and 'a.py' not in journal.read_text()   # no arguments in the journal


def test_log_records_a_declared_plugin_console_run(tmp_path, monkeypatch):
    """A board call from Bash becomes a journal run named for the CLI, owned by the plugin —
    the event the stats count under Plugin tools (the 20.12 gap: hundreds a day, zero records)."""
    monkeypatch.delenv('TOOL_USAGE_OFF', raising=False)
    monkeypatch.setattr(tool_usage_bash, '_tool_usage_bash_declared',
                        lambda: {'toy-board': 'toy-plugin'})
    journal = tmp_path / 'usage.jsonl'
    data = {'session_id': 's-1', 'cwd': str(tmp_path), 'tool_name': 'Bash',
            'tool_input': {'command': 'toy-board wait card-7 --timeout 600'}}
    assert tool_usage_bash_log(data, path=str(journal)) == 1
    event = json.loads(journal.read_text())
    assert (event['kind'], event['name'], event['project'], event['via'], event['src']) == (
        'run', 'toy-board', 'toy-plugin', 'script', 'bash')
    assert 'card-7' not in journal.read_text()                    # no arguments in the journal


def test_worktree_runs_count_for_its_project(tmp_path):
    """A run from `<project>/.claude/worktrees/<copy>` — the owner's project, not the copy's name."""
    from clacoto.tool_.tool_usage_bash import tool_usage_bash_owner
    copy = tmp_path / 'acme-service-ai' / '.claude' / 'worktrees' / 'retro-integration'
    assert tool_usage_bash_owner(copy) == 'acme-service-ai'
    assert tool_usage_bash_owner(copy / 'src') == 'acme-service-ai'
    assert tool_usage_bash_owner(tmp_path / 'acme-service-ai') == 'acme-service-ai'


def test_shared_root_is_the_layer_root_not_the_floors_above():
    from clacoto_tools.config_.config_root import config_root_layer_up
    root = tool_usage_bash.TOOL_USAGE_BASH_SHARED
    assert root == Path(tool_usage_bash.__file__).resolve().parents[
        config_root_layer_up(tool_usage_bash.__file__)]
    assert (root / 'src' / 'clacoto').is_dir() or (root / 'tool_').is_dir()


def test_wheel_package_root_is_recognized_as_the_shared_layer(tmp_path, monkeypatch):
    """In a wheel the shared root is the package directory; it is still recognized as `clacoto`."""
    pkg = tmp_path / 'venv' / 'lib' / 'python3.12' / 'site-packages' / 'clacoto'
    (pkg / 'tool_').mkdir(parents=True)
    monkeypatch.setattr(tool_usage_bash, 'TOOL_USAGE_BASH_SHARED', pkg)
    bases = tool_usage_bash._tool_usage_bash_bases([pkg], [])
    assert (pkg.resolve(), 'clacoto') in bases


def test_detached_the_child_takes_the_line(monkeypatch):
    """The parent answers before the journal is written — the line became the child's errand.

    Search: detached recording fork journal child, record off the turn
    """
    forked, written = [4242], []

    monkeypatch.delenv('PYTEST_CURRENT_TEST', raising=False)
    monkeypatch.delenv('CLACOTO_TOOL_USAGE_DETACH', raising=False)
    monkeypatch.setattr(tool_usage_bash.os, 'fork', lambda: forked.pop(0))      # a pid: no real child
    monkeypatch.setattr(tool_usage_bash, 'tool_usage_bash_log', lambda event, path='': written.append(event))

    assert tool_usage_bash.tool_usage_bash_detached({'tool_input': {'command': 'ls'}}) is True
    assert not written                                # the parent never reached the journal


def test_detached_the_valve_keeps_the_line_here(monkeypatch):
    """`CLACOTO_TOOL_USAGE_DETACH=0` — the old order: no child is asked, no fork is attempted."""
    monkeypatch.delenv('PYTEST_CURRENT_TEST', raising=False)
    monkeypatch.setenv('CLACOTO_TOOL_USAGE_DETACH', '0')
    monkeypatch.setattr(tool_usage_bash.os, 'fork',
                        lambda: (_ for _ in ()).throw(AssertionError('forked with the valve off')))

    assert tool_usage_bash.tool_usage_bash_detached({'tool_input': {'command': 'ls'}}) is False


def test_detached_under_pytest_never_forks():
    """The tests assert on the journal the call itself wrote — under pytest the child stays asleep."""
    assert tool_usage_bash.tool_usage_bash_detached({'tool_input': {'command': 'ls'}}) is False


def test_detached_a_machine_without_fork_records_here(monkeypatch):
    """A refused fork is not a lost record — the caller is told to write it the slow way."""
    monkeypatch.delenv('PYTEST_CURRENT_TEST', raising=False)
    monkeypatch.setattr(tool_usage_bash.os, 'fork',
                        lambda: (_ for _ in ()).throw(OSError('no children here')))

    assert tool_usage_bash.tool_usage_bash_detached({'tool_input': {'command': 'ls'}}) is False


def test_bash_candidates_put_workdir_before_the_session_cwd():
    """A card host's payload `cwd` is its sandbox root, not the call's project: the call's own
    directory (`tool_input.workdir`, then a `cd` target) comes first, the header `cwd` last."""
    from clacoto.tool_.tool_usage_bash import tool_usage_bash_candidates, tool_usage_bash_cwd
    data = {'cwd': '/home/sandbox-root', 'tool_input': {
        'command': 'cd /project/sub && python -m x_.x_y', 'workdir': '/project'}}
    assert tool_usage_bash_candidates(data) == ['/project', '/project/sub', '/home/sandbox-root']
    assert tool_usage_bash_cwd(data) == '/project'
    assert tool_usage_bash_cwd({'cwd': '/home/sandbox-root',
                                'tool_input': {'command': 'cd /project && python -m x_.x_y'}}) == '/project'
    assert tool_usage_bash_cwd({'cwd': '/home/sandbox-root',
                                'tool_input': {'command': 'cd relative && python -m x_.x_y'}}) == '/home/sandbox-root'
    assert tool_usage_bash_cwd({}) == ''


def test_log_records_the_workdir_of_the_call_not_the_header_cwd(tmp_path, monkeypatch):
    """A run from a card in a project worktree is journaled with that worktree as `cwd`, so the
    stats attribute it to the project — the header `cwd` (a sandbox root) would drop it."""
    from clacoto.tool_.tool_usage_bash import tool_usage_bash_log
    monkeypatch.delenv('TOOL_USAGE_OFF', raising=False)
    journal = tmp_path / 'usage.jsonl'
    data = {'session_id': 'continuous-1', 'cwd': '/home/sandbox-root', 'tool_name': 'bash',
            'tool_input': {'command': 'python -m code_.code_import a.py',
                           'workdir': str(ROOT)}}
    assert tool_usage_bash_log(data, path=str(journal)) == 1
    event = json.loads(journal.read_text())
    assert event['cwd'] == str(ROOT) and event['session'] == 'continuous-1'


@pytest.fixture(autouse=True)
def _no_installed_plugins_in_the_parser(monkeypatch):
    """The machine's installed plugins must not leak into the parser tests: the seam answers empty.

    Search: bash run tests isolation, declared console names fixture
    """
    monkeypatch.setattr(tool_usage_bash, '_tool_usage_bash_declared', lambda: {})


def _keys(runs):
    return sorted((run['name'], run.get('func', ''), run['via']) for run in runs)
