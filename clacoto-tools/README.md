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

This is a library, not a Claude Code plugin: installing it registers no plugin, hooks or
marketplace entries. It only puts the `clacoto_tools` package and the frozen tools face on the
Python import path; the `pytest11` entry point is the session-isolation plugin used by the suites.

## Install

```bash
pip install clacoto-tools                  # runtime floor: Pillow, numpy, cryptography, pycryptodome
pip install "clacoto-tools[tools]"         # agent tool stack, databases, HTTP, documents, tests
pip install "clacoto-tools[doc]"           # PDF and font documents
pip install "clacoto-tools[vision]"        # heavy vision stack (insightface, onnxruntime)
pip install "clacoto-tools[rerank]"        # optional search refiners
pip install "clacoto-tools @ git+https://github.com/vskuba/clacoto@<sha>#subdirectory=clacoto-tools"
pip install -e ".[tools]"                  # editable development install
```

Landing, versions and releases: [`docs/tool/deploy_integrate.md`](../docs/tool/deploy_integrate.md)
and [`docs/guide/deploy_ship.md`](../docs/guide/deploy_ship.md) of the core.

All dependencies are declared inline in `pyproject.toml`; the extras are `tools`, `doc`, `vision`
and `rerank`.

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

The suite runs without the `clacoto` core installed: session isolation, the temporary home and
the no-real-model guard come from `clacoto_tools.tests_.tests_isolation`, registered as a
`pytest11` entry point. Heavy optional stacks are imported lazily; `vision` tests skip when the
stack is absent. Do not run the suite in a venv where a non-editable wheel of this distribution is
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
