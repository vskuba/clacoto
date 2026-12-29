"""`project_setup_test`: the readiness checklist of `setup` — scaffold, bin drift, keys, hooks, JSON.

The project is a stand-in, as in `project_tools_test`: a temporary root with `.clacoto/` and a
symlink `clacoto` to this repository; the bash entry point is checked by a separate subprocess on
a real git-submodule (file://) — only there does `src/clacoto/project/bin/cct_setup` see the project root the
way a bare project sees it. The run journal is off: checks must not print searches into the
machine's home directory. The git repositories the cases need come from session-scoped templates
prepared once per worker — a case copies a prepared repo instead of running `git init`. The two
real-submodule entries carry the `e2e` marker: land's runs deselect them (the budget plan adds
`-m "not e2e"` — see `tests_budget`); every other full run pays for them.
"""
import json
import os
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from clacoto.project import project_setup
from clacoto.project.project_doctor import project_doctor_run
from clacoto.project.project_setup import (PROJECT_SETUP_HOOKS,
                                           _project_setup_interpreter,
                                           _project_setup_interpreter_probe,
                                           project_setup_checks, project_setup_claude_hooks,
                                           project_setup_main, project_setup_settings_write)
from clacoto.project.project_tools import PROJECT_TOOLS_ENV_FILE, PROJECT_TOOLS_FIND_FILE

REPO = Path(__file__).resolve().parents[3]

# The argument of the write hooks since M3 — the target that replaced the `pre-write` group.
PRE_WRITE = 'PreToolUse:Write|Edit|MultiEdit|NotebookEdit'


def test_setup_on_bare_project_builds_and_reports(tmp_path, monkeypatch):
    """What a first `setup` on a bare project catches: the scaffold it deploys, the hooks it did
    not register, and the machine-wide `cct` link it lays down in HOME.
    """
    root = _project(tmp_path)
    entry = _home_link_layer(tmp_path, monkeypatch)         # the link points here, not at the suite's checkout
    code, text = _capture(root)
    assert text.startswith(f'+ {PROJECT_TOOLS_FIND_FILE}')   # the scaffold is deployed and shown
    assert '✅ search by words' in text
    # the required hooks are not registered yet — there is something to fix, rc is non-zero:
    assert code == 1 and '❌ hook: the write hooks' in text
    # the entry point is not put into the project — it is a link in HOME, and `.clacoto/bin/` is gone:
    link = Path(os.environ['HOME']) / '.local' / 'bin' / 'cct'
    assert link.is_symlink() and link.resolve() == entry.resolve() and '✅ cct' in text
    assert not (root / '.clacoto' / 'bin').exists()


def test_setup_is_idempotent(tmp_path):
    """What a second `setup` catches: nothing re-deployed, the files reported once, the hooks still pending."""
    root = _project(tmp_path)
    _capture(root)
    code, text = _capture(root)
    assert '+ ' not in text and text.count(f'= {PROJECT_TOOLS_FIND_FILE}') == 1   # the second time only '='
    assert (root / '.clacoto' / 'tools' / 'hello_' / 'hello_world.py').is_file()   # our own is in place
    assert code == 1                                                    # the hooks are still pending


def test_cct_link_drift_fails_and_force_bin_fixes_it(tmp_path, monkeypatch):
    """What a drifted machine-wide `cct` catches: the check fails a link that points elsewhere,
    `--force-bin` lays it back on the plugin's entry point, and the project itself is not touched.
    """
    root = _project(tmp_path)
    entry = _home_link_layer(tmp_path, monkeypatch)
    _capture(root)
    link = Path(os.environ['HOME']) / '.local' / 'bin' / 'cct'
    assert link.is_symlink() and link.resolve() == entry.resolve()   # setup laid the link down
    other = tmp_path / 'elsewhere/bin/cct'
    other.parent.mkdir(parents=True)
    other.write_text('#!/bin/sh\n', encoding='utf-8')
    link.unlink()
    link.symlink_to(other)                            # the drift: another checkout, or none of ours
    rows = {row['name']: row for row in _rows(root)}
    assert rows['cct']['ok'] is False and 'different' in rows['cct']['detail']
    code, text = _capture(root, ['--force-bin'])
    assert link.resolve() == entry.resolve() and '✅ cct' in text      # the repair found its own target
    # the fix touched only the symlink: the project's example was not overwritten
    assert (root / '.env.example').is_file()


def test_home_link_guard_names_the_risky_checkouts(monkeypatch):
    """A session worktree and a temp checkout are refused by name; the checkout that stays is silent."""
    monkeypatch.delenv(project_setup.PROJECT_SETUP_HOME_LINK_ALLOW, raising=False)
    say = project_setup._project_setup_home_link_risk
    assert say('/home/person/projects/clacoto/bin/cct') == ''
    assert 'session worktree' in say('/home/person/projects/app/.claude/worktrees/s-7/bin/cct')
    assert 'session worktree' in say('/home/person/.claude/worktrees/s-7/bin/cct')
    assert 'temporary directory' in say('/tmp/one_off/bin/cct')
    assert say('') == ''
    monkeypatch.setenv(project_setup.PROJECT_SETUP_HOME_LINK_ALLOW, '1')   # the caller built it itself
    assert say('/tmp/one_off/bin/cct') == ''


def test_home_link_guard_refuses_a_worktree_entry_point(tmp_path, monkeypatch):
    """Warn and skip: a candidate that dies with the session never becomes the machine-wide link."""
    home = tmp_path / 'home'
    monkeypatch.setenv('HOME', str(home))
    monkeypatch.delenv(project_setup.PROJECT_SETUP_HOME_LINK_ALLOW, raising=False)
    worktree = tmp_path / 'app' / '.claude' / 'worktrees' / 'session-7'
    (worktree / 'bin').mkdir(parents=True)
    (worktree / 'bin' / 'cct').write_text('#!/bin/sh\n', encoding='utf-8')
    monkeypatch.setenv('CLACOTO_PLUGIN_BIN', str(worktree / 'bin' / 'cct'))

    line = project_setup._project_setup_cct_ensure(force=True)

    assert 'session worktree' in line and 'left as it is' in line
    assert not (home / '.local' / 'bin' / 'cct').exists()


def test_missing_keys_report_names_only(tmp_path, monkeypatch):
    """What the keys check catches: the database keys the project has not set, by name and never by value."""
    root = _project(tmp_path)
    _capture(root)
    _write(root / PROJECT_TOOLS_ENV_FILE, '''
        from project_.project_env import EnvRegistry

        ACME_ENV = EnvRegistry(
            envs=('dev', 'stage'),
            databases={'orders': 'orders'},
            key_prefix='ACME',
        )
    ''')
    code, text = _capture(root)
    assert code == 1
    assert 'ACME_DEV_MYSQL_PASSWORD' in text and 'ACME_STAGE_MYSQL_USER' in text
    keys_row = next(row for row in _rows(root) if row['group'] == 'keys')
    assert keys_row['ok'] is False
    # the output has no values: names only
    assert 'secre' not in text.lower() and 'MYSQL_PASSWORD=' not in text
    _write(root / '.env.local', 'ACME_DEV_MYSQL_USER=u\nACME_DEV_MYSQL_PASSWORD=p\n'
                                'ACME_STAGE_MYSQL_USER=u\nACME_STAGE_MYSQL_PASSWORD=p\n')
    rows = {row['name']: row for row in _rows(root)}
    assert rows['environment keys']['ok'] is True
    # a mode wider than 0600 — there is a note, no failure
    (root / '.env.local').chmod(0o644)
    rows = {row['name']: row for row in _rows(root)}
    assert rows['environment keys']['ok'] is True and '0600' in rows['environment keys']['detail']


def test_optional_declarations_are_not_failures(tmp_path):
    root = _project(tmp_path)
    _capture(root)                                  # the scaffold is deployed — the examples are in place
    rows = {row['name']: row for row in _rows(root)}
    declared = [name for name, row in rows.items()
                if name.startswith('declaration:') and row['ok'] is None]
    assert len(declared) == 7                       # everything but the required find
    assert rows['declaration: the search class']['ok'] is True
    skipped = [row for row in rows.values()
               if row['group'] == 'claude code' and row['ok'] is None]
    assert skipped and all('optional' in row['detail'] for row in skipped)


def test_rerank_is_optional_by_default(tmp_path, monkeypatch):
    root = _project(tmp_path)
    monkeypatch.setitem(sys.modules, 'clacoto_tools.ai_.ai_llm_rerank', None)   # as on a machine without httpx
    rows = {row['name']: row for row in _rows(root)}
    row = rows['the universal reranker']
    assert row['ok'] is None and 'pip install' in row['hint']


def test_json_shape(tmp_path):
    root = _project(tmp_path)
    code, text = _capture(root, ['--json'])
    payload = json.loads(text)
    assert payload['ok'] is (code == 0)
    assert any(item['file'] == PROJECT_TOOLS_FIND_FILE for item in payload['init'])
    assert not any(item['file'].endswith('/bin/cct') for item in payload['init'])
    checks = {(row['group'], row['name']): row for row in payload['checks']}
    assert ('keys', 'environment keys') in checks
    assert all(row['ok'] in (True, False, None) for row in payload['checks'])


def test_claude_hooks_merge_keeps_foreign_and_second_run_noop(tmp_path):
    """The hooks merge keeps foreign entries, adds no env variables, and a second pass changes not a byte."""
    root = _project(tmp_path)
    settings = root / '.claude' / 'settings.local.json'
    _write(settings, '''
        {"env": {"MINE": "1"},
         "hooks": {"PreToolUse": [{"matcher": "Bash",
                                   "hooks": [{"type": "command", "command": "python3 /foreign/x.py"}]}]}}
    ''')
    report = project_setup_claude_hooks(root, 'project')
    data = json.loads(settings.read_text(encoding='utf-8'))
    assert report['added'] and report['env'] == ''
    assert data['env'] == {'MINE': '1'}                  # setup adds no environment variables
    foreign = [entry for group in data['hooks']['PreToolUse'] if group['matcher'] == 'Bash'
               for entry in group['hooks'] if '/foreign/x.py' in entry['command']]
    assert foreign, 'a foreign hook must survive the merge'
    # one command of the core dispatcher per event of its table, no duplicates
    assert _dispatcher_targets(data) == sorted(one['target'] for one in PROJECT_SETUP_HOOKS)
    assert _glob_commands(data, 'claude_hook_deploy.py') == []
    # the session hooks graduated with the session machinery: setup writes none of them
    assert not [cmd for event in data['hooks'].values() for group in event
                for entry in group['hooks'] for cmd in [entry['command']]
                if 'claude_hook_session' in cmd]
    assert report['backup'] and Path(report['backup']).is_file()
    before = settings.read_bytes()
    again = project_setup_claude_hooks(root, 'project')
    assert settings.read_bytes() == before            # the second pass — not a byte
    assert again['added'] == [] and again['backup'] == ''
    rows = _rows(root)
    assert all(row['ok'] is True for row in rows if row['group'] == 'claude code'
               and row['name'].startswith('hook:'))


def test_claude_hooks_grants_read_only_permissions(tmp_path):
    """Setup with hooks grants the agent the right to `find`/`list` without asking — and to nothing else."""
    root = _project(tmp_path)
    settings = root / '.claude' / 'settings.local.json'

    report = project_setup_claude_hooks(root, 'project')
    data = json.loads(settings.read_text(encoding='utf-8'))
    assert report['permissions'] == ['Bash(cct find:*)',
                                     'Bash(cct list:*)']
    assert data['permissions']['allow'] == report['permissions']
    assert not [cmd for cmd in data['permissions']['allow']
                if not cmd.startswith(('Bash(cct find',
                                       'Bash(cct list'))], \
        'rights wider than reading — running tools is decided by a person'

    before = settings.read_bytes()
    again = project_setup_claude_hooks(root, 'project')
    assert again['permissions'] == [] and settings.read_bytes() == before   # no duplicate, not a byte


def test_claude_hooks_permissions_merge_with_human_entries(tmp_path):
    """A person wrote some rights in by hand — setup appends what is missing, the foreign stays."""
    root = _project(tmp_path)
    settings = root / '.claude' / 'settings.local.json'
    _write(settings, '''
        {"permissions": {"allow": ["Bash(cct find:*)",
                                   "Bash(git status:*)"]}}
    ''')

    report = project_setup_claude_hooks(root, 'project')
    data = json.loads(settings.read_text(encoding='utf-8'))
    assert report['permissions'] == ['Bash(cct list:*)']
    assert data['permissions']['allow'] == ['Bash(cct find:*)',
                                            'Bash(git status:*)',
                                            'Bash(cct list:*)']
    before = settings.read_bytes()
    assert project_setup_claude_hooks(root, 'project')['permissions'] == []
    assert settings.read_bytes() == before


def test_claude_hooks_migrates_own_entries_to_dispatcher(tmp_path):
    """Setup replaces its own former entries — the separate check calls and the retired group
    commands — with one command per event of the dispatcher; foreign ones it leaves alone.

    Search: settings.json migration to core dispatcher targets, retired group entry sweep
    """
    root = _project(tmp_path)
    settings = root / '.claude' / 'settings.local.json'
    _write(settings, f'''
        {{"hooks": {{
          "PreToolUse": [
            {{"matcher": "Write|Edit", "hooks": [
              {{"type": "command", "command": "python3 {REPO / 'src/clacoto/hook_/claude_hook/claude_hook_find_first.py'}"}},
              {{"type": "command", "command": "python3 {REPO / 'src/clacoto/hook_/claude_hook/claude_hook_dispatch.py'} pre-write"}}]}},
            {{"matcher": "Bash", "hooks": [
              {{"type": "command", "command": "python3 {REPO / 'src/clacoto/hook_/claude_hook/claude_hook_deploy.py'}"}},
              {{"type": "command", "command": "python3 {REPO / 'src/clacoto/hook_/claude_hook/claude_hook_dispatch.py'} pre-bash"}},
              {{"type": "command", "command": "bash -c 'python3 /foreign/deploy_wrapper.py'"}}]}}],
          "PostToolUse": [
            {{"matcher": "Bash", "hooks": [
              {{"type": "command", "command": "python3 {REPO / 'src/clacoto/hook_/claude_hook/claude_hook_tool_usage.py'}"}},
              {{"type": "command", "command": "python3 {REPO / 'src/clacoto/hook_/claude_hook/claude_hook_dispatch.py'} post-bash"}}]}}]}}}}
    ''')

    report = project_setup_claude_hooks(root, 'project')

    data = json.loads(settings.read_text(encoding='utf-8'))
    assert _dispatcher_targets(data) == sorted(one['target'] for one in PROJECT_SETUP_HOOKS)
    for gone in ('claude_hook_find_first.py', 'claude_hook_deploy.py',
                 'claude_hook_tool_usage.py', 'claude_hook_dispatch.py'):
        assert _glob_commands(data, gone) == [], gone     # ours are swept, the event is under the dispatcher
    assert len(_glob_commands(data, '/foreign/deploy_wrapper.py')) == 1   # the foreign one stands
    assert report['backup'] and Path(report['backup']).is_file()

    before = settings.read_bytes()
    again = project_setup_claude_hooks(root, 'project')
    assert settings.read_bytes() == before                    # the second pass — not a byte

    rows = _rows(root)
    moved = [row for row in rows if row['group'] == 'claude code'
             and ('search first' in row['name'] or 'deploy' in row['name']
                  or 'recipe hint' in row['name'] or 'tool_usage' in row['name'])]
    assert moved and all(row['ok'] is True for row in moved), \
        'the doctor must see the migrated hooks as registered'


def test_claude_hooks_flag_writes_and_checklist_greens(tmp_path):
    root = _project(tmp_path)
    code, text = _capture(root, ['--claude-hooks'])
    assert (root / '.claude' / 'settings.local.json').is_file()
    assert '✅ hook' in text
    # the required part is closed, the optional stayed ➖ — but the optional ones were appended too
    code, text = _capture(root)
    assert not any(line.startswith('❌ hook') for line in text.splitlines())


def test_broken_settings_json_is_not_touched(tmp_path):
    root = _project(tmp_path)
    _write(root / '.claude' / 'settings.local.json', '{oops')
    with pytest.raises(ValueError):
        project_setup_claude_hooks(root, 'project')
    assert (root / '.claude' / 'settings.local.json').read_text() == '{oops'
    from contextlib import redirect_stderr
    import io
    err = io.StringIO()
    with redirect_stderr(err):
        _capture(root, ['--claude-hooks'])
    assert 'hooks are not written' in err.getvalue()   # the warning in stderr, the checklist is alive
    assert (root / '.claude' / 'settings.local.json').read_text() == '{oops'


def test_hooks_user_target_registers_home_file(tmp_path, monkeypatch):
    monkeypatch.setenv('HOME', str(tmp_path / 'home'))
    root = _project(tmp_path)
    code, text = _capture(root, ['--claude-hooks=user'])
    assert (tmp_path / 'home' / '.claude' / 'settings.json').is_file()
    assert 'in the user settings.json' in text


def test_settings_write_keeps_foreign_keys_and_backs_up(tmp_path):
    """The rule of every settings writer: a foreign key survives, a copy goes before the edit."""
    settings = tmp_path / '.claude' / 'settings.json'
    old = {'statusLine': {'type': 'command', 'command': 'my-status.sh'},
           'model': 'opus',
           'env': {'MINE': '1'},
           'enabledPlugins': {'other@market': True}}
    _write(settings, json.dumps(old, indent=2))

    written = project_setup_settings_write(settings, {'enabledPlugins': {'clacoto@clacoto': True}})

    data = json.loads(settings.read_text(encoding='utf-8'))
    assert data['statusLine'] == old['statusLine'] and data['model'] == 'opus'
    assert data['env'] == {'MINE': '1'}
    assert data['enabledPlugins'] == {'other@market': True, 'clacoto@clacoto': True}
    backup = Path(written['backup'])
    assert backup.parent == settings.parent and backup.name.startswith('settings.json.bak-clacoto-')
    assert json.loads(backup.read_text(encoding='utf-8')) == old       # the file as it was before
    assert not list(settings.parent.glob('*.tmp-*'))                   # the atomic move left nothing


def test_settings_write_on_a_new_file_needs_no_backup(tmp_path):
    """A file that is not there yet is created with its parents — and there is nothing to back up."""
    settings = tmp_path / 'deep' / 'settings.local.json'
    written = project_setup_settings_write(settings, {'permissions': {'allow': ['Bash(cct find:*)']}})
    assert json.loads(settings.read_text(encoding='utf-8'))['permissions']['allow'] == \
        ['Bash(cct find:*)']
    assert written['backup'] == '' and not list(settings.parent.glob('*.bak-clacoto-*'))


def test_settings_write_refuses_a_broken_file(tmp_path):
    """A file that does not parse is reported, not overwritten: it is a person's work."""
    settings = tmp_path / '.claude' / 'settings.json'
    _write(settings, '{oops')
    with pytest.raises(ValueError, match='not JSON'):
        project_setup_settings_write(settings, {'enabledPlugins': {'clacoto@clacoto': True}})
    assert settings.read_text(encoding='utf-8').strip() == '{oops'
    assert not list(settings.parent.glob('*.bak-clacoto-*'))           # nothing changed, nothing backed up


def test_claude_hooks_user_target_keeps_the_persons_settings(tmp_path, monkeypatch):
    """The incident: a user settings.json overwritten with a minimal dict — the person's keys stay."""
    home = tmp_path / 'home'
    monkeypatch.setenv('HOME', str(home))
    root = _project(tmp_path)
    _write(home / '.claude' / 'settings.json', json.dumps({
        'statusLine': {'type': 'command', 'command': 'my-status.sh'},
        'model': 'opus',
        'env': {'MINE': '1'},
        'permissions': {'allow': ['Bash(git status:*)']}}, indent=2))

    report = project_setup_claude_hooks(root, 'user')

    data = json.loads((home / '.claude' / 'settings.json').read_text(encoding='utf-8'))
    assert report['added'] and data['statusLine']['command'] == 'my-status.sh'
    assert data['model'] == 'opus' and data['env']['MINE'] == '1'
    assert 'Bash(git status:*)' in data['permissions']['allow']
    assert Path(report['backup']).is_file()


def test_search_probe_finds_the_example(tmp_path):
    """What the `search by words` check catches: a search that answers the scaffold's own example."""
    root = _project(tmp_path)
    _capture(root)
    rows = {row['name']: row for row in _rows(root)}
    row = rows['search by words']
    assert row['ok'] is True and 'Greet' in row['detail']


def test_setup_checklist_has_semantic_search_line(tmp_path, monkeypatch):
    """The setup checklist carries the `Semantic search` line: ➖ when a part is missing, ✅ when ready."""
    import clacoto.tool_.tool_semantic_install as install

    root = _project(tmp_path)
    checks = project_setup_checks(str(root))
    semantic = [one for one in checks if one.name == 'Semantic search']
    assert len(semantic) == 1 and semantic[0].group == 'search'
    assert 'about 720 MB' in semantic[0].hint and '--apply' in semantic[0].hint
    monkeypatch.setattr(install, 'tool_semantic_install_state',
                        lambda: {'libraries': True, 'model': False, 'ready': False})
    assert semantic[0].run() == (None, 'missing: model')
    monkeypatch.setattr(install, 'tool_semantic_install_state',
                        lambda: {'libraries': True, 'model': True, 'ready': True})
    assert semantic[0].run() == (True, 'ready')


def test_search_probe_without_roots_is_a_failed_check(tmp_path, monkeypatch):
    """An empty roots list is the promised search failure, not a NameError."""
    class _EmptyFinder:
        def roots(self):
            return []

    monkeypatch.setattr(project_setup, 'project_files_class_find',
                        lambda root: _EmptyFinder())
    ok, detail = project_setup._project_setup_search(tmp_path)
    assert ok is False and 'roots' in detail


@pytest.mark.e2e
def test_entry_from_bare_submodule_project(tmp_path, submodule_shop):
    """A bare checkout needs one command: superproject + git-submodule (file://) + bash."""
    if shutil.which('git') is None:
        pytest.skip('no git')
    # the prepared superproject, copied: the shallow file:// submodule clone is a per-session
    # cost (see `submodule_shop`), not a per-case one; the copy answers git from its own place.
    shutil.copytree(submodule_shop('clacoto'), tmp_path / 'shop', symlinks=True)
    root = tmp_path / 'shop'
    env = {**os.environ, 'HOME': str(tmp_path / 'home'), 'PATH': '/usr/bin:/bin',
           'CLACOTO_PYTHON': sys.executable, 'TOOL_USAGE_OFF': '1'}
    env.pop('PYTHONPATH', None)
    # the submodule checkout comes from the repository HEAD: while it holds the former setup
    # script, the pair "old script + new folder" is not promised — the scenario does not happen.
    setup = next((one for one in
                  (root / 'clacoto' / 'src' / 'clacoto' / 'project' / 'bin' / 'cct_setup',
                   root / 'clacoto' / 'tools' / 'dev' / 'project_' / 'bin' / 'cct_setup',
                   root / 'clacoto' / 'project_' / 'bin' / 'cct_setup') if one.is_file()),
                 root / 'clacoto' / 'src' / 'clacoto' / 'project' / 'bin' / 'cct_setup')
    if not setup.is_file():
        pytest.skip('HEAD has no cct_setup yet — it works after the rename commit')
    done = subprocess.run([str(setup)], cwd=root, env=env,
                          capture_output=True, text=True, timeout=120)
    # the scaffold is as in the submodule layer HEAD: the first layout file is not named
    assert '+ .clacoto' in done.stdout, done.stdout + done.stderr
    assert 'summary:' in done.stdout
    # the same checklist under the plugin bash entry: the project is recognised by the `.clacoto/` folder
    check = subprocess.run([str(REPO / 'bin' / 'cct'), 'find', 'greet'], cwd=root,
                           env=env, capture_output=True, text=True, timeout=120)
    assert check.returncode == 0 and 'hello' in check.stdout.lower()


@pytest.mark.e2e
def test_entry_from_bare_nested_submodule(tmp_path, submodule_shop):
    """The new layout: a submodule in `.clacoto/core` — setup from it deploys the project root."""
    if shutil.which('git') is None:
        pytest.skip('no git')
    # the prepared superproject of the new layout, copied — see `submodule_shop` for the cost.
    shutil.copytree(submodule_shop('.clacoto/core'), tmp_path / 'shop', symlinks=True)
    root = tmp_path / 'shop'
    env = {**os.environ, 'HOME': str(tmp_path / 'home'), 'PATH': '/usr/bin:/bin',
           'CLACOTO_PYTHON': sys.executable, 'TOOL_USAGE_OFF': '1'}
    env.pop('PYTHONPATH', None)
    setup = next((one for one in
                  (root / '.clacoto' / 'core' / 'src' / 'clacoto' / 'project' / 'bin' / 'cct_setup',
                   root / '.clacoto' / 'core' / 'tools' / 'dev' / 'project_' / 'bin' / 'cct_setup',
                   root / '.clacoto' / 'core' / 'project_' / 'bin' / 'cct_setup') if one.is_file()),
                 root / '.clacoto' / 'core' / 'src' / 'clacoto' / 'project' / 'bin' / 'cct_setup')
    if not setup.is_file():
        pytest.skip('HEAD has no .clacoto/core layout yet')
    done = subprocess.run([str(setup)], cwd=root, env=env,
                          capture_output=True, text=True, timeout=120)
    assert '+ .clacoto' in done.stdout, done.stdout + done.stderr
    assert '"shop"' in done.stdout, done.stdout          # the root is the project, not .clacoto
    assert not (root / '.clacoto' / '.clacoto').exists()
    check = subprocess.run([str(REPO / 'bin' / 'cct'), 'find', 'greet'], cwd=root,
                           env=env, capture_output=True, text=True, timeout=120)
    assert check.returncode == 0 and 'hello' in check.stdout.lower()


def test_interpreter_probe_passes_dependency_names(tmp_path):
    """The probe passes the interpreter a list of dependencies: a failing script reports its arguments."""
    fake = _fake_interpreter(tmp_path, 'echo "$*"\nexit 1')
    ok, detail = _project_setup_interpreter_probe(fake, REPO)
    assert not ok
    assert all(name in detail for name in project_setup.PROJECT_SETUP_INTERPRETER_MODULES)


def test_interpreter_probe_accepts_a_working_interpreter(tmp_path):
    """An interpreter that exited with zero — the probe passed: the dependencies import."""
    fake = _fake_interpreter(tmp_path, 'exit 0')
    ok, detail = _project_setup_interpreter_probe(fake, REPO)
    assert ok and detail == ''


def test_interpreter_probe_missing_interpreter_is_a_report(tmp_path):
    """A nonexistent interpreter — the probe fails with a description, not the whole setup crashing."""
    ok, detail = _project_setup_interpreter_probe(str(tmp_path / 'net-takogo'), REPO)
    assert not ok and 'the probe did not start' in detail


def test_interpreter_check_names_the_fix(tmp_path, monkeypatch):
    """A missing dependency — ❌ with the module name and the fix command, not a bare traceback."""
    root = _project(tmp_path)
    monkeypatch.setattr(project_setup, '_project_setup_interpreter_probe',
                        lambda py, root: (False, "PIL: No module named 'PIL'"))
    ok, detail = _project_setup_interpreter(root)
    assert not ok
    assert 'PIL' in detail and 'pip install' in detail and 'requirements-tools.txt' in detail
    assert 'setup without --no-venv' in detail      # it says about the automatic way, not only by hand


def test_interpreter_check_ok_names_the_source(tmp_path, monkeypatch):
    """A working interpreter — ✅ with its source: without a project .venv it is system python3."""
    root = _project(tmp_path)
    monkeypatch.setattr(project_setup, '_project_setup_interpreter_probe',
                        lambda py, root: (True, ''))
    ok, detail = _project_setup_interpreter(root)
    assert ok and detail.startswith('python3 →')


def test_interpreter_check_env_python_wins(tmp_path, monkeypatch):
    """An executable CLACOTO_PYTHON is chosen over .venv and python3 — with the exact source."""
    root = _project(tmp_path)
    monkeypatch.setenv('CLACOTO_PYTHON', sys.executable)
    monkeypatch.setattr(project_setup, '_project_setup_interpreter_probe',
                        lambda py, root: (True, ''))
    ok, detail = _project_setup_interpreter(root)
    assert ok and detail == f'userConfig python / CLACOTO_PYTHON → {sys.executable}'


def test_interpreter_check_user_option_python_wins_over_env(tmp_path, monkeypatch):
    """The userConfig `python` answer outranks a stale CLACOTO_PYTHON."""
    root = _project(tmp_path)
    option_py = tmp_path / 'option-python'
    option_py.write_text('#!/bin/sh\n', encoding='utf-8')
    option_py.chmod(0o755)
    monkeypatch.setenv('CLAUDE_PLUGIN_OPTION_PYTHON', str(option_py))
    monkeypatch.setenv('CLACOTO_PYTHON', '/usr/bin/python3')
    monkeypatch.setattr(project_setup, '_project_setup_interpreter_probe',
                        lambda py, root: (True, ''))
    ok, detail = _project_setup_interpreter(root)
    assert ok and detail == f'userConfig python / CLACOTO_PYTHON → {option_py}'


def test_interpreter_check_unexecutable_env_python_is_an_error(tmp_path, monkeypatch):
    """CLACOTO_PYTHON is set but not executable — an explicit ❌, no silent fallback to python3."""
    root = _project(tmp_path)
    monkeypatch.setenv('CLACOTO_PYTHON', str(tmp_path / 'net-takogo'))
    ok, detail = _project_setup_interpreter(root)
    assert not ok and 'not executable' in detail


def test_interpreter_probe_real_interpreter():
    """The test's own interpreter passes the probe: the layer dependencies import from it."""
    ok, detail = _project_setup_interpreter_probe(sys.executable, REPO)
    assert ok, detail


def test_setup_root_flag_after_command(tmp_path, monkeypatch):
    """`setup --root X` — X is the project root: the flag is accepted after the subcommand too."""
    seen = []
    monkeypatch.setattr(project_setup, 'project_setup_run',
                        lambda root, **kw: seen.append(root) or 0)
    project_setup_main(str(tmp_path / 'somewhere'), ['--root', str(tmp_path / 'elsewhere')])
    assert seen == [str(tmp_path / 'elsewhere')]
    project_setup_main(str(tmp_path / 'somewhere'), [])
    assert seen[-1] == str(tmp_path / 'somewhere')


def test_stale_hook_entry_is_rewritten_not_duplicated(tmp_path):
    """Rerunning setup changes the interpreter in its own entry without creating a second one."""
    root = _project(tmp_path)
    settings = _stale_settings(root)
    report = project_setup_claude_hooks(root, 'project')
    data = json.loads(settings.read_text(encoding='utf-8'))
    cmds = _dispatch_pre_write_cmds(data)
    assert len(cmds) == 1, 'the update breeds no duplicates'
    assert cmds[0].split()[0] == sys.executable                    # the interpreter is a working one
    assert report['updated']
    assert report['added'], 'the other required hooks were appended as usual'

    before = settings.read_bytes()
    again = project_setup_claude_hooks(root, 'project')
    assert settings.read_bytes() == before                      # the third pass — not a byte
    assert again['updated'] == 0 and again['backup'] == ''


def test_hook_check_spots_stale_interpreter(tmp_path):
    """Registered is not alive: doctor paints a hook with a stale interpreter yellow."""
    root = _project(tmp_path)
    _stale_settings(root)
    rows = [row for row in _rows(root) if row['group'] == 'claude code'
            and row['name'].startswith('hook:') and row['ok'] is not False]
    assert any('stale' in row['detail'] for row in rows)


def test_setup_json_carries_venv_report(tmp_path):
    root = _project(tmp_path)
    _capture(root)                                            # the layout: settings is not there yet
    code, text = _capture(root, ['--json'])
    data = json.loads(text)
    assert set(data) >= {'ok', 'root', 'init', 'venv', 'hooks', 'checks'}
    assert data['venv']['state'] == 'ok'                        # the fixtures stand


def test_venv_failure_is_a_red_line_but_files_stay(tmp_path, monkeypatch):
    """A refused install — a red line and rc≠0, while the deployed files stay deployed."""
    root = _project(tmp_path)
    monkeypatch.setattr(project_setup, 'project_venv_ensure',
                        lambda root='.', no_venv=False, say=None:
                        {'state': 'failed', 'python': '', 'lines': ['  pip did not pass'],
                         'error': 'the dependencies did not install into .venv: the network — fix by hand',
                         'reboot': False})
    code, text = _capture(root)
    assert code == 1 and '❌ the dependencies did not install into .venv' in text
    assert (root / PROJECT_TOOLS_FIND_FILE).is_file()         # by then the files are in place


def test_setup_reboots_into_fresh_venv_only_once(tmp_path, monkeypatch):
    """A freshly created venv — a restart of the same process under a guard; the guard refuses a second time."""
    seen = {}

    def fake_execve(path, argv, env):
        seen.update(path=path, argv=list(argv), env=dict(env))
        raise SystemExit(42)

    def created(root='.', no_venv=False, say=None):
        return {'state': 'created', 'python': sys.executable,
                'lines': ['+ no .venv — creating one'], 'error': '', 'reboot': True}

    root = _project(tmp_path)
    monkeypatch.setattr(project_setup, 'project_venv_ensure', created)
    monkeypatch.setattr(project_setup.os, 'execve', fake_execve)
    monkeypatch.delenv(project_setup.PROJECT_SETUP_REBOOT_ENV, raising=False)
    with pytest.raises(SystemExit) as got:
        _run(root, ['--claude-hooks'])
    assert got.value.code == 42
    assert seen['path'] == sys.executable
    assert seen['argv'][1:3] == ['-m', 'clacoto.project.project_setup']
    assert seen['argv'][-2:] == ['--root', str(root.resolve())]
    assert seen['env'][project_setup.PROJECT_SETUP_REBOOT_ENV] == '1'      # it does not jump a second time
    assert str(project_setup.PROJECT_SETUP_MODULES_DIR) in seen['env']['PYTHONPATH']

    # the guard is already in the environment (a fixture / a survived reboot) — execve is never called
    seen.clear()
    monkeypatch.setenv(project_setup.PROJECT_SETUP_REBOOT_ENV, '1')
    monkeypatch.setattr(project_setup.os, 'execve',
                        lambda *a, **k: pytest.fail('under the guard no restart is needed'))
    code = _run(root, [])
    assert code == 1                                          # it reached the checklist on its own


def test_claude_hooks_skip_when_plugin_enabled(tmp_path):
    """An enabled plugin brings the hooks with it — setup leaves settings.json completely alone.

    A hook copy in the plugin alongside an entry in the settings is not deduplicated: appended
    lines next to it would mean calling every hook twice.
    """
    root = _project(tmp_path)
    _enable_plugin()
    report = project_setup_claude_hooks(root)
    assert report.get('plugin') and not report['added']
    assert not (root / '.claude' / 'settings.local.json').exists()
    assert not (Path(os.environ['HOME']) / '.claude' / 'settings.json').read_text().count('hooks')


def test_hook_state_marks_plugin_registration(tmp_path):
    """The hook checklist: with the plugin enabled everything is "from the clacoto plugin", without it — empty."""
    root = _project(tmp_path)
    checks = project_setup._project_setup_hook_checks(root)
    assert all(ok is False or ok is None for ok, _ in (c.run() for c in checks))  # without the plugin — not registered
    _enable_plugin()
    checks = project_setup._project_setup_hook_checks(root)
    assert all(c.run()[0] is True and 'clacoto plugin' in c.run()[1] for c in checks)


# ————— a wheel install: no checkout around the package —————

def test_modules_dir_is_the_checkout_or_none():
    """The constant: the checkout root (hooks/, bin/, requirements* live there) or None in a wheel."""
    root = project_setup.PROJECT_SETUP_MODULES_DIR
    if root is not None:
        assert (root / 'src' / 'clacoto').is_dir() or (root / 'hooks').is_dir()


def test_claude_hooks_without_a_checkout_raise(tmp_path, monkeypatch):
    monkeypatch.setattr(project_setup, 'PROJECT_SETUP_MODULES_DIR', None)
    with pytest.raises(ValueError, match='checkout'):
        project_setup_claude_hooks(tmp_path)


def test_claude_hooks_plugin_enabled_need_no_checkout(tmp_path, monkeypatch):
    """The plugin brings the hooks itself: an enabled plugin needs no checkout to merge against."""
    monkeypatch.setattr(project_setup, 'PROJECT_SETUP_MODULES_DIR', None)
    monkeypatch.setattr(project_setup, 'project_setup_plugin_enabled', lambda root: True)
    got = project_setup_claude_hooks(tmp_path)
    assert got['plugin'] is True


def test_requirements_cmd_by_path_in_a_checkout_and_by_extra_in_a_wheel(monkeypatch):
    checkout = project_setup.PROJECT_SETUP_MODULES_DIR
    cmd = project_setup._project_setup_requirements_cmd('requirements-tools.txt', 'tools')
    if checkout is not None:
        assert str(checkout / 'requirements-tools.txt') in cmd
    monkeypatch.setattr(project_setup, 'PROJECT_SETUP_MODULES_DIR', None)
    assert 'clacoto[tools]' in project_setup._project_setup_requirements_cmd(
        'requirements-tools.txt', 'tools')


def test_plugin_bin_without_a_checkout_falls_to_path(monkeypatch):
    monkeypatch.setattr(project_setup, 'PROJECT_SETUP_MODULES_DIR', None)
    monkeypatch.delenv('CLACOTO_PLUGIN_BIN', raising=False)
    monkeypatch.setattr(project_setup.shutil, 'which', lambda name: None)
    assert project_setup._project_setup_plugin_bin() is None


def test_command_refresh_without_a_checkout_is_empty():
    assert project_setup._project_setup_command_refresh(
        'python /x/claude_/hook/g.py', 'python', None) == ''


@pytest.mark.parametrize('old_stem', ['claude_gate_deploy', 'claude_hook_gate_deploy'])
def test_command_refresh_moves_old_hook_names_out_of_the_legacy_folder(tmp_path, old_stem):
    """An old `gate/<stem>` hook command lands on the new `claude_hook/<topic>` file,
    out of the gate folder — for both the pre-rename and the gate stem."""
    modules = tmp_path / 'modules'
    new_file = modules / 'src' / 'clacoto' / 'hook_' / 'claude_hook' / 'claude_hook_deploy.py'
    new_file.parent.mkdir(parents=True)
    new_file.write_text('# hook\n', encoding='utf-8')
    old = f'{modules}/src/clacoto/hook_/claude_hook/gate/{old_stem}.py'

    got = project_setup._project_setup_command_refresh(f'python {old}', 'python3', modules)

    assert got == f'python3 {new_file}'


def test_interpreter_probe_without_a_checkout_omits_it(tmp_path, monkeypatch):
    """The probe PYTHONPATH carries no `None` floor when there is no checkout."""
    monkeypatch.setattr(project_setup, 'PROJECT_SETUP_MODULES_DIR', None)
    seen = {}

    class _Done:
        returncode = 0
        stdout = ''
        stderr = ''

    def fake_run(cmd, **kw):
        seen['env'] = kw.get('env')
        return _Done()

    monkeypatch.setattr(project_setup.subprocess, 'run', fake_run)
    ok, _ = _project_setup_interpreter_probe(sys.executable, tmp_path)
    assert ok and 'None' not in seen['env']['PYTHONPATH'].split(':')


def test_rerank_install_in_a_wheel_uses_the_extra(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(project_setup, 'PROJECT_SETUP_MODULES_DIR', None)
    monkeypatch.setattr(sys, 'prefix', str(tmp_path / 'venv'))   # not the system python
    seen = {}

    class _Done:
        returncode = 0
        stderr = ''

    def fake_run(cmd, **kw):
        seen['cmd'] = cmd
        return _Done()

    monkeypatch.setattr(project_setup.subprocess, 'run', fake_run)
    project_setup._project_setup_rerank_install()
    assert seen['cmd'][-1] == 'clacoto[rerank]'
    assert '-r' not in seen['cmd']


LOCAL_ENV_ROW = '.clacoto/.env: the machine file'


def test_setup_lays_the_machine_file_once_and_closed(tmp_path):
    """setup creates `.clacoto/.env` with every key at its default (0600, gitignored);
    a re-run keeps the person's values and returns only the keys the file lost, by name."""
    root = _project(tmp_path)
    _capture(root)
    machine = root / '.clacoto' / '.env'
    assert machine.is_file() and not machine.stat().st_mode & 0o077   # 0600 — secrets may live here
    assert f'CLACOTO_NAME={root.name}' in machine.read_text(encoding='utf-8')   # the registry defaults
    assert 'LLM_LARGE_API_URL=http://127.0.0.1:8000/v1' in machine.read_text(encoding='utf-8')
    assert '.clacoto/.env' in (root / '.gitignore').read_text(encoding='utf-8')
    machine.write_text('LLM_MODEL=mine\n', encoding='utf-8')          # the person trimmed the file
    _, out = _capture(root)
    text = machine.read_text(encoding='utf-8')
    assert 'LLM_MODEL=mine' in text                                   # a second setup never edits
    assert 'CLACOTO_NAME=acme' in text                               # the missing keys came back
    assert 'updated: LLM_MODEL' not in out and 'updated: ' in out    # the report names the additions


def test_doctor_local_env_flags_absent_mode_and_git(tmp_path):
    """The doctor watches the machine file itself — and its rows carry key names, never values."""
    root = _project(tmp_path)                                          # setup has not run: no file
    assert 'absent' in {r['name']: r for r in _rows(root)}[LOCAL_ENV_ROW]['detail']
    machine = root / '.clacoto' / '.env'
    machine.write_text('LLM_MODEL=served-hidden\n', encoding='utf-8')
    os.chmod(machine, 0o644)
    row = {r['name']: r for r in _rows(root)}[LOCAL_ENV_ROW]
    assert row['ok'] is False and 'mode' in row['detail']
    os.chmod(machine, 0o600)
    row = {r['name']: r for r in _rows(root)}[LOCAL_ENV_ROW]
    assert row['ok'] and 'LLM_MODEL' in row['detail']
    assert 'served-hidden' not in row['detail']                        # names, never values
    subprocess.run(['git', 'add', '.clacoto/.env'], cwd=root, check=True)
    row = {r['name']: r for r in _rows(root)}[LOCAL_ENV_ROW]
    assert row['ok'] is False and 'tracked' in row['detail']


def test_name_from_the_machine_file_is_reported(tmp_path):
    """A name in `.clacoto/.env` wins and the checklist says where the name came from."""
    root = _project(tmp_path)
    (root / '.clacoto' / '.env').write_text('CLACOTO_NAME=renamed-bot\n', encoding='utf-8')
    rows = {row['name']: row for row in _rows(root)}
    assert '"renamed-bot" — from .clacoto/.env' in rows['CLACOTO_NAME']['detail']


@pytest.fixture(scope='session')
def submodule_shop(tmp_path_factory):
    """Superprojects with a shallow clacoto submodule: `shop(layout)` answers the prepared one.

    Search: git submodule fixture, bare submodule project, setup subprocess test.

    `git init` + `submodule add --depth 1 file://` is real git work (the shallow file:// clone
    is what keeps it out of the memory cgroup — a full local clone copies ~50 MiB of packs);
    the two submodule cases copy the prepared root instead of repeating it. The copy answers
    git commands from its own place: the submodule gitfile and the module's worktree pointer
    are relative, and `.git/modules/<name>` travels inside the copied root.
    """
    if not shutil.which('git'):
        return lambda layout: pytest.skip('no git')

    def shop(layout):
        if layout not in _GIT_TEMPLATES:
            root = tmp_path_factory.mktemp(f'submodule-{layout.replace("/", "_")}') / 'shop'
            root.mkdir()
            subprocess.run(['git', 'init', '-q'], cwd=root, check=True)
            subprocess.run(['git', '-c', 'protocol.file.allow=always', 'submodule', 'add', '-q',
                            '--depth', '1', f'file://{REPO}', layout], cwd=root, check=True)
            _GIT_TEMPLATES[layout] = root
        return _GIT_TEMPLATES[layout]

    return shop


# The git repositories the cases here need, prepared once per worker session and copied per
# case: the run never repeats a `git init` or a shallow file:// clone case after case.
_GIT_TEMPLATES: dict = {}


@pytest.fixture(scope='session', autouse=True)
def _project_git_template(tmp_path_factory):
    """The `_project` template: one empty git repository per worker session; a case copies it.

    Thirty-three cases ask for a bare project root, and each `git init` re-created the same
    empty object store. With git absent the template stays unprepared and `_project` runs
    `git init` itself — the same hard error as before this fixture.
    """
    if shutil.which('git'):
        root = tmp_path_factory.mktemp('project-git') / 'repo'
        root.mkdir()
        subprocess.run(['git', 'init', '-q'], cwd=root, check=True)
        _GIT_TEMPLATES['project'] = root


@pytest.fixture(autouse=True)
def _off_journal(tmp_path, monkeypatch):
    """The journal is off and the home directory is a stand-in: someone else's `~/.claude` does not green the checklist.

    The ambient `CLACOTO_NAME`/`CLACOTO_PYTHON` are wiped: the checklist and the interpreter
    choice must give one result on any machine, not on the machine that runs the test.
    """
    monkeypatch.setenv('TOOL_USAGE_OFF', '1')
    monkeypatch.setenv('HOME', str(tmp_path / 'home'))
    monkeypatch.delenv('CLACOTO_NAME', raising=False)
    monkeypatch.delenv('CLACOTO_PYTHON', raising=False)


@pytest.fixture(autouse=True)
def _venv_stub(monkeypatch):
    """The venv is a stand-in: installing the environment lives in `project_venv_test`, everything else is here.

    Without the stand, setup would build a real `.venv` in every temporary root and install
    requirements-tools (minutes per test), and on a successfully created venv it would restart
    itself through `os.execve` — a pytest process does not survive that. The restart guard is set
    in advance, `project_venv_ensure` is a stub: state 'ok', no refusal.
    """
    monkeypatch.setenv(project_setup.PROJECT_SETUP_REBOOT_ENV, '1')
    monkeypatch.setattr(project_setup, 'project_venv_ensure',
                        lambda root='.', no_venv=False, say=None:
                        {'state': 'ok', 'python': sys.executable, 'lines': [],
                         'error': '', 'reboot': False})


def _project(tmp_path, name='acme'):
    """A bare project root: an empty git repository with a symlink `clacoto` to the repository.

    The repository is a copy of the session's prepared template (`_project_git_template`) —
    a case does not run git init; without the template (no git in the fixture environment)
    the direct init stands.
    """
    root = tmp_path / name
    if 'project' in _GIT_TEMPLATES:
        shutil.copytree(_GIT_TEMPLATES['project'], root)
    else:
        (root / '.clacoto').mkdir(parents=True)
        subprocess.run(['git', 'init', '-q'], cwd=root, check=True)
    (root / '.clacoto').mkdir(exist_ok=True)
    (root / 'clacoto').symlink_to(REPO)
    return root


def _home_link_layer(tmp_path, monkeypatch):
    """The layer the machine-wide link is pointed at, named by the test instead of by the machine.

    Without this the target is whatever checkout the suite happens to run from — inside a session
    worktree that is a checkout the guard refuses on purpose, and the link tests would then mean
    different things on different machines. The layer here is a disposable one the test built with
    its own hands, so it says so with `CLACOTO_HOME_LINK_ALLOW` — the guard's one override, which
    nothing on a machine sets.
    """
    entry = tmp_path / 'layer' / 'bin' / 'cct'
    entry.parent.mkdir(parents=True, exist_ok=True)
    entry.write_text('#!/bin/sh\n', encoding='utf-8')
    entry.chmod(0o755)
    monkeypatch.setenv('CLACOTO_PLUGIN_BIN', str(entry))
    monkeypatch.setenv(project_setup.PROJECT_SETUP_HOME_LINK_ALLOW, '1')
    return entry


def _run(root, argv=()):
    """Setup from the test process: the exit code and the checklist it printed."""
    old = list(sys.path)
    sys.path[:] = [str(root / '.clacoto'), str(root / 'clacoto'), *old]
    try:
        return project_setup_main(root, list(argv))
    finally:
        sys.path[:] = old


def _capture(root, argv=()):
    """`_run` with stdout captured: the checklist text together with the exit code."""
    from contextlib import redirect_stdout
    import io
    out = io.StringIO()
    with redirect_stdout(out):
        code = _run(root, argv)
    return code, out.getvalue()


def _rows(root, argv=()):
    """The checklist of checks on this root — the list of `project_doctor_run` lines."""
    old = list(sys.path)
    sys.path[:] = [str(root / '.clacoto'), str(root / 'clacoto'), *old]
    try:
        return project_doctor_run(project_setup_checks(root))
    finally:
        sys.path[:] = old


def _rows_by_group(rows, group):
    return [row for row in rows if row['group'] == group]


# ------------------------------------------------------------- the interpreter and --root


def _fake_interpreter(tmp_path, body):
    """A fake interpreter for the probes: a shell script that reacts to arguments the way the test needs."""
    script = tmp_path / 'fake_python'
    script.write_text(f'#!/bin/sh\n{body}\n', encoding='utf-8')
    script.chmod(0o755)
    return script


def _write(file, text):
    from textwrap import dedent
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(dedent(text).lstrip('\n'), encoding='utf-8')


def _glob_commands(data, needle):
    """Every settings hook command containing a substring (for the merge checks)."""
    out = []
    for groups in (data.get('hooks') or {}).values():
        for group in groups:
            for entry in group.get('hooks', []):
                if needle in entry.get('command', ''):
                    out.append(entry['command'])
    return out


# -------------------------------------------------- the interpreter in hooks: refresh


def _stale_settings(root, python='/usr/bin/python3'):
    """Our own registration gone stale: the core dispatcher called by a foreign interpreter."""
    settings = root / '.claude' / 'settings.local.json'
    settings.parent.mkdir(parents=True, exist_ok=True)
    settings.write_text(json.dumps({'hooks': {'PreToolUse': [{
        'matcher': 'Write|Edit|MultiEdit|NotebookEdit', 'hooks': [
            {'type': 'command', 'command': (
                f'{shlex.quote(python)} '
                f'{shlex.quote(str(REPO / "src/clacoto/clacoto/clacoto_hook.py"))} '
                f'{shlex.quote(PRE_WRITE)}')}]}]}}),
        encoding='utf-8')
    return settings


def _dispatch_pre_write_cmds(data):
    return [entry['command'] for group in data['hooks'].get('PreToolUse', [])
            for entry in group['hooks'] if entry['command'].endswith(shlex.quote(PRE_WRITE))]


def _dispatcher_targets(data):
    """The targets of our own dispatcher commands in the settings, sorted — one per wired event."""
    return sorted(shlex.split(cmd)[-1] for groups in (data.get('hooks') or {}).values()
                  for group in groups for entry in group.get('hooks', [])
                  for cmd in [entry.get('command', '')]
                  if 'clacoto_hook.py' in cmd)


def _enable_plugin(home=None):
    """The clacoto plugin is enabled in the user settings (a stand-in home) — merged, not replaced."""
    home = Path(home) if home else Path(os.environ['HOME'])
    project_setup_settings_write(home / '.claude' / 'settings.json',
                                 {'enabledPlugins': {'clacoto@clacoto': True}})
