# The panel suite's harness (`clacoto_tools/tests_/`)

> The suite walks over HTTP into a **running** panel. Everything needed for this is the same
> for everyone — a login, clients, a network watcher, the database's address, cleanup after a test.

## 0. ⚠⚠ Why the namespace is `tests_`, not `pytest_`

At first it was indeed called `pytest_`: the modules are about pytest. The name turned out unusable, and
for a technical reason, not taste.

**Pytest counts any name starting with `pytest_` in a `conftest.py` as its own hook.** Import
`pytest_db_after` there — and pluggy falls during collecting: `unknown hook
'pytest_db_after'`. Not one test launches, and the harness is imported exactly
there.

One could work around it with aliases on every import, but that is a trap for
every next project: forgot an alias — the suite does not start at all.
`tests_` removes the question entirely.

## 0.1 Why the suite is against a live application, not against the `app` object

Half of what is worth checking does not live in the code: a session in a cookie, the trimming
of a proxy prefix, rights on a page, the order of routes. A test against `app` will not
see them — it will check functions, and the deployment will be what breaks.

Hence the harness: raise the panel, log in, hand out clients. It is the same for
everyone, and before the move it lay in each project as its own copy: a measurement showed
that **91% of one project's fixture lines** match another's verbatim, and the client with
a session was copied together with its ⚠ explanations.

| File | What |
|------|-----|
| `tests_panel.py` | a login, a session cache per run, clients |
| `tests_net.py` | the network watcher: the installation does not go outward |
| `tests_db.py` | the database address from the host, `.env`, cleanup after a test |
| `tests_guard.py` | the acceptance watcher: a source without its own explanations |
| `tests_order.py` | a report on the run's order |

## 1. Clients and login

```python
@pytest.fixture
async def client():
    """Without a login — with it they check that what is closed is closed."""
    async with tests_panel_client() as http:
        yield http

@pytest.fixture
async def auth_client():
    async with await tests_panel_as(ADMIN_USERNAME, ADMIN_PASSWORD) as http:
        yield http
```

⚠⚠ **Each test has its own client, while the session is common for the run.** An own client is needed:
it has its own connection pool, and one for all tests would keep it open between
them. But logging in again is pointless — `bcrypt` computes a hash for tens of milliseconds, and over a
hundred tests it adds up.

⚠ **A cookie's liveliness is checked, not assumed.** A cookie lives an hour or two, and a
long run outlives it. Without a check the suite falls with 401s **on the last
files**, and the reason is looked for in edits irrelevant to the case. The probe is
`/auth/me`; a project whose probe is called otherwise passes its own.

⚠ `follow_redirects=False` is deliberate: the panel answers with a refusal by redirecting to login,
and a client that follows it turns a 401 into a 200 with a login page — the test
greens without checking anything.

⚠ A login did not come off — we fall **right away**, not in the middle of a check: "the operator cannot
open backups" looks the same both when rights work and when there simply is
no account.

## 2. ⚠⚠ The network watcher: two watchers, and both are mandatory

```python
@pytest.fixture(autouse=True)
def no_outside_calls(monkeypatch, request):
    tests_net_guard(monkeypatch, request.node.name,
                     ports=(3313,),                       # the database's port outward
                     pairs=[(h, 8021) for h in TESTS_NET_LOOPBACK],
                     hint='External — only through a stub: `hub_fake.py`.')
```

| | what it sees | what it does not see |
|---|---|---|
| the socket one (`tests_net`) | **any** connection | is placed per test and removed with it |
| `clacoto_tools/http_/http_mock.py` | only HTTP, but the **whole run** | non-HTTP connections |

The socket one is placed with `monkeypatch` on each test, and part of the work goes into
**background tasks** a test does not wait for. A task lives until the next test or
until the run's end, when the watcher is already gone, and calmly goes outward. It was caught
by name: four real logins to a live site in one suite run.

⚠⚠ **`ports` and `pairs` are different permissions, and merging them is impossible.** "A port on any
host" for the panel would mean a foreign machine on the same number counts as your own;
"the loopback only" for the database would not work at all — its address is from the compose network.
Verified in reverse: a watcher with one common list let a foreign host through on the panel's
port.

## 3. ⚠⚠ The database: the address is edited by the first line of `conftest.py`

```python
from tests_.tests_db import tests_db_reachable
tests_db_reachable('3313')          # before any import from .clacoto/
```

A container's name does not resolve from the host, and the layer reads the address **at module level** —
that is, at the very first import of anything from the project. Fix it later, and you will fix
something already read.

There the `.env` is also read **over the environment**: a container gets its config from compose, and
on the host nobody gives the suite one. A stray `MYSQL_DATABASE` in the environment would silently
lead the tests into the wrong database.

## 4. ⚠⚠ Cleanup after a test: first the tasks, then the pool

```python
@pytest.fixture(autouse=True)
async def db_pool():
    yield
    await tests_db_after()
```

The pool is tied to the event loop, and each test has its own loop: the first test that called
the database creates the pool on its own loop, the second gets connections from a loop that
no longer exists — and falls on "Event loop is closed" out of nowhere.

And closing the pool without extinguishing the background tasks is impossible: endpoints start work
deliberately and do not wait for it — that is the whole point. An abandoned task holds a connection, the pool's
closing waits for it to be returned, and the suite stands dead **without a single message**.

⚠ Waiting after a task's cancellation is mandatory: the cancellation reaches it only at
the loop's next step, and without waiting it complains already after the test
passed — that is, it reddens the next one with itself.

## 5. What does not live here

The cleanup of **your own rows** from the database: which tables, by which sign, what counts as
seed data — that is installation's subject knowledge, and it does not move into the layer
(`docs/rule/llm_tool.md`, §1). It has only one common rule, and it is written in words:
the cleanup goes **also before a run**, because a tail remains exactly from a `Ctrl-C` and
a fallen fixture — that is, exactly when "clean up at the end" does not fire.
