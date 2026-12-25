"""Checks for `code_deps_py`: the stdlib-ast parse — dotted module names, the three edge kinds, relative resolution, externals."""
from clacoto_tools.code_.deps.code_deps_py import code_deps_py_map


def test_module_names_are_dotted_from_the_folder(tmp_path):
    """Module names are the path parts relative to the root, dotted, with package and file kept."""
    _write(tmp_path, 'a.py', 'import json\n')
    _write(tmp_path, 'sub/b.py', 'import os\n')
    _write(tmp_path, 'sub/deep/c.py', 'import sys\n')

    facts = code_deps_py_map(tmp_path)

    assert sorted(facts['modules']) == ['a', 'sub.b', 'sub.deep.c']
    assert facts['langs'] == ['python']
    assert facts['files'] == 3
    assert facts['modules']['sub.b']['package'] == 'sub'
    assert facts['modules']['sub.b']['name'] == 'b'
    assert facts['modules']['sub.b']['file'].endswith('sub/b.py')


def test_import_and_from_edges_join_parsed_modules(tmp_path):
    """A plain import and a from-import each link their parsed target, with a real line."""
    _write(tmp_path, 'a.py', 'import sub.b\nfrom sub import c\n')
    _write(tmp_path, 'sub/__init__.py', '')
    _write(tmp_path, 'sub/b.py', 'x = 1\n')
    _write(tmp_path, 'sub/c.py', 'y = 2\n')

    facts = code_deps_py_map(tmp_path)

    assert {'from': 'a', 'to': 'sub.b', 'kind': 'import'} in [
        {key: edge[key] for key in ('from', 'to', 'kind')} for edge in _edges_of(facts, 'a')]
    assert {'from': 'a', 'to': 'sub.c', 'kind': 'from'} in [
        {key: edge[key] for key in ('from', 'to', 'kind')} for edge in _edges_of(facts, 'a')]
    assert all(edge['line'] >= 1 for edge in facts['edges'])


def test_relative_from_import_resolves_against_the_package(tmp_path):
    """Relative levels resolve against the package: .b, the parent level, and .sub.name."""
    _write(tmp_path, 'pkg/a.py', 'from .b import thing\nfrom .. import sibling\nfrom .sub import deep_c\n')
    _write(tmp_path, 'pkg/__init__.py', '')
    _write(tmp_path, 'pkg/b.py', 'thing = 1\n')
    _write(tmp_path, 'pkg/sub/__init__.py', '')
    _write(tmp_path, 'pkg/sub/deep_c.py', 'value = 1\n')
    _write(tmp_path, 'sibling.py', 'value = 1\n')   # the package's parent level

    facts = code_deps_py_map(tmp_path)
    targets = {(edge['to'], edge['kind']) for edge in _edges_of(facts, 'pkg.a')}

    assert ('pkg.b', 'from') in targets           # from .b import thing
    assert ('sibling', 'from') in targets         # from .. import sibling — the parent level
    assert ('pkg.sub.deep_c', 'from') in targets  # from .sub import deep_c


def test_absolute_import_links_by_suffix_when_the_folder_is_a_subtree(tmp_path):
    """A full package path links by the longest parsed name the target ends with."""
    # The folder is rooted at `sub` of a wider package: an absolute import of the full
    # package path still links, by the longest parsed name the target ends with.
    _write(tmp_path, 'sub/a.py', 'from pkg.sub.b import thing\nimport pkg.sub.c\n')
    _write(tmp_path, 'sub/b.py', 'thing = 1\n')
    _write(tmp_path, 'sub/c.py', 'x = 1\n')

    facts = code_deps_py_map(tmp_path)
    targets = {(edge['to'], edge['kind']) for edge in _edges_of(facts, 'sub.a')}

    assert ('sub.b', 'from') in targets
    assert ('sub.c', 'import') in targets


def test_absolute_from_import_is_not_prefixed_by_the_package(tmp_path):
    """An absolute from-import stands alone; the module's own package never prefixes it."""
    _write(tmp_path, 'pkg/a.py', 'from shared import thing\nfrom pathlib import Path\nfrom . import b\n')
    _write(tmp_path, 'pkg/b.py', 'x = 1\n')
    _write(tmp_path, 'shared.py', 'thing = 1\n')

    facts = code_deps_py_map(tmp_path)
    targets = {(edge['to'], edge['kind']) for edge in _edges_of(facts, 'pkg.a')}

    assert ('shared', 'from') in targets        # absolute — the module stands alone
    assert ('pkg.b', 'from') in targets         # relative — resolved against the package
    assert facts['external']['pathlib'] == 1    # outside the parsed set


def test_call_edge_from_a_bound_name(tmp_path):
    """A call through a from-import binding adds a call edge, and never a self edge."""
    _write(tmp_path, 'a.py', 'from .b import thing\nimport json\n\nresult = thing()\nplain = json.dumps({})\n')
    _write(tmp_path, 'b.py', 'def thing():\n    return 1\n')

    facts = code_deps_py_map(tmp_path)
    kinds = {(edge['to'], edge['kind']) for edge in _edges_of(facts, 'a')}

    assert ('b', 'call') in kinds                # thing() is bound from b
    assert ('b', 'from') in kinds                # the from-import itself
    assert not any(edge['to'] == 'a' for edge in facts['edges'] if edge['from'] == 'a')  # no self edge


def test_qualified_call_resolves_through_the_module_binding(tmp_path):
    """A qualified call sub.b.make() links sub.b through the plain-import binding."""
    _write(tmp_path, 'a.py', 'import sub.b\n\nsub.b.make()\n')
    _write(tmp_path, 'sub/__init__.py', '')
    _write(tmp_path, 'sub/b.py', 'def make():\n    return 1\n')

    facts = code_deps_py_map(tmp_path)
    kinds = {(edge['to'], edge['kind']) for edge in _edges_of(facts, 'a')}

    assert ('sub.b', 'call') in kinds
    assert ('sub.b', 'import') in kinds


def test_external_counts_imports_outside_the_parsed_set(tmp_path):
    """Targets outside the parsed set are counted by name instead of edged."""
    _write(tmp_path, 'a.py', 'import json\nfrom pathlib import Path\nfrom . import missing\n')
    _write(tmp_path, 'b.py', 'import json\n')

    facts = code_deps_py_map(tmp_path)

    assert facts['external']['json'] == 2
    assert facts['external']['pathlib'] == 1
    assert 'missing' in facts['external']        # the package sibling is not parsed here


def test_syntax_error_is_recorded_and_the_walk_goes_on(tmp_path):
    """A broken file lands in errors while the good files stay parsed."""
    _write(tmp_path, 'good.py', 'import json\n')
    _write(tmp_path, 'broken.py', 'def (:\n')

    facts = code_deps_py_map(tmp_path)

    assert 'good' in facts['modules']
    assert len(facts['errors']) == 1
    assert facts['errors'][0]['file'].endswith('broken.py')
    assert facts['errors'][0]['error']


def test_a_single_file_is_a_map_of_its_own(tmp_path):
    """A single file input maps itself, rooted at its folder."""
    path = _write(tmp_path, 'solo.py', 'import json\n')

    facts = code_deps_py_map(path)

    assert list(facts['modules']) == ['solo']
    assert facts['external'] == {'json': 1}
    assert facts['errors'] == []


def test_repeated_pair_keeps_the_first_line(tmp_path):
    """A repeated from-to pair keeps one edge per kind, each at its first line."""
    _write(tmp_path, 'a.py', 'import sub.b\n\n\ndef make():\n    return sub.b.make()\n')
    _write(tmp_path, 'sub/__init__.py', '')
    _write(tmp_path, 'sub/b.py', 'value = 1\n')

    facts = code_deps_py_map(tmp_path)
    pair = [edge for edge in facts['edges'] if edge['from'] == 'a' and edge['to'] == 'sub.b']

    import_edges = [edge for edge in pair if edge['kind'] == 'import']
    call_edges = [edge for edge in pair if edge['kind'] == 'call']
    assert len(import_edges) == 1 and import_edges[0]['line'] == 1
    assert len(call_edges) == 1 and call_edges[0]['line'] == 5


def _write(root, rel: str, text: str):
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding='utf-8')
    return path


def _edges_of(facts: dict, source: str) -> list:
    return [edge for edge in facts['edges'] if edge['from'] == source]