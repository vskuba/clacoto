# clacoto-tools

The universal tools layer used by the Clacoto core: a plain, core-free Python library with its own
import package, `clacoto_tools`.

The repository has two halves in the wider Clacoto project:

* **clacoto-base** — the core: its own `clacoto` package, the launcher and the ecosystem workflows.
  It depends on this distribution (the range is in the core's `requirements.txt`) and consumes the tools through the
  frozen face in [`clacoto_tools/api.py`](clacoto_tools/api.py).
* **clacoto-tools** (this repository) — the universal tools: 84 topic packages under
  `clacoto_tools/` (web, browser, AI, databases, messaging, documents, testing and the rest),
  plus the root-discovery module [`clacoto_tools/path.py`](clacoto_tools/path.py).

This is a library, not a Claude Code plugin: installing it registers no plugin, hooks, pytest
entry point or marketplace entries. It puts the `clacoto_tools` package and the frozen tools face on
the Python import path and nothing else — a suite reaches the session-isolation plugin only by
naming it in its own conftest.

## Install

```bash
pip install clacoto-tools                  # runtime floor: Pillow, numpy, cryptography, pycryptodome
pip install "clacoto-tools[tools]"         # every topic at once: the whole agent tool stack
pip install "clacoto-tools[http]"          # one topic: see the table under "Use it in your own project"
pip install "clacoto-tools[doc]"           # PDF and font documents
pip install "clacoto-tools[vision]"        # heavy vision stack (insightface, onnxruntime)
pip install "clacoto-tools[rerank]"        # optional search refiners
pip install "clacoto-tools @ git+https://github.com/vskuba/clacoto@<sha>#subdirectory=clacoto-tools"
pip install -e ".[tools]"                  # editable development install
```

Landing, versions and releases: [`docs/tool/deploy_integrate.md`](../docs/tool/deploy_integrate.md)
and [`docs/guide/deploy_ship.md`](../docs/guide/deploy_ship.md) of the core.

All dependencies are declared inline in `pyproject.toml`; `[tools]` is the union of the topics, and
`doc`, `vision`, `rerank`, `dev` keep the sets they always had.

## Use it in your own project

The package needs no `clacoto` core: it is an ordinary library, importable in a service that has
never heard of Clacoto. Install it from the repository, pointing pip at the member folder:

```bash
uv pip install "clacoto-tools[tools] @ git+https://github.com/vskuba/clacoto@<sha>#subdirectory=clacoto-tools"
#  or: pip install "clacoto-tools[tools] @ git+https://github.com/vskuba/clacoto@<sha>#subdirectory=clacoto-tools"
```

`[tools]` brings everything at once: the tool a project needs next month is already there.

Then import what you need — no core, no settings file, no bootstrap:

```python
from clacoto_tools.http_.http_rest import http_rest_get
from clacoto_tools.mysql_.mysql_query import mysql_query_rows
```

A small image can take only the topics its service uses, `clacoto-tools[http,mysql]`. Each one
carries the libraries its folders ask for, plus the floor (`httpx`, `python-dotenv`,
`python-json-logger`) that `logging_` and `config_` stand under, so a topic alone is enough to
import it. `[tools]` is all of them together.

| topic | what it is for |
|---|---|
| `http` | out of the box: httpx and requests, HTML and Markdown parsing, sockets, translation |
| `api` | a service of your own: FastAPI, Starlette, uvicorn, websockets, password hashing |
| `ai` | models and vectors: pydantic-ai agents, MCP servers, the qdrant store, YAML configs |
| `mysql` | MySQL: sync and async drivers, yoyo migrations, SQL parsing |
| `redis` | Redis and rq task queues |
| `browser` | Playwright browsers, the container pool, the process watch |
| `pdf` | PDF and font documents: pypdf, pypdfium2, fontTools |
| `media` | images, frames and audio: OpenCV, speech recognition |
| `telegram` | the Telegram account library (Telethon) |
| `code` | source analysis: tree-sitter and its language pack |
| `config` | the floor on its own: settings, env files, structured JSON logging |
| `tests` | the pytest plugins this package ships: isolation, sandbox, lints, parallel workers |

A library that is missing says which extra carries it: a deferred import that cannot answer raises
`ModuleNotFoundError` with the line to run, e.g. `qdrant_client is not installed — it is optional in
clacoto-tools: pip install "clacoto-tools[ai]"`. The map the topics are cut along is not a hand-kept
list: `clacoto_tools/tests_/tests_deps_test.py` reads the package with `ast` on every test run and
holds the four laws of the split.

The suite of a service reaches the shared pytest isolation only by declaring it — installing this
package switches nothing on. Put the line in the project's root `conftest.py`:

```python
pytest_plugins = ['clacoto_tools.tests_.tests_isolation']   # module level, unconditional
```

Without it your tests run against the machine's real home; `deploy_precheck`'s `isolation` line
stops a repo that never declared it.

Or let one command do the declaring — `tests_connect` prints the plan, then `--apply` adds
the import-guarded block to the root conftest, the package to the development dependencies,
and installs it into the project's interpreter; `--check` proves the connection:

```bash
python -m clacoto_tools.tests_.tests_connect --apply
python -m clacoto_tools.tests_.tests_connect --check
```

The guide is [`docs/guide/connect_test_sandbox.md`](docs/guide/connect_test_sandbox.md).

## Layout

```
clacoto_tools/__init__.py      regular package, version only
clacoto_tools/path.py          root discovery and layout helpers (checkout and wheel)
clacoto_tools/api.py           frozen tools face: major + names + modules
clacoto_tools/<topic>/         universal tool packages; tests stay beside the code as *_test.py
docs/readme.md                 package index, install, face, versioning and migration
pyproject.toml                 dependencies, extras, package data, pytest configuration
```

Imports use the canonical `clacoto_tools.<pkg>` address, for example:

```python
import clacoto_tools.web_.web_shot
from clacoto_tools.config_ import config_env
```

## Tools face and versioning

`clacoto_tools/api.py` is the one public face the core may import. It freezes a major version,
sorted unique module addresses and entry names, and the list of face modules. The face only grows
inside a major version; a breaking change bumps the major. `clacoto-tools 1.x` stays compatible
with the core that asks for this version or a later one of the same major.

## Tests

```bash
pip install -e ".[tools]"     # editable development install; no core needed
pytest -q                     # plain pytest from the repository root
```

The suite runs without the `clacoto` core installed: session isolation, the temporary home and the
no-real-model guard come from `clacoto_tools.tests_.tests_isolation`, declared in this member's root
`conftest.py` — the package ships no `pytest11` entry point, so nothing loads without being asked.
Heavy optional stacks are imported lazily; `vision` tests skip when the stack is absent. Do not run the suite in a venv where a non-editable wheel of this distribution is
installed next to the checkout — its `site-packages` copy would shadow the checkout.

## Migration from `clacoto.<pkg>`

The former shared `clacoto` namespace is gone. Every tools import moved to the package's own
regular package:

```python
# before
from clacoto.config_ import config_env
import clacoto.web_.web_shot
# after
from clacoto_tools.config_ import config_env
import clacoto_tools.web_.web_shot
```

The two root modules moved too: `clacoto_path` → `clacoto_tools.path`, `clacoto_tools_api` →
`clacoto_tools.api`. The core keeps its own `clacoto` package and imports the tools through the
face; see [`docs/readme.md`](docs/readme.md) for the package index grouped by area.

## License

MIT — see [LICENSE](LICENSE).
