"""Машинная настройка плагина clacoto-dsh: файл хуков DSH и ссылка `dsh-board`.

Два машинных следа плагина (команда `dsh-board hooks-sync`):

* `~/.dsh/claude-hooks.json` — хуки ОБОИХ плагинов под ТЕКУЩИЕ пути: каждая запись
  `hooks/hooks.json` превращается в абсолютную строку
  `sh "<корень clacoto-dsh>/scripts/hook.sh" "<абсолютный файл хука>"` со своим
  timeout. Группы диспетчера (`pre-write`, `pre-bash`, `post-bash`) раскрываются в
  отдельные файлы — мост не знает про `claude_plugin_hook.py` и не зависит от него;
  за то же отвечает новая ветка запускателя: абсолютный путь идёт напрямую.
  Matcher'ы пишутся в обоих регистрах (`Bash|bash`): DSH приводит имена инструментов
  к нижнему регистру, клаусд — к своему виду. Существующий файл перед перезаписью
  сохраняется в `claude-hooks.json.bak`.
  Из clacoto сюда не едет только группа `session` (SessionStart): это обслуживание
  venv, не заступа, и живым домом она никогда не регистрировалась.
  ⚠ Хост читает `claude-hooks.json` только на старте: после записи печатаем напоминание
  перезапустить хост — до перезапуска он держит в памяти прежний список хуков.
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
# Явный указатель корня clacoto — тот же, что у запускателя хуков (clacoto_root.sh).
DSH_HOOKS_SYNC_CLACOTO_ENV = 'CLACOTO_ROOT'
# Файл хуков и ссылка внутри HOME.
DSH_HOOKS_SYNC_FILE = Path('.dsh') / 'claude-hooks.json'
DSH_HOOKS_SYNC_BIN = Path('.local') / 'bin' / 'dsh-board'
# Суффикс резервной копии существующего файла хуков.
DSH_HOOKS_SYNC_BACKUP = '.bak'
# Группы, в мост не идущие: `session` — обслуживание venv, не заступа (см. докстринг).
# Потолок времени записи, у которой в hooks.json своего нет (раскрытые группы).
DSH_HOOKS_SYNC_TIMEOUT = 30
DSH_HOOKS_SYNC_SKIP = ('session',)


def dsh_hooks_sync_root(root=None) -> Path:
    """Корень плагина: аргумент, иначе env `CLACOTO_DSH_ROOT`, иначе место этого модуля."""
    if root:
        return Path(root).resolve()
    env = os.environ.get(DSH_HOOKS_SYNC_ROOT_ENV, '').strip()
    if env:
        return Path(env).resolve()
    # harness/dsh_/этот файл — до корня плагина два этажа вверх.
    return Path(__file__).resolve().parents[2]


def dsh_hooks_sync_clacoto_root(root: Path, home=None):
    """Корень clacoto для этого плагина: env, сосед двумя этажами выше, установка маркетплейса."""
    env = os.environ.get(DSH_HOOKS_SYNC_CLACOTO_ENV, '').strip()
    if env and _clacoto_is_root(Path(env)):
        return Path(env).resolve()
    sibling = root.parent.parent          # рабочая копия: <корень>/plugins/clacoto-dsh
    if _clacoto_is_root(sibling):
        return sibling.resolve()
    return _clacoto_installed(home)


def _clacoto_is_root(path: Path) -> bool:
    """Примета корня clacoto — запускатель логики на своём месте (тот же, что у sh-поиска)."""
    return (path / 'harness' / 'claude_' / 'plugin' / 'claude_plugin_hook.py').is_file()


def _clacoto_installed(home=None):
    """Установка Claude Code: installPath карточки `clacoto@*` из installed_plugins.json."""
    home = Path(home) if home else Path.home()
    try:
        with open(home / '.claude' / 'plugins' / 'installed_plugins.json', encoding='utf-8') as fh:
            data = json.load(fh)
    except (OSError, ValueError):
        return None

    found = []

    def walk(node):
        if isinstance(node, dict):
            for key, val in node.items():
                if key.startswith('clacoto@') and isinstance(val, dict):
                    path = val.get('installPath') or val.get('path')
                    if path:
                        found.append(path)
                else:
                    walk(val)
        elif isinstance(node, list):
            for val in node:
                walk(val)

    walk(data)
    for one in found:
        if _clacoto_is_root(Path(one)):
            return Path(one).resolve()
    return None


def _matcher_both(matcher):
    """Matcher в обоих регистрах: DSH приводит имена инструментов к нижнему регистру."""
    tokens = [one for one in str(matcher or '').split('|') if one]
    both = list(tokens)
    both += [one.lower() for one in tokens if one.lower() != one and one.lower() not in tokens]
    return '|'.join(both)


def dsh_hooks_sync_text(root: Path, clacoto=None, notes=None) -> str:
    """Содержимое `claude-hooks.json` под эти корни: абсолютные пути, shell-форма."""
    root = Path(root)
    clacoto = Path(clacoto) if clacoto else dsh_hooks_sync_clacoto_root(root)
    launcher = str(root / 'scripts' / 'hook.sh')
    hooks = {}
    if clacoto is not None:
        _rows_into(hooks, Path(clacoto) / 'hooks' / 'hooks.json', Path(clacoto), launcher, notes)
    _rows_into(hooks, root / 'hooks' / 'hooks.json', root, launcher, notes)
    return json.dumps({'hooks': hooks}, indent=2, ensure_ascii=False) + '\n'


def _rows_into(hooks, hooks_file, base, launcher, notes):
    """Записи одного `hooks/hooks.json` в общий словарь событий."""
    try:
        data = json.loads(hooks_file.read_text(encoding='utf-8'))
    except OSError:
        if notes is not None:
            notes.append(f'! {hooks_file} — не прочитан, записи этого плагина пропущены')
        return
    groups = _dispatch_groups()
    for event, groups_rows in (data.get('hooks') or {}).items():
        for group in groups_rows:
            row = {'hooks': []}
            if group.get('matcher'):
                row['matcher'] = _matcher_both(group['matcher'])
            for hook in group.get('hooks') or []:
                arg = (hook.get('args') or [''])[0] or hook.get('command', '')
                if arg in DSH_HOOKS_SYNC_SKIP:
                    if notes is not None:
                        notes.append(f'= {arg} — в мост не кладётся (не заступа; см. докстринг)')
                    continue
                files = groups.get(arg) or (arg,)    # группа — файлы, путь — сам файл
                seen = set()
                for one in files:
                    if one in seen:
                        continue
                    seen.add(one)
                    # `type` — обязательное поле формата хуков Claude Code; потолок времени
                    # раскрытой группы не наследуется построчно — берём свой или 30 с.
                    entry = {'type': 'command',
                             'command': f'sh "{launcher}" "{(base / one).resolve()}"',
                             'timeout': hook.get('timeout') or DSH_HOOKS_SYNC_TIMEOUT}
                    row['hooks'].append(entry)
            if row['hooks']:
                hooks.setdefault(event, []).append(row)


def _dispatch_groups():
    """Группы диспетчера clacoto — та же таблица, что у запускателя `hook.sh`."""
    from claude_.plugin.claude_plugin_launcher import CLAUDE_PLUGIN_LAUNCHER_GROUPS
    return CLAUDE_PLUGIN_LAUNCHER_GROUPS


def dsh_hooks_sync_run(root=None, home=None, dry_run=False, force=False) -> int:
    """Один проход hooks-sync: напечатать что изменится и (без `--dry-run`) сделать."""
    root = dsh_hooks_sync_root(root)
    home = Path(home) if home else Path.home()
    notes = []
    want = dsh_hooks_sync_text(root, notes=notes)
    for note in notes:
        print(note)
    target = home / DSH_HOOKS_SYNC_FILE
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
        print('⚠ хост читает этот файл только на старте: чтобы хуки применились, перезапустите\n'
              '  службу хоста (например, `sudo systemctl restart dsh-host`) или сам хост, как\n'
              '  он запущен, — до перезапуска хуки идут по старому списку, а указывающие на\n'
              '  прежние пути завершаются кодом 2, то есть блокируют каждый вызов')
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
