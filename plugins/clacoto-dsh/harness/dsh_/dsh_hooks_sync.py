"""Машинная настройка плагина clacoto-dsh: файл хуков DSH и ссылка `dsh-board`.

Два машинных следа плагина (команда `dsh-board hooks-sync`):

* `~/.dsh/claude-hooks.json` — хуки DSH под ТЕКУЩИЕ пути плагина: каждая запись
  `hooks/hooks.json` плагина превращается в абсолютную строку
  `sh "<корень>/scripts/hook.sh" <хук>` с тем же timeout. Существующий файл перед
  перезаписью сохраняется в `claude-hooks.json.bak`.
* `~/.local/bin/dsh-board` — ссылка на `bin/dsh-board` плагина: одна на машину;
  чужой существующий файл не перетирается (про ошибку сообщаем, `--force`
  пересоздаёт).

`--dry-run` печатает диф и ничего не меняет — чтобы увидеть, что sync сделает с живым
домом, до самого sync. Тесты зовут это с временным HOME и настоящий не трогают.
"""
import difflib
import json
import os
from pathlib import Path

# Корень плагина: env-указатель (тот же, что у запускателя hook.sh) или от этого файла.
DSH_HOOKS_SYNC_ROOT_ENV = 'CLACOTO_DSH_ROOT'
# Файл хуков и ссылка внутри HOME.
DSH_HOOKS_SYNC_FILE = Path('.dsh') / 'claude-hooks.json'
DSH_HOOKS_SYNC_BIN = Path('.local') / 'bin' / 'dsh-board'
# Суффикс резервной копии существующего файла хуков.
DSH_HOOKS_SYNC_BACKUP = '.bak'


def dsh_hooks_sync_root(root=None) -> Path:
    """Корень плагина: аргумент, иначе env `CLACOTO_DSH_ROOT`, иначе место этого модуля."""
    if root:
        return Path(root).resolve()
    env = os.environ.get(DSH_HOOKS_SYNC_ROOT_ENV, '').strip()
    if env:
        return Path(env).resolve()
    # harness/dsh_/этот файл — до корня плагина два этажа вверх.
    return Path(__file__).resolve().parents[2]


def dsh_hooks_sync_text(root: Path) -> str:
    """Содержимое `claude-hooks.json` под этот корень плагина: абсолютные пути, shell-форма."""
    data = json.loads((root / 'hooks' / 'hooks.json').read_text(encoding='utf-8'))
    hooks = {}
    for event, groups in (data.get('hooks') or {}).items():
        rows = []
        for group in groups:
            row = {'matcher': group['matcher'], 'hooks': []} if group.get('matcher') else {'hooks': []}
            for hook in group.get('hooks') or []:
                arg = (hook.get('args') or [''])[0] or hook.get('command', '')
                entry = {'command': f'sh "{root}/scripts/hook.sh" "{arg}"'}
                if hook.get('timeout'):
                    entry['timeout'] = hook['timeout']
                row['hooks'].append(entry)
            rows.append(row)
        hooks[event] = rows
    return json.dumps({'hooks': hooks}, indent=2, ensure_ascii=False) + '\n'


def dsh_hooks_sync_run(root=None, home=None, dry_run=False, force=False) -> int:
    """Один проход hooks-sync: напечатать что изменится и (без `--dry-run`) сделать."""
    root = dsh_hooks_sync_root(root)
    home = Path(home) if home else Path.home()
    target = home / DSH_HOOKS_SYNC_FILE
    want = dsh_hooks_sync_text(root)
    have = target.read_text(encoding='utf-8', errors='replace') if target.is_file() else ''
    if have == want:
        print(f'= {target} — уже совпадает с плагином {root}')
    elif dry_run:
        print(f'~ {target} — будет перезаписан из {root} (резерва .bak):')
        print(''.join(difflib.unified_diff(
            have.splitlines(True), want.splitlines(True),
            fromfile=str(target), tofile=f'{target} (новый)')), end='')
    else:
        if have:
            backup = target.with_name(target.name + DSH_HOOKS_SYNC_BACKUP)
            backup.write_text(have, encoding='utf-8')
            print(f'- резерв: {backup}')
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(want, encoding='utf-8')
        print(f'- {target} — записан из {root}')
    _dsh_hooks_sync_link(home / DSH_HOOKS_SYNC_BIN, root / 'bin' / 'dsh-board',
                         dry_run=dry_run, force=force)
    return 0


def _dsh_hooks_sync_link(link: Path, entry: Path, dry_run: bool, force: bool) -> None:
    """Ссылка `~/.local/bin/dsh-board` на вход плагина — те же правила, что у `cct`."""
    if not entry.is_file():
        print(f'! {entry} — вход плагина не найден, ссылка не создаётся')
        return
    if link.is_symlink() and link.resolve() == entry.resolve():
        print(f'= {link} — уже на месте')
        return
    if dry_run:
        if link.is_symlink() or link.exists():
            what = 'пересоздать' if force else 'оставить (чужой файл или иная ссылка); want'
            print(f'~ {link} — {what} {entry}')
        else:
            print(f'+ {link} -> {entry}')
        return
    if (link.is_symlink() or link.exists()) and not force:
        print(f'! {link} — чужой файл, не трогаем; разберитесь руками или --force')
        return
    try:
        link.parent.mkdir(parents=True, exist_ok=True)
        if link.is_symlink() or link.exists():
            link.unlink()
        link.symlink_to(entry)
        print(f'- {link} -> {entry}')
    except OSError as exc:
        print(f'! {link}: {exc}')