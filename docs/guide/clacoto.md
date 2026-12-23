# clacoto — the common layer of libraries for all projects

> A separate repository, connected as a submodule into all projects at once. Inside — what
> everyone needs: database access, journals, config, time, queues, the AI framework's base.
> **It knows nothing about any concrete project** and must not know: an edit arrives into all
> projects that connect it.
>
> Where to write new code — into the library or into the project's tools — is decided by
> [../rule/llm_tool.md](../rule/llm_tool.md) §1. Here: what already exists, how to use it and
> where people stumble.

Search: common layer libraries, clacoto layer architecture, connect clacoto to project, layer naming and aliases, edit shared layer safely, layer pitfalls

## 1. Why it is needed

Several projects each need MySQL access, a journal with tracing, `.env` reading, time in the
configured timezone. Written anew, it diverges within a month. So such code lives once and is
connected as an external dependency. The sign it belongs here: **explainable without the
project context** ("Qdrant client" — here; "fact search for the profile" — the project).
The downside is serious: **a change in the library changes all projects at once**, and their
suites are not run here — hence caution with signatures and names (§7).

## 2. The four layers

The base repository is **core**; the **universal tools** are the separate `clacoto-tools`
distribution it depends on, kept in this checkout as the workspace member `clacoto-tools/`.

| Layer | Where | May depend on |
|---|---|---|
| **core** | this repository: the nested `clacoto.clacoto.*` plus the core-in-place packages | universal tools |
| **universal tools** | the installed `clacoto-tools` distribution (its regular `clacoto_tools` package, `clacoto_tools/<pkg>/` in the `clacoto-tools/` member of this checkout) | each other, top-down floors only; nothing else |
| **plugins** | extensions on top of the base (`clacoto-dsh`, `-session`, `-dashboard`, `-patterns`, …) | core + universal tools; never another plugin by import |
| **project tools** | a consumer app's `.clacoto/tools/` | universal tools; core only via its public API; never a plugin |

The **nine rules** of the boundary are stated once in
[ecosystem.md](../rule/ecosystem.md) §1.1. `code_deps.CODE_DEPS_CORE` is the mechanical mirror of
the core package list; the universal packages are the regular `clacoto_tools` import package
and the path bootstrap is `clacoto_tools.path`.

## 3. How it is connected

The submodule `.clacoto/core/` — inside `.clacoto/`: the layer takes only this folder, and
everything else around it is project stuff, tools — in `.clacoto/tools/<topic>_/`,
plus a catalog in the import paths:

```bash
git submodule update --init --recursive     # the first pull
```

| Where | How it is set |
|-----|--------------|
| application container | `PYTHONPATH=/app:/app/.clacoto/core` (the image installs `clacoto-tools`, e.g. `requirements-tools.txt`) |
| tests | `pythonpath = [".", ".clacoto/core"]` in `pyproject.toml` |

The root is needed for the project's code; `.clacoto/core` lets the path bootstrap
(`clacoto_tools.path`, from `clacoto-tools`) lay out the core `src/` and hook floors. The
canonical universal import is `clacoto_tools.<pkg>.<mod>`, core keeps `clacoto.<core>.<mod>`;
the short and former forms still resolve to the same object (below). Not-yet-migrated projects
may keep the submodule at `clacoto/` or `py_modules/`; `cct migrate --apply` moves it.

### 3.1 ⚠️ Import in one way

The canonical address for a universal tool is `clacoto_tools.<pkg>.<mod>`; core modules
stay under their own regular `clacoto` package (`clacoto.<core>.<mod>`, for example
`clacoto.project.project`). During the transition the short names (`mysql_.mysql_`) and the
former `clacoto.<moved pkg>.<mod>` spelling still import. The core's alias finder maps the
old `clacoto.<moved pkg>` path to the very same object as `clacoto_tools.<pkg>` and emits a
`DeprecationWarning` naming the new import; the old group is removed in the next major
release:

```python
from clacoto_tools.mysql_.mysql_ import mysql_get_db_async   # the canonical form for tools
from mysql_.mysql_ import mysql_get_db_async                 # the short form — still works, same object
from clacoto.mysql_.mysql_ import mysql_get_db_async         # deprecated alias — warns, same object
```

This is not style. Python would otherwise count them as **different modules**: two objects, two
sets of module variables, two singletons. `mysql_` has `pool` at the module level —
which means two independent connection pools instead of one, and the database's connection
limit is spent twice. The alias finder prevents that; it is checked with one line:

```python
import mysql_.mysql_ as a, clacoto_tools.mysql_.mysql_ as b
assert a is b, 'module loaded twice — different state'
```

**New code writes the canonical `clacoto_tools.` form for universal tools and the
`clacoto.` form for core modules.** The short and former-package forms are kept for one
minor release so the projects and plugins that have not migrated yet keep working; the
alias finder is removed in the next major. Importing the regular `clacoto` package installs
the compatibility finder; the tools package itself is plain and knows nothing of core.

### 3.2 pip install — the layer as a package

A venv can take the base as a pip package — the same runtime, no `PYTHONPATH` lines. The base
declares `clacoto-tools>=1.0,<2`; both distributions come from this checkout:

```bash
pip install "clacoto-tools @ git+https://github.com/vskuba/clacoto@<sha>#subdirectory=clacoto-tools" \
            "clacoto @ git+https://github.com/vskuba/clacoto@<sha>"   # add [tools] for the extra
```

`site-packages/clacoto/` holds the 8 core packages plus `cct.py`;
`site-packages/clacoto_tools/` holds the 84 universal packages plus `path.py` and `api.py`;
`<venv>/bin/cct` is the console twin. Each wheel is a **plain package**: no `clacoto.pth`, no
`sitecustomize.py`, no floors, no shared PEP 420 namespace; the hook/plugin floors and config stay
in the checkout, while each wheel ships its docs under `clacoto/docs/` and `clacoto_tools/docs/`.
`cct find --docs` and the `Documentation:` page line resolve those installed pages, so a pip user
can open them without a checkout. Under pip the project root comes from cwd — `CLACOTO_PROJECT_ROOT`,
then the `.clacoto/` and `.git` markers, never a directory inside site-packages.

The tests are excluded: the distribution is built sdist-first (`setup.py sdist`, then `pip wheel <sdist>`), and `MANIFEST.in`'s `global-exclude *_test.py` drops them from the sdist.
The requirements files stay in the repository — a project's docker still installs them by path (`-r .clacoto/core/requirements.txt`), and they resolve to `clacoto-tools` plus its extras.
The checkout is a uv workspace (`clacoto-tools` is a member), so `uv sync --extra tools` fills the venv; with plain pip use `pip install ./clacoto-tools .` (`-e` for live tools edits).
The machine runtime, versions and releases: [../tool/deploy_integrate.md](../tool/deploy_integrate.md).

## 4. What is inside

The base owns the 8 core packages: the nested `clacoto/`, `claude_`, `code_`, `commit_`,
`deploy_`, `docs_`, `project`, `tool_`, plus `cct.py`. The universal packages and their topics
are in [universal_tools.md](../reference/universal_tools.md) and [external_services.md](../reference/external_services.md);
the [tools documentation index](../../clacoto-tools/docs/readme.md) is the package inventory.

The layer ships four Claude Code skills: `clacoto-first` ("before writing your own, ask
`tool_find`"), `find`, `setup` and `tool-new`. Link the first into the home from a **separate
checkout**, not the project's submodule (the target must be absolute):
`ln -sfn "$PWD/skills/clacoto-first" ~/.claude/skills/clacoto-first`. Live: in four projects the
pointer lagged by 69–150 commits, and `python3 -m clacoto.tool_.tool_find` answered
`ModuleNotFoundError` — the tool was recommended, but physically was not there.

## 5. The project's machine settings

Each project keeps machine-only values in one gitignored file at its root:
`<project root>/.clacoto/.env` (a checkout is its own project). Rights `600`, secrets allowed;
setup writes every key with its default from one registry in `config_/config_local.py`, and the loader's fallbacks and the project doctor read the same registry.
The loopback addresses in the file are the defaults the code falls back to; stating a default is not choosing it — a real edit wins.
A re-run never edits a value — it appends missing keys and names them.
A variable only an extension reads is declared by the extension ([extension_declarations.md](../rule/extension_declarations.md) §1); see [../rule/env_config.md](../rule/env_config.md).

Precedence is the same for every reader: the real environment > `.clacoto/.env` > the deprecated fallbacks (the project's `.env`/`.env.local` for `CLACOTO_NAME`, and the legacy machine env file).
`cct setup` creates the file; the project doctor (`cct project.project_doctor`, check `project_doctor_local_env`) reports it missing, open to other readers or tracked by git — key names only, values never.
The loader finds the project by an explicit `CLACOTO_PROJECT_ROOT` or by the layer's own place — never by a borrowed working directory, so a test launched inside another project does not inherit its settings.

## 6. Naming

The same rule as in all the code ([../rule/code.md](../rule/code.md) §2.2): **a public
function's name starts with its file's namespace**.

```
clacoto_tools/mysql_/mysql_.py -> mysql_get_db_async()   # and datetime_utc_now(), qdrant_search()
```

A trailing underscore in the file name does not enter the prefix — it is put only to not
conflict with a built-in module or package (`json_`, `datetime_`, `logging_`).

**Historical exceptions are not "fixed".** In several modules the prefix does not match the
file: `logger_info` (not `logging_info`), `translate_text`. Renaming here breaks all the
projects that call them — the price is above the benefit. New code is written by the rule.

## 7. Editing the library is editing a foreign repository

The order of work:

1. An edit inside `.clacoto/core/` — **a commit to its own repository**, not to the project;
   this applies to code and `docs/` (a file opened through `.claude/docs-common` lies here).
2. In the project the submodule pointer then changes — a separate deliberate commit. `M
   .clacoto/core` in `git status` is a **moved pointer**, not file edits.

What requires caution:

- **Signatures and names.** Neighboring projects call them the old way and will break
  silently. Extend with defaulted parameters; never rename, reorder or delete. The names an
  extension may import are frozen in [../reference/api_names.md](../reference/api_names.md).
- **Behavior defaults.** Changed the time format or the journal level — changed it everywhere.
- **Project knowledge.** One project detail and the module stops being portable: the common
  part stays here, the specific goes to the project and imports it.
- **Coherence between namespace folders.** The folders do not import each other; a shared
  calculation may be copied rather than cross the border. Duplication is cheaper than
  coherence, **but count the copies: a third — a signal to move out** into a common module.

## 8. How to check the result

```bash
cct status
python -c 'import clacoto, clacoto_tools; print(clacoto.__file__, clacoto_tools.__file__)'
```

Both commands answer with the layer's paths and matching versions; a mismatch or a missing module means the connection is incomplete.

## 9. If a step fails

1. **Double import** (`mysql_.mysql_` and `clacoto_tools.mysql_.mysql_` in one process) —
   two module objects, two connection pools, singletons do not work.
2. **Committing a library edit into the project's repository** — it never reaches the
   neighbors, and the submodule pointer diverges from the content.
3. **Project logic in the library** or **renaming a public function** — breaks portability or
   the neighbors silently.
4. **`M .clacoto/core` taken for a file edit** — the moved pointer gets committed unasked.
5. **Expecting that a library function becomes an LLM tool** — auto-discovery does not look
   here, see [../rule/llm_tool.md](../rule/llm_tool.md) §1.

## 10. What to read nearby

| Question | File |
|---|---|
| The nine rules and extension points | [ecosystem.md](../rule/ecosystem.md) |
| A one-off run of code in the project environment | [project_runtime.md](project_runtime.md) |
| A database query and containers in the project | [project_database.md](project_database.md), [project_containers.md](project_containers.md) |
| Namespace, splitting, private at the bottom | [../rule/code.md](../rule/code.md), [../rule/code_structure.md](../rule/code_structure.md), [../rule/code_layout.md](../rule/code_layout.md) |
| Time, journal, LLM providers | [../rule/datetime.md](../rule/datetime.md), [../rule/observability.md](../rule/observability.md) |
