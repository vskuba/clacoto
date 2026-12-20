"""The reverse-leak source guard tests: names from the manifest, look on known, stop on new.

Search: code_eco tests, reverse leak guard fixtures, extension name stop look tests.

The guard reads its watched names and known sites from `code_eco_allow.txt`; these tests
inject a small manifest with `monkeypatch` so no real extension name is fixed here. The
stop/look split against git mirrors `code_deps_test`: a committed name is debt, a name
written now stops, and a documented site is `look` even when fresh.
"""
import subprocess
from pathlib import Path

from clacoto.clacoto.code_ import code_eco


def test_eco_allow_reads_names_and_sites(tmp_path):
    """The manifest declares watched names (`extension`) and known sites (`path:line: reason`)."""
    spot = tmp_path / 'allow.txt'
    spot.write_text('# a comment\nextension clacoto-foo\nextension clacoto-bar\n'
                    '*/x.py:3: a known site\n', encoding='utf-8')
    extensions, allow = code_eco.code_eco_allow(spot)
    assert extensions == ['clacoto-foo', 'clacoto-bar']
    assert allow == [('*/x.py', '3', 'a known site')]


def test_eco_allow_missing_file_is_empty(tmp_path):
    """A missing manifest watches nothing — the guard degrades to no findings."""
    assert code_eco.code_eco_allow(tmp_path / 'absent.txt') == ([], [])


def test_eco_names_matches_distribution_and_package_form():
    """Both the distribution name and its package form are watched; an unrelated name is not."""
    pattern = code_eco.code_eco_names(['clacoto-foo'])
    assert pattern.search('clacoto-foo')
    assert pattern.search('clacoto_foo')
    assert not pattern.search('clacoto-bar')
    assert code_eco.code_eco_names([]) is None


def test_reverse_a_new_name_stops_a_known_site_looks(tmp_path, monkeypatch):
    """No git history — a name is fresh: an uncovered name stops, a documented site looks."""
    _eco_file(tmp_path, 'src/clacoto/foo/foo.py', 'X = "clacoto-foo"\n')
    monkeypatch.setattr(code_eco, 'code_eco_allow',
                        lambda path=None: (['clacoto-foo'], []))
    found = code_eco.code_eco_reverse(tmp_path)
    assert [(one['name'], one['level']) for one in found] == [('clacoto-foo', 'stop')]

    monkeypatch.setattr(code_eco, 'code_eco_allow',
                        lambda path=None: (['clacoto-foo'], [('*/foo.py', '*', 'the seam')]))
    found = code_eco.code_eco_reverse(tmp_path)
    assert [(one['name'], one['level'], one['what']) for one in found] == \
        [('clacoto-foo', 'look', 'the seam')]


def test_reverse_catches_the_package_form(tmp_path, monkeypatch):
    """The underscore package form `clacoto_<domain>` is a name of the extension too."""
    _eco_file(tmp_path, 'src/clacoto/foo/foo.py', 'from clacoto_foo import stats\n')
    monkeypatch.setattr(code_eco, 'code_eco_allow',
                        lambda path=None: (['clacoto-foo'], []))
    found = code_eco.code_eco_reverse(tmp_path)
    assert [one['name'] for one in found] == ['clacoto_foo']
    assert found[0]['level'] == 'stop'


def test_reverse_no_watched_name_is_clean(tmp_path, monkeypatch):
    """An empty manifest watches nothing, so even a named extension is not a finding."""
    _eco_file(tmp_path, 'src/clacoto/foo/foo.py', 'X = "clacoto-foo"\n')
    monkeypatch.setattr(code_eco, 'code_eco_allow', lambda path=None: ([], []))
    assert code_eco.code_eco_reverse(tmp_path) == []


def test_reverse_a_committed_name_is_look_a_fresh_one_stops(tmp_path, monkeypatch):
    """The stop/look split against git: a committed name is debt, a name written now stops."""
    _eco_git_init(tmp_path)
    _eco_file(tmp_path, 'src/clacoto/foo/foo.py', 'X = "clacoto-foo"\n')
    _eco_git(tmp_path, 'add', '-A')
    _eco_git(tmp_path, 'commit', '-q', '-m', 'base')
    spot = tmp_path / 'src' / 'clacoto' / 'foo' / 'foo.py'
    spot.write_text(spot.read_text(encoding='utf-8') + 'Y = "clacoto-bar"\n', encoding='utf-8')
    monkeypatch.setattr(code_eco, 'code_eco_allow',
                        lambda path=None: (['clacoto-foo', 'clacoto-bar'], []))
    found = code_eco.code_eco_reverse(tmp_path)
    assert {one['name']: one['level'] for one in found} == \
        {'clacoto-foo': 'look', 'clacoto-bar': 'stop'}


def test_reverse_walks_the_pyproject_top_level_package(tmp_path, monkeypatch):
    """A plain library with no src/ floor is walked through its top-level import package."""
    _eco_file(tmp_path, 'pyproject.toml', '[project]\nname = "clacoto-foo-tools"\n')
    _eco_file(tmp_path, 'clacoto_foo_tools/__init__.py', '')
    _eco_file(tmp_path, 'clacoto_foo_tools/mod.py', 'X = "clacoto-foo"\n')
    monkeypatch.setattr(code_eco, 'code_eco_allow',
                        lambda path=None: (['clacoto-foo'], []))
    found = code_eco.code_eco_reverse(tmp_path)
    assert [(one['name'], one['level']) for one in found] == [('clacoto-foo', 'stop')]


def _eco_file(root: Path, rel: str, text: str) -> None:
    spot = root / rel
    spot.parent.mkdir(parents=True, exist_ok=True)
    spot.write_text(text, encoding='utf-8')


def _eco_git(root: Path, *args: str) -> None:
    subprocess.run(['git', '-c', 'commit.gpgsign=false', '-C', str(root), *args],
                   capture_output=True, text=True, check=True)


def _eco_git_init(root: Path) -> None:
    _eco_git(root, 'init', '-q')
    _eco_git(root, 'config', 'user.name', 'test')
    _eco_git(root, 'config', 'user.email', 'test@example.invalid')
