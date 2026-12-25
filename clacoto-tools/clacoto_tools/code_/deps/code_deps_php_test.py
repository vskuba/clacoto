"""Checks for `code_deps_php`: the tree-sitter parse — use/require/class-reference edges, PSR-4 and convention resolution, externals."""
import json

import pytest

pytest.importorskip('tree_sitter_language_pack')

from clacoto_tools.code_.deps.code_deps_php import code_deps_php_map  # noqa: E402


def test_module_names_are_dotted_from_the_folder(tmp_path):
    """Module names are the path parts relative to the root, dotted, with package and file kept."""
    _write(tmp_path, 'a.php', '<?php\n')
    _write(tmp_path, 'sub/b.php', '<?php\n')
    _write(tmp_path, 'sub/deep/c.php', '<?php\n')

    facts = code_deps_php_map(tmp_path)

    assert sorted(facts['modules']) == ['a', 'sub.b', 'sub.deep.c']
    assert facts['langs'] == ['php']
    assert facts['files'] == 3
    assert facts['modules']['sub.b']['package'] == 'sub'
    assert facts['modules']['sub.b']['name'] == 'b'
    assert facts['modules']['sub.b']['file'].endswith('sub/b.php')


def test_use_statements_link_by_namespace(tmp_path):
    """A use of a declared class links its file; the alias carries the reference edges too."""
    _write(tmp_path, 'src/Repo/UserRepo.php', '<?php\nnamespace App\\Repo;\nclass UserRepo {}\n')
    _write(tmp_path, 'src/Service/Consumer.php',
           '<?php\nnamespace App\\Service;\nuse App\\Repo\\UserRepo;\n'
           'class Consumer {\n    public function run(UserRepo $repo): void {\n        new UserRepo();\n    }\n}\n')

    facts = code_deps_php_map(tmp_path)
    kinds = {(edge['to'], edge['kind']) for edge in _edges_of(facts, 'src.Service.Consumer')}

    assert ('src.Repo.UserRepo', 'import') in kinds    # the use statement
    assert ('src.Repo.UserRepo', 'call') in kinds      # the type hint and the new
    assert all(edge['line'] >= 1 for edge in facts['edges'])


def test_grouped_and_function_const_use(tmp_path):
    """Grouped use spreads its prefix over the group; function and const use link their files."""
    _write(tmp_path, 'src/Util/Helper.php', '<?php\nnamespace App\\Util;\nclass Helper {}\n')
    _write(tmp_path, 'src/Util/Formatter.php', '<?php\nnamespace App\\Util;\nclass Formatter {}\n')
    _write(tmp_path, 'Func/helper.php', '<?php\nnamespace App\\Func;\nfunction helper() {}\n')
    _write(tmp_path, 'Konst/MAX.php', '<?php\nnamespace App\\Konst;\nconst MAX = 10;\n')
    _write(tmp_path, 'src/Consumer.php',
           '<?php\nnamespace App;\n'
           'use App\\Util\\{Helper, Formatter as Fmt};\n'
           'use function App\\Func\\helper;\n'
           'use const App\\Konst\\MAX;\n'
           'class Consumer {\n    public function run(): void {\n        new Helper();\n        new Fmt();\n        helper();\n    }\n}\n')

    facts = code_deps_php_map(tmp_path)
    kinds = {(edge['to'], edge['kind']) for edge in _edges_of(facts, 'src.Consumer')}

    assert ('src.Util.Helper', 'import') in kinds
    assert ('src.Util.Formatter', 'import') in kinds   # the aliased clause
    assert ('src.Util.Formatter', 'call') in kinds     # new Fmt() through the alias
    assert ('Func.helper', 'import') in kinds          # use function
    assert ('Func.helper', 'call') in kinds            # the bound function call
    assert ('Konst.MAX', 'import') in kinds            # use const


def test_require_and_include_with_static_paths(tmp_path):
    """require/include link by a static path: file-relative, root-relative and __DIR__ concatenation."""
    _write(tmp_path, 'boot.php', '<?php\n')
    _write(tmp_path, 'lib/legacy.php', '<?php\n')
    _write(tmp_path, 'src/Service/Consumer.php',
           "<?php\nrequire_once __DIR__ . '/../../boot.php';\ninclude 'lib/legacy.php';\n")

    facts = code_deps_php_map(tmp_path)
    targets = {(edge['to'], edge['kind']) for edge in _edges_of(facts, 'src.Service.Consumer')}

    assert ('boot', 'from') in targets          # __DIR__ . '/…' resolved against the file's folder
    assert ('lib.legacy', 'from') in targets    # a plain path resolved against the map root


def test_dynamic_require_is_not_an_edge(tmp_path):
    """A require with a variable path is not static — no edge and no external count for it."""
    _write(tmp_path, 'a.php', '<?php\nrequire $path;\ninclude "x_{$name}.php";\n')
    _write(tmp_path, 'b.php', '<?php\n')

    facts = code_deps_php_map(tmp_path)

    assert facts['edges'] == []
    assert facts['external'] == {}


def test_class_references_resolve_by_the_own_namespace(tmp_path):
    """new, static calls, extends/implements and type hints link without a use when the namespace matches."""
    _write(tmp_path, 'src/Base.php', '<?php\nnamespace App;\nclass Base {}\n')
    _write(tmp_path, 'src/Iface.php', '<?php\nnamespace App;\ninterface Iface {}\n')
    _write(tmp_path, 'src/Repo.php', '<?php\nnamespace App;\nclass Repo { public static function make() {} }\n')
    _write(tmp_path, 'src/Consumer.php',
           '<?php\nnamespace App;\n'
           'class Consumer extends Base implements Iface {\n'
           '    private ?Repo $repo = null;\n'
           '    public function run(): Repo {\n'
           '        Repo::make();\n'
           '        return new Repo();\n'
           '    }\n}\n')

    facts = code_deps_php_map(tmp_path)
    targets = {edge['to'] for edge in _edges_of(facts, 'src.Consumer')}

    assert targets == {'src.Base', 'src.Iface', 'src.Repo'}
    assert all(edge['kind'] == 'call' for edge in _edges_of(facts, 'src.Consumer'))


def test_absolute_reference_and_trait_use(tmp_path):
    """An absolute \\Name reference and a trait use inside a class both link their file."""
    _write(tmp_path, 'src/Other/Thing.php', '<?php\nnamespace App\\Other;\nclass Thing {}\n')
    _write(tmp_path, 'src/SomeTrait.php', '<?php\nnamespace App;\ntrait SomeTrait {}\n')
    _write(tmp_path, 'src/Consumer.php',
           '<?php\nnamespace App;\nclass Consumer {\n    use SomeTrait;\n'
           '    public function run(): void {\n        new \\App\\Other\\Thing();\n    }\n}\n')

    facts = code_deps_php_map(tmp_path)
    targets = {edge['to'] for edge in _edges_of(facts, 'src.Consumer')}

    assert targets == {'src.Other.Thing', 'src.SomeTrait'}


def test_psr4_from_composer_json_resolves_the_prefix(tmp_path):
    """composer.json autoload.psr-4 maps a namespace prefix to a folder; a class-less file links through it."""
    _write(tmp_path, 'composer.json', json.dumps({'autoload': {'psr-4': {'App\\': 'lib/'}}}))
    _write(tmp_path, 'lib/Repo/UserRepo.php', '<?php\nnamespace App\\Repo;\nfunction make_repo() {}\n')
    _write(tmp_path, 'app/Consumer.php',
           '<?php\nuse App\\Repo\\UserRepo;\nnew UserRepo();\n')

    facts = code_deps_php_map(tmp_path)
    kinds = {(edge['to'], edge['kind']) for edge in _edges_of(facts, 'app.Consumer')}

    # lib.Repo.UserRepo is neither the namespace-as-path nor a suffix of it — only PSR-4 links it.
    assert ('lib.Repo.UserRepo', 'import') in kinds
    assert ('lib.Repo.UserRepo', 'call') in kinds


def test_psr4_found_in_a_parent_of_the_mapped_folder(tmp_path):
    """Mapping a subfolder of a project still finds the composer.json above it — even when the path differs from the namespace."""
    _write(tmp_path, 'composer.json', json.dumps({'autoload': {'psr-4': {'App\\Repo\\': 'src/Storage/'}}}))
    _write(tmp_path, 'src/Storage/UserRepo.php', '<?php\nreturn [];\n')
    _write(tmp_path, 'src/Service/Consumer.php', '<?php\nnamespace App\\Service;\nuse App\\Repo\\UserRepo;\n')

    facts = code_deps_php_map(tmp_path / 'src')

    # Storage.UserRepo is neither the namespace-as-path nor a suffix of it — only the parent's PSR-4 links it.
    assert ('Storage.UserRepo', 'import') in {(edge['to'], edge['kind']) for edge in _edges_of(facts, 'Service.Consumer')}


def test_namespace_to_path_convention_without_composer(tmp_path):
    """Without composer.json the namespace reads as a path under the root, even for a class-less file."""
    _write(tmp_path, 'App/Repo/UserRepo.php', '<?php\nreturn [];\n')
    _write(tmp_path, 'src/Consumer.php', '<?php\nuse App\\Repo\\UserRepo;\n')

    facts = code_deps_php_map(tmp_path)

    assert ('App.Repo.UserRepo', 'import') in {(edge['to'], edge['kind']) for edge in _edges_of(facts, 'src.Consumer')}


def test_suffix_links_when_the_folder_is_a_subtree(tmp_path):
    """A use of the full namespace links by the longest parsed path-name it ends with."""
    _write(tmp_path, 'src/Repo/UserRepo.php', '<?php\nreturn [];\n')
    _write(tmp_path, 'src/Consumer.php', '<?php\nuse App\\Repo\\UserRepo;\n')

    facts = code_deps_php_map(tmp_path / 'src')

    # App\Repo\UserRepo is not a path under `src`, but its tail Repo.UserRepo is the parsed path-name.
    assert ('Repo.UserRepo', 'import') in {(edge['to'], edge['kind']) for edge in _edges_of(facts, 'Consumer')}


def test_external_counts_unresolved_use_and_require(tmp_path):
    """Use names and require paths outside the parsed set are counted by name."""
    _write(tmp_path, 'a.php', '<?php\nuse Vendor\\Package\\Thing;\nuse Vendor\\Package\\Thing as T;\nrequire "missing.php";\n')
    _write(tmp_path, 'b.php', '<?php\nuse Vendor\\Package\\Thing;\n')

    facts = code_deps_php_map(tmp_path)

    assert facts['external']['Vendor\\Package\\Thing'] == 3   # both files, the alias counts its target
    assert facts['external']['missing.php'] == 1
    assert facts['edges'] == []


def test_self_static_parent_and_scalars_are_not_dependencies(tmp_path):
    """self/static/parent and scalar type hints never become edges or externals; no self edge."""
    _write(tmp_path, 'a.php',
           '<?php\nnamespace App;\nclass A extends B {\n'
           '    public function f(self $x, int $n, string $s): static {\n'
           '        self::g();\n        static::h();\n        parent::f();\n        return new self();\n    }\n}\n')

    facts = code_deps_php_map(tmp_path)

    assert facts['edges'] == []                 # B is undeclared here — a reference, not a use; nothing parsed to link
    assert facts['external'] == {}


def test_syntax_error_is_recorded_and_the_walk_goes_on(tmp_path):
    """A file the grammar cannot parse lands in errors while the good files stay parsed."""
    _write(tmp_path, 'good.php', '<?php\nuse App\\Thing;\n')
    _write(tmp_path, 'broken.php', '<?php\nclass {{{\n')

    facts = code_deps_php_map(tmp_path)

    assert 'good' in facts['modules']
    assert len(facts['errors']) == 1
    assert facts['errors'][0]['file'].endswith('broken.php')
    assert 'line' in facts['errors'][0]['error']


def test_vendor_is_never_walked(tmp_path):
    """vendor holds other people's code — it is cut from the walk."""
    _write(tmp_path, 'a.php', '<?php\n')
    _write(tmp_path, 'vendor/pkg/Lib.php', '<?php\n')

    facts = code_deps_php_map(tmp_path)

    assert list(facts['modules']) == ['a']
    assert facts['files'] == 1


def test_a_single_file_is_a_map_of_its_own(tmp_path):
    """A single file input maps itself, rooted at its folder."""
    path = _write(tmp_path, 'solo.php', '<?php\nuse Vendor\\Thing;\n')

    facts = code_deps_php_map(path)

    assert list(facts['modules']) == ['solo']
    assert facts['external'] == {'Vendor\\Thing': 1}
    assert facts['errors'] == []


def test_repeated_pair_keeps_the_first_line(tmp_path):
    """A repeated from-to pair keeps one edge per kind, each at its first line."""
    _write(tmp_path, 'src/Repo.php', '<?php\nnamespace App;\nclass Repo {}\n')
    _write(tmp_path, 'src/Consumer.php',
           '<?php\nnamespace App;\nuse App\\Repo;\n'
           'class Consumer {\n    public function run(): void {\n        new Repo();\n    }\n}\n')

    facts = code_deps_php_map(tmp_path)
    pair = [edge for edge in facts['edges'] if edge['from'] == 'src.Consumer' and edge['to'] == 'src.Repo']

    import_edges = [edge for edge in pair if edge['kind'] == 'import']
    call_edges = [edge for edge in pair if edge['kind'] == 'call']
    assert len(import_edges) == 1 and import_edges[0]['line'] == 3
    assert len(call_edges) == 1 and call_edges[0]['line'] == 6


def _write(root, rel: str, text: str):
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding='utf-8')
    return path


def _edges_of(facts: dict, source: str) -> list:
    return [edge for edge in facts['edges'] if edge['from'] == source]