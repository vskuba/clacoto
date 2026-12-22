"""Checks for `code_deps_floors`: the media floors rule of owner 7.

An upward edge between the universal packages is a finding, a downward one is free, a
package that is not a floor is not judged; against git the committed reach is debt and
the line written now stops. The layer itself must hold the rule: no upward edges
between the real universal packages.

Search: code_deps floors tests, upward edge guard tests, rule 7 cycle guard tests.
"""
import subprocess
import textwrap
from pathlib import Path

from clacoto.clacoto.code_ import code_deps as cd


def test_floors_upward_edge_is_a_finding_downward_is_free(tmp_path):
    """Rule 7 in force: a floor reading a floor above it is a finding; a floor reading one
    below it is free, and a package that is not a floor is not judged at all."""
    _file(tmp_path, 'http_/http_a.py', 'from clacoto_tools.data_.data_b import data_b_thing\n')
    _file(tmp_path, 'web_/web_b.py', 'from clacoto_tools.data_.data_b import data_b_thing\n')
    _file(tmp_path, 'data_/data_b.py', 'def data_b_thing() -> None:\n    return None\n')
    _file(tmp_path, 'browser/browser_d.py', 'from clacoto_tools.media_.media_c import media_c_thing\n')
    _file(tmp_path, 'media_/media_c.py', 'from clacoto_tools.pdf_.pdf_d import pdf_d_thing\n')
    _file(tmp_path, 'pdf_/pdf_d.py', 'def pdf_d_thing() -> None:\n    return None\n')
    _file(tmp_path, 'file_/file_e.py', 'from clacoto_tools.media_.media_c import media_c_thing\n')

    found = cd.code_deps_floors(tmp_path)

    assert {(one['from'], one['to']) for one in found} == {('http_', 'data_'),
                                                           ('browser', 'media_')}


def test_floors_committed_reach_is_look_a_fresh_one_stops(tmp_path):
    """The stop/look split against git, the same as the other boundaries: the old upward
    edge is debt, the line written now stops."""
    _git_init(tmp_path)
    _file(tmp_path, 'http_/http_a.py', 'from clacoto_tools.data_.data_b import data_b_thing\n')
    _file(tmp_path, 'data_/data_b.py', 'def data_b_thing() -> None:\n    return None\n')
    _git(tmp_path, 'add', '-A')
    _git(tmp_path, 'commit', '-q', '-m', 'base')
    spot = tmp_path / 'http_' / 'http_a.py'
    spot.write_text(spot.read_text(encoding='utf-8')
                    + 'from clacoto_tools.browser.browser_d import browser_d_thing\n', encoding='utf-8')
    _file(tmp_path, 'browser/browser_d.py', 'def browser_d_thing() -> None:\n    return None\n')

    found = cd.code_deps_floors(tmp_path)

    assert {one['line']: one['level'] for one in found} == {1: cd.CODE_DEPS_LOOK,
                                                            2: cd.CODE_DEPS_STOP}


def test_floors_real_tree_is_clean():
    """The layer itself holds the rule: no upward edges between the universal packages —
    the six-package SCC is broken (http_ < data_ < web_ < image_ < pdf_ < browser < tiktok
    < media_)."""
    root = Path(__file__).resolve().parents[2]

    assert cd.code_deps_floors(root) == []


def _file(root, name: str, code: str) -> None:
    """Write a fixture file under a tree. Deliberate duplicate of the family's test
    helper (docs/rule/code_structure.md §3): every sibling test stands on its own."""
    (root / name).parent.mkdir(parents=True, exist_ok=True)
    (root / name).write_text(textwrap.dedent(code).lstrip('\n'), encoding='utf-8')


def _git_init(root: Path) -> None:
    """A throwaway repository: the stop/look split has no other home. Deliberate
    duplicate of the family's test helper (docs/rule/code_structure.md §3)."""
    _git(root, 'init', '-q')
    _git(root, 'config', 'user.name', 'test')
    _git(root, 'config', 'user.email', 'test@example.invalid')


def _git(root: Path, *args: str) -> None:
    """One git call with signing off. Deliberate duplicate of the family's test
    helper (docs/rule/code_structure.md §3)."""
    subprocess.run(['git', '-c', 'commit.gpgsign=false', '-C', str(root), *args],
                   capture_output=True, text=True, check=True)
