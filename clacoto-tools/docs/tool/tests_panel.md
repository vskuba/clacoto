# The panel suite's harness — shared login, clients, network watcher, database address, and cleanup over HTTP

> The suite walks over HTTP into a running panel; login, clients, the network watcher, the database address, and cleanup are shared.

Search: panel test harness, login fixture for live panel, socket network watcher in tests, database address before imports, clean tasks then pool after test

## 1. Why the namespace is `tests_`, not `pytest_`

Pytest treats any name starting with `pytest_` in a `conftest.py` as its own hook. Importing
`pytest_db_after` there makes pluggy fail while collecting with `unknown hook`. A workaround with
aliases on every import is a trap for the next project; `tests_` removes the question.

## 2. Why the suite is against a live application, not against the `app` object

A session in a cookie, the trimming of a proxy prefix, page rights, and route order do not live
in the code. A test against `app` checks functions, and deployment is what breaks. The harness
walks into a running panel, logs in, and hands out clients.

| File | What |
|------|------|
| `tests_panel.py` | login, session cache per run, clients |
| `tests_net.py` | network watcher: the installation does not go outward |
| `tests_db.py` | database address from the host, `.env`, cleanup after a test |
| `tests_guard.py` | acceptance watcher: a source without its own explanations |
| `tests_order.py` | report on the run's order |

## 3. Commands

The panel helpers are fixtures, not a CLI. Two supporting modules have a command:

```bash
PYTHONPATH=clacoto-tools python -m clacoto_tools.tests_.tests_guard code src/app.py
PYTHONPATH=clacoto-tools python -m clacoto_tools.tests_.tests_order report.txt
```

`tests_guard` prints code without explanations (comments and docstrings removed, string literals
kept); its other commands are `calls`, `kwargs`, and `text`. `tests_order` reads a failed-run
report and shows what fails alone and what came from order. The `-m` option repeats markers.

## 4. Clients and login

```python
@pytest.fixture
async def client():
    async with tests_panel_client() as http:
        yield http

@pytest.fixture
async def auth_client():
    async with await tests_panel_as(ADMIN_USERNAME, ADMIN_PASSWORD) as http:
        yield http
```

Each test has its own client with its own connection pool; one for all tests would keep it open
between them. The login session is shared per run and role, because a deliberately slow password
hash per test adds up. A cookie lives an hour or two, and a long run can
outlive it. Its liveliness is checked through `/auth/me`, not assumed; a project whose probe is
called otherwise passes its own. `follow_redirects=False` is deliberate: a refusal is a
redirect to login, and following it turns 401 into 200 with a login page. A failed login falls
immediately, not in the middle of a check: a missing account looks the same as a rights failure.

## 5. The network watcher: two watchers, and both are mandatory

```python
@pytest.fixture(autouse=True)
def no_outside_calls(monkeypatch, request):
    tests_net_guard(monkeypatch, request.node.name,
                     ports=(3313,),
                     pairs=[(h, 8021) for h in TESTS_NET_LOOPBACK],
                     hint='External - only through a stub.')
```

| | What it sees | What it misses |
|---|---|---|
| the socket watcher (`tests_net`) | any connection | placed per test, removed with it |
| `http_mock` | only HTTP, but the whole run | non-HTTP connections |

Background tasks started by a test outlive the per-test watcher. The HTTP guard at session scope
covers them. One run was caught by four real logins to a live site. `ports` and `pairs` are
different permissions: a port on any host, and a loopback pair. Ports 3306 and 6379 are allowed
on any host by default; `ports` adds more. The database's address is from the compose network, so
loopback-only would not work at all. Merging them lets a foreign host on the panel's port through.

## 6. The database: the address is edited by the first line of `conftest.py`

```python
from tests_.tests_db import tests_db_reachable
tests_db_reachable('3313')
```

A container name does not resolve from the host, and the layer reads the address at module level.
Fix it before importing anything from the project. `.env`, then `.env.local`, are read over the
environment in the same order as `config.config`: a stray `MYSQL_DATABASE` in the environment
would silently lead the suite into the wrong database.

## 7. Cleanup after a test: first the tasks, then the pool

```python
@pytest.fixture(autouse=True)
async def db_pool():
    yield
    await tests_db_after()
```

The pool is tied to the event loop, and each test has its own loop. Without cleanup, the second
test gets connections from a closed loop and falls on `Event loop is closed` out of nowhere.
Closing the pool while background tasks still hold connections deadlocks the suite, without a
single message. Cancel tasks first, then close the pool; wait after cancellation, because it
arrives at the loop's next step. Without the wait it complains after the test passed and reddens
the next test.

## 8. What does not live here

Cleanup of the project's own rows is installation knowledge: which tables, by which sign, what
counts as seed data. The one common rule is that cleanup also runs before a run, because a tail
remains after `Ctrl-C` or a failed fixture, exactly when "clean up at the end" does not fire.

## 9. Known problems

- A suite against an `app` object misses production wiring. Run against the live application.
- The network watchers are mandatory. A test without them can leak background requests.
- The database address is edited by the first line of `conftest.py`. A second pool reads the wrong
  address.
- Cleanup order is tasks first, then the pool. Closing the pool while tasks hold connections
  deadlocks the suite.
- A module named `pytest_*` collides with pytest plugins. The namespace is `tests_*`.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          d890c345
tests_db      b4f29609
tests_guard   c7d6e48b
tests_net     d7139bf9
tests_order   5717da88
tests_panel   c8986eea
-->
