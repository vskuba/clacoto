"""`page_wire_check` tests: a page's three places (route, template, navigation) on a tmp project.

The test never touches the real project: routers, templates and navigation are files
the test itself writes into `tmp_path`; what is checked is decorator parsing and hole
finding.
"""
import subprocess
import os
import sys
from pathlib import Path

import pytest

from clacoto_tools.page_.page_wire import page_wire_check

REPO = Path(__file__).resolve().parents[2]


ROUTER = """
from fastapi import APIRouter
router = APIRouter()

@router.get('/users')
async def users(request):
    return _page(request, 'admin/users.html')

@router.post('/orders/export')
async def export(request):
    return _page(request, 'admin/export.html')

@router.get('/health')
async def health():
    return {'ok': True}
"""


def test_all_three_places_present_is_a_clean_page(tmp_path):
    """Route, template and navigation highlight — the page is marked whole."""
    routers, tpl, nav = _project(
        tmp_path, ROUTER, ['admin/users.html', 'admin/export.html'],
        "<a href='/users'>users</a><a href='/orders/export'>export</a>")
    rows = {r['url']: r for r in page_wire_check(routers, tpl, nav)}
    assert rows['/users'] == {'url': '/users', 'template': 'admin/users.html',
                              'file': True, 'nav': True}


def test_missing_template_file_is_a_hole(tmp_path):
    """The router references a template that is not on disk — `file` is false."""
    routers, tpl, nav = _project(
        tmp_path, ROUTER, ['admin/users.html'],
        "<a href='/users'>u</a><a href='/orders/export'>e</a>")
    rows = {r['url']: r for r in page_wire_check(routers, tpl, nav)}
    assert rows['/orders/export']['file'] is False
    assert rows['/users']['file'] is True


def test_url_absent_from_navigation_is_a_hole(tmp_path):
    """The page works, but navigation lacks it — the section never highlights."""
    routers, tpl, nav = _project(
        tmp_path, ROUTER, ['admin/users.html', 'admin/export.html'],
        "<a href='/users'>users</a>")
    rows = {r['url']: r for r in page_wire_check(routers, tpl, nav)}
    assert rows['/orders/export']['nav'] is False
    assert rows['/users']['nav'] is True


def test_navigation_double_quotes_recognised(tmp_path):
    """Navigation in double quotes reads the same as in single quotes."""
    routers, tpl, nav = _project(
        tmp_path, ROUTER, ['admin/users.html', 'admin/export.html'],
        '<a href="/users">u</a><a href="/orders/export">e</a>')
    assert all(r['nav'] for r in page_wire_check(routers, tpl, nav))


def test_route_without_template_literal_gets_no_row(tmp_path):
    """`/health` returns JSON, no template literal — no entry about it in the answer."""
    routers, tpl, nav = _project(tmp_path, ROUTER, [], '')
    urls = {r['url'] for r in page_wire_check(routers, tpl, nav)}
    assert '/health' not in urls
    assert urls == {'/users', '/orders/export'}


def test_long_docstring_route_still_matched(tmp_path):
    """Regression for the 600-char window: a route with a detailed docstring does not drop out."""
    text = ("@router.get('/wide')\nasync def wide(request):\n"
            "    \"\"\"Decision. " + 'x' * 3000 + "\"\"\"\n"
            "    return _page(request, 'wide.html')\n")
    routers, tpl, nav = _project(tmp_path, text, ['wide.html'], "'/wide'")
    [row] = page_wire_check(routers, tpl, nav)
    assert row == {'url': '/wide', 'template': 'wide.html', 'file': True, 'nav': True}


def test_template_is_not_leaked_across_decorators(tmp_path):
    """The match boundary is the next decorator: a literal below is not taken from a foreign route."""
    text = ("@router.get('/no-template')\nasync def a(r):\n    return ok()\n"
            "@router.get('/b')\nasync def b(r):\n    return page('b.html')\n")
    routers, tpl, nav = _project(tmp_path, text, ['b.html'], '')
    rows = page_wire_check(routers, tpl, nav)
    assert [r['url'] for r in rows] == ['/b']


def test_routers_accept_dir_file_or_list(tmp_path):
    """Routers are given as a directory, a file, or a list — the route set is the same."""
    text_b = "@router.get('/b')\nasync def b(r):\n    return page('b.html')\n"
    routers, tpl, nav = _project(tmp_path, ROUTER, ['admin/users.html',
                                                    'admin/export.html'], '')
    (routers / 'other.py').write_text(text_b, encoding='utf-8')
    from_dir = {r['url'] for r in page_wire_check(routers, tpl, nav)}
    from_list = {r['url'] for r in page_wire_check([routers / 'main.py',
                                                    routers / 'other.py'], tpl, nav)}
    from_file = {r['url'] for r in page_wire_check(routers / 'other.py', tpl, nav)}
    assert from_dir == from_list == {'/users', '/orders/export', '/b'}
    assert from_file == {'/b'}


def test_module_level_literal_after_last_route_is_not_paired(tmp_path):
    """A module-level `.html` literal after the last decorator is not the last route's template."""
    text = ("@router.get('/page')\nasync def page(r):\n    return _render(r)\n\n"
            "FALLBACK = 'admin/fallback.html'\n")
    routers, tpl, nav = _project(tmp_path, text, ['admin/fallback.html'], '')
    rows = page_wire_check(routers, tpl, nav)
    assert rows == [], f'a literal outside the route body must not spawn a page: {rows}'


def test_cli_marks_holes(tmp_path):
    """Project CLI: a whole page with ✓, without a template — ✗ and 'NO' in the line."""
    routers, tpl, nav = _project(
        tmp_path, ROUTER, ['admin/users.html'],
        "<a href='/users'>u</a><a href='/orders/export'>e</a>")
    env = {**os.environ, 'PYTHONPATH': str(REPO)}    # layer: PYTHONPATH, the rest — inherited
    proc = subprocess.run([sys.executable, '-m', 'clacoto_tools.page_.page_wire',
                           str(routers), '--templates', str(tpl), '--nav', str(nav)],
                          cwd=REPO, env=env, capture_output=True, text=True, timeout=30)
    assert proc.returncode == 0
    users_line = [ln for ln in proc.stdout.splitlines() if '/users' in ln][0]
    export_line = [ln for ln in proc.stdout.splitlines() if '/orders/export' in ln][0]
    assert users_line.startswith('✓') and export_line.startswith('✗')
    assert 'template=NO' in export_line


def _project(tmp_path, routers_text, templates, nav_text, routers_name='main.py'):
    """A mini project: one router file, a templates directory, a navigation file."""
    routers = tmp_path / 'routers'
    routers.mkdir()
    (routers / routers_name).write_text(routers_text, encoding='utf-8')
    templates_dir = tmp_path / 'templates'
    for name in templates:
        target = templates_dir / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text('<html></html>', encoding='utf-8')
    nav = tmp_path / 'nav.html'
    nav.write_text(nav_text, encoding='utf-8')
    return routers, templates_dir, nav
