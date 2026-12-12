"""
Тесты диспетчера хуков: один stdin на группу, порядок проверок, «первая находка
берёт», спотыль одной не глушит группу, таблица не разъезжается с заставой.

Настоящие модули застав, подменённые только `_look`: проверяется проводка —
кого диспетчер зовёт, в каком порядке и что делает с ответом, — а не предмет
каждой заставы, у той свои тесты.
"""
import json
import subprocess
import sys
from pathlib import Path

import claude_hook.claude_hook_dispatch as dispatch
import claude_hook.claude_hook_recipe_show as recipe_show
import claude_hook.claude_hook_tool_usage as tool_usage
import claude_hook.gate.claude_hook_gate_deploy as deploy
import claude_hook.gate.claude_hook_gate_find_first as find_first
import claude_hook.gate.claude_hook_gate_tool_exists_check as tool_exists

BASH = {'tool_name': 'Bash', 'tool_input': {'command': 'ls'}, 'cwd': '.'}
WRITE = {'tool_name': 'Edit', 'tool_input': {'file_path': 'a.py'}, 'cwd': '.'}


def test_groups_cover_grouped_hooks_of_the_table():
    """Каждый групповой хук таблицы project_setup стоит в своей группе — и наоборот."""
    from project_.project_setup import PROJECT_SETUP_HOOKS

    table = {(spec['group'], spec['file']) for spec in PROJECT_SETUP_HOOKS if spec.get('group')}
    wired = {(group, dispatch.CLAUDE_HOOK_DISPATCH_CHECKS[name]['file'])
             for group, names in dispatch.CLAUDE_HOOK_DISPATCH_GROUPS.items() for name in names}

    assert table == wired


def test_check_tools_match_their_own_gate():
    """Инструменты в таблице диспетчера — те же, что у самой заставы: проводка не ширит и не сузит."""
    assert dispatch.CLAUDE_HOOK_DISPATCH_CHECKS['find_first']['tools'] \
        == find_first.CLAUDE_HOOK_GATE_FIND_FIRST_TOOLS
    assert dispatch.CLAUDE_HOOK_DISPATCH_CHECKS['tool_exists']['tools'] \
        == tool_exists.CLAUDE_HOOK_GATE_TOOL_EXISTS_CHECK_TOOLS
    assert dispatch.CLAUDE_HOOK_DISPATCH_CHECKS['deploy']['tools'] \
        == deploy.CLAUDE_HOOK_GATE_DEPLOY_TOOLS


def test_first_note_blocks_and_silences_the_rest(monkeypatch, capsys):
    """Первая находка отменяет вызов; остальные проверки не зовутся: дважды Claude не слушает."""
    calls = []
    monkeypatch.setattr(find_first, '_look', lambda data: calls.append('find') or 'найдено прежде')
    monkeypatch.setattr(deploy, '_look', lambda data: calls.append('deploy') or '')

    assert dispatch.claude_hook_dispatch_run('pre-bash', BASH) == 2
    assert calls == ['find']
    assert 'найдено прежде' in capsys.readouterr().err


def test_second_check_speaks_when_first_is_silent(monkeypatch, capsys):
    """Молчавшая первая — не основание молчать второй: проверка за проверкой, пока группа цела."""
    monkeypatch.setattr(find_first, '_look', lambda data: '')
    monkeypatch.setattr(deploy, '_look', lambda data: 'выкладка остановлена')

    assert dispatch.claude_hook_dispatch_run('pre-bash', BASH) == 2
    assert 'выкладка остановлена' in capsys.readouterr().err


def test_checks_run_in_table_order(monkeypatch):
    """Порядок проверок в группе — порядок таблицы: «сначала поиск» прежде «есть ли готовое»."""
    calls = []
    monkeypatch.setattr(find_first, '_look', lambda data: calls.append('find') or '')
    monkeypatch.setattr(tool_exists, '_look', lambda data: calls.append('exists') or '')

    assert dispatch.claude_hook_dispatch_run('pre-write', WRITE) == 0
    assert calls == ['find', 'exists']


def test_other_tool_passes_without_touching_checks(monkeypatch):
    """Не их инструмент — ни одна проверка группы не позвана, молча и с нулём."""
    def _never(data):
        raise AssertionError('звать не следовало')

    for gate in (find_first, tool_exists, deploy):
        monkeypatch.setattr(gate, '_look', _never)

    assert dispatch.claude_hook_dispatch_run('pre-bash', {'tool_name': 'Read'}) == 0
    assert dispatch.claude_hook_dispatch_run('pre-write', {'tool_name': 'Read'}) == 0


def test_broken_check_does_not_silence_the_group(monkeypatch, capsys):
    """Спотыль одной проверки — строка в stderr, группа идёт дальше; молчание поломки недопустимо."""
    def _boom(data):
        raise RuntimeError('проверка сломалась')

    monkeypatch.setattr(find_first, '_look', _boom)
    monkeypatch.setattr(deploy, '_look', lambda data: 'второй сказал')

    assert dispatch.claude_hook_dispatch_run('pre-bash', BASH) == 2

    err = capsys.readouterr().err
    assert 'сорвалась' in err and 'второй сказал' in err


def test_broken_module_still_passes_group(monkeypatch, capsys):
    """Застава, которую даже не импортировать, — та же судьба: stderr и следующие проверки."""
    monkeypatch.setitem(dispatch.CLAUDE_HOOK_DISPATCH_CHECKS, 'deploy',
                        {'file': 'claude_/hook/gate/claude_hook_gate_deploy.py',
                         'module': 'no_such_module_zz9', 'look': '_look', 'tools': ('Bash',)})
    monkeypatch.setattr(find_first, '_look', lambda data: '')

    assert dispatch.claude_hook_dispatch_run('pre-bash', BASH) == 0
    assert 'сорвалась' in capsys.readouterr().err


def test_post_bash_checks_never_block(monkeypatch):
    """Post-группа отменять нечего: ни показ, ни журнал не дают находок и не блокируют."""
    monkeypatch.setattr(recipe_show, 'claude_hook_recipe_show_say', lambda data: 0)
    monkeypatch.setattr(tool_usage, 'claude_hook_tool_usage_check', lambda data: '')

    assert dispatch.claude_hook_dispatch_run('post-bash', BASH) == 0


def test_main_reads_stdin_once(monkeypatch, capsys):
    """Ради этого всё и затевалось: трубу читаем один раз на всю группу."""
    reads = []

    class _Stdin:
        def read(self):
            reads.append(1)

            return json.dumps(BASH)

    monkeypatch.setattr(sys, 'stdin', _Stdin())
    monkeypatch.setattr(find_first, '_look', lambda data: '')
    monkeypatch.setattr(deploy, '_look', lambda data: '')

    assert dispatch.main(['pre-bash']) == 0
    assert len(reads) == 1


def test_main_without_group_passes_with_note(capsys):
    """Команда без группы — пропуск с подсказкой: неверно записанный хук не должен глушить работу."""
    assert dispatch.main([]) == 0
    assert 'употребление' in capsys.readouterr().err


def test_cli_unknown_group_passes(capsys):
    """Живой запуск: неизвестная группа — код 0 и строка в stderr, stdin не важен."""
    got = subprocess.run([sys.executable, str(Path(dispatch.__file__)), 'bogus-group-zz'],
                         input=json.dumps(BASH), capture_output=True, text=True, check=False)

    assert got.returncode == 0 and 'неизвестна' in got.stderr
