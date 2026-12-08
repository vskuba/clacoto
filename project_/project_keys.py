"""
Ключи проекта из одного `.env` главной выкладки: имена `<PREFIX>_<ENV>_<FIELD>`.

Инструменты, которые ходят в чужие системы (база, OpenSearch, брокер), всегда спотыкаются
об один и тот же вопрос — *чей* файл ключей читать. Из агентской выкладки
(`.claude/worktrees/…`) он выглядит соседним каталогом без `.env.local`, и ответ «читай
отсюда» уводит к ключам, которых там нет; из чужого каталога — к чужим. Поэтому корень
ключей спрашивают не у рабочего каталога, а у git: `.env`/`.env.local` лежат в **главной
выкладке**, одной на проект и все его worktree.

Именование — `<PREFIX>_<ENV>_<FIELD>`: префикс проекта, среда (`dev`, `stage`, `prod`),
поле (`MYSQL_USER`, `TOKEN`). Одна таблица имён на все среды: `SHOP_STAGE_MYSQL_PASSWORD`
ищется так же, как `SHOP_PROD_MYSQL_PASSWORD`, и опечатка в имени падает словами
«ключа нет», а не молчаливым пустым значением.

Значения наружу не печатаются никогда: текст ошибки называет ключ и файл, где его ждать.

    from project_.project_keys import project_key, project_keys
    project_keys()                      # весь словарь ключей главной выкладки
    project_key('shop', 'stage', 'mysql_user')
"""
from pathlib import Path

from config.config import ENV_BASE_DIR, config_env

from project_.project_ import project_main_root


def project_keys_root(root=None) -> Path:
    """
    Корень, где лежат `.env`/`.env.local` с ключами: главная выкладка, не worktree.

    Linked worktree (агентские прогоны) ключей не содержит по устройству — они в одном
    месте, и вторая копия протухла бы после первой ротации. Путь берётся у git
    (`project_.project_.project_main_root`); вне git — тот же checkout, откуда подключён
    py_modules, чтобы ошибка называла правильный путь, а не случайную соседнюю папку.

    Args:
        root: чужой checkout, для которого ищут ключи; пусто — checkout этого py_modules.

    Returns:
        Абсолютный путь корня ключей.
    """
    return project_main_root(str(root or ENV_BASE_DIR))


def project_keys(root: str = '') -> dict:
    """
    Ключи проекта из `.env` и `.env.local` (накладка побеждает), `os.environ` не трогая.

    Только файлы, без переменных окружения процесса: инструмент, нацеленный на соседний
    проект или на выкладку, не должен отвечать своими значениями. Для process-окружения
    есть `config.config_get` — здесь же один источник правды, файлы корня
    `project_keys_root()`.

    Args:
        root: чужой checkout; пусто — `project_keys_root()`.

    Returns:
        dict с ключами в верхнем регистре; пустой — файлов нет.
    """
    return config_env(root or str(project_keys_root()))


def project_key(prefix: str, env: str, field: str, root: str = '') -> str:
    """
    Один ключ по конвенции `<PREFIX>_<ENV>_<FIELD>` — чтобы имя не держать в голове.

    Ищут словами: взять ключ среды из `.env`; пароль базы stage; токен прод-окружения.

    Args:
        prefix: префикс проекта (`shop` или `SHOP`).
        env: среда (`dev`, `stage`, `prod`).
        field: поле (`mysql_user`, `token`).
        root: чужой checkout; пусто — `project_keys_root()`.

    Returns:
        Значение ключа, непустое.

    Raises:
        ValueError: ключа нет или он пустой — в тексте имя ключа и корень, где его
            ждать; значение не печатается никогда.
    """
    key = '_'.join(p for p in (prefix, env, field) if p).upper()
    value = str(project_keys(root).get(key, ''))
    if not value:
        raise ValueError(f'ключа {key} нет в файлах .env/.env.local корня '
                         f'{project_keys_root(root if root else None)}')
    return value
