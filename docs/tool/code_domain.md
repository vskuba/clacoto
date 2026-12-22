# Code Domain — the domain declaration and its graduation report

> `code_domain` is the one place that names domains and their in-base packages.
> `code_graduation` measures each declared domain against the thresholds and says whether
> it is ready to leave the base.

Search: which packages are domains, graduation thresholds for a domain, ready to extract an extension, domain package declaration

## 1. What it is for

The base plugin keeps only the core and the universal tools. A package that needs
application-domain knowledge is marked as a **domain** package: it incubates inside the base
and becomes an extension plugin when it has grown enough tools. The declaration
names domains, their in-base packages, skills and hooks — never an extension plugin: the
base does not depend on, import or name an extension. The move takes a domain out; it never
adds one to the base.

The graduation report measures each declared domain: its modules and public functions, its
live runs in the usage journal, the skills and hooks that travel with it, and its edges to
the rest of the base. The decisive edge is **base → domain**: it must reach zero, because
the base must not depend on an extension. Domain → base is fine; cross-domain edges are
debt to cut or co-locate.

## 2. Commands

```bash
PYTHONPATH=src:. python3 -m clacoto.clacoto.code_.code_domain .        # the declaration
PYTHONPATH=src:. python3 -m clacoto.clacoto.code_.code_graduation .    # the report
PYTHONPATH=src:. python3 -m clacoto.clacoto.code_.code_deps . --domains  # report + boundary
```

`code_domain` prints the declared domains, their packages, skills, hooks and the thresholds.
`code_graduation` is a report, not a gate: it exits 0. `code_deps --domains` prints the
graduation report and the base → domain boundary, and exits with the number of boundary
stops.

## 3. How it works

A package is named by its path under the layout floor: a whole package (`demo_`) or a
subpackage of a core package (`code_/sub`). The slash form is the path; the dotted form
(`code_.sub`) is the namespace the dependency graph folds it to when the subpackage is kept
unfolded (`code_domain_keep()`). The boundary rule and the graduation report both read the
declaration, so a package is marked once and judged everywhere.

A domain is a graduation candidate when it has at least **20 public functions** and at
least **10 live runs** in the usage journal, and no base package references it (base →
domain edge count zero). The report also lists its modules, skills, hooks, edges and
blockers. It names no extension plugin.

The declaration is currently empty: every domain the base has incubated so far has
graduated, and the mechanism stays for the next domain. `code_domain_of_namespace` and
`code_domain_of_where` answer which domain a namespace or a catalog path belongs to; the
nested core (`src/clacoto/clacoto/...`) is never a domain.

## 4. Known problems

- **A domain is never named as an extension plugin.** The base holds no extension name;
  `code_eco` guards that.
- **Base → domain sites count only production edges** — test files are excluded.
- **The report reads the graph modules directly**, not through the `code_deps` facade, so
  the facade can delegate `--domains` without forming a cycle.
- **Live runs are journal events**, and synthetic probe records are dropped: a probe is
  not usage.
- A subpackage folded into its parent namespace needs `keep` (the declaration's slash form)
  or the boundary cannot see the edge.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          322f10e7
code_domain   bb4ee0fb  unverified
code_graduation c4740274  unverified
-->
