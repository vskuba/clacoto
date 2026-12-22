# Your own collection — a Python package the core discovers through clacoto.collections

> A tool collection is a regular Python package registered under the `clacoto.collections` entry-point group and discovered by the core only through that group.

Search: create your own tool collection, clacoto collections entry point, collection package layout, import clacoto_tools but not core, editable install and pytest

## 1. Before you start

A collection is a regular Python package at the distribution root. It needs:

- `__init__.py` holding the version; no shared PEP 420 namespace;
- `pyproject.toml` with dependencies, extras, and the `clacoto.collections` entry point;
- `README.md`, `LICENSE`, and `docs/`;
- topic subpackages and tests next to the code as `*_test.py`.

The collection may import `clacoto_tools`, preferably the frozen face in `clacoto_tools.api`.
It must never import the core `clacoto` package and must not depend on it. The core discovers it
only through the entry point.

## 2. Steps

1. Create the package and its entry point. The entry-point name is the collection label
   (`example-tools` here); the value is the import package (`example_tools` here).

```toml
[project.entry-points."clacoto.collections"]
example-tools = "example_tools"
```

2. Install the collection in editable mode from the checkout root:

```bash
python -m pip install -e .
```

3. Add a tool module that imports the frozen face:

```python
from clacoto_tools import api
```

4. Run the collection's tests from the checkout root:

```bash
python -m pytest
```

## 3. Check the result

After the editable install, the core reads the entry point and resolves the package:

```bash
python -c "from importlib.metadata import entry_points; print([e.value for e in entry_points(group='clacoto.collections') if e.name == 'example-tools'])"
```

The output contains `example_tools`. The core reads the collection through its entry point, and
the collection reads the tools layer through the public face. Neither imports the other's
internals.

## 4. If a step fails

- `python -m pip install -e .` fails with a missing package: add `__init__.py`; a PEP 420
  namespace does not match this layout.
- Importing `clacoto` from a collection fails or is rejected: use `clacoto_tools.api` or a
  documented module; the collection must not depend on the core.
- The core does not see a local change: install editable; a non-editable copy hides the checkout
  from the core.
- The entry point does not resolve: the name is a label, the value is the import package.
  Correct the TOML and reinstall with `python -m pip install -e .`.

## 5. Rules for a collection

- It may import `clacoto_tools`; prefer the frozen face in `clacoto_tools.api` and the public
  modules documented by the tools layer.
- It must never import the core `clacoto` package and must not depend on the core.
- The core discovers it only through the `clacoto.collections` entry point.
- Development and tests use an editable install and plain `pytest` from the checkout root.
