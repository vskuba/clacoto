"""Database in a suite: where to call it from and how not to drag it into a closed event loop.

Search: database in a test suite, address fix and clean pool shutdown, avoid closed loop traps in db tests
Documentation: tests_panel

Two things every suite walking into a real database needs, and everyone
did them their own way: a database address valid from the host, and cleanup after the test.

## ⚠⚠ Address: the container name does not resolve from the host

`MYSQL_HOST` in `.env` is a name in the compose network (`app_mysql`), and inside the container
it is correct. But the suite runs from the host, where that name does not exist; the database comes out
through the published port.

⚠ Fixed **before any import** from the project: the layer reads the address at module level,
that is, at the very first import of anything. Fix it later — you fix what was already
read.

⚠ By check, not unconditionally: in a container (if the suite is ever run there) the name
resolves, and there is nothing and no reason to substitute it.

## ⚠⚠ One `os.environ` is not enough — the address is also pinned on the module

`config.config` applies `.env.local` with `override=True`, that is, **later**
it returns into the environment what we just fixed. And `mysql_.mysql_` reads
the address once, at import. The order turns out such that the environment fix lives until
the first config access and is silently cancelled.

So the address is set twice: into the environment (for everything that reads the config
later) and directly onto the already imported database module. Caught in a project where
`.env.local` exists; where it does not, the second step simply changes nothing.

## ⚠⚠ `.env` is read with priority over the environment

The container gets the config from compose, but nobody passes it to the suite on the host —
the domain modules the tests import directly need the same database name and the
same password the panel sees. A random process environment (a foreign
`MYSQL_DATABASE`) would silently lead the tests into the wrong database.

## ⚠⚠ Cleanup: first tasks, then pool, and the order cannot be swapped

The pool is bound to the event loop, and each test has its own loop: the first test that called
the database creates a pool on its loop, the second gets connections from a loop that
is already gone — and falls with "Event loop is closed" out of nowhere.

And closing the pool without extinguishing background tasks is impossible: handles start work deliberately
and do not wait for it — that is the whole point. An abandoned task holds a connection, pool closure
waits for it to be returned, and the suite hangs dead **without a single message**.
"""

import asyncio
import os
import socket

# Where to go when the name from `.env` does not resolve from the host. The local loop and
# the port published outside — how compose exposes the database to the host.
TESTS_DB_LOCAL_HOST = '127.0.0.1'

# The name of the variable holding the published port. ⚠ Not the port itself: each
# installation has its own, so two databases on one machine do not collide.
TESTS_DB_PORT_ENV = 'MYSQL_PORT_HOST'


def tests_db_reachable(default_port: str = '3306') -> bool:
    """Fix the database address if the name from `.env` does not resolve from here.

    Search: fix the database address if it does not resolve, find a reachable db host from here, patch the db host for the suite

    Args:
        default_port: port if `MYSQL_PORT_HOST` is not set.

    Returns:
        `True` — the address was substituted (the suite runs from the host); `False` — the name resolves,
        nothing to touch.

    ⚠ Called **as the first line of `conftest.py`**, before imports from the project: otherwise
    the address is already read at module level and the fix is late.
    """
    tests_db_env_load()

    host = os.getenv('MYSQL_HOST', 'mysql')
    try:
        socket.getaddrinfo(host, None)
    except socket.gaierror:
        pass
    else:
        return False

    port = os.getenv(TESTS_DB_PORT_ENV, default_port)
    os.environ['MYSQL_HOST'] = TESTS_DB_LOCAL_HOST
    os.environ['MYSQL_PORT'] = port
    tests_db_pin(TESTS_DB_LOCAL_HOST, port)

    return True


def tests_db_pin(host: str, port: str) -> None:
    """Pin the address **on the database module itself**, not only in the environment.

    Search: pin the db address on the module itself, force the host and port into the code, stop the db module re-reading env

    ⚠⚠ Without this the fix is silently cancelled: `config.config` applies `.env.local`
    with `override=True` already **after** us, and `mysql_.mysql_` reads the address once,
    at import. Caught in a project where `.env.local` exists; where it does not,
    the second step simply changes nothing.

    The module is not imported yet — do nothing: it will read the already fixed
    environment itself.
    """
    import sys

    module = sys.modules.get('clacoto_tools.mysql_.mysql_')
    if module is None:
        return

    module.host = host
    module.port = int(port)


def tests_db_env_load() -> None:
    """Read the installation `.env` **over** the process environment.

    Search: read the project env over the process, .env wins in tests, load test env from the install

    ⚠ Exactly over: a random `MYSQL_DATABASE` in the environment would silently lead the tests
    into the wrong database, and what went red would not be what broke.

    ⚠⚠ **Both layers and in the same order as `config.config`: `.env`, then
    `.env.local`.** Only one `.env` was read over everything — and it silently overwrote
    `.env.local`, which `config.config` had already applied at import. An empty key in
    `.env` (the sample keeps passwords empty and puts the real ones in `.env.local`)
    turned the password into an empty string: the suite went to log in with `''` and fell
    with "Fill in the password" while the panel was alive and the account correct. Caught on a fresh
    consumer project; neighbours did not show it because their passwords lie
    in `.env` itself.

    Paths — the same as `config.config` (project root from the module, not a walk
    from the working directory): two ways to find `.env` would one day find different ones.

    No `python-dotenv` — quietly nothing: a suite that does not need it is not obliged
    to install it.
    """
    try:
        from dotenv import load_dotenv

        from clacoto_tools.config_.config_ import ENV_LOCAL_PATH, ENV_PATH
    except ImportError:
        return

    load_dotenv(ENV_PATH, override=True)
    load_dotenv(ENV_LOCAL_PATH, override=True)


async def tests_db_after() -> None:
    """Cleanup after the test: extinguish background tasks and close the pool.

    Search: cleanup after the test closes the pool, extinguish background tasks and db connections, per test db teardown

    ⚠⚠ The order cannot be swapped — see ⚠⚠ in the module header.

    Installed by a fixture with `autouse=True`:

    ```python
    @pytest.fixture(autouse=True)
    async def db_pool():
        yield
        await tests_db_after()
    ```

    The price — a new connection per test; the database is local, it is fractions of a millisecond.
    Tests that do not touch it at all are unaffected: nothing to extinguish
    or close.
    """
    from clacoto_tools.mysql_.mysql_ import mysql_pool_close

    await tests_db_tasks_stop()
    await mysql_pool_close()


async def tests_db_tasks_stop() -> None:
    """Cancel everything the test left running in the background and wait for the end.

    Search: cancel everything the test left running, stop background tasks and await their end, no task outlives the test

    ⚠ Waiting after cancellation is **mandatory**: cancellation reaches the task only at
    the next loop step, and without waiting it manages to complain already after
    the test passed — that is, it paints the next one red.
    """
    mine = asyncio.current_task()
    tasks = [task for task in asyncio.all_tasks()
             if task is not mine and not task.done()]

    for task in tasks:
        task.cancel()

    if tasks:
        await asyncio.gather(*tasks, return_exceptions=True)
