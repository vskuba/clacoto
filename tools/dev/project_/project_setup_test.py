"""`project_setup_test`: чеклист готовности `setup` — scaffold, drift bin, ключи, хуки, JSON.

Проект подменный, как в `project_tools_test`: временный корень с `.clacoto/` и symlink
`clacoto` на этот репозиторий; bash-вход проверяется отдельным subprocess-ом на
настоящем git-submodule (file://) — только там `project_/bin/cct_setup` видит корень
проекта так, как видит его голый проект. Журнал запусков выключен: проверки не должны
печатать поиски в домашний каталог машины.
"""
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from project_ import project_setup
from project_.project_doctor import project_doctor_run
from project_.project_setup import (_project_setup_interpreter, _project_setup_interpreter_probe,
                                    project_setup_checks, project_setup_claude_hooks,
                                    project_setup_main)
from project_.project_tools import PROJECT_TOOLS_ENV_FILE, PROJECT_TOOLS_FIND_FILE

REPO = Path(__file__).resolve().parents[3]


@pytest.fixture(autouse=True)
def _off_journal(tmp_path, monkeypatch):
    """Журнал выключен, домашний каталог — подменный: чужой `~/.claude` не зелёнит чеклист.

    Фоновые `CLACOTO_NAME`/`CLACOTO_PYTHON` стёрты: чеклист и выбор интерпретатора
    обязаны давать один результат на любой машине, а не на машине запуска.
    """
    monkeypatch.setenv('TOOL_USAGE_OFF', '1')
    monkeypatch.setenv('HOME', str(tmp_path / 'home'))
    monkeypatch.delenv('CLACOTO_NAME', raising=False)
    monkeypatch.delenv('CLACOTO_PYTHON', raising=False)


@pytest.fixture(autouse=True)
def _venv_stub(monkeypatch):
    """venv — подменный: установка окружения живёт в `project_venv_test`, здесь — всё прочее.

    Без стенда setup заводил бы в каждом временном корне настоящий `.venv` и ставил бы
    requirements-tools (минуты на тест), а успешно созданному venv перезапускал бы себя
    через `os.execve` — процесс pytest этого не переживает. Охрана перезапуска стоит
    заранее, `project_venv_ensure` — заглушка: state 'ok', отказа нет.
    """
    monkeypatch.setenv(project_setup.PROJECT_SETUP_REBOOT_ENV, '1')
    monkeypatch.setattr(project_setup, 'project_venv_ensure',
                        lambda root='.', no_venv=False, say=None:
                        {'state': 'ok', 'python': sys.executable, 'lines': [],
                         'error': '', 'reboot': False})


def _project(tmp_path, name='acme'):
    """Голый корень проекта: пустой git-репозиторий с symlink `clacoto` на репозиторий."""
    root = tmp_path / name
    (root / '.clacoto').mkdir(parents=True)
    subprocess.run(['git', 'init', '-q'], cwd=root, check=True)
    (root / 'clacoto').symlink_to(REPO)
    return root


def _run(root, argv=()):
    """Setup из процесса теста: код возврата и напечатанный чеклист."""
    old = list(sys.path)
    sys.path[:] = [str(root / '.clacoto'), str(root / 'clacoto'), *old]
    try:
        return project_setup_main(root, list(argv))
    finally:
        sys.path[:] = old


def _capture(root, argv=()):
    """`_run` с перехватом stdout: текст чеклиста вместе с кодом возврата."""
    from contextlib import redirect_stdout
    import io
    out = io.StringIO()
    with redirect_stdout(out):
        code = _run(root, argv)
    return code, out.getvalue()


def _rows(root, argv=()):
    """Проверки чеклиста этим корнем — списком строк `project_doctor_run`."""
    old = list(sys.path)
    sys.path[:] = [str(root / '.clacoto'), str(root / 'clacoto'), *old]
    try:
        return project_doctor_run(project_setup_checks(root))
    finally:
        sys.path[:] = old


def _rows_by_group(rows, group):
    return [row for row in rows if row['group'] == group]


def test_setup_on_bare_project_builds_and_reports(tmp_path):
    root = _project(tmp_path)
    code, text = _capture(root)
    assert text.startswith(f'+ {PROJECT_TOOLS_FIND_FILE}')   # scaffold развёрнут и показан
    assert '✅ cct' in text and '✅ поиск словами' in text
    # обязательные хуки ещё не зарегистрированы — есть что чинить, rc ненулевой:
    assert code == 1 and '❌ хук: застава' in text
    # вход в проект кладёт symlink в HOME, самого `.clacoto/bin/` больше нет:
    assert (Path(os.environ['HOME']) / '.local' / 'bin' / 'cct').is_symlink()
    assert not (root / '.clacoto' / 'bin').exists()


def test_setup_is_idempotent(tmp_path):
    root = _project(tmp_path)
    _capture(root)
    code, text = _capture(root)
    assert '+ ' not in text and text.count(f'= {PROJECT_TOOLS_FIND_FILE}') == 1   # второе — только '='
    assert (root / '.clacoto' / 'tools' / 'hello_' / 'hello_world.py').is_file()   # своё на месте
    assert code == 1                                                    # хуки всё ещё ждём


def test_cct_link_drift_fails_and_force_bin_fixes_it(tmp_path):
    root = _project(tmp_path)
    _capture(root)
    link = Path(os.environ['HOME']) / '.local' / 'bin' / 'cct'
    other = tmp_path / 'elsewhere/bin/cct'
    other.parent.mkdir(parents=True)
    other.write_text('#!/bin/sh\n', encoding='utf-8')
    link.unlink()
    link.symlink_to(other)
    rows = {row['name']: row for row in _rows(root)}
    assert rows['cct']['ok'] is False and 'другой' in rows['cct']['detail']
    code, text = _capture(root, ['--force-bin'])
    assert link.resolve() == (REPO / 'bin' / 'cct').resolve() and '✅ cct' in text
    # починка коснулась только symlink: example проекта не перетёрт
    assert (root / '.env.example').is_file()


def test_missing_keys_report_names_only(tmp_path, monkeypatch):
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
    keys_row = next(row for row in _rows(root) if row['group'] == 'ключи')
    assert keys_row['ok'] is False
    # значений в выводе нет: имена — и всё
    assert 'secre' not in text.lower() and 'MYSQL_PASSWORD=' not in text
    _write(root / '.env.local', 'ACME_DEV_MYSQL_USER=u\nACME_DEV_MYSQL_PASSWORD=p\n'
                                'ACME_STAGE_MYSQL_USER=u\nACME_STAGE_MYSQL_PASSWORD=p\n')
    rows = {row['name']: row for row in _rows(root)}
    assert rows['ключи окружения']['ok'] is True
    # права шире 0600 — заметка есть, падения нет
    (root / '.env.local').chmod(0o644)
    rows = {row['name']: row for row in _rows(root)}
    assert rows['ключи окружения']['ok'] is True and '0600' in rows['ключи окружения']['detail']


def test_optional_declarations_are_not_failures(tmp_path):
    root = _project(tmp_path)
    _capture(root)                                  # scaffold развёрнут — примеры на месте
    rows = {row['name']: row for row in _rows(root)}
    declared = [name for name, row in rows.items()
                if name.startswith('объявление:') and row['ok'] is None]
    assert len(declared) == 7                       # всё, кроме обязательного find
    assert rows['объявление: поисковый класс']['ok'] is True
    skipped = [row for row in rows.values()
               if row['group'] == 'claude code' and row['ok'] is None]
    assert skipped and all('необязательно' in row['detail'] for row in skipped)


def test_rerank_is_optional_by_default(tmp_path, monkeypatch):
    root = _project(tmp_path)
    monkeypatch.setitem(sys.modules, 'ai.ai_llm_rerank', None)   # как на машине без httpx
    rows = {row['name']: row for row in _rows(root)}
    row = rows['реранкер поиска']
    assert row['ok'] is None and 'pip install' in row['hint']


def test_json_shape(tmp_path):
    root = _project(tmp_path)
    code, text = _capture(root, ['--json'])
    payload = json.loads(text)
    assert payload['ok'] is (code == 0)
    assert any(item['file'] == PROJECT_TOOLS_FIND_FILE for item in payload['init'])
    assert not any(item['file'].endswith('/bin/cct') for item in payload['init'])
    checks = {(row['group'], row['name']): row for row in payload['checks']}
    assert ('ключи', 'ключи окружения') in checks
    assert all(row['ok'] in (True, False, None) for row in payload['checks'])


def test_claude_hooks_merge_keeps_foreign_and_second_run_noop(tmp_path):
    root = _project(tmp_path)
    settings = root / '.claude' / 'settings.local.json'
    _write(settings, '''
        {"env": {"MINE": "1"},
         "hooks": {"PreToolUse": [{"matcher": "Bash",
                                   "hooks": [{"type": "command", "command": "python3 /foreign/x.py"}]}]}}
    ''')
    report = project_setup_claude_hooks(root, 'project')
    data = json.loads(settings.read_text(encoding='utf-8'))
    assert report['added'] and report['env'] == 'CLAUDE_SESSION_GOAL_PYPATH'
    assert data['env'] == {'MINE': '1', 'CLAUDE_SESSION_GOAL_PYPATH': str(REPO)}
    foreign = [entry for group in data['hooks']['PreToolUse'] if group['matcher'] == 'Bash'
               for entry in group['hooks'] if '/foreign/x.py' in entry['command']]
    assert foreign, 'чужой хук обязан пережить мерж'
    # групповые хуки — одной командой диспетчера на группу, дублей нет
    assert sorted(cmd.split()[-1] for cmd in _glob_commands(data, 'claude_hook_dispatch.py')) == \
        ['post-bash', 'pre-bash', 'pre-write']
    assert _glob_commands(data, 'claude_hook_gate_deploy.py') == []
    # вне групп — по-прежнему отдельной командой; goal-хук теперь дважды: на промпт
    # и страховкой после AskUserQuestion (там он только гасит тревогу, оттого timeout)
    goal = [entry for event in ('UserPromptSubmit', 'PostToolUse')
            for group in data['hooks'].get(event, [])
            for entry in group['hooks'] if 'claude_hook_session_goal.py' in entry['command']]
    assert len(goal) == 2
    assert [one.get('timeout') for one in goal] == [None, 10]
    assert report['backup'] and Path(report['backup']).is_file()
    before = settings.read_bytes()
    again = project_setup_claude_hooks(root, 'project')
    assert settings.read_bytes() == before            # второй проход — ни байта
    assert again['added'] == [] and again['backup'] == ''
    rows = _rows(root)
    assert all(row['ok'] is True for row in rows if row['group'] == 'claude code'
               and row['name'].startswith('хук:'))


def test_claude_hooks_grants_read_only_permissions(tmp_path):
    """Setup с хуками выдаёт агенту право на `find`/`list` без спроса — и только на них."""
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
        'права шире чтения — запуск инструментов решает человек'

    before = settings.read_bytes()
    again = project_setup_claude_hooks(root, 'project')
    assert again['permissions'] == [] and settings.read_bytes() == before   # ни дубля, ни байта


def test_claude_hooks_permissions_merge_with_human_entries(tmp_path):
    """Человек сам вписал часть прав — setup дописывает недостающее, чужое стоит."""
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
    """Свои прежние раздельные команды застав setup заменяет командой диспетчера, чужие — нет."""
    root = _project(tmp_path)
    settings = root / '.claude' / 'settings.local.json'
    _write(settings, f'''
        {{"hooks": {{
          "PreToolUse": [
            {{"matcher": "Write|Edit|MultiEdit|NotebookEdit", "hooks": [
              {{"type": "command", "command": "python3 {REPO / 'harness' / 'claude_/hook/gate/claude_gate_find_first.py'}"}},
              {{"type": "command", "command": "python3 {REPO / 'harness' / 'claude_/hook/gate/claude_gate_tool_exists_check.py'}"}}]}},
            {{"matcher": "Bash", "hooks": [
              {{"type": "command", "command": "python3 {REPO / 'harness' / 'claude_/hook/gate/claude_gate_find_first.py'}"}},
              {{"type": "command", "command": "python3 {REPO / 'harness' / 'claude_/hook/gate/claude_gate_deploy.py'}"}},
              {{"type": "command", "command": "bash -c 'python3 /foreign/deploy_wrapper.py'"}}]}}],
          "PostToolUse": [
            {{"matcher": "Bash", "hooks": [
              {{"type": "command", "command": "python3 {REPO / 'harness' / 'claude_/hook/claude_hook_recipe_show.py'}"}},
              {{"type": "command", "command": "python3 {REPO / 'harness' / 'claude_/hook/claude_hook_tool_usage.py'}"}}]}}]}}}}
    ''')

    report = project_setup_claude_hooks(root, 'project')

    data = json.loads(settings.read_text(encoding='utf-8'))
    assert sorted(cmd.split()[-1] for cmd in _glob_commands(data, 'claude_hook_dispatch.py')) == \
        ['post-bash', 'pre-bash', 'pre-write']
    for gone in ('claude_hook_gate_find_first.py', 'claude_hook_gate_tool_exists_check.py',
                 'claude_hook_gate_deploy.py', 'claude_hook_recipe_show.py', 'claude_hook_tool_usage.py'):
        assert _glob_commands(data, gone) == [], gone          # свои выметены, группа — под диспетчером
    assert len(_glob_commands(data, '/foreign/deploy_wrapper.py')) == 1   # чужое стоит
    assert report['backup'] and Path(report['backup']).is_file()

    before = settings.read_bytes()
    again = project_setup_claude_hooks(root, 'project')
    assert settings.read_bytes() == before                    # второй проход — ни байта

    rows = _rows(root)
    grouped = [row for row in rows if row['group'] == 'claude code'
               and ('сначала поиск' in row['name'] or 'deploy' in row['name']
                    or 'рецептов' in row['name'] or 'tool_usage' in row['name'])]
    assert grouped and all(row['ok'] is True for row in grouped), \
        'доктор обязан видеть групповые хуки зарегистрированными'


def test_claude_hooks_flag_writes_and_checklist_greens(tmp_path):
    root = _project(tmp_path)
    code, text = _capture(root, ['--claude-hooks'])
    assert (root / '.claude' / 'settings.local.json').is_file()
    assert '✅ хук' in text
    # обязательное закрыто, опциональное осталось ➖ — но и факультативные дописаны тоже
    code, text = _capture(root)
    assert not any(line.startswith('❌ хук') for line in text.splitlines())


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
    assert 'не записаны' in err.getvalue()   # предупреждение в stderr, чеклист живой
    assert (root / '.claude' / 'settings.local.json').read_text() == '{oops'


def test_hooks_user_target_registers_home_file(tmp_path, monkeypatch):
    monkeypatch.setenv('HOME', str(tmp_path / 'home'))
    root = _project(tmp_path)
    code, text = _capture(root, ['--claude-hooks=user'])
    assert (tmp_path / 'home' / '.claude' / 'settings.json').is_file()
    assert 'в пользовательском settings.json' in text


def test_search_probe_finds_the_example(tmp_path):
    root = _project(tmp_path)
    _capture(root)
    rows = {row['name']: row for row in _rows(root)}
    row = rows['поиск словами']
    assert row['ok'] is True and 'Поздороваться' in row['detail']


def test_entry_from_bare_submodule_project(tmp_path):
    """Голой выкладке хватает одной команды: superproject + git-submodule (file://) + bash."""
    if shutil.which('git') is None:
        pytest.skip('нет git')
    root = tmp_path / 'shop'
    root.mkdir()
    subprocess.run(['git', 'init', '-q'], cwd=root, check=True)
    subprocess.run(['git', '-c', 'protocol.file.allow=always', 'submodule', 'add', '-q',
                    str(REPO), 'clacoto'], cwd=root, check=True)
    env = {**os.environ, 'HOME': str(tmp_path / 'home'), 'PATH': '/usr/bin:/bin',
           'CLACOTO_PYTHON': sys.executable, 'TOOL_USAGE_OFF': '1'}
    env.pop('PYTHONPATH', None)
    # чекаут submodule — из HEAD репозитория: пока в нём прежний setup-скрипт,
    # связка «старый скрипт + новая папка» не обещана — сценаря не бывает.
    setup = next((one for one in
                  (root / 'clacoto' / 'tools' / 'dev' / 'project_' / 'bin' / 'cct_setup',
                   root / 'clacoto' / 'project_' / 'bin' / 'cct_setup') if one.is_file()),
                 root / 'clacoto' / 'tools' / 'dev' / 'project_' / 'bin' / 'cct_setup')
    if not setup.is_file():
        pytest.skip('в HEAD ещё нет cct_setup — заработает после коммита переименования')
    done = subprocess.run([str(setup)], cwd=root, env=env,
                          capture_output=True, text=True, timeout=120)
    # scaffold — как в HEAD submodule-слоя: имя первого файла раскладки не называем
    assert '+ .clacoto' in done.stdout, done.stdout + done.stderr
    assert 'итог:' in done.stdout
    # тот же чеклист из-под bash-входа плагина: проект узнаётся по папке `.clacoto/`
    check = subprocess.run([str(REPO / 'bin' / 'cct'), 'find', 'поздороваться'], cwd=root,
                           env=env, capture_output=True, text=True, timeout=120)
    assert check.returncode == 0 and 'hello' in check.stdout.lower()


def test_entry_from_bare_nested_submodule(tmp_path):
    """Свежая раскладка: submodule в `.clacoto/core` — setup из него разворачивает корень проекта."""
    if shutil.which('git') is None:
        pytest.skip('нет git')
    root = tmp_path / 'shop'
    root.mkdir()
    subprocess.run(['git', 'init', '-q'], cwd=root, check=True)
    subprocess.run(['git', '-c', 'protocol.file.allow=always', 'submodule', 'add', '-q',
                    str(REPO), '.clacoto/core'], cwd=root, check=True)
    env = {**os.environ, 'HOME': str(tmp_path / 'home'), 'PATH': '/usr/bin:/bin',
           'CLACOTO_PYTHON': sys.executable, 'TOOL_USAGE_OFF': '1'}
    env.pop('PYTHONPATH', None)
    setup = next((one for one in
                  (root / '.clacoto' / 'core' / 'tools' / 'dev' / 'project_' / 'bin' / 'cct_setup',
                   root / '.clacoto' / 'core' / 'project_' / 'bin' / 'cct_setup') if one.is_file()),
                 root / '.clacoto' / 'core' / 'tools' / 'dev' / 'project_' / 'bin' / 'cct_setup')
    if not setup.is_file():
        pytest.skip('в HEAD ещё нет раскладки .clacoto/core')
    done = subprocess.run([str(setup)], cwd=root, env=env,
                          capture_output=True, text=True, timeout=120)
    assert '+ .clacoto' in done.stdout, done.stdout + done.stderr
    assert '«shop»' in done.stdout, done.stdout          # корень — проект, а не .clacoto
    assert not (root / '.clacoto' / '.clacoto').exists()
    check = subprocess.run([str(REPO / 'bin' / 'cct'), 'find', 'поздороваться'], cwd=root,
                           env=env, capture_output=True, text=True, timeout=120)
    assert check.returncode == 0 and 'hello' in check.stdout.lower()


# ------------------------------------------------------------------ интерпретатор и --root


def _fake_interpreter(tmp_path, body):
    """Фиктивный интерпретатор для проб: шелл-скрипт, реагирующий на аргументы как надо тесту."""
    script = tmp_path / 'fake_python'
    script.write_text(f'#!/bin/sh\n{body}\n', encoding='utf-8')
    script.chmod(0o755)
    return script


def test_interpreter_probe_passes_dependency_names(tmp_path):
    """Проба передаёт интерпретатору список зависимостей: падающий скрипт отдаёт аргументы отчётом."""
    fake = _fake_interpreter(tmp_path, 'echo "$*"\nexit 1')
    ok, detail = _project_setup_interpreter_probe(fake, REPO)
    assert not ok
    assert all(name in detail for name in project_setup.PROJECT_SETUP_INTERPRETER_MODULES)


def test_interpreter_probe_accepts_a_working_interpreter(tmp_path):
    """Интерпретатор, вышедший с нулём, — проба принята: зависимости импортируются."""
    fake = _fake_interpreter(tmp_path, 'exit 0')
    ok, detail = _project_setup_interpreter_probe(fake, REPO)
    assert ok and detail == ''


def test_interpreter_probe_missing_interpreter_is_a_report(tmp_path):
    """Несуществующий интерпретатор — провал пробы с описанием, а не падение всего setup."""
    ok, detail = _project_setup_interpreter_probe(str(tmp_path / 'net-takogo'), REPO)
    assert not ok and 'проба не запустилась' in detail


def test_interpreter_check_names_the_fix(tmp_path, monkeypatch):
    """Недостающая зависимость — ❌ с именем модуля и командой починки, а не голый трейсбек."""
    root = _project(tmp_path)
    monkeypatch.setattr(project_setup, '_project_setup_interpreter_probe',
                        lambda py, root: (False, "PIL: No module named 'PIL'"))
    ok, detail = _project_setup_interpreter(root)
    assert not ok
    assert 'PIL' in detail and 'pip install' in detail and 'requirements-tools.txt' in detail
    assert 'setup без --no-venv' in detail      # сказано и про автосамок, а не только про руки


def test_interpreter_check_ok_names_the_source(tmp_path, monkeypatch):
    """Рабочий интерпретатор — ✅ с источником: без .venv в проекте это системный python3."""
    root = _project(tmp_path)
    monkeypatch.setattr(project_setup, '_project_setup_interpreter_probe',
                        lambda py, root: (True, ''))
    ok, detail = _project_setup_interpreter(root)
    assert ok and detail.startswith('python3 →')


def test_interpreter_check_env_python_wins(tmp_path, monkeypatch):
    """Исполнимый CLACOTO_PYTHON выбирается поверх .venv и python3 — с точным источником."""
    root = _project(tmp_path)
    monkeypatch.setenv('CLACOTO_PYTHON', sys.executable)
    monkeypatch.setattr(project_setup, '_project_setup_interpreter_probe',
                        lambda py, root: (True, ''))
    ok, detail = _project_setup_interpreter(root)
    assert ok and detail == f'userConfig python / CLACOTO_PYTHON → {sys.executable}'


def test_interpreter_check_user_option_python_wins_over_env(tmp_path, monkeypatch):
    """Ответ userConfig `python` важнее устаревшего CLACOTO_PYTHON."""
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
    """CLACOTO_PYTHON задан, но не исполняется — явный ❌, без тихого отката на python3."""
    root = _project(tmp_path)
    monkeypatch.setenv('CLACOTO_PYTHON', str(tmp_path / 'net-takogo'))
    ok, detail = _project_setup_interpreter(root)
    assert not ok and 'не исполняется' in detail


def test_interpreter_probe_real_interpreter():
    """Собственный интерпретатор теста проходит пробу: зависимости слоя импортируются из него."""
    ok, detail = _project_setup_interpreter_probe(sys.executable, REPO)
    assert ok, detail


def test_setup_root_flag_after_command(tmp_path, monkeypatch):
    """`setup --root X` — X корень проекта: флаг принимается и после подкоманды."""
    seen = []
    monkeypatch.setattr(project_setup, 'project_setup_run',
                        lambda root, **kw: seen.append(root) or 0)
    project_setup_main(str(tmp_path / 'somewhere'), ['--root', str(tmp_path / 'elsewhere')])
    assert seen == [str(tmp_path / 'elsewhere')]
    project_setup_main(str(tmp_path / 'somewhere'), [])
    assert seen[-1] == str(tmp_path / 'somewhere')


def _write(file, text):
    from textwrap import dedent
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(dedent(text).lstrip('\n'), encoding='utf-8')


def _glob_commands(data, needle):
    """Все команды хуков настроек, содержащие подстроку (для проверок мержа)."""
    out = []
    for groups in (data.get('hooks') or {}).values():
        for group in groups:
            for entry in group.get('hooks', []):
                if needle in entry.get('command', ''):
                    out.append(entry['command'])
    return out


# ----------------------------------------------------- интерпретатор в хуках: refresh


def _stale_settings(root, python='/usr/bin/python3'):
    """Своя регистрация встаревшую: групповой хук, зовущий чужой интерпретатор."""
    import shlex
    settings = root / '.claude' / 'settings.local.json'
    settings.parent.mkdir(parents=True, exist_ok=True)
    settings.write_text(json.dumps({'hooks': {'PreToolUse': [{'matcher': 'Write|Edit', 'hooks': [
        {'type': 'command', 'command': (
            f'{shlex.quote(python)} {shlex.quote(str(REPO / "harness" / "claude_/hook/claude_hook_dispatch.py"))} pre-write')}]}]}}),
        encoding='utf-8')
    return settings


def _dispatch_pre_write_cmds(data):
    return [entry['command'] for group in data['hooks'].get('PreToolUse', [])
            for entry in group['hooks'] if entry['command'].endswith(' pre-write')]


def test_stale_hook_entry_is_rewritten_not_duplicated(tmp_path):
    """Перезапуск setup меняет интерпретатор в своей записи, не заводя вторую такую же."""
    root = _project(tmp_path)
    settings = _stale_settings(root)
    report = project_setup_claude_hooks(root, 'project')
    data = json.loads(settings.read_text(encoding='utf-8'))
    cmds = _dispatch_pre_write_cmds(data)
    assert len(cmds) == 1, 'обновление не плодит дублей'
    assert cmds[0].split()[0] == sys.executable                    # интерпретатор — рабочий
    assert report['updated']
    assert report['added'], 'остальные обязательные хуки дописаны как обычно'

    before = settings.read_bytes()
    again = project_setup_claude_hooks(root, 'project')
    assert settings.read_bytes() == before                      # третий проход — ни байта
    assert again['updated'] == 0 and again['backup'] == ''


def test_hook_check_spots_stale_interpreter(tmp_path):
    """Зарегистрирован — не значит жив: doctor красит хук с устаревшим интерпретатором в жёлтый."""
    root = _project(tmp_path)
    _stale_settings(root)
    rows = [row for row in _rows(root) if row['group'] == 'claude code'
            and row['name'].startswith('хук:') and row['ok'] is not False]
    assert any('устарел' in row['detail'] for row in rows)


def test_setup_json_carries_venv_report(tmp_path):
    root = _project(tmp_path)
    _capture(root)                                            # раскладка: settings ещё нет
    code, text = _capture(root, ['--json'])
    data = json.loads(text)
    assert set(data) >= {'ok', 'root', 'init', 'venv', 'hooks', 'checks'}
    assert data['venv']['state'] == 'ok'                        # стенд fixtures-а


def test_venv_failure_is_a_red_line_but_files_stay(tmp_path, monkeypatch):
    """Отказ установки — красная строка и rc≠0, а разложенные файлы остаются разложенными."""
    root = _project(tmp_path)
    monkeypatch.setattr(project_setup, 'project_venv_ensure',
                        lambda root='.', no_venv=False, say=None:
                        {'state': 'failed', 'python': '', 'lines': ['  pip не прошёл'],
                         'error': 'зависимости в .venv не встали: сеть — починка вручную',
                         'reboot': False})
    code, text = _capture(root)
    assert code == 1 and '❌ зависимости в .venv не встали' in text
    assert (root / PROJECT_TOOLS_FIND_FILE).is_file()         # файлы к этому моменту на месте


def test_setup_reboots_into_fresh_venv_only_once(tmp_path, monkeypatch):
    """Свежесозданный venv — перезапуск тем же процессом с охраной; повторный запрет охраны."""
    seen = {}

    def fake_execve(path, argv, env):
        seen.update(path=path, argv=list(argv), env=dict(env))
        raise SystemExit(42)

    def created(root='.', no_venv=False, say=None):
        return {'state': 'created', 'python': sys.executable,
                'lines': ['+ .venv нет — создаю'], 'error': '', 'reboot': True}

    root = _project(tmp_path)
    monkeypatch.setattr(project_setup, 'project_venv_ensure', created)
    monkeypatch.setattr(project_setup.os, 'execve', fake_execve)
    monkeypatch.delenv(project_setup.PROJECT_SETUP_REBOOT_ENV, raising=False)
    with pytest.raises(SystemExit) as got:
        _run(root, ['--claude-hooks'])
    assert got.value.code == 42
    assert seen['path'] == sys.executable
    assert seen['argv'][1:3] == ['-m', 'project_.project_setup']
    assert seen['argv'][-2:] == ['--root', str(root.resolve())]
    assert seen['env'][project_setup.PROJECT_SETUP_REBOOT_ENV] == '1'      # второй раз не прыгнет
    assert str(project_setup.PROJECT_SETUP_MODULES_DIR) in seen['env']['PYTHONPATH']

    # охрана уже в окружении ( fixtures / пережитый reboot ) — execve не зовётся вообще
    seen.clear()
    monkeypatch.setenv(project_setup.PROJECT_SETUP_REBOOT_ENV, '1')
    monkeypatch.setattr(project_setup.os, 'execve',
                        lambda *a, **k: pytest.fail('под охраной перезапуск не нужен'))
    code = _run(root, [])
    assert code == 1                                          # дошёл до чеклиста своим ходом


def _enable_plugin():
    """Плагин clacoto включён в пользовательских настройках (подменной home)."""
    user = Path(os.environ['HOME']) / '.claude'
    user.mkdir(parents=True, exist_ok=True)
    (user / 'settings.json').write_text(
        json.dumps({'enabledPlugins': {'clacoto@clacoto': True}}), encoding='utf-8')


def test_claude_hooks_skip_when_plugin_enabled(tmp_path):
    """Включённый плагин приносит хуки собой — setup не трогает settings.json совсем.

    Копия хука в плагине с записью в настройках не дедуплицируется: дописанные рядом
    строки значили бы двойной зов каждой заставы.
    """
    root = _project(tmp_path)
    _enable_plugin()
    report = project_setup_claude_hooks(root)
    assert report.get('plugin') and not report['added']
    assert not (root / '.claude' / 'settings.local.json').exists()
    assert not (Path(os.environ['HOME']) / '.claude' / 'settings.json').read_text().count('hooks')


def test_hook_state_marks_plugin_registration(tmp_path):
    """Чеклист хуков: с включённым плагином всё «из плагина clacoto», без него — пусто."""
    root = _project(tmp_path)
    checks = project_setup._project_setup_hook_checks(root)
    assert all(ok is False or ok is None for ok, _ in (c.run() for c in checks))  # без плагина — не зарегистрирован
    _enable_plugin()
    checks = project_setup._project_setup_hook_checks(root)
    assert all(c.run()[0] is True and 'плагина clacoto' in c.run()[1] for c in checks)
