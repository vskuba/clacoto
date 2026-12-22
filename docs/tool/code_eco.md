# Code Eco — the three guards of the ecosystem boundary

> `code_eco` forbids the base to name a graduated extension; `code_channel` forbids a
> hard-coded literal of another layer's channel; `code_surface` lets an extension import
> the base only through its frozen public face.

Search: reverse leak of an extension name, hard-coded port of another layer, undeclared environment variable in shell, off-surface import of the base, frozen public face

## 1. What it is for

Three guards sit on the same ecosystem rules, each for one kind of boundary crossing:
**names** (`code_eco`, rule 6), **literals** (`code_channel`, rule 9) and **imports**
(`code_surface`, the two-tier public face). They report `stop` on a new or changed line and
`look` on existing debt, the same split `code_deps` and `code_lint` use; each exits with the
number of stops.

`code_eco` watches the base's code floors (`src/`, `hooks/`, `scripts/`), the package
folders `pyproject.toml` declares and its ecosystem artifacts for a graduated extension's
distribution name `clacoto-<domain>` or package name
`clacoto_<domain>`. No extension name lives in the module: watched names and known sites
are read from `code_eco_allow.txt` (`extension <name>` lines; `path:line: reason` lines).

`code_channel` guards the **literal** side: files, env variables, HTTP ports and command
calls are dependencies too, each with one owner that declares its name. Declarations come
from `config_.config_channel` (the base ledger plus what a repo file, an installed
distribution or the machine plugin registry shows). It reports `path` (a literal naming
another zone's declared folder), `port` (a literal of a port another repo declared) and
`env` (a variable read whose namespace the registry speaks but no name declares) — in
shell, JS and HTML files and in Python test files; a production Python read belongs to the
lint.

`code_surface` flags an import of the base's namespaces that leaves the frozen face:
`private` (an underscore-prefixed name or module), `phantom` (a module the base does not
have), `unfrozen` (a public core name with no line in the frozen list). The core
(`clacoto.clacoto.*` and the core-in-place packages) may be crossed only at the frozen
`module:name` pairs of `clacoto_api.CLACOTO_API_NAMES`; every other package under
`src/clacoto/` is a universal tool and its public names are surface as they stand.

## 2. Commands

```bash
PYTHONPATH=src:. python3 -m clacoto.clacoto.code_.code_eco . --base origin/master
PYTHONPATH=src:. python3 -m clacoto.clacoto.code_.code_channel . --base origin/master
PYTHONPATH=src:. python3 -m clacoto.clacoto.code_.code_surface . --base origin/master
```

Without `--base` the diff base is empty: the comparison is the working tree and index
against `HEAD`, so a new or changed line is `stop` and existing debt is `look` (a
production file's off-surface import is always `stop`). The exit code is the number of
`stop` findings.

## 3. How it works

`code_eco` reads the allow-list; it never hard-codes an extension, so a newly graduated
extension is watched by adding one line. A documented site is existing debt (`look`); a
name on a new or changed line that no entry covers is `stop`.

`code_channel` reads declarations from the ledger; two honest exemptions keep it quiet: a
**ledger file** (`config_env.py`, `config_channel.py`, `clacoto.env.json`, a repo's
`.clacoto/env.json`) declares channels by carrying them, and a deliberate foreign literal
carries a `# channel-owner: why` mark on its line.

`code_surface` reads the frozen list live from its declaration and the package layout from
the base tree it ships in. A module-level import of an existing public module passes in
either tier: importing the module is reaching the face, not a name behind it. Only
`import`, `from`, lazy imports and `import_module` calls are judged; constants that merely
look like modules (an entry-point group name, an `importorskip` probe) are not import
sites.

## 4. Known problems

- **`code_surface` runs where a repo CONSUMES the face**, not in the base repo itself —
  there the `api` check holds names and level together.
- **In a production file an off-surface import is always `stop`**, committed debt included.
  In a test file the stop/look split applies: committed debt is a survey, adding to it is
  not.
- **`code_eco`'s allow-list is not a loophole**: a new name needs a decision, not just a
  line.
- **`code_channel` judges only declared ports**: a number nobody owns says nothing.
- **A finding in production Python for an undeclared env is the lint's**, not
  `code_channel`'s — do not expect a second report here.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          a1634357
code_channel  7f4d3baf
code_eco      e9672317
code_surface  b1adc46f
-->
