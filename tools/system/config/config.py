"""Чтение окружения: базовый слой `.env` и накладка машины `.env.local` поверх него."""
import os
from pathlib import Path
from typing import Any

from dotenv import dotenv_values, find_dotenv, set_key

# Два слоя: `.env` — базовый (на деплое он пересобирается из секрета, поэтому
# правки в нём недолговечны), `.env.local` — необязательная накладка машины
# разработчика. Накладка идёт с `override=True`: она обязана побеждать и значение
# из `.env`, и переменную, которую контейнеру подсунул `env_file` compose-а, —
# иначе локальные порты и учётки в ней бессмысленны. Файла нет (прод) — остаётся
# один слой, поведение прежнее.
#
# Корень проекта берём **от себя**, а не обходом вверх от рабочего каталога.
# Слой стоит в проекте как `<корень>/.clacoto/core` (прежде — `<корень>/clacoto`),
# поэтому корень проекта — над ним, откуда бы процесс ни запустили (`_base_dir`).
#
# Так было не всегда, и прежний способ (`find_dotenv(usecwd=True)`) стоил дорого.
# Обход поднимается вверх до первого встреченного `.env` и границы репозитория не
# знает. В проекте, где `.env` нет вовсе (бывает: вся конфигурация в `.env.local`),
# он уходил выше корня и находил **чужой** `.env` в домашнем каталоге: свой
# `.env.local` при этом не читался совсем, а в окружение процесса подмешивался
# посторонний секрет. Тихо и без единой ошибки в журнале.
#
# Слоёв два уровня. Главный — корень проекта, к которому clacoto подключён
# подмодулем: ключи живут там. Запасной — корень самого Clacoto: из него
# берётся только то, чего проект не задал. Отдельный клон clacoto (его `.git` —
# каталог, а не файл-ссылка подмодуля) сам себе проект: над ним лежит общая папка
# клонов (`~/projects`), а не хозяин, и её `.env` читать нельзя. Копия без
# `.git` (образ контейнера) — по-прежнему корень над clacoto (2026-12-07).
ENV_MODULES_DIR = Path(__file__).resolve().parents[3]


def _base_dir(modules: Path) -> Path:
    """Корень проекта по корню слоя; `.clacoto` — папка инструментов, а не корень."""
    if (modules / '.git').is_dir():
        return modules
    if modules.name == 'core' and modules.parent.name == '.clacoto':
        return modules.parent.parent
    return modules.parent


ENV_BASE_DIR = _base_dir(ENV_MODULES_DIR)
ENV_PATH = str(ENV_BASE_DIR / '.env')
ENV_LOCAL_PATH = str(ENV_BASE_DIR / '.env.local')





def config_get(key: str, default: str = '') -> Any:
    """
    Возвращает конфиги по ключу из .env (значение из .env.local, если оно там есть)
    """
    return os.getenv(key.upper(), default)


def config_env(root: str) -> dict:
    """
    Окружение **другой** выкладки: `.env` плюс `.env.local`, не трогая `os.environ`.

    Нужно инструментам, нацеленным на соседний проект: адресам и учёткам там
    свои, а процесс стоит в своём окружении.

    ⚠ Никакого `load_dotenv()`: он подмешал бы чужие секреты в `os.environ`,
    и `config_get` с этого момента отвечал соседними значениями вместо своих —
    та же ловушка, что описана в шапке про посторонний `.env`.
    """
    values = {}
    for name in ('.env', '.env.local'):
        for key, value in dotenv_values(str(Path(root) / name)).items():
            if value is not None:
                values[key.upper()] = value
    return values


def config_setting(key: str, default: str = '', root: str = '') -> str:
    """
    Одна переменная окружения, при желании — из другой выкладки.

    Без `root` — прежнее поведение `config_get`: окружение процесса, куда
    переменная могла прийти и от compose. С `root` — только файлы `.env` и
    `.env.local` той выкладки: окружение этого процесса ей чужое, и своя
    переменная с тем же именем иначе перезаписала бы соседнюю.
    """
    if not root:
        return str(config_get(key, default))
    return str(config_env(root).get(key.upper(), default))


def config_update_and_save(key: str, value: Any):
    """
    Сохраняет конфиги по ключу и значение в .env

    Пишем в базовый слой. Если этот же ключ переопределён в `.env.local`, после
    перезапуска процесса вернётся значение накладки, а не сохранённое, — правку
    надо делать в самой накладке.

    Файла может не быть (проект держит всё в накладке): `set_key` заводит его сам,
    поэтому отдельной проверки здесь нет. `find_dotenv` остаётся запасным адресом
    для случая, когда модуль подключён не из корня проекта.
    """
    set_key(ENV_PATH or find_dotenv(), key.upper(), value)
    os.environ[key.upper()] = value


# ------------------------------------------------------------------- приватные функции

def _config_layers() -> tuple:
    """Слои `.env` и `.env.local` проекта; ключи, которых проект не задал ни в одном, — из корня Clacoto."""
    def read(root: Path) -> tuple:
        return tuple({k: v for k, v in dotenv_values(str(root / name)).items() if v is not None}
                     if (root / name).is_file() else {} for name in ('.env', '.env.local'))
    base, local = read(ENV_BASE_DIR)
    if ENV_BASE_DIR != ENV_MODULES_DIR:
        own = set(base) | set(local)
        fb_base, fb_local = read(ENV_MODULES_DIR)
        base = {**{k: v for k, v in fb_base.items() if k not in own}, **base}
        local = {**{k: v for k, v in fb_local.items() if k not in own}, **local}
    return base, local


# `.env` не перебивает окружение процесса (compose `env_file`), `.env.local` — перебивает.
_base, _local = _config_layers()
for _key, _value in _base.items():
    os.environ.setdefault(_key, _value)
os.environ.update(_local)
