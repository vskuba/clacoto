# Dependency map — modules, cycles, orphans and boundary crossings

> Walks Python, PHP or JS/TS through `code_tree`'s parse, turns the files into one fact shape and renders
> the same map for every language: edges with lines, cycles, orphans, external targets and crossings.

Search: dependency map of a folder, python import graph, php namespace dependency graph, js ts import graph, cycles and orphans report, boundary crossings between packages

## 1. Purpose

The implementation lives in `clacoto-tools/clacoto_tools/code_/deps/`. The map (`code_deps_map`) answers what a folder imports and what imports it. Python is read through the
stdlib `ast` (no third-party parse); PHP and JS/TS through the same tree-sitter parse as the code
map (`code_tree_parse`; one grammar only). All languages produce one fact shape, so the
renderers draw Python, PHP and JS/TS identically. The Python parser names
its dotted paths through `code_dotted` (`clacoto_tools.code_.code_dotted:code_dotted_name`) —
the same helper the core's `code_lint` imports, kept as one copy in `clacoto_tools`. A mixed folder is one map. The map is read-only and
always exits `0`: a file that does not parse becomes an entry in `errors`.

## 2. Commands

```bash
python3 -m clacoto_tools.code_.deps.code_deps_py src
python3 -m clacoto_tools.code_.deps.code_deps_py src --json
python3 -m clacoto_tools.code_.deps.code_deps_py src --boundary clacoto_tools.code_
python3 -m clacoto_tools.code_.deps.code_deps_php src
python3 -m clacoto_tools.code_.deps.code_deps_php src --boundary src.Service
python3 -m clacoto_tools.code_.deps.code_deps_js src
python3 -m clacoto_tools.code_.deps.code_deps_js src --runtime-only
python3 -m clacoto_tools.code_.deps.code_deps_folder src
python3 -m clacoto_tools.code_.deps.code_deps_folder src --runtime-only
python3 -m clacoto_tools.code_.deps.code_deps_py a/ b/ --json
```

The default root is `.`; `--boundary PREFIX` is repeatable and adds one crossing block per prefix.
`--runtime-only` is available for JS/TS and the folder map and drops type-only edges from the whole
picture.

## 3. How it works

`code_deps_py_map(paths)`, `code_deps_php_map(paths)`, `code_deps_js_map(paths)` and `code_deps_folder_map(paths)` return
the same fact shape:

| Key | What it holds |
|---|---|
| `files` / `paths` | how many files were walked and their paths: `.py` for Python, `.php` for PHP, `.js/.jsx/.mjs/.cjs/.ts/.tsx` for JS/TS, all of them for the folder map |
| `langs` | `['python']`, `['php']`, or the JS/TS languages actually parsed (one or both of `javascript`, `typescript`), united in the folder map |
| `modules` | `{dotted: {'name', 'package', 'file'}}`; `code_deps_map_module_name` names path parts relative to the root, sanitized and deduped with `_2` suffixes; every directory is a package level even without `__init__.py` |
| `edges` | `{'from', 'to', 'kind', 'line'}`; `kind` is `import`, `from` or `call`; a repeated pair keeps its smallest line; a JS/TS type-only edge also carries `'type': True` (every other edge omits the key) |
| `external` | `{name: count}` — targets that resolve to no parsed module; externals are counted, not walked (vendor names such as `Psr\Log\LoggerInterface` and the HTTPlug clients appear here) |
| `errors` | `{'file', 'error'}` — files that did not parse; the walk goes on |

### 3.1 Python resolution

1. **Relative from-imports** resolve against the module's package: the level steps up, the module name
   appends; each imported name is tried as a submodule first (`pkg.x`), then the package itself as a
   fallback.
2. **Absolute imports** stand alone: `from shared import thing` links `shared.thing` or `shared`, never
   `pkg.shared`.
3. **A folder map is a subtree of a wider package**: an absolute import links by the longest parsed name
   the target ends with — `from pkg.sub.b import x` links `b` when the map is rooted at `sub`, or `sub.b`
   when it is rooted at its parent.
4. **Call edges** follow the bindings the imports make: `import a.b` binds the root `a` to `a`;
   `from X import n as m` binds `m` to `(X, n)`. A call chain is matched most specific first
   (`sub.b.make()` → `sub.b`), self-edges are skipped.

### 3.2 PHP resolution

The walk cuts `vendor` (other people's code) on top of the base `file_walk` service branches. Edges are:

- **import** — a `use` statement, one edge per clause: grouped (`use A\{B, C as D};`), `use function`
  and `use const` included;
- **from** — a `require`/`include` (and the `_once` forms) with a static path: a plain string literal
  or `__DIR__ . '/…'`; `__DIR__` resolves against the file's folder, a plain `/…` path is absolute, and
  any other plain path is tried against the file's folder then the map root; a dynamic path (a variable,
  an interpolation) is skipped;
- **call** — a class reference: `new`, a static call or constant access (`Foo::bar()`, `Foo::K`),
  `extends`/`implements`, a trait `use`, type hints (parameters, returns, properties, catch); a function
  call bound by `use function` counts too.

A name resolves against `use` aliases first, then the file's own namespace, then an absolute `\Name`;
`self`/`static`/`parent` and scalar types are never dependencies. Fully qualified names are looked up as
declared classes (class, interface, trait, enum indexed by namespace + name, case-insensitive, as PHP
names are), then
PSR-4 from `composer.json` `autoload.psr-4` and `autoload-dev.psr-4` at the map root or nearest parent
(longest matching prefix maps the name to a file; a PSR-4 match is decisive — an unparsed file there is
external, not a suffix guess), then the namespace-to-path convention (`App\Repo\UserRepo` →
`App/Repo/UserRepo.php`) and the longest parsed suffix (the subtree rule, as in Python). `external` counts unresolved `use` names
(backslash form) and unresolved static require paths; a parse error carries its first broken line.

### 3.3 JS/TS resolution

The walk uses the base `file_walk` service branches (they cut `node_modules`) and skips `.d.ts`
declaration files (ambient types, not code modules). `.tsx` takes the pack's `tsx` grammar (the `typescript` grammar does not read JSX);
every other extension takes `javascript` or `typescript`, all through `code_tree_parse`. Edges are:

- **import** — named, default, namespace, side-effect, and the TS `import x = require('y')` form;
- **from** — a re-export (`export * from`, `export * as ns from`, `export {x} from`) and a static
  `require('…')`;
- **call** — a dynamic `import('…')` with a static string.

A static string is a plain literal or a template literal with no substitution; a variable or
interpolated argument is skipped (no edge, no external count). A type-only edge carries
`'type': True`: `import type …`, `export type … from`, and a clause whose every specifier is
type-marked. A clause mixing a type specifier with a runtime one stays runtime; when a pair is both,
the runtime edge wins and the type twin drops.

Relative specifiers resolve against the file's folder with extension and index probing: the exact
file, the TS `.js`→`.ts/.tsx` (and `.jsx`→`.tsx`) substitution, then `.ts/.tsx/.js/.jsx/.mjs/.cjs`
appended, then `/index.*`; a leading `/` resolves against the map root. Bare specifiers go through `tsconfig.json`
`compilerOptions.paths` (longest prefix, `*` wildcard) resolved against `baseUrl` (or the config's own
folder when paths stand without a baseUrl), then a bare `baseUrl` fallback. The config is found at the
map root or nearest parent; `extends` and project `references` are followed (a solution-style config
points at the app config that holds the paths), and comments/trailing commas are tolerated. A bare
package that resolves to no parsed file is external, never suffix-matched against a parsed namesake; an
unresolved relative path (an asset, a missing module) is counted by its raw specifier.

### 3.4 The mixed folder and renderers

`code_deps_folder_map` folds languages with `code_deps_map_facts_merge`: files are summed, paths and languages
united, a name clash takes a numeric tail and the edges follow the rename, edges are deduped per
`(from, to, kind)` at the smallest line, externals are summed, and a type-only edge is kept unless a
runtime edge covers the same pair. A language with zero files and no errors contributes nothing, not
even its marker.

`code_deps_map_text` prints the header, the top-30 fan-out table and the sections, including the top
external targets. `code_deps_map_json` returns `{'label', 'summary', 'modules', 'edges', 'external',
'errors'}`. Both stand on `code_deps_map_summary`, which derives counts, kinds, fan in/out, cycles (Tarjan
components of more than one module or a self-edge, comma-joined and sorted), orphans (parsed modules
with no edge to any other parsed module — importers only of the outside world), crossings (per prefix,
edges with exactly one end inside: `mod == prefix or mod.startswith(prefix + '.')`), external, errors
and the `type_edges` count. The layer line is a tool importing core or a test reaching past its
namespace. `runtime_only` derives everything from runtime edges only, dropping type-only edges from
every section and from the JSON `edges` list, so a type edge never reads as a runtime dependency. A boundary that covers the whole folder crosses nothing by construction;
a narrower boundary such as `code_lint` in the core's `src/clacoto/code_/` shows the import crossings.

## 4. Known problems

- **Call resolution is name-based.** A dynamic call or a call through a variable may become an external
  or no edge; the map never guesses an unresolved relative path.
- **Type-only edges are still in the JSON `edges` list unless `runtime_only` is used.** Use
  `--runtime-only` for a runtime picture.
- **A folder map is not a package manager.** Composer autoload and `tsconfig.json` are read only when
  present at the map root or a parent; a missing config falls back to the namespace-to-path convention
  or external counting.
- **Empty `__init__` files show as orphans.** They import nothing and nobody imports them; that is the
  honest picture.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          8ae16ecc
code_deps_folder bf5fac0e  unverified
code_deps_js  9c32c18f  unverified
code_deps_map c79c6d0a  unverified
code_deps_php 1d9633cc  unverified
code_deps_py  a5239fd0  unverified
code_dotted   5b1772e4  unverified
-->
