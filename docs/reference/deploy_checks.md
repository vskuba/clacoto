# Deploy checks — the reference table of every precheck

> One row per check: what runs it, the severity it answers with, and what breaks a deploy.
> How to run the checks, the two scopes and the departure selection are `docs/tool/deploy_precheck.md`.

Search: what does deploy precheck check, which check stops a deploy, severity of a precheck finding,
the debt ratchet row, what the channels check looks at, list of all deploy checks

## 1. How to read the table

**Severity**: `stop` holds the deploy, `look` records a finding and lets it go; "a note" means the
check found nothing to look at here. When a row writes "stop (x — look)", the case named in
parentheses is the one answered with `look`. "By find type" — the tool decides per finding shape.

## 2. The checks

| Check | By what | Severity | Why it breaks the deploy |
|----------|-----|-----------|----------------------------|
| `cyrillic` | `code_cyrillic` + `tool_typo_cyrillic` | stop/look | names **and dictionary keys** in Latin letters — the rule in `rule/code_latin.md` § 1; a foreign key is marked `# cyrillic-key: reason`; a finding on an old line that only moved is `look` |
| `lint` | `code_lint` | stop/look | the tool pattern: order, names, docstrings, Search lines (`rule/pattern_tool.md`) |
| `docs_lint` | `docs_lint` | stop (docs not moved — a note) | a documentation page breaking the docs pattern, caught before the suite runs (`tool/docs_lint.md`) |
| `lekalo14` | `lekalo14` | stop (no `.lekalo14` folder — a note) | a declared pattern, validator, exception or debt fault in the tree; every fault stops a land (`rule/pattern.md`) |
| `deploy_lint` | `deploy_lint` repository rules (`--stage land`) | stop | a repository release rule a landing can hold: versions, floors, git pins, unique scripts/entry points/modules, clean services, current-only runtime paths, API level or a deploy rule without an existing holder; release-only rules do not block a land |
| `debt` | `code_lint` (`--full` counts) | stop (a rule grew) / note (no base) | the debt ratchet: a rule whose whole-tree count grew since the base holds the deploy; paying debt down never holds (`tool/code_lint.md`) |
| `env` | `config_env` | stop (no registry page — a note) | the env registry docs page drifted from `config_.config_env` — the table lies about a variable |
| `alias` | `clacoto_alias` | stop/look (no registry page — a note) | an alias site without a registry row, a row whose place is gone, the alias page drifted, a row past its `remove_after`; a constant-reuse site is `look` |
| `docs` | `docs_blocks` | stop (no registered blocks — a note) | a generated docs block drifted from its renderer — the block lies about the code it describes |
| `isolation` | `tests_isolation_adopt` | stop (no pytest suite — a note) | the suite conftest dropped the shared isolation or adopted it inside a `try:`/`if:` branch — exactly on the machine without the base such a suite runs on the real home; the rule — `rule/testing_isolation.md` § 3 |
| `api` | the `clacoto_api.py` declarations vs the base branch | stop (no module / no base copy — a note) | the frozen public names list changed without an API level bump, or the level went down — an extension's compatibility contract must not move silently (`rule/ecosystem_versioning.md` § 1) |
| `lock` | `deploy_lock` | stop (no lock adopted — a note) | a dependency declaration moved while `uv.lock` stayed, or the lock moved while the committed export `requirements-pinned.txt` did not and the lock no longer exports to its rows. For a package whose `[tool.uv.sources]` names a git source only its version floor may move without a lock change, because the lock records its source and commit, not the floor; a changed source, commit, extras, marker or registry floor still stops — the installer gets another dependency graph than the developer |
| `layers` | `code_deps` | stop/look | a tool reaching into the core — the core/tools boundary; a production reach is `stop` always (the universal side stays free of core reaches), a test reach stays `look` |
| `eco` | `code_eco` | stop/look | the base naming a graduated extension — the reverse rule (`rule/ecosystem.md` § 1.1, rule 6); `look` is a known site, `stop` is a new name on a touched line |
| `channels` | `code_channel` | stop/look | rule 9 on literals — a path or port of another owner hard-coded in code (the ledger `config_channel`: base rows, env defaults, a repo's `.clacoto/env.json`, installed plugins), an env read no registry declares in the shell/web the lint does not parse; `look` is existing debt, `stop` is a new line (`rule/extension_declarations.md` § 2) |
| `tools_face` | `clacoto_tools.api` | stop/look | a production core import of a universal name/module absent from the frozen tools face, or a face entry removed without a major bump; a test import is `look` |
| `surface` | `code_surface` | stop/look | an import of the base off its public face: a private name, a module that does not exist, a core name absent from `CLACOTO_API_NAMES`; `look` is existing debt, `stop` is a new line (`api_names.md`) |
| `js` | `js_check` | stop (no node — a note) | a typo in the module = a dead page, the suite is silent |
| `migrations` | `mysql_migration_check_check` | by find type | `ALTER` before `CREATE`, a shared label, a migration that re-runs on start, merged statements, a new `UNIQUE` on a defaulted column; `unguarded` and `no-stage-markers` are `look` |
| `collate` | `mysql_collate_risks` | look | different collations on prod and locally |
| `pages` | `page_wire_check` | look | a template is missing, a page outside navigation |
| `dead` | `code_dead` | look | a name the change left without callers |
| `instead` | `tool_instead` | look | your own on top of a ready one |
| `keys` | dict-registry parsing | look | a key vanished from a registry — a set value reverts to the default |
| `smoke` | `deploy_smoke` | stop (plugin-only repo install staleness — look) | a live entry point broken — the suite imports modules one by one and never sees the call site |
| `conflict` | `deploy_conflict` | stop | a file still carrying both sides of a conflict (`<<<<<<<` with `>>>>>>>`), or a path the index still holds unmerged: half a merge deploys as a broken artifact, and git lets you commit it |
| `hooks` | `deploy_hooks` | stop (an unregistered file, a missing card — look) | the hook wiring run: a registered hook that is gone, a card naming another event than the wiring, a hook that dies or overruns on the event it is handed |
| `private` | `code_private` | stop (LAN addresses — look) | traces of the private machine in a public repo (`tool/deploy_precheck.md` § 7): denylist words, routable IPv4, an e-mail at a real domain |
| `commits` | `git log` + `code_private` | stop (message shape — look) | the commits ahead of the upstream: a non-noreply author on a public repo, a denylisted address, message shape, a required trailer (`tool/deploy_precheck.md` § 8) |
| `test_removed` | `deploy_test_removed` | stop (no base — a note) | a test name of the base absent from every head test file, unless a commit of the range names it in `Removes test:`; a broken touched test file stops with its parse error (`tool/deploy_precheck.md` § 9) |
| `memory` | the `tests.memory` journal | look | the last full suite took more than 85 % of the memory limit of its check profile — the next run may be killed |
| `plugin` | `deploy_plugin` | stop (wiring is a guess — look) | a `hooks.json` entry points at a file that does not exist, a skill without frontmatter — the plugin loads with a hole in it |

## 3. Adjacent

* `tool/deploy_precheck.md` — running, the two scopes, severities, the live checks
* `tool/deploy_integrate.md` — where the checks sit in the landing loop

<!-- docs_lint:synced — written by docs_lint, do not edit
page          240de98c
-->
