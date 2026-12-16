"""
A new page — three places; whether they are whole, in one command.

Search: a new page wired in three places, router template navigation consistency, forgotten page template or menu entry

The route in the router, the template, the highlight in navigation: a forgotten
place stays silent — the page runs with no highlighted section, or the router
references a template that does not exist. The function looks at all three at
once and answers per page: where the hole is. It knows nothing about any
specific project — paths to routers, templates and navigation are passed to it;
any FastAPI project with a section map in the template will do.
"""
import argparse
import re
import sys

from pathlib import Path

# The file may be run by path (`python3 clacoto/page_/page_wire.py`). Then the file's
# own directory leads the paths, and the sibling namespace (`file_`) is not found at all.
if __package__ in (None, ''):
    _here = str(Path(__file__).resolve().parent)
    sys.path[:] = [item for item in sys.path if item not in ('', '.', _here)]
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
    import clacoto_path  # noqa: F401,E402  — lays out hooks/, scripts/ and src/ on the path itself

from clacoto.file_.file_walk import file_walk

# decorator with a URL → a template literal inside the function (usually via a helper
# _dashboard_page(request, user, 'admin/x.html') — the literal itself is what matters).
#
# The boundary is set by the NEXT decorator, not by window length: the middle is
# "any number of characters, but not a single route decorator". That way a match
# cannot leak into a neighbouring route at any function-body size.
#
# After the `def` line the scan runs while body lines stay indented: module code
# after the last route (literals, constants) is not that route's function body,
# and a template of that route cannot become one from there.
#
# ⚠ There used to be a 600-character window here, and it lied in the worst
# direction: a route with a detailed docstring (in projects that explain
# decisions right in the code, those are the most important ones) dropped out of
# the check ENTIRELY — silently, with no line in the output. Two AnotherAi pages
# vanished that way as soon as their docstrings grew. A guard that cannot see the
# plainly valid is worse than absent: its output is read as "no holes".
_ROUTE = re.compile(r'@\w+\.(?:get|post|put|delete)\(\s*[\'"]([^\'"]+)[\'"]'
                    r'(?:(?!@\w+\.(?:get|post|put|delete)\()[\s\S])*?def[^\n]*'
                    r'(?:(?!@\w+\.(?:get|post|put|delete)\()(?!\n[^\s])[\s\S])*?'
                    r'[\'"]([\w/.\-]+\.html)[\'"]')


def page_wire_check(routers, template_dir, nav_file) -> list[dict]:
    """Pages the routers serve as templates, against templates and navigation.

    Search: check pages served against templates and navigation, every route has its template, navigation covers all pages

    Args:
        routers: a file or directory of routers (a list works too).
        template_dir: the templates directory.
        nav_file: the navigation file (in projects — a header with a section map).

    Returns:
        [{'url', 'template', 'file': bool, 'nav': bool}, ...] — one entry per
        template literal in a router; the hole is wherever False sits.
    """
    roots = [Path(r) for r in (routers if isinstance(routers, (list, tuple))
                               else [routers])]
    py_files = [p for root in roots for p in file_walk(root, ('.py',))]
    nav_text = Path(nav_file).read_text(encoding='utf-8')
    out = []
    for rf in py_files:
        if rf.suffix != '.py':
            continue
        for url, name in _ROUTE.findall(rf.read_text(encoding='utf-8')):
            out.append({'url': url, 'template': name,
                        'file': (Path(template_dir) / name).exists(),
                        'nav': (f"'{url}'" in nav_text) or (f'"{url}"' in
                                                           nav_text)})
    return out


if __name__ == '__main__':
    ap = argparse.ArgumentParser(
        description='The three places of a new page: route, template, navigation.')
    ap.add_argument('routers', help='router file(s)/directory(s), comma-separated')
    ap.add_argument('--templates', default='templates', help='templates directory')
    ap.add_argument('--nav', required=True, help='navigation file')
    ns = ap.parse_args()
    try:
        for row in page_wire_check(ns.routers.split(','), ns.templates, ns.nav):
            mark = '✓' if row['file'] and row['nav'] else '✗'
            print(f"{mark} {row['url']:26} {row['template']:26} "
                  f"template={'✓' if row['file'] else 'NO':4} "
                  f"nav={'✓' if row['nav'] else 'NO'}")
    except (RuntimeError, ValueError, OSError) as err:
        raise SystemExit(f'error: {err}')
