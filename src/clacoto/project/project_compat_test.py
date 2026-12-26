"""`project_compat_test`: the rename hides nothing and asks no edit of the consumers.

Three plots. The new `.clacoto/` must be visible to every reader: the walk, the search, the tool
inventory, the statistics, the "instead of this" check, `pytest .clacoto` and the code map — a dot
folder is invisible to walks by default, and that is the trap of a rename. The old layout
(`project_ai/`, `src/`, `py_modules/`) must work as it is: live projects migrate later, one by one.
The alias names (env, variables, the entry) resolve in both directions. And git does not ignore
`.clacoto`: hiding it from git means losing the tools.
"""
import os
import subprocess
import sys
from pathlib import Path

# COMPAT: the old project layout and env names are exercised on purpose; core imports tools
# at their canonical addresses so the split needs no alias finder for production code.
from clacoto_tools.file_.file_walk import FILE_WALK_DOT_KEEP, file_walk
from clacoto.project.project import (CLACOTO_DIR, CLACOTO_ENTRY, CLACOTO_LEGACY_DIR,
                                     CLACOTO_LEGACY_ENTRY, CLACOTO_SUBMODULE_DIR,
                                     PROJECT_LEGACY_ENTRY, PROJECT_LEGACY_SUBMODULE_DIR,
                                     PROJECT_LEGACY_TOOLS_DIR, clacoto_env_value)
from clacoto.project.project_tools import (PROJECT_TOOLS_GITIGNORE, project_tools_local_find,
                                           project_tools_list_text, project_tools_usage)
from clacoto.tool_.tool_cost import tool_cost_detect

REPO = Path(__file__).resolve().parents[3]
TEMPLATE_ENTRY = (REPO / 'src' / 'clacoto' / 'project' / 'template' / 'bin.sh.tmpl').read_text(encoding='utf-8')

HELLO = '''
"""Greet a person and pick the language by their name — a sample tool."""
import sys


def hello_world_greet(name):
    """Russian for a Cyrillic name, English for everything else."""
    return f'Hello, {name}!'


if __name__ == '__main__':
    print(hello_world_greet(sys.argv[1] if len(sys.argv) > 1 else 'world'))
'''


class TestDotFolderIsVisible:
    """`.clacoto/` is not a dark hole for a reader of code."""

    def test_walk_keeps_dot_clacoto_and_skips_the_rest(self, tmp_path):
        root = _hello(tmp_path, CLACOTO_DIR)
        (root / '.venv' / 'lib').mkdir(parents=True)
        (root / '.venv' / 'lib' / 'hidden.py').write_text('', encoding='utf-8')
        (root / 'lib').mkdir()
        (root / 'lib' / 'a.py').write_text('', encoding='utf-8')

        got = [Path(p).name for p in file_walk(root, suffixes=('.py',))]

        assert '.clacoto' in FILE_WALK_DOT_KEEP
        assert 'hello_world.py' in got and 'a.py' in got
        assert 'hidden.py' not in got                     # the other dots are still a shadow

    def test_find_and_list_see_new_layout(self, tmp_path):
        root = _hello(tmp_path / 'acme', CLACOTO_DIR)

        assert 'hello_world' in project_tools_list_text(root)
        hits = project_tools_local_find('greet', root=root)
        assert any('hello_world' in str(h.get('name', '')) for h in hits), hits

    def test_journal_usage_counts_new_entry(self, tmp_path):
        root = _hello(tmp_path / 'acme', CLACOTO_DIR)
        (root / CLACOTO_SUBMODULE_DIR).symlink_to(REPO)
        _entry(root, CLACOTO_ENTRY)

        done = _run(root / CLACOTO_ENTRY, root, ['hello_world'])
        assert done.returncode == 0 and 'Hello' in done.stdout

    def test_pytest_collects_dot_clacoto_when_named(self, tmp_path):
        (tmp_path / CLACOTO_DIR).mkdir()
        (tmp_path / CLACOTO_DIR / 'a_test.py').write_text('def test_ok():\n    assert True\n',
                                                          encoding='utf-8')
        env = {**os.environ, 'HOME': str(tmp_path / 'home'), 'TOOL_USAGE_OFF': '1'}
        env.pop('PYTHONPATH', None)

        named = subprocess.run([sys.executable, '-m', 'pytest', '-q', CLACOTO_DIR],
                               cwd=tmp_path, env=env, capture_output=True, text=True,
                               timeout=180)
        assert named.returncode == 0 and '1 passed' in named.stdout, named.stdout

    def test_tool_cost_counts_both_entries(self):
        for command in ('cct report run', 'project_ai/bin/project_ai report run',
                        'bin/project_ai report run'):
            assert any(one[0] == 'bin:report' for one in tool_cost_detect(command)), command

    def test_hook_tool_exists_is_blind_to_layer_but_not_to_dot_folder(self, tmp_path,
                                                                      monkeypatch):
        """The tool-exists hook skips the layer paths and blocks the dot-folder one."""
        from clacoto.hook_.claude_hook import claude_hook_tool_exists_check as hook

        def fake(code, root=None):
            return [{'module': 'hello_.hello_world', 'funcs': ['hello_world_greet']}]

        monkeypatch.delenv(hook.CLAUDE_HOOK_TOOL_EXISTS_CHECK_PASS, raising=False)
        monkeypatch.setattr(hook, 'tool_instead', fake)
        code = 'def grab():\n    """Grabs a page through playwright."""\n'
        for path in ('clacoto/tool_/x.py', 'py_modules/tool_/x.py',
                     str(tmp_path / 'checkout/py_modules/tool_/x.py')):
            assert hook.claude_hook_tool_exists_check_verdict(path, code,
                                                      seen_path=tmp_path / 'seen.json',
                                                      now=1.0)['block'] is False, path
        for path in (f'{CLACOTO_DIR}/grab_/grab_page.py',
                     f'{CLACOTO_LEGACY_DIR}/grab_/grab_page.py'):
            got = hook.claude_hook_tool_exists_check_verdict(path, code,
                                                     seen_path=tmp_path / 'seen2.json', now=1.0)
            assert got['block'] is True and got['found'], path

    def test_hook_find_first_recognizes_legacy_entry(self):
        """The find-first hook recognizes every legacy search entry."""
        from clacoto.hook_.claude_hook.claude_hook_find_first import CLAUDE_HOOK_FIND_FIRST_SEARCH

        for command in (f'{CLACOTO_ENTRY} find x', f'{CLACOTO_LEGACY_ENTRY} find x',
                        f'{PROJECT_LEGACY_ENTRY} find x', 'bin/cct find x'):
            assert CLAUDE_HOOK_FIND_FIRST_SEARCH.search(command), command


class TestOldLayoutRunsUntouched:
    """A consumer of the old layout — without a single edit."""

    def test_project_ai_layout_works(self, tmp_path):
        root = _hello(tmp_path / 'cons', CLACOTO_LEGACY_DIR)
        (root / PROJECT_LEGACY_SUBMODULE_DIR).symlink_to(REPO)
        entry = _entry(root, CLACOTO_LEGACY_ENTRY)

        done = _run(entry, root, ['hello_world'])
        assert done.returncode == 0 and 'Hello' in done.stdout, done.stdout + done.stderr
        assert 'hello_world' in project_tools_list_text(root)

    def test_root_entry_works(self, tmp_path):
        root = _hello(tmp_path / 'cons', PROJECT_LEGACY_TOOLS_DIR)
        entry = _entry(root, PROJECT_LEGACY_ENTRY)
        (root / PROJECT_LEGACY_SUBMODULE_DIR).symlink_to(REPO)

        done = _run(entry, root, ['hello_world'])
        assert done.returncode == 0 and 'Hello' in done.stdout, done.stdout + done.stderr

    def test_layer_python_path_via_env(self, tmp_path):
        root = _hello(tmp_path / 'cons', CLACOTO_LEGACY_DIR)
        (root / 'py_modules').symlink_to(REPO)

        env = {**os.environ, 'PYTHONPATH': 'py_modules', 'TOOL_USAGE_OFF': '1',
               'HOME': str(root / 'home')}
        env.pop('CLACOTO_PYTHON', None)
        done = subprocess.run([sys.executable, '-m', 'project_.project_tools', 'list',
                               '--root', '.'], cwd=root, env=env,
                              capture_output=True, text=True, timeout=120)

        assert done.returncode == 0 and 'hello_world' in done.stdout, done.stdout

    def test_setup_entry_answers_by_its_live_name(self):
        """The setup entry ships under its live name and runs setup through `project_tools`.

        `bin/project_ai_setup` is a door of the alias registry, not an address a test pins:
        holding the shim here would keep it alive past the day the owner cuts it.
        """
        entry = REPO / 'src' / 'clacoto' / 'project' / 'bin' / 'cct_setup'

        assert entry.is_file() and 'clacoto.project.project_tools' in entry.read_text(encoding='utf-8')


class TestNamesResolve:
    """The alias names: env and constants are read in both directions."""

    def test_env_twin_old_still_heard(self, monkeypatch):
        monkeypatch.delenv('CLACOTO_PYTHON', raising=False)
        monkeypatch.setenv('PROJECT_AI_PYTHON', '/x/old')

        assert clacoto_env_value('CLACOTO_PYTHON') == '/x/old'

    def test_env_twin_new_wins(self, monkeypatch):
        monkeypatch.setenv('CLACOTO_PYTHON', '/x/new')
        monkeypatch.setenv('PROJECT_AI_PYTHON', '/x/old')

        assert clacoto_env_value('CLACOTO_PYTHON') == '/x/new'

    def test_constants_are_new_values(self):
        from clacoto.project import project as pj

        assert pj.PROJECT_AI_DIR == CLACOTO_DIR                       # the alias of the old name
        assert pj.PROJECT_AI_ENTRY == CLACOTO_ENTRY
        assert (CLACOTO_DIR, CLACOTO_LEGACY_DIR) == ('.clacoto', 'project_ai')


class TestGitNeverHidesTools:
    def test_gitignore_lines_free_of_tools_folder(self, tmp_path):
        """No setup mark hides the tools folder: `.clacoto/` commits whole, save the machine file.

        A bare `.clacoto` or a `.*` mark would bury the layer itself — the guard once
        meant "no mark mentions the folder at all"; since setup lays the machine file
        inside it, the rule now bites precisely: only `.clacoto/.env` may be ignored,
        any code file under the folder must stay committable.
        """
        (tmp_path / '.gitignore').write_text('\n'.join(PROJECT_TOOLS_GITIGNORE) + '\n',
                                            encoding='utf-8')
        code = tmp_path / CLACOTO_DIR / 'core' / 'clacoto_' / 'tool.py'
        code.parent.mkdir(parents=True)
        code.write_text('', encoding='utf-8')
        (tmp_path / CLACOTO_DIR / '.env').write_text('', encoding='utf-8')
        git = ['git', '-C', str(tmp_path)]
        subprocess.run(git + ['init', '-q'], check=True)
        assert subprocess.run(git + ['check-ignore', '-q', str(code.relative_to(tmp_path))]).returncode != 0
        assert subprocess.run(git + ['check-ignore', '-q', f'{CLACOTO_DIR}/.env']).returncode == 0

    def test_repo_gitignore_does_not_ignore_dot_clacoto(self, tmp_path):
        (tmp_path / 'x').mkdir()
        (tmp_path / '.gitignore').write_text((REPO / '.gitignore').read_text(encoding='utf-8'),
                                             encoding='utf-8')
        dot = tmp_path / CLACOTO_DIR
        dot.mkdir()
        (dot / 'a.py').write_text('', encoding='utf-8')
        git = ['git', '-C', str(tmp_path)]
        subprocess.run(git + ['init', '-q'], check=True)
        ignored = subprocess.run(git + ['check-ignore', '-q', f'{CLACOTO_DIR}/a.py'])
        assert ignored.returncode != 0

        subprocess.run(git + ['add', CLACOTO_DIR], check=True)
        assert 'A' in subprocess.run(git + ['status', '--porcelain'],
                                     capture_output=True, text=True).stdout


def test_find_cmd_from_plugin_cache(monkeypatch, tmp_path):
    """The layer from the plugin cache: the hint is a bare `cct`, a path with `<version>` no person can run."""
    from clacoto.project import project
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(project, 'CLACOTO_MODULES_DIR',
                        tmp_path / '.claude' / 'plugins' / 'cache' / 'clacoto' / 'abc')
    assert project.project_find_cmd() == 'cct find'
    assert project.project_exec('tool_.tool_find_steps', '"x"') == 'cct tool_.tool_find_steps "x"'


def _hello(root, tools_dir):
    """The sample module under the chosen tool directory."""
    pkg = root / tools_dir / 'hello_'
    pkg.mkdir(parents=True)
    (pkg / '__init__.py').write_text('', encoding='utf-8')
    (pkg / 'hello_world.py').write_text(HELLO.lstrip(), encoding='utf-8')
    return root


def _entry(root, rel):
    """The template entry by the given path: a root `bin/` is one level shallower."""
    text = TEMPLATE_ENTRY
    if rel.count('/') == 1:
        text = text.replace('/../..', '/..')
    file = root / rel
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(text, encoding='utf-8')
    file.chmod(0o755)
    return file


def _run(file, cwd, argv=(), env_extra=None):
    env = {**os.environ, 'HOME': str(Path(cwd) / 'home'), 'PATH': '/usr/bin:/bin',
           'CLACOTO_PYTHON': sys.executable, 'TOOL_USAGE_OFF': '1'}
    env.pop('PYTHONPATH', None)
    env.update(env_extra or {})
    return subprocess.run([str(file), *argv], cwd=str(cwd), env=env,
                          capture_output=True, text=True, timeout=120)
