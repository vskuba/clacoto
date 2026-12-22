"""Checks for `code_deps_domains`: the outward boundary of the base against a domain.

A synthetic declaration stands in for the domain list (`code_domain.CODE_DOMAINS` is
empty in the base now): a base reach into a domain package is a finding, domain → base
is free, within one domain is free, a cross-domain reach is `look` even when fresh, and
against git a committed reach is debt while a fresh line stops. Test files as sources
are excluded — a test exercising the guard is not debt.

Search: code_deps domains tests, base to domain findings tests, cross-domain look test.
"""
import subprocess
import textwrap
from pathlib import Path

from clacoto.clacoto.code_ import code_deps as cd
from clacoto.clacoto.code_ import code_domain as cdom

# A synthetic declaration for the outward-boundary checks: the base declares no domain
# now, so the guard and the graduation hook run against fixture names that match no
# real package.
DOMAIN_FAKE = {'demo': {'packages': ('demo_', 'code_/sub', 'code_/sub2'),
                        'skills': (), 'hooks': ()}}


def test_domains_base_reach_is_a_finding_domain_to_base_is_free(tmp_path, monkeypatch):
    """The outward rule: a base package reading a domain package is a finding; a domain
    reading the base is fine (an extension may read the base)."""
    _declare(monkeypatch)
    _file(tmp_path, 'src/clacoto/demo_/demo_tool.py', 'def demo_tool() -> None:\n    return None\n')
    _file(tmp_path, 'src/clacoto/image_/image_film.py',
          'from clacoto.demo_.demo_tool import demo_tool\n')
    _file(tmp_path, 'src/clacoto/demo_/demo_page.py',
          'from clacoto_tools.file_.file_walk import file_walk\n')
    _file(tmp_path, 'src/clacoto/file_/file_walk.py', 'def file_walk() -> None:\n    return None\n')

    found = cd.code_deps_domains(tmp_path)

    assert {(one['from'], one['to']) for one in found} == {('image_', 'demo_')}


def test_domains_keep_subpackage_unfolded_a_base_reach_is_seen(tmp_path, monkeypatch):
    """A domain subpackage folds into core `code_` by default; the domain rule keeps it
    unfolded so a base reach into the subpackage is a finding instead of invisible
    core-to-core."""
    _declare(monkeypatch)
    _file(tmp_path, 'src/clacoto/code_/sub/code_sub.py', 'def code_sub() -> None:\n    return None\n')
    _file(tmp_path, 'src/clacoto/tool_/tool_mod.py',
          'from clacoto.code_.sub.code_sub import code_sub\n')

    folded = cd.code_deps_graph(tmp_path)
    assert 'code_.sub' not in folded['namespaces']         # default folds into code_
    found = cd.code_deps_domains(tmp_path)
    assert {(one['from'], one['to']) for one in found} == {('tool_', 'code_.sub')}


def test_domains_within_one_domain_is_not_a_finding(tmp_path, monkeypatch):
    """Two subpackages of one domain read each other freely — they graduate together."""
    _declare(monkeypatch)
    _file(tmp_path, 'src/clacoto/code_/sub/code_sub.py', 'def code_sub() -> None:\n    return None\n')
    _file(tmp_path, 'src/clacoto/code_/sub2/code_sub2.py',
          'from clacoto.code_.sub.code_sub import code_sub\n')

    assert cd.code_deps_domains(tmp_path) == []


def test_domains_cross_domain_is_look_even_when_fresh(tmp_path, monkeypatch):
    """A reach from one domain into another is cross-domain debt: always `look`, never blocks."""
    monkeypatch.setattr(cdom, 'CODE_DOMAINS', {
        'demo': {'packages': ('demos_',), 'skills': (), 'hooks': ()},
        'style': {'packages': ('styles_',), 'skills': (), 'hooks': ()}})
    _file(tmp_path, 'src/clacoto/demos_/demo_scan.py',
          'from clacoto.styles_.style_check import style_check\n')
    _file(tmp_path, 'src/clacoto/styles_/style_check.py',
          'def style_check() -> None:\n    return None\n')

    found = cd.code_deps_domains(tmp_path)

    assert [(one['from'], one['to'], one['level']) for one in found] == [
        ('demos_', 'styles_', cd.CODE_DEPS_LOOK)]


def test_domains_committed_reach_is_look_a_fresh_one_stops(tmp_path, monkeypatch):
    """The stop/look split against git, the same as the core boundary: old debt looks,
    a line written now stops."""
    _declare(monkeypatch)
    _git(tmp_path, 'init', '-q')
    _file(tmp_path, 'src/clacoto/demo_/demo_tool.py', 'def demo_tool() -> None:\n    return None\n')
    _file(tmp_path, 'src/clacoto/image_/image_film.py',
          'from clacoto.demo_.demo_tool import demo_tool\n')
    _git(tmp_path, 'add', '-A')
    _git(tmp_path, '-c', 'user.name=test', '-c', 'user.email=test@example.invalid',
         'commit', '-q', '-m', 'base')
    spot = tmp_path / 'src' / 'clacoto' / 'image_' / 'image_film.py'
    spot.write_text(spot.read_text(encoding='utf-8')
                    + 'from clacoto.demo_.demo_tool import demo_tool as more\n', encoding='utf-8')

    found = cd.code_deps_domains(tmp_path)

    assert {one['line']: one['level'] for one in found} == {1: cd.CODE_DEPS_LOOK,
                                                           2: cd.CODE_DEPS_STOP}


def test_domains_exclude_test_file_sources(tmp_path, monkeypatch):
    """A test naming a domain to exercise the guard is not debt; the production reach is."""
    _declare(monkeypatch)
    _file(tmp_path, 'src/clacoto/demo_/demo_tool.py', 'def demo_tool() -> None:\n    return None\n')
    _file(tmp_path, 'src/clacoto/image_/image_film.py',
          'from clacoto.demo_.demo_tool import demo_tool\n')
    _file(tmp_path, 'src/clacoto/image_/image_film_test.py',
          'from clacoto.demo_.demo_tool import demo_tool\n')

    found = cd.code_deps_domains(tmp_path)

    assert [Path(one['file']).name for one in found] == ['image_film.py']


def _file(root, name: str, code: str) -> None:
    """Write a fixture file under a tree. Deliberate duplicate of the family's test
    helper (docs/rule/code_structure.md §3): every sibling test stands on its own."""
    (root / name).parent.mkdir(parents=True, exist_ok=True)
    (root / name).write_text(textwrap.dedent(code).lstrip('\n'), encoding='utf-8')


def _git(root: Path, *args: str) -> None:
    """One git call with signing off. Deliberate duplicate of the family's test
    helper (docs/rule/code_structure.md §3)."""
    subprocess.run(['git', '-c', 'commit.gpgsign=false', '-C', str(root), *args],
                   capture_output=True, text=True, check=True)


def _declare(monkeypatch):
    """Pin the synthetic domain onto the classifier's registry."""
    monkeypatch.setattr(cdom, 'CODE_DOMAINS', DOMAIN_FAKE)
