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

⚠️ Copies of this folder must not be set up in projects. It already happened: before the move `code_rules.md`
diverged between projects by 67 lines — an edit was made in one and not carried over, and in a
month that was two different documents with one name.

## Contents

<!-- generated:docs-toc -->
| File | Contents |
|------|----------|
| `alias_registry.md` | Deprecated alias registry |
| `api_rules.md` | API Rules — the endpoint contract |
| `auth_rules.md` | Auth Rules — authentication, roles, permissions |
| `backup_rules.md` | Backup Rules — seed and backup |
| `clacoto.md` | clacoto — the common layer of libraries for all projects |
| `claude/hook/claude_hook.md` | Claude Hook — the Claude Code hook contract in one place for all gates |
| `claude/hook/claude_hook_gate.md` | Claude Gate — the interruption policy: valve, budget, memory |
| `claude/hook/claude_hook_gate_code_review.md` | The code-review gate after an edit — the code is cut across three files, compare with the rules |
| `claude/hook/claude_hook_gate_deploy.md` | The deploy gate — do not let a deploy command through with unpassed checks |
| `claude/hook/claude_hook_gate_find_first.md` | claude_hook_gate_find_first — search first, or no code |
| `claude/hook/claude_hook_gate_loop.md` | Creation hook — offer matured tools and create them directly |
| `claude/hook/claude_hook_gate_shared_tmp.md` | The shared-temp gate — a delete that sweeps another session's live roots out of `/tmp` is refused |
| `claude/hook/claude_hook_gate_stray_file.md` | The stray-file gate — temp output belongs in /tmp |
| `claude/hook/claude_hook_gate_test_sandbox.md` | The test-sandbox gate — a pytest run that does not go through the sandbox is held |
| `claude/hook/claude_hook_gate_tool_exists_check.md` | The code-writing gate — first look whether this is already in the common layer |
| `claude/hook/claude_hook_gate_tool_shadow.md` | claude_hook_gate_tool_shadow — the hidden twin of a same-named file |
| `claude/hook/readme.md` | Gates — what stands in the agent's path |
| `claude_plugin_ext.md` | Extension points: how a harness is mixed into Clacoto |
| `claude_session_switch.md` | Claude Code sessions panel — graduated to an extension plugin |
| `code_cyrillic.md` | Cyrillic in code names: find it without confusing it with comments and strings |
| `code_dead.md` | Tool dead — names that are defined but nobody reads them |
| `code_import.md` | Tool import — imports that nobody in the file reads |
| `code_map.md` | Code map — graduated to an extension plugin |
| `code_overengineering.md` | Tool overengineering — wrapping that outlived its reason |
| `code_pattern.md` | Code patterns — graduated to an extension plugin |
| `code_rules.md` | Code Rules — naming, placement, splitting, docstringing |
| `code_unbound.md` | A variable read before assignment: `UnboundLocalError` before a run |
| `css_check.md` | CSS check — graduated to an extension plugin |
| `database_rules.md` | Database Rules — schema, migrations, prod safety |
| `datetime_rules.md` | Datetime Rules — time and time zones |
| `deploy_integrate.md` | Deploy Integrate — landing, checks, versions and release in one document |
| `deploy_rules.md` | Deploy Rules — Blue-Green deploy |
| `deploy_sha.md` | Static deploy to surge and the hash check |
| `docs_blocks.md` | Docs Blocks — generated tables inside markdown pages |
| `docs_rules.md` | Docs Rules — documentation format |
| `ecosystem.md` | The Clacoto ecosystem: the base layer and its extensions |
| `english_style.md` | English style: docstrings, messages, and documentation |
| `env_config_rules.md` | Env & Config Rules — environment, secrets, settings |
| `font_tooling.md` | Font tooling — graduated to an extension plugin |
| `frontend_check_rules.md` | Frontend Check Rules — acceptance of an interface written blind |
| `frontend_rules.md` | Frontend Rules — server-side rendering of the admin panel |
| `getting_started.md` | Where to start — clacoto in your project |
| `hook_pattern.md` | Hook pattern: the one shape of a Claude Code hook (`code_lint`, profile `hook`) |
| `html_translate.md` | html_translate — graduated to an extension plugin |
| `llm_rules.md` | LLM Rules — routing, fallback, parallelism |
| `naming_rules.md` | Naming rules: the trailing underscore on layer packages |
| `new_project.md` | New Project — the skeleton of a new project |
| `observability_rules.md` | Observability Rules — the execution trace |
| `outcome_pattern.md` | Outcome Pattern — the record shape of a learned search outcome |
| `panel.md` | The panel skeleton (`dashboard/src/panel/`) |
| `plugin.md` | Clacoto as a Claude Code plugin |
| `project_probe_ssh.md` | Project probe ssh — domain code inside the prod container |
| `project_runtime.md` | Project runtime — what to run code with in a project and what to ask its database with |
| `project_submodule.md` | The Clacoto pointer: state and bump without stealing someone else's line |
| `project_test.md` | The project's suite in one line: the same interpreter as the panel's |
| `project_tools.md` | Project tools: `cct` on top of clacoto |
| `readme.md` | Docs Common — universal rules for all projects |
| `retrospective.md` | Retrospective — a tools review after a task |
| `rule/docs_pattern.md` | Documentation pattern — the one shape of a page |
| `rule/docs_tie.md` | Tool and page tie — how a page stays true to its tool |
| `search_memory.md` | Search Memory — how a search learns its outcome |
| `testing_rules.md` | Testing Rules — a check after implementation |
| `tool_cost.md` | Tool Cost — how long the agent would have taken to make a tool itself |
| `tool_find.md` | Tool Find — find a tool by intent, not by memory |
| `tool_pattern.md` | Tool pattern: the one shape of a module tool (`code_lint`) |
| `tool_report.md` | Tool Report — the statistics engine in the base; the HTML page in clacoto-dashboard |
| `tool_rules.md` | Tool Rules — auto-discoverable tools for an LLM |
| `tool_typo.md` | Tool Typo — traces of a botched edit in prose, before a commit |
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
(`docs/project_tools.md`, §0). In the project's application requirements — still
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
