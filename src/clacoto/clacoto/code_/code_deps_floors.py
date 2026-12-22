"""
The media floors rule of `code_deps`: no upward edges between the universal packages.

Search: media floors rule, upward edge between universal packages, rule 7 cycle guard,
universal package dependency order, floors report, core import cycle floors,
import cycle between universal packages check.
Documentation: code_deps

Owner rule 7 (`docs/guide/ecosystem.md`): the universal tools depend on each other only
top-down, so no cycle of them can form. The order bottom → top is
`CODE_DEPS_MEDIA_FLOORS`: http_ (transport) < data_ (mask) < web_ (capture) < image_ <
pdf_ < browser < tiktok < media_ (composers). An edge from a floor into a floor above
it is a finding — `stop` when its line is new or changed in the diff, `look` on existing
debt, the same diff machinery as the other boundaries. Edges into or out of a package
that is not a floor are not judged; test files are excluded as sources, as everywhere.
"""
from clacoto.clacoto.code_.code_deps_graph import code_deps_graph, _is_test, _shown
from clacoto.clacoto.code_.code_deps_layers import CODE_DEPS_STOP, _allow_list, _allowed, _level_of

# The universal media floors and their order (owner rule 7: the universal tools depend on
# each other only top-down — no cycles). Bottom → top: http_ (transport), data_ (mask),
# web_ (capture), image_, pdf_, browser, tiktok, media_ (the composers on top). An edge
# from a floor into a floor ABOVE it is a cycle in the making — `code_deps_floors` judges it.
CODE_DEPS_MEDIA_FLOORS = ('http_', 'data_', 'web_', 'image_', 'pdf_', 'browser', 'tiktok',
                          'media_')


def code_deps_floors(root='.', base='') -> list:
    """The media floors rule: a universal package must not reference one ABOVE it.

    Search: media floors rule, upward edge between universal packages, rule 7 cycle guard, core import cycle floors, import cycle between universal packages check.

    Owner rule 7: the universal tools depend on each other only top-down (floors), no
    cycles. The order bottom → top is `CODE_DEPS_MEDIA_FLOORS`: http_ (transport) < data_
    (mask) < web_ (capture) < image_ < pdf_ < browser < tiktok < media_ (composers). An
    edge from a floor into a floor above it is a finding — `stop` when its line is new or
    changed in the diff, `look` on existing debt. Edges into or out of a package that is
    not a floor are not judged (the rule is between the universal packages only), and the
    composers in media_ read every floor downward. Test files are excluded as sources, as
    in the other boundary checks. A finding is `{file, line, level, kind, from, to, what}`.
    """
    floors = {name: order for order, name in enumerate(CODE_DEPS_MEDIA_FLOORS)}
    allow = _allow_list()
    diffs = {}
    out = []
    for edge in code_deps_graph(root)['edges']:
        src, dst = floors.get(edge['from']), floors.get(edge['to'])
        if src is None or dst is None or src >= dst:
            continue                        # only a floor -> a floor above it is judged
        for site in edge['sites']:
            if _is_test(site['file']):
                continue                    # a test exercising the floors is not debt
            if _allowed(site['file'], site['line'], allow):
                continue
            level = _level_of(diffs, base, site['file'], site['line'])
            what = (f'{site["kind"]} reference upward from floor `{edge["from"]}` '
                    f'to floor `{edge["to"]}`'
                    + (f' ({", ".join(edge["names"])})' if edge['names'] else ''))
            out.append({'file': site['file'], 'line': site['line'], 'level': level,
                        'kind': site['kind'], 'from': edge['from'], 'to': edge['to'],
                        'what': what})
    return sorted(out, key=lambda one: (str(one['file']), one['line']))


def code_deps_floors_format(found) -> str:
    """The floors report in words; no findings — the floors hold no upward edges.

    Search: media floors report text, upward edges between universal packages.
    """
    if not found:
        return 'No upward edges between the universal media floors.'
    stop = sum(1 for one in found if one['level'] == CODE_DEPS_STOP)
    out = [f'{len(found)} floor -> floor upward reference(s), of them stop {stop}.']
    for one in found[:40]:
        out.append(f"  {one['level']:5} {_shown(one['file'])}:{one['line']} "
                   f"{one['from']} -> {one['to']}: {one['what']}")
    if len(found) > 40:
        out.append(f'  … and {len(found) - 40} more')
    return '\n'.join(out)
