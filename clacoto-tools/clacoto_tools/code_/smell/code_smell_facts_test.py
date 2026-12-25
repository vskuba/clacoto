"""Checks for `code_smell_facts`: the walker — classes, methods, parameters, member uses, class references, key families, in every covered language."""
from pathlib import Path

import pytest

pytest.importorskip('tree_sitter_language_pack')

from clacoto_tools.code_.smell.code_smell_facts import code_smell_facts_map


def test_python_class_method_params_and_key_family(tmp_path):
    """A Python class gives its methods, their parameter counts, member uses and dict key families."""
    _write(tmp_path, 'shop.py', """
class Cart:
    def __init__(self, store):
        self.store = store

    def total(self, data):
        return data.sum() + self.store.rate()

row = {'name': 1, 'size': 2, 'color': 3}
""")

    facts = code_smell_facts_map(tmp_path)

    assert facts['langs'] == ['python']
    assert facts['files'] == 1
    cls = facts['classes'][0]
    assert cls['name'] == 'Cart' and cls['line'] >= 1
    assert [m['name'] for m in cls['methods']] == ['__init__', 'total']
    assert cls['methods'][0]['param_count'] == 2          # (self, store)
    assert cls['methods'][1]['param_count'] == 2          # (self, data)
    assert cls['methods'][1]['foreign_uses'] == 2         # data.sum() and rate on self.store's result
    assert cls['methods'][1]['own_uses'] == 1             # self.store
    assert facts['key_families'][0]['keys'] == ['color', 'name', 'size']
    assert facts['errors'] == []


def test_python_function_params_and_class_refs(tmp_path):
    """A top-level function's parameters are counted; a capitalized call in a class body is a class reference."""
    _write(tmp_path, 'wide.py', """
class Engine:
    def start(self):
        return Spark()

def build(a, b, c, d, e, f, g):
    return Engine()
""")

    facts = code_smell_facts_map(tmp_path)

    func = next(f for f in facts['funcs'] if f['name'] == 'build')
    assert func['param_count'] == 7
    assert func['param_names'] == ['a', 'b', 'c', 'd', 'e', 'f', 'g']
    cls = next(c for c in facts['classes'] if c['name'] == 'Engine')
    assert 'Spark' in cls['refs']                          # return Spark() — a class reference


def test_php_class_promoted_params_interface_and_array_keys(tmp_path):
    """A PHP class counts promoted constructor parameters, interface methods and array literal keys."""
    _write(tmp_path, 'Shop.php', """<?php
class Repo {
    public function __construct(private string $dsn, private int $port) {}
    public function find(string $id): array {
        return ['id' => $id, 'rows' => [], 'meta' => []];
    }
}
interface Taggable {
    public function tag(): string;
}
""")

    facts = code_smell_facts_map(tmp_path)

    assert facts['langs'] == ['php']
    names = {c['name'] for c in facts['classes']}
    assert names == {'Repo', 'Taggable'}
    repo = next(c for c in facts['classes'] if c['name'] == 'Repo')
    assert [m['name'] for m in repo['methods']] == ['__construct', 'find']
    assert repo['methods'][0]['param_count'] == 2          # both promoted parameters
    assert repo['methods'][1]['param_count'] == 1          # (string $id)
    taggable = next(c for c in facts['classes'] if c['name'] == 'Taggable')
    assert [m['name'] for m in taggable['methods']] == ['tag']
    assert facts['key_families'][0]['keys'] == ['id', 'meta', 'rows']


def test_a_computed_php_member_name_does_not_stop_the_walk(tmp_path):
    """`$obj->$name` has no name to count; the other uses of the method are still counted."""
    _write(tmp_path, 'Bag.php', "<?php\nclass Bag {\n  function read($o, $n) { $o->$n; return $o->$n() + $o->size(); }\n}\n")
    facts = code_smell_facts_map(tmp_path)
    assert facts['errors'] == [] and facts['classes'][0]['methods'][0]['foreign_uses'] == 1


def test_js_class_methods_arrow_and_object_keys(tmp_path):
    """A JS class counts its methods; a paren-less arrow function still counts its one parameter."""
    _write(tmp_path, 'app.js', """
class Cart {
  constructor(store) { this.store = store; }
  total() { return this.store.sum(); }
}
const cfg = { a: 1, b: 2, c: 3 };
const half = x => x / 2;
""")

    facts = code_smell_facts_map(tmp_path)

    assert facts['langs'] == ['javascript']
    cls = facts['classes'][0]
    assert cls['name'] == 'Cart'
    assert [m['name'] for m in cls['methods']] == ['constructor', 'total']
    arrow = next(f for f in facts['funcs'] if f['name'] == 'half')
    assert arrow['param_count'] == 1
    assert facts['key_families'][0]['keys'] == ['a', 'b', 'c']


def test_typescript_files_are_parsed_as_typescript(tmp_path):
    """A .ts file lands in the facts with its own language, generics and type annotations included."""
    _write(tmp_path, 'grid.ts', """
class Grid<T> {
  private items: T[] = [];
  add(item: T): void { this.items.push(item); }
  size(): number { return this.items.length; }
}
""")

    facts = code_smell_facts_map(tmp_path)

    assert facts['langs'] == ['typescript']
    cls = facts['classes'][0]
    assert cls['name'] == 'Grid'
    assert [m['name'] for m in cls['methods']] == ['add', 'size']


def test_overlapping_paths_are_parsed_once(tmp_path):
    """A folder and a file inside it are not walked twice — each file is parsed once."""
    _write(tmp_path, 'a.py', 'x = 1\n')
    _write(tmp_path, 'sub/b.py', 'y = 2\n')

    facts = code_smell_facts_map([tmp_path, tmp_path / 'sub' / 'b.py', tmp_path / 'sub'])

    assert facts['files'] == 2
    assert len(facts['paths']) == 2


def test_test_files_and_vendor_are_skipped(tmp_path):
    """Test files and the vendor folder are not walked — the smell facts are about source."""
    _write(tmp_path, 'a.py', 'class A:\n    pass\n')
    _write(tmp_path, 'a_test.py', 'class B:\n    pass\n')
    _write(tmp_path, 'BarTest.php', '<?php\nclass C {}\n')
    _write(tmp_path, 'app.test.js', 'class D {}\n')
    _write(tmp_path, 'vendor/lib.py', 'class E:\n    pass\n')

    facts = code_smell_facts_map(tmp_path)

    assert [Path(p).name for p in facts['paths']] == ['a.py']


def test_unsupported_file_is_skipped_quietly(tmp_path):
    """A file whose extension no parser covers is skipped without an error."""
    _write(tmp_path, 'notes.md', '# Notes\n')
    _write(tmp_path, 'a.py', 'x = 1\n')

    facts = code_smell_facts_map(tmp_path)

    assert facts['files'] == 1
    assert facts['errors'] == []


def test_broken_file_lands_in_errors_and_the_walk_goes_on(tmp_path):
    """A file that does not parse cleanly is an errors entry; the rest of the walk continues."""
    _write(tmp_path, 'broken.py', 'def f(\n')
    _write(tmp_path, 'good.py', 'class Good:\n    pass\n')

    facts = code_smell_facts_map(tmp_path)

    assert facts['files'] == 2
    assert any(e['file'].endswith('broken.py') for e in facts['errors'])
    assert any(c['name'] == 'Good' for c in facts['classes'])


def test_js_and_ts_class_heritage_refs(tmp_path):
    """JS/TS extends and implements bases are class references, including a dotted extends target."""
    _write(tmp_path, 'app.js', """
class JsChild extends JsBase {}
class DottedChild extends pkg.DottedBase {}
""")
    _write(tmp_path, 'grid.ts', """
class TsChild extends TsBase implements TsFoo, TsBar {}
""")
    facts = code_smell_facts_map(tmp_path)
    by_name = {cls['name']: cls for cls in facts['classes']}
    assert 'JsBase' in by_name['JsChild']['refs']
    assert 'DottedBase' in by_name['DottedChild']['refs']
    assert {'TsBase', 'TsFoo', 'TsBar'} <= set(by_name['TsChild']['refs'])


def _write(root, name, text):
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding='utf-8')
    return path