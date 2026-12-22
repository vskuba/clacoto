# API — the frozen tools face and package layout helpers

> The public names the core may import from `clacoto_tools`, and the root, module-address, and ownership helpers behind them.

Search: tools public api contract, frozen tools names, package root and layout, module address by path, layer package ownership

<!-- pattern_lint: allow name — the root modules api.py and path.py have a dotted namespace that no snake_case page name can start with -->

## 1. What it is for

`clacoto_tools.api` is the frozen public face between the core and the universal tools. The core
reads tools only through the names and modules listed there; a precheck stops any other
core-to-tools import. The list may only grow within one tools major.

`clacoto_tools.path` contains the layout helpers: find the package root, convert a module address
to a file and back, report package ownership and conflicts, and resolve the layer root from an
explicit argument, `CLACOTO_PATH_ROOT`, or the file's own place.

## 2. How to call

```python
from clacoto_tools import api
from clacoto_tools.path import clacoto_path_root, clacoto_path_module_path

root = clacoto_path_root()
path = clacoto_path_module_path('clacoto_tools.http_.http_rest', root)
```

`clacoto_path_root(root=None)` prefers an explicit argument, then `CLACOTO_PATH_ROOT`, then the
directory containing the package. `clacoto_path_module_path(module, core)` returns the file path
for a module address. `clacoto_path_owner(base, path)` names the package area that owns a path.

## 3. Worked example

Resolve where the package lives and where a tool module is on disk:

```python
from clacoto_tools.path import clacoto_path_root, clacoto_path_module_path

root = clacoto_path_root()
print(root)
print(clacoto_path_module_path('clacoto_tools.mysql_.mysql_query', root))
```

The first line is the checkout or `site-packages` directory containing `clacoto_tools/`. The
second is the module file inside it.

## 4. Known problems

- Do not import a core module from a universal tool. The API face is the only allowed boundary.
- Removing or renaming a public name requires a new tools major. Additions within a major are
  allowed.
- No short-name alias finder is installed at import. Use canonical `clacoto_tools.<pkg>` imports.
- A root resolved from a pip install is the `site-packages` directory containing the package; an
  explicit root or `CLACOTO_PATH_ROOT` points at another base.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          025ac9d1
api           663a5a4d  unverified
path          6ef84203  unverified
-->
