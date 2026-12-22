# Documentation — the map of the Clacoto docs

> The shared layer's documentation: one page per question, in four folders. Universal tool
> pages live in the [tools documentation index](../../clacoto-tools/docs/readme.md); this
> index covers the base repository.

Search: clacoto documentation index, docs folders guide rule tool reference, documentation map, find a clacoto page

## 1. The four folders

| Folder | The question it answers | What a page is |
|---|---|---|
| [guide/](guide/) | How do I do it? | one job, from the first command to the check |
| [rule/](rule/) | What is right, and why? | one topic; a rule with its reason |
| [tool/](tool/) | How does this tool work? | one module or one group of modules used together |
| [reference/](reference/) | Where do I look up a value? | one table or list |

The page shape, the tie between a tool and its page, and the length limit are in
[rule/pattern_docs.md](rule/pattern_docs.md). Project-specific documentation stays in the
project's own `.claude/docs/`, never here. A practical test: **if a file cannot be copied into
an empty new project without edits, it is not for `docs-common/`.** A rule is added when you
stepped on a rake twice — speculative best practices without a debugging history are not needed;
code examples use placeholders (`<entity>`, `<domain>`, `<namespace>`), not real names.

## 2. Contents

<!-- generated:docs-toc -->
| File | Contents |
|------|----------|
| `readme.md` | Documentation — the map of the Clacoto docs |
| **guide/** | |
| `guide/clacoto.md` | clacoto — the common layer of libraries for all projects |
| `guide/ecosystem.md` | The Clacoto ecosystem — the base layer and its extensions |
| `guide/ecosystem_versioning.md` | Ecosystem versioning — per-repo semver and one API level |
| `guide/extension_contract.md` | The extension contract — tool roots, hooks, skills and signals |
| `guide/extension_declarations.md` | Extension declarations — env variables, channels and deprecated names |
| `guide/extension_sections.md` | Report sections — how an extension adds a page to the stats report |
| `guide/external_services.md` | External services and device tools — HTTP, browsers, documents and phones |
| `guide/getting_started.md` | Where to start — attach the layer, run setup, search your own tools |
| `guide/hook_dispatcher.md` | Hook dispatcher — register a hook and run one process per event |
| `guide/new_project.md` | New project — found one from the common skeleton |
| `guide/new_project_skeleton.md` | New project skeleton — the panel comes ready; the project adds the catalog and the menu |
| `guide/new_project_stack.md` | New project stack — folders, containers, settings, migrations, docs, deploy |
| `guide/new_project_tests.md` | New project tests — the suite goes over HTTP to a raised panel |
| `guide/plugin.md` | Clacoto as a Claude Code plugin — one install for the whole machine |
| `guide/project_config.md` | Project configuration — three env layers, one key convention, one interpreter |
| `guide/project_containers.md` | Project containers — commands, code and checks inside a compose service |
| `guide/project_database.md` | Project database — which address answers and how to query it |
| `guide/project_hooks.md` | Project hooks — the search gate in Claude Code |
| `guide/project_recipes.md` | Project recipes — save a chain the search should remember |
| `guide/project_runtime.md` | Project runtime — what to run code with in a project |
| `guide/project_tools.md` | Project tools — layout, module contract, launching, and search |
| `guide/project_usage.md` | Project usage — read the journal, find missing tools, settle decisions |
| `guide/project_usage_contract.md` | Usage contracts — weak clusters, decisions, and contributed signals |
| `guide/retrospective.md` | Retrospective — a tools review after a task |
| `guide/search_memory.md` | Search Memory — how a search learns its outcome |
| `guide/universal_tools.md` | Universal tools — what the clacoto-tools layer provides |
| **rule/** | |
| `rule/api.md` | API Rules — the endpoint contract |
| `rule/auth.md` | Auth Rules — authentication, roles, permissions |
| `rule/backup.md` | Backup Rules — seed and backup |
| `rule/code.md` | Code Rules — naming, placement and constants |
| `rule/code_checks.md` | Code Checks — the machine checks over the code rules |
| `rule/code_checks_shell.md` | Code Checks Shell — the fallback recipes for a tree without the layer |
| `rule/code_docstring.md` | Code Docstring — the search index over public functions |
| `rule/code_folders.md` | Code Folders — when a subfolder earns its place |
| `rule/code_latin.md` | Code Latin — names in Latin letters and English words |
| `rule/code_layout.md` | Code Layout — privates at the bottom, the hook at the very end |
| `rule/code_reuse.md` | Code Reuse — look for something ready first |
| `rule/code_structure.md` | Code Structure — split by responsibility, keep one pattern |
| `rule/database.md` | Database Rules — schema, data and prod safety |
| `rule/database_migrations.md` | Database Migrations — data from a task, timestamps, sandbox, connection blocks |
| `rule/datetime.md` | Datetime Rules — time and time zones |
| `rule/deploy_blue_green.md` | Deploy Rules — Blue-Green deploy |
| `rule/english_style.md` | English Style — docstrings, messages, and documentation |
| `rule/env_config.md` | Env & Config Rules — environment, secrets, settings |
| `rule/frontend.md` | Frontend Rules — server-side rendering of the admin panel |
| `rule/frontend_check.md` | Frontend Check — acceptance of an interface written blind |
| `rule/frontend_check_live.md` | Frontend Check Live — matrix, live page, eyesight, aspects, checklist |
| `rule/frontend_check_measure.md` | Frontend Check Measure — base frame, DOM numbers, geometry, the frame |
| `rule/llm.md` | LLM Rules — routing, fallback, parallelism |
| `rule/llm_tool.md` | LLM Tool — auto-discoverable tools for an LLM |
| `rule/naming.md` | Naming — the trailing underscore on layer packages |
| `rule/observability.md` | Observability — the execution trace |
| `rule/observability_secrets.md` | Observability Secrets — no secrets in the log |
| `rule/observability_watch.md` | Observability Watch — where the database time goes, by a counter |
| `rule/pattern.md` | Pattern — the one shape every pattern has |
| `rule/pattern_docs.md` | Documentation pattern — the one shape of a page |
| `rule/pattern_docs_text.md` | Documentation text — the body, the words and the length of a page |
| `rule/pattern_docs_tie.md` | Tool and page tie — how a page stays true to its tool |
| `rule/pattern_hook.md` | Hook pattern — the one shape of a Claude Code hook (`code_lint`, profile `hook`) |
| `rule/pattern_hook_budget.md` | Hook budget — choosing `budget_ms` for a hook |
| `rule/pattern_outcome.md` | Outcome Pattern — the record shape of a learned search outcome |
| `rule/pattern_test.md` | Test pattern — the one shape of a test file (`code_lint`, test profile) |
| `rule/pattern_tool.md` | Tool pattern — the one shape of a module tool (`code_lint`) |
| `rule/testing.md` | Testing Rules — a check after implementation |
| `rule/testing_isolation.md` | Testing Isolation — working data, live HTTP, the shared pytest plugin |
| `rule/testing_model.md` | Testing Model — tests never run a real model |
| **tool/** | |
| `tool/cct.md` | cct — the one command that finds a project and runs a tool in it |
| `tool/clacoto_alias.md` | clacoto_alias — the registry of deprecated names and their removal dates |
| `tool/clacoto_extensions.md` | clacoto_extensions — what the base finds installed, and what it promises to keep |
| `tool/clacoto_hook.md` | clacoto_hook — one process per event, one merged answer for all checks |
| `tool/clacoto_journal.md` | clacoto_journal — one append-only event stream for the layer |
| `tool/clacoto_machine.md` | clacoto_machine — the once-per-plugin-version refresh stamp |
| `tool/clacoto_report.md` | clacoto_report — the base side of the stats report page |
| `tool/clacoto_retro.md` | clacoto_retro — the one contract for the fenced retro block |
| `tool/clacoto_settings.md` | clacoto_settings — the journalled way to read and change machine settings |
| `tool/clacoto_tests_seam.md` | clacoto_tests_seam — the core's subscription to the universal test-isolation seam |
| `tool/claude_hook.md` | Claude Hook — the Claude Code hook contract in one place for all gates |
| `tool/claude_hook_gate.md` | Claude Gate — the interruption policy: valve, budget, memory |
| `tool/claude_hook_gate_code_review.md` | The code-review gate after an edit — the code is cut across three files, compare with the rules |
| `tool/claude_hook_gate_deploy.md` | The deploy gate — do not let a deploy command through with unpassed checks |
| `tool/claude_hook_gate_find_first.md` | claude_hook_gate_find_first — search first, or no code |
| `tool/claude_hook_gate_loop.md` | Creation hook — offer matured tools and create them directly |
| `tool/claude_hook_gate_shared_tmp.md` | The shared-temp gate — a delete that sweeps another session's live roots out of `/tmp` is refused |
| `tool/claude_hook_gate_stray_file.md` | The stray-file gate — temp output belongs in /tmp |
| `tool/claude_hook_gate_test_sandbox.md` | The test-sandbox gate — a pytest run that does not go through the sandbox is held |
| `tool/claude_hook_gate_tool_exists_check.md` | The code-writing gate — first look whether this is already in the common layer |
| `tool/claude_hook_gate_tool_shadow.md` | claude_hook_gate_tool_shadow — the hidden twin of a same-named file |
| `tool/claude_plugin_ext.md` | Extension points: how a harness is mixed into Clacoto |
| `tool/claude_session.md` | Claude session — find a transcript and match a subscription account |
| `tool/code_change.md` | Code Change — moved lines and AST names as facts |
| `tool/code_cyrillic.md` | Code Cyrillic — Cyrillic in names, not in comments and strings |
| `tool/code_dead.md` | Code Dead — names that are defined but nobody reads |
| `tool/code_deps.md` | Code Deps — who reads whom, and the layer boundaries |
| `tool/code_deps_tests.md` | Code Deps Tests — select the tests a change touches |
| `tool/code_domain.md` | Code Domain — the domain declaration and its graduation report |
| `tool/code_eco.md` | Code Eco — the three guards of the ecosystem boundary |
| `tool/code_impact.md` | Code Impact — where a name stands, and what to remove with it |
| `tool/code_import.md` | Code Import — dead imports and the prefix codemod |
| `tool/code_lint.md` | code_lint — the tool, test and hook pattern validator |
| `tool/code_move.md` | Code Move — move a definition whole and check the order of pieces |
| `tool/code_overengineering.md` | Code Overengineering — wrapping that outlived its reason |
| `tool/code_private.md` | Code Private — what must not leave the machine |
| `tool/code_twin.md` | Code Twin — identical bodies named in different words |
| `tool/code_unbound.md` | Code Unbound — a local read before its first assignment |
| `tool/commit_pr.md` | Commit PR — where branch commits went, environment PRs, and the ship chain |
| `tool/commit_scope.md` | Commit scope — what changed, who touched it, and whether the docs moved |
| `tool/deploy_integrate.md` | Deploy Integrate — landing, checks, versions and release in one document |
| `tool/deploy_sha.md` | Static deploy to surge and the hash check |
| `tool/docs_blocks.md` | Docs Blocks — generated tables inside markdown pages |
| `tool/docs_lint.md` | Docs lint — checks documentation pages and their tie to tools |
| `tool/project_db.md` | Project database — one query with the project's registry and keys |
| `tool/project_doctor.md` | Project doctor — one command to check keys, hosts, databases, and files |
| `tool/project_env.md` | Project environment — one registry for hosts, databases, services, and keys |
| `tool/project_layer_template.md` | Project layer template — render and check a plugin's layer-bootstrap kit |
| `tool/project_logs.md` | Project logs — search a declared log source in one command |
| `tool/project_probe_ssh.md` | Project probe SSH — domain code inside the production container |
| `tool/project_release.md` | Project release — the task ladder from branch to production |
| `tool/project_report.md` | Project report — spec, check, render, publish |
| `tool/project_run.md` | Project run — one-off code with the project's interpreter and environment |
| `tool/project_setup.md` | Project setup — one command to lay out the tools and prove the project is ready |
| `tool/project_submodule.md` | Clacoto pointer — state and bump without stealing someone else's line |
| `tool/project_test.md` | Project test — the suite with the project's interpreter and PYTHONPATH |
| `tool/project_worktree.md` | Project worktree — raise a task server over a copy and run its suite |
| `tool/tool_cost.md` | Tool Cost — how long the agent would have taken to make a tool itself |
| `tool/tool_find.md` | Tool Find — find a tool by intent, not by memory |
| `tool/tool_find_chain.md` | Tool Find Chain — multi-step queries, relatedness and the bench |
| `tool/tool_find_journal.md` | Tool Find Journal — numbered choices, the show journal and the miss registry |
| `tool/tool_find_ranking.md` | Tool Find Ranking — how the search scores and how to tune it |
| `tool/tool_find_semantic.md` | Tool Find Semantic — the "by meaning" top-up and the shared encoder |
| `tool/tool_loop.md` | Tool Loop — from a repeated need to a created tool |
| `tool/tool_outcome.md` | Outcome — what a search remembers after the task |
| `tool/tool_recipe.md` | Tool Recipe — a saved chain the search did not assemble |
| `tool/tool_report.md` | Tool Report — the statistics engine in the base; the HTML page in clacoto-dashboard |
| `tool/tool_stats_engine.md` | Tool Stats Engine — model shape, renderer contract and self-refresh |
| `tool/tool_stats_sections.md` | Tool Stats Sections — what each report page shows and which collector feeds it |
| `tool/tool_typo.md` | Tool Typo — traces of a botched edit in prose, before a commit |
| `tool/tool_usage.md` | Tool Usage — the run journal, weak searches and the decisions they feed |
| **reference/** | |
| `reference/alias_registry.md` | Deprecated alias registry |
| `reference/api_names.md` | Frozen plugin-facing surface — the names an extension may import |
| `reference/claude_hooks.md` | Gates — what stands in the agent's path |
<!-- /generated:docs-toc -->
## 3. Dependencies

The libraries of the common modules are declared next to them, not guessed in a project:

```bash
pip install -r .clacoto/core/requirements.txt          # base: clacoto-tools floor + httpx
pip install -r .clacoto/core/requirements-tools.txt    # clacoto-tools[tools]: agent tools (dotenv, http, mysql, pytest…) without torch
pip install -r .clacoto/core/requirements-vision.txt   # clacoto-tools[vision]: vision through ai_vision (pydantic-ai)
pip install -r .clacoto/core/requirements-doc.txt      # clacoto-tools[doc]: documents (pdf_ and font tooling)
pip install -r .clacoto/core/requirements-rerank.txt   # clacoto-tools[rerank]: the reranker and semantic top-up
```

The universal tools and their runtime floor (Pillow, numpy, cryptography, pycryptodome) come from
the `clacoto-tools` distribution; the base requirements add `httpx>=0.28` for core. The extras
are `clacoto-tools` extras, not separate base packages.

The project installs nothing by hand: `.clacoto/core/src/clacoto/project/bin/cct_setup` sets up
the project's `.venv` and puts `requirements-tools.txt` into it itself
([guide/project_tools.md](guide/project_tools.md) §0). The project's application requirements
still take one line — `-r .clacoto/core/requirements.txt`; the needed extra is topped up with
its own line.

The split exists for one reason: `adb_` works without the LLM stack, and a screen measurement
must not drag either `pydantic-ai` or PDF parsing. The halves connect their own lazily, inside
functions, so **importing a module does not check dependencies** — a function call fails, not
the `import`.

<!-- generated:docs-index -->
### guide
| Page | What it is about |
|------|------------------|
| [`guide/clacoto.md`](guide/clacoto.md) | clacoto — the common layer of libraries for all projects |
| [`guide/ecosystem.md`](guide/ecosystem.md) | The Clacoto ecosystem — the base layer and its extensions |
| [`guide/ecosystem_versioning.md`](guide/ecosystem_versioning.md) | Ecosystem versioning — per-repo semver and one API level |
| [`guide/extension_contract.md`](guide/extension_contract.md) | The extension contract — tool roots, hooks, skills and signals |
| [`guide/extension_declarations.md`](guide/extension_declarations.md) | Extension declarations — env variables, channels and deprecated names |
| [`guide/extension_sections.md`](guide/extension_sections.md) | Report sections — how an extension adds a page to the stats report |
| [`guide/external_services.md`](guide/external_services.md) | External services and device tools — HTTP, browsers, documents and phones |
| [`guide/getting_started.md`](guide/getting_started.md) | Where to start — attach the layer, run setup, search your own tools |
| [`guide/hook_dispatcher.md`](guide/hook_dispatcher.md) | Hook dispatcher — register a hook and run one process per event |
| [`guide/new_project.md`](guide/new_project.md) | New project — found one from the common skeleton |
| [`guide/new_project_skeleton.md`](guide/new_project_skeleton.md) | New project skeleton — the panel comes ready; the project adds the catalog and the menu |
| [`guide/new_project_stack.md`](guide/new_project_stack.md) | New project stack — folders, containers, settings, migrations, docs, deploy |
| [`guide/new_project_tests.md`](guide/new_project_tests.md) | New project tests — the suite goes over HTTP to a raised panel |
| [`guide/plugin.md`](guide/plugin.md) | Clacoto as a Claude Code plugin — one install for the whole machine |
| [`guide/project_config.md`](guide/project_config.md) | Project configuration — three env layers, one key convention, one interpreter |
| [`guide/project_containers.md`](guide/project_containers.md) | Project containers — commands, code and checks inside a compose service |
| [`guide/project_database.md`](guide/project_database.md) | Project database — which address answers and how to query it |
| [`guide/project_hooks.md`](guide/project_hooks.md) | Project hooks — the search gate in Claude Code |
| [`guide/project_recipes.md`](guide/project_recipes.md) | Project recipes — save a chain the search should remember |
| [`guide/project_runtime.md`](guide/project_runtime.md) | Project runtime — what to run code with in a project |
| [`guide/project_tools.md`](guide/project_tools.md) | Project tools — layout, module contract, launching, and search |
| [`guide/project_usage.md`](guide/project_usage.md) | Project usage — read the journal, find missing tools, settle decisions |
| [`guide/project_usage_contract.md`](guide/project_usage_contract.md) | Usage contracts — weak clusters, decisions, and contributed signals |
| [`guide/retrospective.md`](guide/retrospective.md) | Retrospective — a tools review after a task |
| [`guide/search_memory.md`](guide/search_memory.md) | Search Memory — how a search learns its outcome |
| [`guide/universal_tools.md`](guide/universal_tools.md) | Universal tools — what the clacoto-tools layer provides |

### rule
| Page | What it is about |
|------|------------------|
| [`rule/api.md`](rule/api.md) | API Rules — the endpoint contract |
| [`rule/auth.md`](rule/auth.md) | Auth Rules — authentication, roles, permissions |
| [`rule/backup.md`](rule/backup.md) | Backup Rules — seed and backup |
| [`rule/code.md`](rule/code.md) | Code Rules — naming, placement and constants |
| [`rule/code_checks.md`](rule/code_checks.md) | Code Checks — the machine checks over the code rules |
| [`rule/code_checks_shell.md`](rule/code_checks_shell.md) | Code Checks Shell — the fallback recipes for a tree without the layer |
| [`rule/code_docstring.md`](rule/code_docstring.md) | Code Docstring — the search index over public functions |
| [`rule/code_folders.md`](rule/code_folders.md) | Code Folders — when a subfolder earns its place |
| [`rule/code_latin.md`](rule/code_latin.md) | Code Latin — names in Latin letters and English words |
| [`rule/code_layout.md`](rule/code_layout.md) | Code Layout — privates at the bottom, the hook at the very end |
| [`rule/code_reuse.md`](rule/code_reuse.md) | Code Reuse — look for something ready first |
| [`rule/code_structure.md`](rule/code_structure.md) | Code Structure — split by responsibility, keep one pattern |
| [`rule/database.md`](rule/database.md) | Database Rules — schema, data and prod safety |
| [`rule/database_migrations.md`](rule/database_migrations.md) | Database Migrations — data from a task, timestamps, sandbox, connection blocks |
| [`rule/datetime.md`](rule/datetime.md) | Datetime Rules — time and time zones |
| [`rule/deploy_blue_green.md`](rule/deploy_blue_green.md) | Deploy Rules — Blue-Green deploy |
| [`rule/english_style.md`](rule/english_style.md) | English Style — docstrings, messages, and documentation |
| [`rule/env_config.md`](rule/env_config.md) | Env & Config Rules — environment, secrets, settings |
| [`rule/frontend.md`](rule/frontend.md) | Frontend Rules — server-side rendering of the admin panel |
| [`rule/frontend_check.md`](rule/frontend_check.md) | Frontend Check — acceptance of an interface written blind |
| [`rule/frontend_check_live.md`](rule/frontend_check_live.md) | Frontend Check Live — matrix, live page, eyesight, aspects, checklist |
| [`rule/frontend_check_measure.md`](rule/frontend_check_measure.md) | Frontend Check Measure — base frame, DOM numbers, geometry, the frame |
| [`rule/llm.md`](rule/llm.md) | LLM Rules — routing, fallback, parallelism |
| [`rule/llm_tool.md`](rule/llm_tool.md) | LLM Tool — auto-discoverable tools for an LLM |
| [`rule/naming.md`](rule/naming.md) | Naming — the trailing underscore on layer packages |
| [`rule/observability.md`](rule/observability.md) | Observability — the execution trace |
| [`rule/observability_secrets.md`](rule/observability_secrets.md) | Observability Secrets — no secrets in the log |
| [`rule/observability_watch.md`](rule/observability_watch.md) | Observability Watch — where the database time goes, by a counter |
| [`rule/pattern.md`](rule/pattern.md) | Pattern — the one shape every pattern has |
| [`rule/pattern_docs.md`](rule/pattern_docs.md) | Documentation pattern — the one shape of a page |
| [`rule/pattern_docs_text.md`](rule/pattern_docs_text.md) | Documentation text — the body, the words and the length of a page |
| [`rule/pattern_docs_tie.md`](rule/pattern_docs_tie.md) | Tool and page tie — how a page stays true to its tool |
| [`rule/pattern_hook.md`](rule/pattern_hook.md) | Hook pattern — the one shape of a Claude Code hook (`code_lint`, profile `hook`) |
| [`rule/pattern_hook_budget.md`](rule/pattern_hook_budget.md) | Hook budget — choosing `budget_ms` for a hook |
| [`rule/pattern_outcome.md`](rule/pattern_outcome.md) | Outcome Pattern — the record shape of a learned search outcome |
| [`rule/pattern_test.md`](rule/pattern_test.md) | Test pattern — the one shape of a test file (`code_lint`, test profile) |
| [`rule/pattern_tool.md`](rule/pattern_tool.md) | Tool pattern — the one shape of a module tool (`code_lint`) |
| [`rule/testing.md`](rule/testing.md) | Testing Rules — a check after implementation |
| [`rule/testing_isolation.md`](rule/testing_isolation.md) | Testing Isolation — working data, live HTTP, the shared pytest plugin |
| [`rule/testing_model.md`](rule/testing_model.md) | Testing Model — tests never run a real model |

### tool
| Page | What it is about |
|------|------------------|
| [`tool/cct.md`](tool/cct.md) | cct — the one command that finds a project and runs a tool in it |
| [`tool/clacoto_alias.md`](tool/clacoto_alias.md) | clacoto_alias — the registry of deprecated names and their removal dates |
| [`tool/clacoto_extensions.md`](tool/clacoto_extensions.md) | clacoto_extensions — what the base finds installed, and what it promises to keep |
| [`tool/clacoto_hook.md`](tool/clacoto_hook.md) | clacoto_hook — one process per event, one merged answer for all checks |
| [`tool/clacoto_journal.md`](tool/clacoto_journal.md) | clacoto_journal — one append-only event stream for the layer |
| [`tool/clacoto_machine.md`](tool/clacoto_machine.md) | clacoto_machine — the once-per-plugin-version refresh stamp |
| [`tool/clacoto_report.md`](tool/clacoto_report.md) | clacoto_report — the base side of the stats report page |
| [`tool/clacoto_retro.md`](tool/clacoto_retro.md) | clacoto_retro — the one contract for the fenced retro block |
| [`tool/clacoto_settings.md`](tool/clacoto_settings.md) | clacoto_settings — the journalled way to read and change machine settings |
| [`tool/clacoto_tests_seam.md`](tool/clacoto_tests_seam.md) | clacoto_tests_seam — the core's subscription to the universal test-isolation seam |
| [`tool/claude_hook.md`](tool/claude_hook.md) | Claude Hook — the Claude Code hook contract in one place for all gates |
| [`tool/claude_hook_gate.md`](tool/claude_hook_gate.md) | Claude Gate — the interruption policy: valve, budget, memory |
| [`tool/claude_hook_gate_code_review.md`](tool/claude_hook_gate_code_review.md) | The code-review gate after an edit — the code is cut across three files, compare with the rules |
| [`tool/claude_hook_gate_deploy.md`](tool/claude_hook_gate_deploy.md) | The deploy gate — do not let a deploy command through with unpassed checks |
| [`tool/claude_hook_gate_find_first.md`](tool/claude_hook_gate_find_first.md) | claude_hook_gate_find_first — search first, or no code |
| [`tool/claude_hook_gate_loop.md`](tool/claude_hook_gate_loop.md) | Creation hook — offer matured tools and create them directly |
| [`tool/claude_hook_gate_shared_tmp.md`](tool/claude_hook_gate_shared_tmp.md) | The shared-temp gate — a delete that sweeps another session's live roots out of `/tmp` is refused |
| [`tool/claude_hook_gate_stray_file.md`](tool/claude_hook_gate_stray_file.md) | The stray-file gate — temp output belongs in /tmp |
| [`tool/claude_hook_gate_test_sandbox.md`](tool/claude_hook_gate_test_sandbox.md) | The test-sandbox gate — a pytest run that does not go through the sandbox is held |
| [`tool/claude_hook_gate_tool_exists_check.md`](tool/claude_hook_gate_tool_exists_check.md) | The code-writing gate — first look whether this is already in the common layer |
| [`tool/claude_hook_gate_tool_shadow.md`](tool/claude_hook_gate_tool_shadow.md) | claude_hook_gate_tool_shadow — the hidden twin of a same-named file |
| [`tool/claude_plugin_ext.md`](tool/claude_plugin_ext.md) | Extension points: how a harness is mixed into Clacoto |
| [`tool/claude_session.md`](tool/claude_session.md) | Claude session — find a transcript and match a subscription account |
| [`tool/code_change.md`](tool/code_change.md) | Code Change — moved lines and AST names as facts |
| [`tool/code_cyrillic.md`](tool/code_cyrillic.md) | Code Cyrillic — Cyrillic in names, not in comments and strings |
| [`tool/code_dead.md`](tool/code_dead.md) | Code Dead — names that are defined but nobody reads |
| [`tool/code_deps.md`](tool/code_deps.md) | Code Deps — who reads whom, and the layer boundaries |
| [`tool/code_deps_tests.md`](tool/code_deps_tests.md) | Code Deps Tests — select the tests a change touches |
| [`tool/code_domain.md`](tool/code_domain.md) | Code Domain — the domain declaration and its graduation report |
| [`tool/code_eco.md`](tool/code_eco.md) | Code Eco — the three guards of the ecosystem boundary |
| [`tool/code_impact.md`](tool/code_impact.md) | Code Impact — where a name stands, and what to remove with it |
| [`tool/code_import.md`](tool/code_import.md) | Code Import — dead imports and the prefix codemod |
| [`tool/code_lint.md`](tool/code_lint.md) | code_lint — the tool, test and hook pattern validator |
| [`tool/code_move.md`](tool/code_move.md) | Code Move — move a definition whole and check the order of pieces |
| [`tool/code_overengineering.md`](tool/code_overengineering.md) | Code Overengineering — wrapping that outlived its reason |
| [`tool/code_private.md`](tool/code_private.md) | Code Private — what must not leave the machine |
| [`tool/code_twin.md`](tool/code_twin.md) | Code Twin — identical bodies named in different words |
| [`tool/code_unbound.md`](tool/code_unbound.md) | Code Unbound — a local read before its first assignment |
| [`tool/commit_pr.md`](tool/commit_pr.md) | Commit PR — where branch commits went, environment PRs, and the ship chain |
| [`tool/commit_scope.md`](tool/commit_scope.md) | Commit scope — what changed, who touched it, and whether the docs moved |
| [`tool/deploy_integrate.md`](tool/deploy_integrate.md) | Deploy Integrate — landing, checks, versions and release in one document |
| [`tool/deploy_sha.md`](tool/deploy_sha.md) | Static deploy to surge and the hash check |
| [`tool/docs_blocks.md`](tool/docs_blocks.md) | Docs Blocks — generated tables inside markdown pages |
| [`tool/docs_lint.md`](tool/docs_lint.md) | Docs lint — checks documentation pages and their tie to tools |
| [`tool/project_db.md`](tool/project_db.md) | Project database — one query with the project's registry and keys |
| [`tool/project_doctor.md`](tool/project_doctor.md) | Project doctor — one command to check keys, hosts, databases, and files |
| [`tool/project_env.md`](tool/project_env.md) | Project environment — one registry for hosts, databases, services, and keys |
| [`tool/project_layer_template.md`](tool/project_layer_template.md) | Project layer template — render and check a plugin's layer-bootstrap kit |
| [`tool/project_logs.md`](tool/project_logs.md) | Project logs — search a declared log source in one command |
| [`tool/project_probe_ssh.md`](tool/project_probe_ssh.md) | Project probe SSH — domain code inside the production container |
| [`tool/project_release.md`](tool/project_release.md) | Project release — the task ladder from branch to production |
| [`tool/project_report.md`](tool/project_report.md) | Project report — spec, check, render, publish |
| [`tool/project_run.md`](tool/project_run.md) | Project run — one-off code with the project's interpreter and environment |
| [`tool/project_setup.md`](tool/project_setup.md) | Project setup — one command to lay out the tools and prove the project is ready |
| [`tool/project_submodule.md`](tool/project_submodule.md) | Clacoto pointer — state and bump without stealing someone else's line |
| [`tool/project_test.md`](tool/project_test.md) | Project test — the suite with the project's interpreter and PYTHONPATH |
| [`tool/project_worktree.md`](tool/project_worktree.md) | Project worktree — raise a task server over a copy and run its suite |
| [`tool/tool_cost.md`](tool/tool_cost.md) | Tool Cost — how long the agent would have taken to make a tool itself |
| [`tool/tool_find.md`](tool/tool_find.md) | Tool Find — find a tool by intent, not by memory |
| [`tool/tool_find_chain.md`](tool/tool_find_chain.md) | Tool Find Chain — multi-step queries, relatedness and the bench |
| [`tool/tool_find_journal.md`](tool/tool_find_journal.md) | Tool Find Journal — numbered choices, the show journal and the miss registry |
| [`tool/tool_find_ranking.md`](tool/tool_find_ranking.md) | Tool Find Ranking — how the search scores and how to tune it |
| [`tool/tool_find_semantic.md`](tool/tool_find_semantic.md) | Tool Find Semantic — the "by meaning" top-up and the shared encoder |
| [`tool/tool_loop.md`](tool/tool_loop.md) | Tool Loop — from a repeated need to a created tool |
| [`tool/tool_outcome.md`](tool/tool_outcome.md) | Outcome — what a search remembers after the task |
| [`tool/tool_recipe.md`](tool/tool_recipe.md) | Tool Recipe — a saved chain the search did not assemble |
| [`tool/tool_report.md`](tool/tool_report.md) | Tool Report — the statistics engine in the base; the HTML page in clacoto-dashboard |
| [`tool/tool_stats_engine.md`](tool/tool_stats_engine.md) | Tool Stats Engine — model shape, renderer contract and self-refresh |
| [`tool/tool_stats_sections.md`](tool/tool_stats_sections.md) | Tool Stats Sections — what each report page shows and which collector feeds it |
| [`tool/tool_typo.md`](tool/tool_typo.md) | Tool Typo — traces of a botched edit in prose, before a commit |
| [`tool/tool_usage.md`](tool/tool_usage.md) | Tool Usage — the run journal, weak searches and the decisions they feed |

### reference
| Page | What it is about |
|------|------------------|
| [`reference/alias_registry.md`](reference/alias_registry.md) | Deprecated alias registry |
| [`reference/api_names.md`](reference/api_names.md) | Frozen plugin-facing surface — the names an extension may import |
| [`reference/claude_hooks.md`](reference/claude_hooks.md) | Gates — what stands in the agent's path |
<!-- /generated:docs-index -->
