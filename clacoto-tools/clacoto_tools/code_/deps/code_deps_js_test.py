"""Checks for `code_deps_js`: the tree-sitter parse — import/export/re-export/require/dynamic edges, type-only marking, extension and tsconfig resolution, externals."""
import json

import pytest

pytest.importorskip('tree_sitter_language_pack')

from clacoto_tools.code_.deps.code_deps_js import code_deps_js_map  # noqa: E402
from clacoto_tools.code_.deps.code_deps_map import code_deps_map_json, code_deps_map_text  # noqa: E402


def test_module_names_are_dotted_from_the_folder(tmp_path):
    """Module names are the path parts relative to the root, dotted, with package and file kept."""
    _write(tmp_path, 'a.js', '')
    _write(tmp_path, 'sub/b.ts', '')
    _write(tmp_path, 'sub/deep/c.tsx', 'export const C = () => <div/>;')

    facts = code_deps_js_map(tmp_path)

    assert sorted(facts['modules']) == ['a', 'sub.b', 'sub.deep.c']
    assert facts['langs'] == ['javascript', 'typescript']
    assert facts['files'] == 3
    assert facts['modules']['sub.b']['package'] == 'sub'
    assert facts['modules']['sub.b']['file'].endswith('sub/b.ts')


def test_named_default_namespace_and_side_effect_imports(tmp_path):
    """Every import clause form links its target as an import edge at its line."""
    _write(tmp_path, 'lib/named.ts', 'export const x = 1;')
    _write(tmp_path, 'lib/default.ts', 'export default 1;')
    _write(tmp_path, 'lib/ns.ts', 'export const y = 2;')
    _write(tmp_path, 'lib/side.ts', 'console.log(1);')
    _write(tmp_path, 'consumer.ts',
           "import { x } from './lib/named';\n"
           "import D from './lib/default';\n"
           "import * as N from './lib/ns';\n"
           "import './lib/side';\n")

    facts = code_deps_js_map(tmp_path)
    edges = _edges_of(facts, 'consumer')

    assert {(e['to'], e['kind'], e['line']) for e in edges} == {
        ('lib.named', 'import', 1), ('lib.default', 'import', 2),
        ('lib.ns', 'import', 3), ('lib.side', 'import', 4)}
    assert all(not e.get('type') for e in edges)


def test_reexports_link_as_from_edges(tmp_path):
    """export * from, export * as ns from and export {x} from are from edges; a local export is not."""
    _write(tmp_path, 'a.ts', 'export const a = 1;')
    _write(tmp_path, 'b.ts', 'export const b = 2;')
    _write(tmp_path, 'c.ts', 'export const c = 3;')
    _write(tmp_path, 'barrel.ts',
           "export * from './a';\n"
           "export * as ns from './b';\n"
           "export { c } from './c';\n"
           "export const local = 1;\n")

    facts = code_deps_js_map(tmp_path)
    edges = _edges_of(facts, 'barrel')

    assert {(e['to'], e['kind']) for e in edges} == {('a', 'from'), ('b', 'from'), ('c', 'from')}


def test_require_and_dynamic_import_with_static_strings(tmp_path):
    """require('…') is a from edge, dynamic import('…') a call edge; a template without substitution is static."""
    _write(tmp_path, 'a.js', 'module.exports = 1;')
    _write(tmp_path, 'b.js', 'module.exports = 2;')
    _write(tmp_path, 'c.js', 'module.exports = 3;')
    _write(tmp_path, 'consumer.js',
           "const a = require('./a');\n"
           "const b = require(`./b`);\n"
           "const c = import('./c');\n")

    facts = code_deps_js_map(tmp_path)
    edges = _edges_of(facts, 'consumer')

    assert {(e['to'], e['kind']) for e in edges} == {('a', 'from'), ('b', 'from'), ('c', 'call')}


def test_dynamic_require_and_import_are_not_edges(tmp_path):
    """A variable or interpolated argument is not static — no edge and no external count for it."""
    _write(tmp_path, 'a.js', '')
    _write(tmp_path, 'consumer.js',
           'const p = require(varPath);\n'
           'const q = import(`./x${name}`);\n'
           'const r = require("./a" + suffix);\n')

    facts = code_deps_js_map(tmp_path)

    assert facts['edges'] == []
    assert facts['external'] == {}


def test_type_only_import_is_marked_and_excluded_at_runtime(tmp_path):
    """import type and export type … from carry type:True; runtime_only drops them from cycles and crossings."""
    _write(tmp_path, 'a.ts', "import type { T } from './b';\nexport const a = 1;")
    _write(tmp_path, 'b.ts', "import type { U } from './a';\nexport type U = string;\nexport type T = number;")

    facts = code_deps_js_map(tmp_path)

    assert all(e.get('type') for e in facts['edges'])
    assert len(facts['edges']) == 2
    # The default picture sees the type cycle; the runtime picture sees none.
    assert code_deps_map_json(facts)['summary']['cycles'] == [['a', 'b']]
    runtime = code_deps_map_json(facts, runtime_only=True)
    assert runtime['summary']['cycles'] == []
    assert runtime['edges'] == []
    assert runtime['summary']['edges'] == 0
    assert 'type-only excluded' in code_deps_map_text(facts, runtime_only=True)


def test_inline_type_specifiers_all_type_vs_mixed(tmp_path):
    """import { type X } is a type edge; import { type X, y } stays runtime; export { type X } from is type."""
    _write(tmp_path, 'x.ts', 'export type X = string;\nexport const y = 1;')
    _write(tmp_path, 'pure.ts', "import { type X } from './x';")
    _write(tmp_path, 'mixed.ts', "import { type X, y } from './x';")
    _write(tmp_path, 'reexport.ts', "export { type X } from './x';")

    facts = code_deps_js_map(tmp_path)

    assert _edges_of(facts, 'pure')[0]['type'] is True
    assert not _edges_of(facts, 'mixed')[0].get('type')
    assert _edges_of(facts, 'reexport')[0]['type'] is True


def test_runtime_edge_supersedes_its_type_twin(tmp_path):
    """A pair imported both at runtime and type-only keeps one runtime edge, not a type edge."""
    _write(tmp_path, 'lib.ts', 'export type T = string;\nexport const v = 1;')
    _write(tmp_path, 'consumer.ts',
           "import type { T } from './lib';\n"
           "import { v } from './lib';\n")

    facts = code_deps_js_map(tmp_path)
    edges = _edges_of(facts, 'consumer')

    assert len(edges) == 1
    assert edges[0]['kind'] == 'import' and not edges[0].get('type')
    assert edges[0]['line'] == 2


def test_extension_and_index_probing(tmp_path):
    """An extensionless specifier probes .ts/.tsx/.js… and /index.*; an explicit extension resolves directly."""
    _write(tmp_path, 'lib/a.ts', 'export const a = 1;')
    _write(tmp_path, 'lib/b/index.ts', 'export const b = 2;')
    _write(tmp_path, 'lib/c.jsx', 'export const c = 3;')
    _write(tmp_path, 'lib/d.mjs', 'export const d = 4;')
    _write(tmp_path, 'consumer.ts',
           "import { a } from './lib/a';\n"
           "import { b } from './lib/b';\n"
           "import { c } from './lib/c';\n"
           "import { d } from './lib/d.mjs';\n")

    facts = code_deps_js_map(tmp_path)

    assert {e['to'] for e in _edges_of(facts, 'consumer')} == {'lib.a', 'lib.b.index', 'lib.c', 'lib.d'}


def test_js_to_ts_extension_substitution(tmp_path):
    """A './x.js' specifier links x.ts when the .js file is absent (the TS ESM convention)."""
    _write(tmp_path, 'lib/x.ts', 'export const x = 1;')
    _write(tmp_path, 'consumer.ts', "import { x } from './lib/x.js';")

    facts = code_deps_js_map(tmp_path)

    assert _edges_of(facts, 'consumer')[0]['to'] == 'lib.x'


def test_tsconfig_paths_and_baseurl_resolve_bare_names(tmp_path):
    """tsconfig paths (wildcard and exact) and baseUrl link bare specifiers to parsed files."""
    _write(tmp_path, 'tsconfig.json', json.dumps({
        'compilerOptions': {'baseUrl': '.', 'paths': {'@lib/*': ['src/*'], 'exact': ['src/e.ts']}}}))
    _write(tmp_path, 'src/a.ts', 'export const a = 1;')
    _write(tmp_path, 'src/e.ts', 'export const e = 1;')
    _write(tmp_path, 'src/consumer.ts',
           "import { a } from '@lib/a';\n"
           "import { e } from 'exact';\n")

    facts = code_deps_js_map(tmp_path)

    assert {e['to'] for e in _edges_of(facts, 'src.consumer')} == {'src.a', 'src.e'}


def test_tsconfig_found_in_a_parent_with_references_and_comments(tmp_path):
    """A solution-style tsconfig above the mapped folder points at the app config that holds the paths; comments are tolerated."""
    _write(tmp_path, 'tsconfig.json', '{ "files": [], "references": [ { "path": "./tsconfig.app.json" } ] }')
    _write(tmp_path, 'tsconfig.app.json',
           '{\n  // config\n  "compilerOptions": { "baseUrl": "./", "paths": { "@parts/*": ["src/ui/*"], } }\n}\n')
    _write(tmp_path, 'src/ui/Button.tsx', 'export const B = () => <div/>;')
    _write(tmp_path, 'src/consumer.ts', "import { B } from '@parts/Button';")

    facts = code_deps_js_map(tmp_path / 'src')

    assert _edges_of(facts, 'consumer')[0]['to'] == 'ui.Button'


def test_tsconfig_baseurl_without_paths(tmp_path):
    """baseUrl alone lets a bare name resolve under it."""
    _write(tmp_path, 'tsconfig.json', json.dumps({'compilerOptions': {'baseUrl': './src'}}))
    _write(tmp_path, 'src/lib/a.ts', 'export const a = 1;')
    _write(tmp_path, 'src/consumer.ts', "import { a } from 'lib/a';")

    facts = code_deps_js_map(tmp_path)

    assert _edges_of(facts, 'src.consumer')[0]['to'] == 'src.lib.a'


def test_bare_packages_are_external_counted_not_walked(tmp_path):
    """A bare package name that resolves to no parsed file is counted external, never suffix-matched."""
    _write(tmp_path, 'react.ts', 'export const fake = 1;')   # a parsed namesake must not capture the package
    _write(tmp_path, 'consumer.ts',
           "import React from 'react';\n"
           "import { fp } from 'lodash/fp';\n"
           "import fs from 'node:fs';\n")

    facts = code_deps_js_map(tmp_path)

    assert facts['edges'] == []
    assert facts['external'] == {'react': 1, 'lodash/fp': 1, 'node:fs': 1}


def test_unresolved_relative_specifier_is_external(tmp_path):
    """A relative path that resolves to no parsed file (an asset, a missing module) is counted external."""
    _write(tmp_path, 'consumer.ts', "import './styles.css';\nimport { x } from './missing';")

    facts = code_deps_js_map(tmp_path)

    assert facts['edges'] == []
    assert facts['external'] == {'./styles.css': 1, './missing': 1}


def test_node_modules_and_dts_are_not_walked(tmp_path):
    """node_modules holds other people's code; .d.ts declarations are not modules."""
    _write(tmp_path, 'a.ts', '')
    _write(tmp_path, 'node_modules/pkg/index.js', '')
    _write(tmp_path, 'types.d.ts', 'declare const x: number;')

    facts = code_deps_js_map(tmp_path)

    assert list(facts['modules']) == ['a']
    assert facts['files'] == 1


def test_syntax_error_is_recorded_and_the_walk_goes_on(tmp_path):
    """A file the grammar cannot parse lands in errors while the good files stay parsed."""
    _write(tmp_path, 'good.ts', "import { x } from './other';")
    _write(tmp_path, 'other.ts', 'export const x = 1;')
    _write(tmp_path, 'broken.ts', 'const {{{ = ;')

    facts = code_deps_js_map(tmp_path)

    assert 'good' in facts['modules']
    assert len(facts['errors']) == 1
    assert facts['errors'][0]['file'].endswith('broken.ts')
    assert 'line' in facts['errors'][0]['error']


def test_a_single_file_is_a_map_of_its_own(tmp_path):
    """A single file input maps itself, rooted at its folder."""
    path = _write(tmp_path, 'solo.ts', "import React from 'react';")

    facts = code_deps_js_map(path)

    assert list(facts['modules']) == ['solo']
    assert facts['external'] == {'react': 1}
    assert facts['errors'] == []


def test_repeated_pair_keeps_the_first_line(tmp_path):
    """A repeated from-to pair keeps one edge per kind, each at its first line."""
    _write(tmp_path, 'lib.ts', 'export const a = 1;\nexport const b = 2;')
    _write(tmp_path, 'consumer.ts',
           "import { a } from './lib';\n"
           "import { b } from './lib';\n")

    facts = code_deps_js_map(tmp_path)
    edges = _edges_of(facts, 'consumer')

    assert len(edges) == 1 and edges[0]['line'] == 1


def test_no_self_edge(tmp_path):
    """A module importing itself draws no edge."""
    _write(tmp_path, 'a.ts', "import { x } from './a';\nexport const x = 1;")

    facts = code_deps_js_map(tmp_path)

    assert facts['edges'] == []


def _write(root, rel: str, text: str):
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding='utf-8')
    return path


def _edges_of(facts: dict, source: str) -> list:
    return [edge for edge in facts['edges'] if edge['from'] == source]
