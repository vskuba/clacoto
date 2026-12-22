"""
The domain declaration: which base packages carry application-domain knowledge.

Search: domain packages declaration, incubation graduation mapping, graduated domain.
Documentation: code_domain

The base plugin keeps only the core and the universal tools (`docs/guide/ecosystem.md`). A
package that needs application-domain knowledge is marked here as a **domain** package:
it incubates inside the base and graduates into an extension plugin once the domain has
enough tools. This module is the one place that names the domains and their packages; the
boundary rule (`code_deps.code_deps_domains`) and the graduation report
(`code_graduation`) both read it, so a package is marked once and judged everywhere.

A package is named by its path under the layout floor: a whole package (`demo_`) or a
subpackage of a core package (`code_/sub`). The slash form is the path; the dotted form
(`code_.sub`) is the namespace the dependency graph folds it to when the subpackage is
kept unfolded (`code_deps.code_deps_graph(..., keep=...)`).

The declaration names domains and their in-base packages, skills and hooks only — never
an extension plugin. The base does not depend on, import or name an extension; graduation
moves a domain out, it does not wire one in. Every domain the base has incubated so far
has graduated, so the declaration below is currently empty — the mechanism stays for the
next domain to incubate.

    PYTHONPATH=src:. python -m clacoto.clacoto.code_.code_domain          # the declaration
    PYTHONPATH=src:. python -m clacoto.clacoto.code_.code_deps . --domains  # the graduation report
"""
import sys

# domain → its declaration. `packages` are paths under the floor (a whole package or a
# `pkg/sub` subpackage); `skills` and `hooks` are the in-base names that travel with the
# domain when it graduates. The graduated domains are gone; none incubates in the base now.
CODE_DOMAINS: dict = {}

# Graduation thresholds (`code_graduation`): a domain is a graduation candidate when it
# has at least this many public functions and this many live runs in the usage journal,
# and no base package references it (the base → domain edge count must be zero).
CODE_DOMAIN_GRADUATION_MIN_FUNCTIONS = 20
CODE_DOMAIN_GRADUATION_MIN_RUNS = 10


def code_domain_packages() -> tuple:
    """Every declared package path, flat across domains — what the boundary rule judges.

    Search: all domain package paths, the domain package set.
    """
    return tuple(pkg for decl in CODE_DOMAINS.values() for pkg in decl['packages'])


def code_domain_keep() -> tuple:
    """The subpackage paths (`pkg/sub`) the graph must keep unfolded to see a domain edge.

    Search: domain subpackages to keep, unfolded namespace granularity.

    A whole package (`demo_`) is already its own namespace; a subpackage (`code_/sub`)
    folds into its parent (`code_`) unless the graph is asked to keep it — these are the
    paths to pass as `code_deps_graph(..., keep=...)`.
    """
    return tuple(pkg for pkg in code_domain_packages() if '/' in pkg)


def code_domain_of_namespace(ns: str) -> str:
    """The domain a namespace belongs to, or empty — a base (core/universal) namespace.

    Search: which domain is this namespace, domain of a package name.

    With a declared domain `demo` over packages `demo_` and `code_/sub`: `demo_` →
    `demo`; `code_.sub` (the kept form of `code_/sub`) → `demo`; `tool_`, `image_`,
    `clacoto.code_` → empty (base).
    """
    for domain, decl in CODE_DOMAINS.items():
        for pkg in decl['packages']:
            if ns == (pkg.replace('/', '.') if '/' in pkg else pkg):
                return domain
    return ''


def code_domain_of_where(where: str) -> str:
    """The domain of an inventory record's path (`src/clacoto/demo_/demo_tool.py`), or empty.

    Search: domain of a catalog path, which domain a tool file belongs to.

    The floor is folded the way `tool_catalog_namespace` folds it: `src/clacoto/…`, the
    project's `.clacoto/tools/…`, or a bare walked directory. The nested core
    (`src/clacoto/clacoto/…`) is never a domain. A subpackage is matched by its two-part
    path (`code_/sub`), a whole package by its first part.
    """
    parts = str(where).replace('\\', '/').split('/')
    rest = _package_parts(parts)
    if not rest:
        return ''
    two = f'{rest[0]}/{rest[1]}' if len(rest) > 1 else ''
    for domain, decl in CODE_DOMAINS.items():
        for pkg in decl['packages']:
            if pkg == two or pkg == rest[0]:
                return domain
    return ''


def _package_parts(parts: list) -> list:
    """The path parts after the layout floor: the package and what lies under it."""
    if parts[:2] == ['src', 'clacoto']:
        rest = parts[2:]
        if rest and rest[0] == 'clacoto':
            return []                       # the nested core is not a domain package
        return rest
    for index in range(len(parts) - 1):
        if parts[index] == '.clacoto' and parts[index + 1] == 'tools':
            return parts[index + 2:]
    return parts


def _main(argv) -> int:
    """CLI: print the declaration — the domains, their packages, skills and hooks."""
    for domain, decl in sorted(CODE_DOMAINS.items()):
        print(f"{domain}: packages {', '.join(decl['packages'])}")
        print(f"  skills: {', '.join(decl['skills']) or '—'}; "
              f"hooks: {', '.join(decl['hooks']) or '—'}")
    print(f'graduation thresholds: >= {CODE_DOMAIN_GRADUATION_MIN_FUNCTIONS} public functions, '
          f'>= {CODE_DOMAIN_GRADUATION_MIN_RUNS} live runs, 0 base -> domain edges')
    return 0


if __name__ == '__main__':
    raise SystemExit(_main(sys.argv[1:]))
