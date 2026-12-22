"""
The project keys from one `.env` of the main checkout: names `<PREFIX>_<ENV>_<FIELD>`.

Search: project keys from one env file, credentials by prefix env field, where the project keys lie
Documentation: project_env

The tools that reach into foreign systems (a database, OpenSearch, a broker) always stumble on the
same question — *whose* key file to read. From the agent checkout (`.claude/worktrees/…`) it looks
like a neighbouring directory without `.env.local`, and the answer "read it from here" leads to
keys that are not there; from a foreign directory — to foreign keys. So the key root is asked not
of the working directory but of git: `.env`/`.env.local` lie in the **main checkout**, one for the
project and all of its worktrees.

The naming is `<PREFIX>_<ENV>_<FIELD>`: the project prefix, the environment (`dev`, `stage`,
`prod`), the field (`MYSQL_USER`, `TOKEN`). One table of names for all environments:
`SHOP_STAGE_MYSQL_PASSWORD` is looked up the same way as `SHOP_PROD_MYSQL_PASSWORD`, and a typo in
a name fails with "there is no such key" rather than a silent empty value.

The values are never printed outward: the error text names the key and the file where to expect it.

    from clacoto.project.project_keys import project_key, project_keys
    project_keys()                      # the whole key dictionary of the main checkout
    project_key('shop', 'stage', 'mysql_user')
"""
from pathlib import Path

from clacoto_tools.config_.config_ import ENV_BASE_DIR, config_env

from clacoto_tools.config_.config_root import config_root_main_root


def project_keys_root(root=None) -> Path:
    """
    The root where the `.env`/`.env.local` files with keys lie: the main checkout, not a worktree.

    Search: root where the env files with keys lie, main checkout not the worktree for keys, where keys are read from

    A linked worktree (agent runs) holds no keys by design — they live in one place, and a second
    copy would rot after the first rotation. The path is taken from git
    (`clacoto_tools.config_.config_root.config_root_main_root`); outside git — the same checkout Clacoto is attached
    from, so the error names the right path and not a random neighbouring folder.

    Args:
        root: a foreign checkout the keys are looked up for; empty — the checkout of this Clacoto.

    Returns:
        The absolute path of the key root.
    """
    return config_root_main_root(str(root or ENV_BASE_DIR))


def project_keys(root: str = '') -> dict:
    """
    The project keys from `.env` and `.env.local` (the overlay wins), `os.environ` untouched.

    Search: project keys from env and env local files, key dict with overlay winning, read all project credentials

    The files only, without the process environment variables: a tool aimed at a neighbouring
    project or at a checkout must not answer with its own values. For the process environment
    there is `config.config_get` — here there is one source of truth, the files of the root
    `project_keys_root()`.

    Args:
        root: a foreign checkout; empty — `project_keys_root()`.

    Returns:
        dict with the keys in upper case; empty — there are no files.
    """
    return config_env(root or str(project_keys_root()))


def project_key(prefix: str, env: str, field: str, root: str = '') -> str:
    """
    One key by the convention `<PREFIX>_<ENV>_<FIELD>` — so the name is not held in your head.

    Search: take an environment key from `.env`; the stage database password; the token of the
    production environment.

    Args:
        prefix: the project prefix (`shop` or `SHOP`).
        env: the environment (`dev`, `stage`, `prod`).
        field: the field (`mysql_user`, `token`).
        root: a foreign checkout; empty — `project_keys_root()`.

    Returns:
        The value of the key, not empty.

    Raises:
        ValueError: the key is absent or empty — the text names the key and the root where to
            expect it; the value is never printed.
    """
    key = '_'.join(p for p in (prefix, env, field) if p).upper()
    value = str(project_keys(root).get(key, ''))
    if not value:
        raise ValueError(f'there is no key {key} in the .env/.env.local files of the root '
                         f'{project_keys_root(root if root else None)}')
    return value
