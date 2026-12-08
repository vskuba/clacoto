"""
Файл прогона: каждый вызов наружу — отдельный timestamped-файл, который не перезаписывается.

Инструменты, которые ходят в живые среды (API партнёра, платёжная страница, вебхук),
оставляют после себя вопрос «что реально ушло и вернулось». Ответ, записанный в один
`last_run.json`, перетирается следующим запуском — и по тикуту ровно того ответа уже нет.
Здесь каждый прогон — отдельный файл `<YYYYmmdd-HHMMSS>-<cmd>-<uuid8>.json`: имя само
разводит одноимённые прогоны, а `O_EXCL` не даёт промахнуться по уже существующему файлу
даже при столкновении имён.

Права — 0600 на файл, 0700 на каталог: в прогоне ответы живой среды с токенами и
пациентскими полями, наружу такие файлы не несут.

    from project_.project_run_artifact import project_run_save
    project_run_save({'status': 200, 'sent': {...}}, cmd='deposit')
"""
import json
import os
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

from project_.project_keys import project_keys_root
from project_.project_tools import project_tools_project

# Сколько имён подряд пробуем, прежде чем признать каталог занятым. Столкновение uuid8
# в одну секунду — шанс на порядки меньше разумного, но цикл короткий и без него: лучше
# пять попыток, чем молчаливая перезапись.
PROJECT_RUN_TRIES = 5


def project_run_save(payload, cmd: str = 'run', runs_dir: str = '') -> Path:
    """
    Сохранить прогон timestamped-файлом 0600 и вернуть путь — не перезаписывает никогда.

    Ищут словами: записать что ушло и вернулось; сохранить ответ среды по тикету;
    артефакт прогона.

    Args:
        payload: dict (дописывается `saved_at`) или любое значение — тогда под ключом
            `payload`; datetime сериализуются как строки.
        cmd: подпись команды в имени файла; небуквенные символы сворачиваются в `-`.
        runs_dir: куда писать; пусто — `~/.cache/<имя проекта>/runs`.

    Returns:
        Путь созданного файла.

    Raises:
        RuntimeError: пять имён подряд заняты (практически не случается).
    """
    folder = Path(runs_dir) if runs_dir else project_run_dir()
    folder.mkdir(parents=True, mode=0o700, exist_ok=True)
    record = dict(payload) if isinstance(payload, dict) else {'payload': payload}
    record.setdefault('saved_at', datetime.now(timezone.utc).isoformat())
    raw = json.dumps(record, ensure_ascii=False, indent=2, default=str)
    stamp = time.strftime('%Y%m%d-%H%M%S')
    safe = ''.join(ch if ch.isalnum() or ch in '-_.' else '-' for ch in str(cmd)) or 'run'
    for _ in range(PROJECT_RUN_TRIES):
        path = folder / f'{stamp}-{safe}-{uuid.uuid4().hex[:8]}.json'
        try:
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        except FileExistsError:
            continue
        with os.fdopen(fd, 'w') as handle:
            handle.write(raw)
        return path
    raise RuntimeError(f'не удалось создать файл прогона в {folder}: имена заняты')


def project_run_dir() -> Path:
    """Каталог прогонов по умолчанию: `~/.cache/<имя проекта>/runs`, имя — как в журнале."""
    # Имя — то же, что в журнале запусков; корень передаём главный checkout, чтобы из
    # worktree каталог кэша не назывался именем выкладки.
    name = project_tools_project(str(project_keys_root()))
    safe = ''.join(ch if ch.isalnum() or ch in '-_.' else '-' for ch in name).strip('-')
    return Path.home() / '.cache' / (safe or 'project') / 'runs'
