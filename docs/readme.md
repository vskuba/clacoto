# Docs Common — universal rules for all projects

> Here lies the documentation **without a tie to a specific project**: rules that
> apply the same across all repositories. Everything containing table names, ports,
> containers, routes and other details of one installation lives in the project's own `.claude/docs/`.
>
> **The only source is `.clacoto/core/docs/`.** The folder lives in the common submodule and
> is connected into the project with a symlink `.claude/docs-common -> ../clacoto/docs`. An edit
> is made here once and arrives in all projects with a submodule update; there are no longer
> copies that diverge.
>
> **Universal tools documentation lives with the tools.** The universal packages are
> shipped as the separate `clacoto-tools` distribution, maintained in this repository's
> `clacoto-tools/` member; the [tools documentation index](../clacoto-tools/docs/readme.md)
> is the reference for the package inventory, installation and compatibility contract. This
> index covers the topics that remain in the base repository.

## How to separate `docs-common/` and `docs/`

| | `.claude/docs-common/` | `.claude/docs/` |
|--|------------------------|-----------------|
| What it describes | a rule, a principle, a pattern | how it is implemented here |
| Example | "the schema lives in one migration file" | "the schema is `migrations/20260101000000_initial_schema.sql`" |
| Example | "a page is registered in the menu map" | "append the URL to `groupMap` in `base.html`" |
| Portability | copied into a new project as is | has no meaning outside the project |

A practical test: **if a file cannot be copied into an empty new project without edits —
it is not for `docs-common/`.** Specifics are replaced with a role: not `migrations/20260101000000_initial_schema.sql`,
but "the single DDL file"; not `uvicorn`, but "the application container".

## How to edit

1. The edit is made **in `.clacoto/core/docs/`** — that is the source.
2. The commit goes to the `clacoto` repository, not into the project.
3. In projects that need a fresh version, the submodule pointer is moved:
   `git submodule update --remote Clacoto` and a commit of the new pointer.

The reverse rule looks the same: **editing a file through the symlink from the project means editing
the common repository.** The changes will be seen by everyone, which is why project specifics do not get
here (the portability test above).

⚠️ Copies of this folder must not be set up in projects. It already happened: before the move `rule/code.md`
diverged between projects by 67 lines — an edit was made in one and not carried over, and in a
month that was two different documents with one name.

## Contents

<!-- generated:docs-toc -->
| File | Contents |
|------|----------|
| `guide/clacoto.md` | clacoto — the common layer of libraries for all projects |
| `guide/ecosystem.md` | The Clacoto ecosystem: the base layer and its extensions |
| `guide/getting_started.md` | Where to start — clacoto in your project |
| `guide/hook_dispatcher.md` | Hook dispatcher — register a hook and run one process per event |
| `guide/new_project.md` | New Project — the skeleton of a new project |
| `guide/panel.md` | The panel skeleton (`dashboard/src/panel/`) |
| `guide/plugin.md` | Clacoto as a Claude Code plugin |
| `guide/project_runtime.md` | Project runtime — what to run code with in a project and what to ask its database with |
| `guide/project_tools.md` | Project tools: `cct` on top of clacoto |
| `guide/retrospective.md` | Retrospective — a tools review after a task |
| `guide/search_memory.md` | Search Memory — how a search learns its outcome |
| `readme.md` | Docs Common — universal rules for all projects |
| `reference/alias_registry.md` | Deprecated alias registry |
| `reference/claude_hooks.md` | Gates — what stands in the agent's path |
| `rule/api.md` | API Rules — the endpoint contract |
| `rule/auth.md` | Auth Rules — authentication, roles, permissions |
| `rule/backup.md` | Backup Rules — seed and backup |
| `rule/code.md` | Code Rules — naming, placement, splitting, docstringing |
| `rule/database.md` | Database Rules — schema, migrations, prod safety |
| `rule/datetime.md` | Datetime Rules — time and time zones |
| `rule/deploy_blue_green.md` | Deploy Rules — Blue-Green deploy |
| `rule/english_style.md` | English style: docstrings, messages, and documentation |
| `rule/env_config.md` | Env & Config Rules — environment, secrets, settings |
| `rule/frontend.md` | Frontend Rules — server-side rendering of the admin panel |
| `rule/frontend_check.md` | Frontend Check Rules — acceptance of an interface written blind |
| `rule/llm.md` | LLM Rules — routing, fallback, parallelism |
| `rule/llm_tool.md` | Tool Rules — auto-discoverable tools for an LLM |
| `rule/naming.md` | Naming rules: the trailing underscore on layer packages |
| `rule/observability.md` | Observability Rules — the execution trace |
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
| `tool/code_cyrillic.md` | Cyrillic in code names: find it without confusing it with comments and strings |
| `tool/code_dead.md` | Tool dead — names that are defined but nobody reads them |
| `tool/code_import.md` | Tool import — imports that nobody in the file reads |
| `tool/code_lint.md` | code_lint — the tool, test and hook pattern validator |
| `tool/code_overengineering.md` | Tool overengineering — wrapping that outlived its reason |
| `tool/code_unbound.md` | A variable read before assignment: `UnboundLocalError` before a run |
| `tool/deploy_integrate.md` | Deploy Integrate — landing, checks, versions and release in one document |
| `tool/deploy_sha.md` | Static deploy to surge and the hash check |
| `tool/docs_blocks.md` | Docs Blocks — generated tables inside markdown pages |
| `tool/docs_lint.md` | Docs lint — checks documentation pages and their tie to tools |
| `tool/project_probe_ssh.md` | Project probe ssh — domain code inside the prod container |
| `tool/project_submodule.md` | The Clacoto pointer: state and bump without stealing someone else's line |
| `tool/project_test.md` | The project's suite in one line: the same interpreter as the panel's |
| `tool/tool_cost.md` | Tool Cost — how long the agent would have taken to make a tool itself |
| `tool/tool_find.md` | Tool Find — find a tool by intent, not by memory |
| `tool/tool_report.md` | Tool Report — the statistics engine in the base; the HTML page in clacoto-dashboard |
| `tool/tool_typo.md` | Tool Typo — traces of a botched edit in prose, before a commit |
<!-- /generated:docs-toc -->

## Dependencies

The libraries of common modules are declared next to them, and are not guessed in a project:

```bash
pip install -r .clacoto/core/requirements.txt          # base dependency: clacoto-tools floor + httpx
pip install -r .clacoto/core/requirements-tools.txt    # clacoto-tools[tools]: agent tools (dotenv, http, mysql, pytest…) without torch
pip install -r .clacoto/core/requirements-vision.txt   # clacoto-tools[vision]: vision through ai_vision (pydantic-ai)
pip install -r .clacoto/core/requirements-doc.txt      # clacoto-tools[doc]: documents: pdf_ and font_
```

The universal tools and their runtime floor (Pillow, numpy, cryptography, pycryptodome) come from
the `clacoto-tools` distribution; the base requirements add `httpx>=0.28` for core. The extras
are `clacoto-tools` extras, not separate base packages.

The project must install nothing by hand: `.clacoto/core/src/clacoto/project/bin/cct_setup`
sets up the project's `.venv` and puts `requirements-tools.txt` into it itself
(`docs/guide/project_tools.md`, §0). In the project's application requirements — still
one line `-r .clacoto/core/requirements.txt`: then the venv installs the tools dependency
together with the common modules' dependencies, and does not top the packages up in a separate
session; the needed extra the project tops up with its own line.

The split exists for one reason: `adb_` works without the LLM stack, and a screen measurement
must not drag either `pydantic-ai` or PDF parsing. The halves connect their own lazily, inside
functions, therefore **importing a module does not check dependencies** — a function call
falls, not the `import`.

## The rules of this folder itself

1. **One file — one topic.** The guide is ~200 lines; more — a signal to split.
2. **Names** — lowercase snake_case, the `_rules` suffix for rule files.
3. **No secrets and no hosts.** Neither passwords, nor domains, nor IP — even in examples.
4. **Code examples are generalized.** `<entity>`, `<domain>`, `<namespace>` instead of real names.
5. **A rule is added when you stepped on a rake twice.** Speculative best practices
   without a debugging history are not needed in this folder.

<!-- generated:docs-index -->
### guide
| Page | What it is about |
|------|------------------|
| [`guide/clacoto.md`](guide/clacoto.md) | clacoto — the common layer of libraries for all projects |
| [`guide/ecosystem.md`](guide/ecosystem.md) | The Clacoto ecosystem: the base layer and its extensions |
| [`guide/getting_started.md`](guide/getting_started.md) | Where to start — clacoto in your project |
| [`guide/hook_dispatcher.md`](guide/hook_dispatcher.md) | Hook dispatcher — register a hook and run one process per event |
| [`guide/new_project.md`](guide/new_project.md) | New Project — the skeleton of a new project |
| [`guide/panel.md`](guide/panel.md) | The panel skeleton (`dashboard/src/panel/`) |
| [`guide/plugin.md`](guide/plugin.md) | Clacoto as a Claude Code plugin |
| [`guide/project_runtime.md`](guide/project_runtime.md) | Project runtime — what to run code with in a project and what to ask its database with |
| [`guide/project_tools.md`](guide/project_tools.md) | Project tools: `cct` on top of clacoto |
| [`guide/retrospective.md`](guide/retrospective.md) | Retrospective — a tools review after a task |
| [`guide/search_memory.md`](guide/search_memory.md) | Search Memory — how a search learns its outcome |

### rule
| Page | What it is about |
|------|------------------|
| [`rule/api.md`](rule/api.md) | API Rules — the endpoint contract |
| [`rule/auth.md`](rule/auth.md) | Auth Rules — authentication, roles, permissions |
| [`rule/backup.md`](rule/backup.md) | Backup Rules — seed and backup |
| [`rule/code.md`](rule/code.md) | Code Rules — naming, placement, splitting, docstringing |
| [`rule/database.md`](rule/database.md) | Database Rules — schema, migrations, prod safety |
| [`rule/datetime.md`](rule/datetime.md) | Datetime Rules — time and time zones |
| [`rule/deploy_blue_green.md`](rule/deploy_blue_green.md) | Deploy Rules — Blue-Green deploy |
| [`rule/english_style.md`](rule/english_style.md) | English style: docstrings, messages, and documentation |
| [`rule/env_config.md`](rule/env_config.md) | Env & Config Rules — environment, secrets, settings |
| [`rule/frontend.md`](rule/frontend.md) | Frontend Rules — server-side rendering of the admin panel |
| [`rule/frontend_check.md`](rule/frontend_check.md) | Frontend Check Rules — acceptance of an interface written blind |
| [`rule/llm.md`](rule/llm.md) | LLM Rules — routing, fallback, parallelism |
| [`rule/llm_tool.md`](rule/llm_tool.md) | Tool Rules — auto-discoverable tools for an LLM |
| [`rule/naming.md`](rule/naming.md) | Naming rules: the trailing underscore on layer packages |
| [`rule/observability.md`](rule/observability.md) | Observability Rules — the execution trace |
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

### tool
| Page | What it is about |
|------|------------------|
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
| [`tool/code_cyrillic.md`](tool/code_cyrillic.md) | Cyrillic in code names: find it without confusing it with comments and strings |
| [`tool/code_dead.md`](tool/code_dead.md) | Tool dead — names that are defined but nobody reads them |
| [`tool/code_import.md`](tool/code_import.md) | Tool import — imports that nobody in the file reads |
| [`tool/code_lint.md`](tool/code_lint.md) | code_lint — the tool, test and hook pattern validator |
| [`tool/code_overengineering.md`](tool/code_overengineering.md) | Tool overengineering — wrapping that outlived its reason |
| [`tool/code_unbound.md`](tool/code_unbound.md) | A variable read before assignment: `UnboundLocalError` before a run |
| [`tool/deploy_integrate.md`](tool/deploy_integrate.md) | Deploy Integrate — landing, checks, versions and release in one document |
| [`tool/deploy_sha.md`](tool/deploy_sha.md) | Static deploy to surge and the hash check |
| [`tool/docs_blocks.md`](tool/docs_blocks.md) | Docs Blocks — generated tables inside markdown pages |
| [`tool/docs_lint.md`](tool/docs_lint.md) | Docs lint — checks documentation pages and their tie to tools |
| [`tool/project_probe_ssh.md`](tool/project_probe_ssh.md) | Project probe ssh — domain code inside the prod container |
| [`tool/project_submodule.md`](tool/project_submodule.md) | The Clacoto pointer: state and bump without stealing someone else's line |
| [`tool/project_test.md`](tool/project_test.md) | The project's suite in one line: the same interpreter as the panel's |
| [`tool/tool_cost.md`](tool/tool_cost.md) | Tool Cost — how long the agent would have taken to make a tool itself |
| [`tool/tool_find.md`](tool/tool_find.md) | Tool Find — find a tool by intent, not by memory |
| [`tool/tool_report.md`](tool/tool_report.md) | Tool Report — the statistics engine in the base; the HTML page in clacoto-dashboard |
| [`tool/tool_typo.md`](tool/tool_typo.md) | Tool Typo — traces of a botched edit in prose, before a commit |

### reference
| Page | What it is about |
|------|------------------|
| [`reference/alias_registry.md`](reference/alias_registry.md) | Deprecated alias registry |
| [`reference/claude_hooks.md`](reference/claude_hooks.md) | Gates — what stands in the agent's path |
<!-- /generated:docs-index -->
