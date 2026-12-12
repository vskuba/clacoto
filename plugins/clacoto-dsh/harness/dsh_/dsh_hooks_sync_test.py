"""`dsh_hooks_sync_test`: hooks-sync пишет в подменный HOME и настоящий не трогает.

Три вещи, за которые здесь держатся: `--dry-run` ничего не пишет, но показывает диф;
обычный проход пишет `~/.dsh/claude-hooks.json` из текущих путей плагина (резерва старого
файла — `.bak`) и ставит ссылку `~/.local/bin/dsh-board` на вход плагина; чужой
существующий файл по пути ссылки без `--force` не перетирается.
"""
import json

from dsh_.dsh_hooks_sync import DSH_HOOKS_SYNC_BIN, DSH_HOOKS_SYNC_FILE, dsh_hooks_sync_root, \
    dsh_hooks_sync_run

PLUGIN = dsh_hooks_sync_root()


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
    """Обычный проход: файл хуков из абсолютных путей плагина и ссылка на вход."""
    assert dsh_hooks_sync_run(root=PLUGIN, home=tmp_path) == 0
    data = json.loads((tmp_path / DSH_HOOKS_SYNC_FILE).read_text(encoding='utf-8'))
    stop = [hook for group in data['hooks']['Stop'] for hook in group['hooks']]
    assert any('claude_hook_dsh_wait.py' in hook['command'] for hook in stop)
    assert all(hook['command'].startswith(f'sh "{PLUGIN}/scripts/hook.sh"')
               for hooks in data['hooks'].values() for group in hooks for hook in group['hooks'])
    link = tmp_path / DSH_HOOKS_SYNC_BIN
    assert link.is_symlink() and link.resolve() == (PLUGIN / 'bin' / 'dsh-board').resolve()


def test_run_is_idempotent(tmp_path, capsys):
    """Второй проход ничего не переписывает и резерву не создаёт."""
    dsh_hooks_sync_run(root=PLUGIN, home=tmp_path)
    capsys.readouterr()
    assert dsh_hooks_sync_run(root=PLUGIN, home=tmp_path) == 0
    out = capsys.readouterr().out
    assert 'уже совпадает' in out and 'уже на месте' in out
    assert '.bak' not in out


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