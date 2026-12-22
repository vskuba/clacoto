"""
The outward boundary of `code_deps`: the base must not reference a domain package.

Search: domain boundary check, base imports domain package, graduation edge debt,
cross-domain reference look, domain package reference report.
Documentation: code_deps

The companion of `code_deps_layers.py` turned outward (`docs/guide/ecosystem.md`): the base
(core + universal) never reads a domain package, because a domain graduates into an
extension and the base must not depend on an extension. The graph is built with the
domain subpackages kept unfolded (`code_domain_keep()`) so an edge into one is seen
instead of folded into the parent namespace; test files are excluded as sources
(`code_deps_is_test`) — the boundary measures production references. A reference from
one domain into another is `look` (cross-domain debt, never blocks); the stop/look
split against the diff is the same machinery the inward boundary uses. `--domains`
additionally prints the graduation report (`code_graduation`), assembled in the CLI of
the facade `code_deps.py`.
"""
from clacoto.clacoto.code_.code_domain import code_domain_keep, code_domain_of_namespace
from clacoto.clacoto.code_.code_deps_graph import code_deps_graph, _is_test, _shown
from clacoto.clacoto.code_.code_deps_layers import (CODE_DEPS_LOOK, CODE_DEPS_STOP,
                                                   _allow_list, _allowed, _level_of)


def code_deps_domains(root='.', base='') -> list:
    """The outward boundary: a base package must not reference a domain package.

    Search: domain boundary check, base imports domain package, graduation edge debt.

    The companion of `code_deps_layers` turned outward (`docs/guide/ecosystem.md`): the base
    (core + universal) never reads a domain package, because a domain graduates into an
    extension and the base must not depend on an extension. A reference **into** a domain
    package (`code_domain.CODE_DOMAINS`) from a base namespace is a finding — `stop` when
    its line is new or changed in the diff, `look` on existing debt. A reference from one
    domain into **another** domain is `look` (cross-domain debt, never blocks). Domain →
    base and within one domain are fine and produce nothing.

    The graph keeps the domain subpackages unfolded (`code_domain_keep()`) so an edge into
    one is seen instead of folded into the parent namespace. The seam allowlist applies as
    it does for the core boundary. Test files are excluded as sources (`code_deps_is_test`):
    the boundary measures production references, and a test naming a domain to exercise the
    classifier or the guard is not architectural debt. A finding is
    `{file, line, level, kind, from, to, what}`.
    """
    allow = _allow_list()
    diffs = {}
    out = []
    for edge in code_deps_graph(root, keep=code_domain_keep())['edges']:
        dst = code_domain_of_namespace(edge['to'])
        if not dst:
            continue                        # only edges into a domain package are judged
        src = code_domain_of_namespace(edge['from'])
        if src == dst:
            continue                        # within one domain — fine
        for site in edge['sites']:
            if _is_test(site['file']):
                continue                    # a test exercising the domain machinery is not debt
            if _allowed(site['file'], site['line'], allow):
                continue
            level = (CODE_DEPS_LOOK if src else
                     _level_of(diffs, base, site['file'], site['line']))
            what = (f'{site["kind"]} reference into domain `{dst}` package `{edge["to"]}`'
                    + (f' ({", ".join(edge["names"])})' if edge['names'] else ''))
            if src:
                what += f' [cross-domain from `{src}`]'
            out.append({'file': site['file'], 'line': site['line'], 'level': level,
                        'kind': site['kind'], 'from': edge['from'], 'to': edge['to'],
                        'what': what})
    return sorted(out, key=lambda one: (str(one['file']), one['line']))


def code_deps_domains_format(found) -> str:
    """The domain boundary report in words; no findings — the outward boundary is clean.

    Search: domain boundary report text, base to domain references.
    """
    if not found:
        return 'No base references into a domain package.'
    stop = sum(1 for one in found if one['level'] == CODE_DEPS_STOP)
    out = [f'{len(found)} base -> domain reference(s), of them stop {stop}.']
    for one in found[:40]:
        out.append(f"  {one['level']:5} {_shown(one['file'])}:{one['line']} "
                   f"{one['from']} -> {one['to']}: {one['what']}")
    if len(found) > 40:
        out.append(f'  … and {len(found) - 40} more')
    return '\n'.join(out)
