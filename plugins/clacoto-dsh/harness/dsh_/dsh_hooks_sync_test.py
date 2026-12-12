"""`dsh_hooks_sync_test`: hooks-sync пишет в подменный HOME и настоящий не трогает.

Четыре вещи, за которые здесь держатся: `--dry-run` ничего не пишет, но показывает диф;
обычный проход пишет `~/.dsh/claude-hooks.json` из текущих путей ОБОИХ плагинов —
записи clacoto раскрытыми группами и абсолютными файлами, всё через запускатель
плагина (резерва старого файла — `.bak`) — и ставит ссылку `~/.local/bin/dsh-board`
на вход плагина; чужой существующий файл по пути ссылки без `--force` не перетирается.
"""
import json

from dsh_.dsh_hooks_sync import DSH_HOOKS_SYNC_BIN, DSH_HOOKS_SYNC_FILE, dsh_hooks_sync_root, \
    dsh_hooks_sync_run

PLUGIN = dsh_hooks_sync_root()
CORE = PLUGIN.parents[1]                      # clacoto: рабочая копия, <корень>/plugins/...
LAUNCH = f'sh "{PLUGIN}/scripts/hook.sh"'


def _commands(data):
    return [hook['command'] for hooks in data['hooks'].values()
            for group in hooks for hook in group['hooks']]


def test_root_is_the_plugin_dir():
    """Корень по умолчанию — каталог плагина: файл хуков и вход `dsh-board` на месте."""
    assert PLUGIN.name == 'clacoto-dsh'
    assert (PLUGIN / 'hooks' / 'hooks.json').is_file()
    assert (PLUGIN / 'bin' / 'dsh-board').is_file()


def test_dry_run_writes_nothing(tmp_path, capsys):
    """Показывает, что будет, и не создаёт ни файла хуков, ни ссылки."""
    assert dsh_hooks_sync_run(root=PLUGIN, home=tmp_path, dry_run=True) == 0
    out = capsys.readouterr().out
    assert 'будет перезаписан' in out
    assert 'hook.sh' in out                              # в дифе — shell-форма записи
    assert not (tmp_path / DSH_HOOKS_SYNC_FILE).exists()
    assert not (tmp_path / DSH_HOOKS_SYNC_BIN).exists()


def test_run_writes_file_and_link(tmp_path):
    """Обычный проход: файл хуков из абсолютных путей обоих плагинов и ссылка на вход."""
    assert dsh_hooks_sync_run(root=PLUGIN, home=tmp_path) == 0
    data = json.loads((tmp_path / DSH_HOOKS_SYNC_FILE).read_text(encoding='utf-8'))
    stop = [hook for group in data['hooks']['Stop'] for hook in group['hooks']]
    assert any('claude_hook_dsh_wait.py' in hook['command'] for hook in stop)
    assert all(hook['command'].startswith(f'{LAUNCH} ')
               for hooks in data['hooks'].values() for group in hooks for hook in group['hooks'])
    link = tmp_path / DSH_HOOKS_SYNC_BIN
    assert link.is_symlink() and link.resolve() == (PLUGIN / 'bin' / 'dsh-board').resolve()


def test_both_plugins_in_one_file(tmp_path):
    """Мост — один файл на оба плагина: заставы clacoto зовёт запускатель плагина."""
    assert dsh_hooks_sync_run(root=PLUGIN, home=tmp_path) == 0
    data = json.loads((tmp_path / DSH_HOOKS_SYNC_FILE).read_text(encoding='utf-8'))
    commands = _commands(data)
    # файл clacoto — абсолютный, а зовёт его запускатель clacoto-dsh: один Python-след
    deploy = [c for c in commands if 'claude_gate_deploy.py' in c]
    assert deploy and deploy[0].startswith(f'{LAUNCH} "{CORE}/')
    # группа `pre-write` раскрыта: в hooks.json её нет поимённо, в мосте — оба файла
    assert any('claude_gate_tool_exists_check.py' in c for c in commands)
    assert any('claude_gate_find_first.py' in c for c in commands)
    # хуки самого плагина — тоже здесь же
    assert any('claude_hook_dsh_mode.py' in c for c in commands)


def test_matchers_in_both_registers(tmp_path):
    """Matcher'ы в обоих регистрах: DSH приводит имена инструментов к нижнему регистру."""
    assert dsh_hooks_sync_run(root=PLUGIN, home=tmp_path) == 0
    data = json.loads((tmp_path / DSH_HOOKS_SYNC_FILE).read_text(encoding='utf-8'))
    matchers = [group['matcher'] for hooks in data['hooks'].values()
                for group in hooks if group.get('matcher')]
    assert any('Bash' in m and 'bash' in m for m in matchers)
    assert any('NotebookEdit' in m and 'notebookedit' in m for m in matchers)


def test_session_group_not_in_bridge(tmp_path, capsys):
    """Группа `session` — не заступа: в мост не кладётся, но о пропуске сказано."""
    assert dsh_hooks_sync_run(root=PLUGIN, home=tmp_path) == 0
    out = capsys.readouterr().out
    assert 'session' in out                                  # пропуск назван вслух
    data = json.loads((tmp_path / DSH_HOOKS_SYNC_FILE).read_text(encoding='utf-8'))
    assert not any(c.endswith('"session"') for c in _commands(data))
    # на SessionStart остаётся только rearm самого плагина
    start = [hook for group in data['hooks']['SessionStart'] for hook in group['hooks']]
    assert len(start) == 1 and 'claude_hook_dsh_rearm.py' in start[0]['command']


def test_run_is_idempotent(tmp_path, capsys):
    """Второй проход ничего не переписывает и резерву не создаёт."""
    dsh_hooks_sync_run(root=PLUGIN, home=tmp_path)
    capsys.readouterr()
    assert dsh_hooks_sync_run(root=PLUGIN, home=tmp_path) == 0
    out = capsys.readouterr().out
    assert 'уже совпадает' in out and 'уже на месте' in out
    assert '.bak' not in out


def test_restart_note_after_write(tmp_path, capsys):
    """После записи — строка о перезапуске хоста: файл читается только на старте."""
    dsh_hooks_sync_run(root=PLUGIN, home=tmp_path)
    out = capsys.readouterr().out
    assert 'перезапустите' in out and 'только на старте' in out
    dsh_hooks_sync_run(root=PLUGIN, home=tmp_path)        # не писал — нечего и напоминать
    assert 'перезапустите' not in capsys.readouterr().out


def test_existing_file_gets_backup(tmp_path):
    """Старый файл хуков сохраняется в `.bak` перед перезаписью."""
    target = tmp_path / DSH_HOOKS_SYNC_FILE
    target.parent.mkdir(parents=True)
    target.write_text('{"hooks": {}}', encoding='utf-8')
    dsh_hooks_sync_run(root=PLUGIN, home=tmp_path)
    assert (target.with_name(target.name + '.bak')).read_text(encoding='utf-8') == '{"hooks": {}}'


def test_foreign_file_not_touched_without_force(tmp_path):
    """Чужой файл по пути ссылки не перетирается; `--force` пересоздаёт."""
    link = tmp_path / DSH_HOOKS_SYNC_BIN
    link.parent.mkdir(parents=True)
    link.write_text('#!/bin/sh\n', encoding='utf-8')
    dsh_hooks_sync_run(root=PLUGIN, home=tmp_path)
    assert link.read_text(encoding='utf-8') == '#!/bin/sh\n'
    dsh_hooks_sync_run(root=PLUGIN, home=tmp_path, force=True)
    assert link.is_symlink() and link.resolve() == (PLUGIN / 'bin' / 'dsh-board').resolve()

def test_entries_have_type_and_timeout():
    """Каждая запись — по формату хуков Claude Code: `type` и потолок времени."""
    from dsh_.dsh_hooks_sync import dsh_hooks_sync_text
    data = json.loads(dsh_hooks_sync_text(PLUGIN, CORE))
    rows = [hook for groups in data['hooks'].values() for group in groups for hook in group['hooks']]
    assert rows and all(h['type'] == 'command' and h['timeout'] for h in rows)
