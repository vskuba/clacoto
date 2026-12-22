# Your own collection

Clacoto discovers tool collections only through one entry-point group, `clacoto.collections`.
This distribution, `clacoto-tools`, is the first collection:

```toml
[project.entry-points."clacoto.collections"]
clacoto-tools = "clacoto_tools"
```

A collection uses the same layout as this repository:

- its own regular Python import package at the distribution root (`__init__.py` holds the version;
  no shared PEP 420 namespace) with topic subpackages and tests next to the code as `*_test.py`;
- `pyproject.toml` with dependencies, extras and the collection entry point inline, plus
  `README.md`, `LICENSE` and `docs/`;
- the entry-point name is the collection label (`clacoto-tools` here), and the value is the
  collection's import package (`clacoto_tools` here);
- development and tests work through an editable install and plain `pytest` from the checkout
  root.

Rules for a collection:

- it **may import `clacoto_tools`** — prefer the frozen face in `clacoto_tools.api` and the
  public modules documented by the tools layer;
- it must **never import the core `clacoto` package** (and must not depend on the core);
- the core discovers it only through the `clacoto.collections` entry point; it needs no plugin
  hooks, marketplace entries or shared namespace files.
