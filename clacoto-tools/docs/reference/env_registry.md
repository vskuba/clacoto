# Environment variable registry — every name, its default and its owner

> Generated from `clacoto/config_/config_env.py` — do not edit by hand.
> Regenerate with `python -m clacoto_tools.config_.config_env --docs`; the precheck
> `env` drift check holds the page to the registry.

Search: environment variable registry, which env names the layer declares, env default value and owner, open family of env names

## 1. What this page is

The layer declares 216 exact variables and 14 open families.
A `*` in a name is a family: an open set derived at run time, matched with `fnmatch`.
`In .clacoto/.env` marks the keys the per-project machine file carries; secrets keep an
empty default and are never printed. Defaults are the generic fallbacks, never a real value.

## 2. The columns

A `Replaces` entry is a deprecated name kept as a fallback, or a family that answers for an
old shape; its dates ride on the same entry (`renamed_on`, `remove_after`) and the dated
view of them is `docs/reference/alias_registry.md`, the page of every deprecated name the layer
still answers to. A passed date is a wall: the precheck `alias` stop, the `code_lint`
`alias_use` stop.

An extension declares its own variables through the `clacoto_env` entry-point group
or, when it plugs in by path and has no package metadata, through a committed
`.clacoto/env.json` at its repo root; the lint knows them at run time, but they are
not listed here — this page is the base registry alone, identical with or without an
extension installed (`docs/rule/ecosystem.md`).

## 3. The registry

| Name | Purpose | Default | Secret | Owner | In `.clacoto/.env` | Replaces |
|------|---------|---------|--------|-------|--------------------|----------|
| `CLACOTO_NAME` | the label journals and tools answer with; default — the project folder name | `(project folder name)` | no | config_/config_local.py | yes | — |
| `BROWSER_TAB_CHROME_PROFILE` | the chrome profile folder browser tabs open; empty — the newest home `.*-chrome` folder, else `~/.chrome` | `(empty)` | no | browser/browser_tab.py | yes | — |
| `LLM_LOCAL_BIN` | the local model binary, an absolute path to the wrapper over the server; empty — the newest machine-shaped wrapper in `~/.claude/bin` | `(empty)` | no | ai_/ai_local.py | yes | — |
| `LLM_MODEL` | the served model name the local server knows; empty — the registry name as is | `(empty)` | no | ai_/ai_local.py | yes | — |
| `LLM_LARGE_API_URL` | the address of the large local model, with the /v1 tail — the local server port by default; per-role keys keep the role word: LLM_<SIZE>_API_URL, LLM_<SIZE>_API_KEY, LLM_<SIZE>_MODEL | `http://127.0.0.1:8000/v1` | no | ai_/ai_local.py | yes | — |
| `LLM_VISION_API_URL` | the vision server address, with the /v1 tail — one card answers all roles (clacoto-tools/docs/tool/ai_vision.md) | `http://127.0.0.1:8000/v1` | no | ai_/vision.py | yes | — |
| `LLM_VISION_API_URL_FALLBACK` | the spare vision machine, asked when the first goes silent mid-story; empty — no spare | `(empty)` | no | ai_/vision.py | yes | — |
| `LLM_RERANK_API_URL` | the optional reranker service address of the universal client, with the /v1 tail, a local llama-server on http://127.0.0.1:8080/v1 by default; empty — the universal client stays off (search never calls it) | `(empty)` | no | ai_/ai_llm_rerank.py | yes | — |
| `LLM_API_KEY` | the one key of the local server, shared by all roles | `(empty)` | yes | ai_/ai_local.py | yes | — |
| `CLACOTO_PROJECT_ROOT` | explicit claim of the project root the machine file and app layers resolve against | `(empty)` | no | config_/config_root.py | no | — |
| `CLACOTO_PATH_ROOT` | explicit base checkout root the tools path layout and installed tools use to find the base layer | `(empty)` | no | config_/config_root.py | no | — |
| `CLACOTO_ROOT` | the explicit base checkout pointer the project layer reads | `(empty)` | no | project/project_layer_template.py | no | — |
| `CLACOTO_LOCAL_ENV` | explicit path override of the machine file itself | `(empty)` | no | config_/config_local.py | no | — |
| `CLACOTO_PYTHON` | the interpreter the project tools run on | `(empty)` | no | project/project_venv.py | no | — |
| `CLACOTO_PLUGIN_BIN` | the plugin bin directory placed on PATH | `(empty)` | no | project/project_setup.py | no | — |
| `CLACOTO_HOME_LINK_ALLOW` | allow the setup to link the layer into the home dir | `(empty)` | no | project/project_setup.py | no | — |
| `CLACOTO_PRIVATE_WORDS_FILE` | the denylist words file code_private reads | `(empty)` | no | code_/code_private.py | no | — |
| `CLACOTO_COMMIT_TRAILER` | the trailer a project requires on every departing commit | `(empty)` | no | deploy_/deploy_precheck.py | no | — |
| `CLACOTO_USAGE_PROBE` | mark a search as a probe so it stays out of usage statistics | `(empty)` | no | tool_/tool_usage.py | no | — |
| `CLACOTO_ALIAS_WARN` | let the deprecated-alias warning speak under pytest (a test that pins it) | `(empty)` | no | clacoto/clacoto_alias.py | no | — |
| `PROJECT_AI_NAME` | legacy name of CLACOTO_NAME, still read as a fallback | `(empty)` | no | project/project_tools.py | no | `CLACOTO_NAME` |
| `PROJECT_SETUP_VENV_REBOOT` | setup re-creates the venv even when it exists | `(empty)` | no | project/project_setup.py | no | — |
| `VIRTUAL_ENV` | the active virtual environment the project detects | `(empty)` | no | project/project.py | no | — |
| `PYTHONPATH` | the module search path the project and plugin lay out | `(empty)` | no | project/project.py | no | — |
| `DATA_DIR` | the app data directory (config_get data_dir) | `(empty)` | no | logging_/logging_.py | no | — |
| `LOG_DIR` | the log subdirectory under DATA_DIR (config_get log_dir) | `(empty)` | no | logging_/logging_.py | no | — |
| `LLM` | the default model name of the ai framework (config_get llm) | `(empty)` | no | ai_/framework.py | no | — |
| `MCP_DIR` | the mcp config subdirectory under DATA_DIR (config_get mcp_dir) | `(empty)` | no | mcp_/mcp_.py | no | — |
| `SQLITE3_DIR` | the sqlite subdirectory under DATA_DIR (config_get sqlite3_dir) | `(empty)` | no | ai_/ai_memory_short.py | no | — |
| `SQLLITE3_DIR` | legacy name of SQLITE3_DIR, still read as a fallback | `(empty)` | no | ai_/ai_memory_short.py | no | `SQLITE3_DIR` |
| `BASE_PATH` | the base path the uvicorn panel mounts under | `(empty)` | no | uvicorn_/uvicorn_base.py | no | — |
| `BASE_URL` | the base url the panel and tests answer at | `http://localhost:8000` | no | uvicorn_/uvicorn_panel.py | no | — |
| `ADMIN_USERNAME` | the panel admin login | `admin` | no | uvicorn_/uvicorn_panel.py | no | — |
| `ADMIN_PASSWORD` | the panel admin password | `change-me` | yes | uvicorn_/uvicorn_panel.py | no | — |
| `AI_VISION_MODEL_NAME` | the model the vision call uses when none is passed | `(empty)` | no | ai_/vision.py | no | — |
| `LLM_FAKE_API_URL` | the fake provider base url used by the thinking-ban tests | `(empty)` | no | ai_/provider.py | no | — |
| `LLM_FAKE_API_KEY` | the fake provider key (the literal substitute, not a credential) | `fake` | no | ai_/provider.py | no | — |
| `LLM_RERANK_API_KEY` | the optional key of the universal reranker client | `(empty)` | yes | ai_/ai_llm_rerank.py | no | — |
| `LLM_RERANK_TIMEOUT` | the universal reranker client request timeout in seconds | `3.0` | no | ai_/ai_llm_rerank.py | no | — |
| `BROWSER_URL` | the browser service address | `http://browser:8000` | no | browser/browser_http.py | no | — |
| `BROWSER_API_TOKEN` | the token the browser service asks for | `(empty)` | yes | browser/browser_api.py | no | — |
| `BROWSER_SECRET_KEY` | the key that encrypts stored browser secrets | `(empty)` | yes | browser/browser_secret.py | no | — |
| `BROWSER_DOWNLOAD_DIR` | where browser downloads land | `/tmp/browser_download` | no | browser/browser_file.py | no | — |
| `BROWSER_STATE_DIR` | where browser storage state is kept | `/tmp/browser_state` | no | browser/browser_cookie.py | no | — |
| `BROWSER_POOL_HEADLESS` | run the pooled browser headless | `1` | no | browser/browser_pool.py | no | — |
| `BROWSER_SESSION_LIMIT` | the most browser sessions the pool keeps | `25` | no | browser/browser_pool.py | no | — |
| `BROWSER_SESSION_IDLE_MIN` | minutes an idle browser session lives | `60` | no | browser/browser_pool.py | no | — |
| `BROWSER_LOGIN_CHECK_CDP` | the CDP address the login check attaches to | `http://127.0.0.1:9223` | no | browser/browser_login_check.py | no | — |
| `BROWSER_LOGIN_CHECK_MIN_SEC` | seconds between login checks | `3600` | no | browser/browser_login_check.py | no | — |
| `BROWSER_LOGIN_CHECK_STATE` | the login-check state file | `~/.cache/browser_login_check.json` | no | browser/browser_login_check.py | no | — |
| `CLAUDE_CODE_SESSION_ID` | the Claude Code console session id the usage journal records | `(empty)` | no | tool_/tool_usage.py | no | — |
| `DSH_SESSION_ID` | the subagent console session id (the DSH counterpart) | `(empty)` | no | tool_/tool_usage.py | no | — |
| `DSH_SHELL` | mark the shell as a DSH subagent console | `(empty)` | no | tool_/tool_usage.py | no | — |
| `CLAUDE_CONFIG_DIR` | the Claude config directory the plugin deploy reads | `(empty)` | no | deploy_/deploy_plugin.py | no | — |
| `CLAUDE_PLUGIN_DATA` | the plugin data directory handed to hook processes | `(empty)` | no | scripts/claude_plugin.py | no | — |
| `CLAUDE_PLUGIN_OPTION_PYTHON` | the userConfig python the plugin runs tools on | `(empty)` | no | project/project_setup.py | no | — |
| `CLACOTO_PLUGIN_PYTHON` | deprecated interpreter env the plugin still reads | `(empty)` | no | scripts/claude_plugin.py | no | `CLAUDE_PLUGIN_OPTION_PYTHON` |
| `PROJECT_AI_PYTHON` | legacy interpreter env the plugin still reads | `(empty)` | no | scripts/claude_plugin.py | no | `CLAUDE_PLUGIN_OPTION_PYTHON` |
| `CLAUDE_PLUGIN_OPTION_EVERYWHERE` | the userConfig option: checkpoints on in all folders | `(empty)` | no | scripts/claude_plugin.py | no | — |
| `CLACOTO_PLUGIN_EVERYWHERE` | deprecated everywhere env the plugin still reads | `(empty)` | no | scripts/claude_plugin.py | no | `CLAUDE_PLUGIN_OPTION_EVERYWHERE` |
| `CLAUDE_RECIPE_SHOW_COLOR` | color the recipe-show hook output | `1` | no | src/clacoto/hook_/claude_hook.py | no | — |
| `CLAUDE_SESSION_TRANSCRIPT_HOMES` | the home globs whose transcripts the session reads | `~/projects/*,/srv/www/*,~/*` | no | claude_/session/claude_session_transcript.py | no | — |
| `CLAUDE_SESSION_SCRATCH_DIR` | the scratch dir the stray-file hook blesses | `(empty)` | no | src/clacoto/hook_/claude_hook/ | no | — |
| `CLAUDE_HOOK_SPOT_DIR` | where the hook keeps its checkpoint spots | `(empty)` | no | src/clacoto/hook_/claude_hook/ | no | — |
| `CLAUDE_GATE_SPOT_DIR` | deprecated CLAUDE_HOOK_SPOT_DIR spelling, still read as a fallback | `(empty)` | no | src/clacoto/hook_/claude_hook/ | no | `CLAUDE_HOOK_SPOT_DIR` |
| `CLAUDE_HOOK_CODE_REVIEW_PASS` | release valve: skip the code-review hook once | `(empty)` | no | src/clacoto/hook_/claude_hook/ | no | — |
| `CLAUDE_GATE_CODE_REVIEW_PASS` | deprecated CLAUDE_HOOK_CODE_REVIEW_PASS spelling, still read as a fallback | `(empty)` | no | src/clacoto/hook_/claude_hook/ | no | `CLAUDE_HOOK_CODE_REVIEW_PASS` |
| `CLAUDE_HOOK_DEPLOY_PASS` | release valve: skip the deploy hook once (env or a prefix on the deploy segment) | `(empty)` | no | src/clacoto/hook_/claude_hook/ | no | — |
| `CLAUDE_GATE_DEPLOY_PASS` | deprecated CLAUDE_HOOK_DEPLOY_PASS spelling, still read as a fallback | `(empty)` | no | src/clacoto/hook_/claude_hook/ | no | `CLAUDE_HOOK_DEPLOY_PASS` |
| `CLAUDE_HOOK_FIND_FIRST_PASS` | release valve: skip the find-first hook once (env or a Bash command prefix) | `(empty)` | no | src/clacoto/hook_/claude_hook/ | no | — |
| `CLAUDE_GATE_FIND_FIRST_PASS` | deprecated CLAUDE_HOOK_FIND_FIRST_PASS spelling, still read as a fallback | `(empty)` | no | src/clacoto/hook_/claude_hook/ | no | `CLAUDE_HOOK_FIND_FIRST_PASS` |
| `CLAUDE_HOOK_STRAY_FILE_PASS` | release valve: skip the stray-file hook once (env or a command prefix) | `(empty)` | no | src/clacoto/hook_/claude_hook/ | no | — |
| `CLAUDE_GATE_STRAY_FILE_PASS` | deprecated CLAUDE_HOOK_STRAY_FILE_PASS spelling, still read as a fallback | `(empty)` | no | src/clacoto/hook_/claude_hook/ | no | `CLAUDE_HOOK_STRAY_FILE_PASS` |
| `CLAUDE_HOOK_TOOL_EXISTS_CHECK_PASS` | release valve: skip the tool-exists hook once | `(empty)` | no | src/clacoto/hook_/claude_hook/ | no | — |
| `CLAUDE_GATE_TOOL_EXISTS_CHECK_PASS` | deprecated CLAUDE_HOOK_TOOL_EXISTS_CHECK_PASS spelling, still read as a fallback | `(empty)` | no | src/clacoto/hook_/claude_hook/ | no | `CLAUDE_HOOK_TOOL_EXISTS_CHECK_PASS` |
| `CLAUDE_HOOK_TOOL_SHADOW_PASS` | release valve: skip the tool-shadow hook once | `(empty)` | no | src/clacoto/hook_/claude_hook/ | no | — |
| `CLAUDE_GATE_TOOL_SHADOW_PASS` | deprecated CLAUDE_HOOK_TOOL_SHADOW_PASS spelling, still read as a fallback | `(empty)` | no | src/clacoto/hook_/claude_hook/ | no | `CLAUDE_HOOK_TOOL_SHADOW_PASS` |
| `CLAUDE_HOOK_RETRO_OUT_PASS` | release valve: skip the retro OUT hook once | `(empty)` | no | src/clacoto/hook_/claude_hook/ | no | — |
| `CLAUDE_GATE_RETRO_OUT_PASS` | deprecated CLAUDE_HOOK_RETRO_OUT_PASS spelling, still read as a fallback | `(empty)` | no | src/clacoto/hook_/claude_hook/ | no | `CLAUDE_HOOK_RETRO_OUT_PASS` |
| `CLAUDE_HOOK_LOOP_PASS` | release valve: skip the creation-hook ask once | `(empty)` | no | src/clacoto/hook_/claude_hook/ | no | — |
| `CLAUDE_GATE_LOOP_PASS` | deprecated CLAUDE_HOOK_LOOP_PASS spelling, still read as a fallback | `(empty)` | no | src/clacoto/hook_/claude_hook/ | no | `CLAUDE_HOOK_LOOP_PASS` |
| `CLAUDE_HOOK_OUTCOME_PASS` | release valve: skip the outcome hook once | `(empty)` | no | src/clacoto/hook_/claude_hook/ | no | — |
| `CLAUDE_GATE_OUTCOME_PASS` | deprecated CLAUDE_HOOK_OUTCOME_PASS spelling, still read as a fallback | `(empty)` | no | src/clacoto/hook_/claude_hook/ | no | `CLAUDE_HOOK_OUTCOME_PASS` |
| `CLACOTO_RETRO_OUT` | the retro contract the OUT hook put on a shell channel's command environment; empty — no configured channel marked the call | `(empty)` | no | clacoto/clacoto_retro.py | no | — |
| `CLACOTO_HOOK_TIMING` | the hook dispatcher timing: unset — journal the hook.timing events (default on), 0 — off, any other value — also print the timing line on stderr | `(empty)` | no | clacoto/clacoto_hook.py | no | — |
| `CLACOTO_HOOK_PLUGINS` | the plugin roots whose hooks one launch per event asks, `:` between them; empty — the switched-on plugins, `:` alone — none | `(empty)` | no | clacoto/clacoto_hook_event.py | no | — |
| `CLACOTO_HOOK_HOST` | the host that started the process: empty — `claude` (an add-on must be switched on), any other host needs only an installed package | `(empty)` | no | clacoto/clacoto_hook_event.py | no | — |
| `CLACOTO_HOOK_RECORD_CAP_MS` | wall-time ceiling of one record check in ms, 0 — no ceiling: a record must never delay the tool it watches | `(empty)` | no | clacoto/clacoto_hook.py | no | — |
| `CLACOTO_HOOK_CANCEL_FILE` | where the dispatcher remembers the calls a cancel-once hook already stopped; empty — the cache home | `(empty)` | no | clacoto/clacoto_hook.py | no | — |
| `CLACOTO_TOOL_USAGE_DETACH` | the tool_usage recording: 0 — record in process; unset — a detached child writes the journal, the caller answers at once (under pytest the recording always stays in process) | `(empty)` | no | clacoto/tool_/tool_usage_bash.py | no | — |
| `CLACOTO_DEPLOY_VERDICT_CACHE_DIR` | the deploy verdict cache directory (verdicts keyed by repo, HEAD tree and check version) | `~/.cache/clacoto/deploy-gate` | no | src/clacoto/hook_/claude_hook/claude_hook_deploy.py | no | — |
| `CLACOTO_DEPLOY_GATE_CACHE_DIR` | deprecated CLACOTO_DEPLOY_VERDICT_CACHE_DIR spelling, still read as a fallback | `~/.cache/clacoto/deploy-gate` | no | src/clacoto/hook_/claude_hook/claude_hook_deploy.py | no | `CLACOTO_DEPLOY_VERDICT_CACHE_DIR` |
| `CLACOTO_DEPLOY_ROOT` | the root of the deploy workdirs: land roots, scratch and retained sandboxes; unset — `/tmp/<user>` when `/tmp` is on disk, else `/var/tmp/<user>` when `/tmp` is tmpfs | `(empty)` | no | deploy_/deploy_workdirs.py | no | — |
| `CLACOTO_TESTS_SANDBOX` | set inside a sandboxed test run — the marker the isolation plugin reads and does not re-exec again; the value names the shape (bwrap or the opt-out), and the bwrap word also tells a Chrome argv builder to add --no-sandbox | `(empty)` | no | tests_/tests_sandbox.py, web_/web_shot.py | no | — |
| `CLACOTO_TESTS_SANDBOX_OFF` | run the test command without the OS sandbox — the wrapper opt-out; the sandboxed run fails closed when bubblewrap is missing | `(empty)` | no | tests_/tests_sandbox.py | no | — |
| `CLACOTO_TESTS_SANDBOX_REAL_HOME` | the real home a sandboxed test run must not write to — a proof test reads it | `(empty)` | no | tests_/tests_sandbox.py | no | — |
| `CLACOTO_TESTS_SANDBOX_KEEP` | how many newest failed test-sandbox trees the retention sweep keeps (the keep cap) — outranks the stored tests.sandbox_keep_failed; the settings page shows and changes the setting, this variable shadows it while it stands | `3` | no | tests_/tests_sandbox.py | no | — |
| `CLACOTO_TESTS_SANDBOX_MAX_AGE_HOURS` | the age in hours past which the retention sweep removes a failed test-sandbox tree even inside the keep cap — outranks the stored tests.sandbox_keep_max_age_hours | `24` | no | tests_/tests_sandbox.py | no | — |
| `CLACOTO_TESTS_FULL` | choose the whole suite over the tests_budget selection — the wrapper's --full as an env switch; a FULL run takes a full-suite slot and derives its -n | `(empty)` | no | tests_/tests_budget.py | no | — |
| `CLACOTO_TESTS_BUDGET_OFF` | switch the test-run budget plan off entirely (no selection, no slots, no worker rewrite) — the escape hatch for measuring the machine | `(empty)` | no | tests_/tests_budget.py | no | — |
| `CLACOTO_TESTS_WORKERS` | workers of one full test run — outranks the stored tests.workers; named when the command asks no -n and the ceiling when it does, still bounded by cores and active full runs | `8` | no | tests_/tests_budget.py | no | — |
| `CLACOTO_TESTS_MEMORY_LIMIT_MB` | the MemoryMax of one full test run, MiB — outranks the stored tests.memory_limit_mb and a repository pyproject [tool.clacoto.tests] memory_mib; the integrate default, the precheck headroom and the test sandbox read it | `3072` | no | tests_/tests_budget.py | no | — |
| `CLACOTO_TESTS_DIST` | the xdist --dist mode a full run gets when the command names none — outranks the stored tests.dist | `worksteal` | no | tests_/tests_budget.py | no | — |
| `CLACOTO_TESTS_FAST_DEFAULT` | whether an ordinary whole-suite pytest run takes the fast test lane (1 — on; unset — the whole suite unless --fast is passed) — outranks the stored tests.fast; --full still forces the whole suite | `0` | no | tests_/tests_budget.py | no | — |
| `CLACOTO_TESTS_PROOF_TIMEOUT_S` | seconds one integration check command may run before it is stopped as a timeout — outranks the stored tests.check_timeout_s | `3600` | no | deploy_/deploy_integrate.py | no | — |
| `CLACOTO_TESTS_LOG_KEEP` | how many newest integration check logs one repository keeps — outranks the stored tests.log_keep | `5` | no | deploy_/deploy_integrate.py | no | — |
| `CLACOTO_TESTS_SLOTS` | how many concurrent FULL-suite test runs one machine allows (the slot cap) — outranks the stored setting beside the slot locks; the Tests page shows and changes the setting, this variable shadows it while it stands | `2` | no | tests_/tests_budget.py | no | — |
| `CLACOTO_TESTS_SLOT_DIR` | where the full-suite slot locks live — one machine-wide pool the base sandbox contends for, under the base run dir; the slots setting file lives beside them | `~/.cache/clacoto/runs/full-suite` | no | tests_/tests_budget.py | no | — |
| `CLACOTO_TESTS_SLOT_WAIT` | the seconds a full-suite run spent waiting for a slot — the budget wrapper marks the child, the isolation plugin reads it into the tests.run event | `(empty)` | no | tests_/tests_budget.py, tests_/tests_isolation.py | no | — |
| `CLAUDE_HOOK_TEST_SANDBOX_PASS` | release valve: skip the test-sandbox hook once (env or a command prefix) | `(empty)` | no | src/clacoto/hook_/claude_hook/ | no | — |
| `CLAUDE_GATE_TEST_SANDBOX_PASS` | deprecated CLAUDE_HOOK_TEST_SANDBOX_PASS spelling, still read as a fallback | `(empty)` | no | src/clacoto/hook_/claude_hook/ | no | `CLAUDE_HOOK_TEST_SANDBOX_PASS` |
| `CLAUDE_HOOK_SHARED_TMP_PASS` | release valve: skip the shared-temp-delete hook once (env or a command prefix) | `(empty)` | no | src/clacoto/hook_/claude_hook/ | no | — |
| `CLAUDE_GATE_SHARED_TMP_PASS` | deprecated CLAUDE_HOOK_SHARED_TMP_PASS spelling, still read as a fallback | `(empty)` | no | src/clacoto/hook_/claude_hook/ | no | `CLAUDE_HOOK_SHARED_TMP_PASS` |
| `TOOL_USAGE_FILE` | the usage journal file the tools append to | `(empty)` | no | tool_/tool_usage.py | no | — |
| `TOOL_USAGE_OFF` | switch the usage journal off | `(empty)` | no | tool_/tool_usage.py | no | — |
| `TOOL_USAGE_SYNTHETIC` | mark a run as synthetic so it is not attributed to a person | `(empty)` | no | tool_/tool_usage.py | no | — |
| `TOOL_USAGE_DECISIONS_PENDING` | the pending tool-decisions file | `(empty)` | no | tool_/tool_usage_decisions.py | no | — |
| `TOOL_USAGE_DECISIONS_STATE` | the tool-decisions state file | `(empty)` | no | tool_/tool_usage_decisions.py | no | — |
| `TOOL_CATALOG_CACHE` | the tool-catalog cache file; empty or 0 — cache off | `(empty)` | no | tool_/tool_catalog.py | no | — |
| `TOOL_CATALOG_CACHE_DIR` | the directory the tool-catalog cache file lives in | `(empty)` | no | tool_/tool_catalog.py | no | — |
| `TOOL_CATALOG_MEMO` | switch the in-process catalog memo off; 0 — off | `(empty)` | no | tool_/tool_catalog.py | no | — |
| `TOOL_CATALOG_STATIC` | the trees the catalog memo may remember, os.pathsep — separated | `(empty)` | no | tool_/tool_catalog.py | no | — |
| `TOOL_FIND_ROOTS` | extra roots the tool search walks | `(empty)` | no | tool_/tool_find.py | no | — |
| `TOOL_FIND_SEMANTIC` | the semantic top-up block of the tool search | `1` | no | tool_/tool_find_semantic.py | no | — |
| `TOOL_SEMANTIC_SERVICE` | the shared semantic encoder service: 0 — every consumer encodes in-process; unset — on, one service per machine spawned on first need (the base clacoto plugin owns the model) | `1` | no | tool_/tool_semantic_encoder.py | no | — |
| `TOOL_SEMANTIC_SERVICE_IDLE_MIN` | idle minutes before the encoder service exits | `15` | no | tool_/tool_semantic_encoder.py | no | — |
| `TOOL_SEMANTIC_SERVICE_SOCK` | the service unix socket path (tests, overrides) | `(empty)` | no | tool_/tool_semantic_encoder.py | no | — |
| `TOOL_SEMANTIC_SERVICE_PY` | the interpreter the encoder service spawns from; empty — the first candidate with onnxruntime and tokenizers (the base plugin venv first) | `(empty)` | no | tool_/tool_semantic_encoder.py | no | — |
| `TOOL_SEMANTIC_SERVICE_WAIT` | seconds a spawned encoder service gets to answer; empty — 2 (bounded wait, then lexical-only with a note) | `(empty)` | no | tool_/tool_semantic_encoder.py | no | — |
| `TOOL_FIND_JOURNAL_FILE` | the search-journal file | `(empty)` | no | tool_/tool_find_journal.py | no | — |
| `CLACOTO_PROJECTS_FILE` | the machine registry of installed projects | `(empty)` | no | project/project_registry.py | no | — |
| `TOOL_FIND_MEASURE_DEV` | the blind-dev measure file of the search | `~/.cache/tool-find/blind-dev.json` | no | tool_/tool_find_semantic_measure.py | no | — |
| `TOOL_FIND_MEASURE_ROOT` | the root the search measure runs over | `(empty)` | no | tool_/tool_find_semantic_measure.py | no | — |
| `TOOL_FIND_CACHE_DIR` | override the find result-cache directory (tests, measurement) | `(empty)` | no | tool_/tool_find_memory.py | no | — |
| `TOOL_FIND_MEMORY` | the search-memory read side (0 — no learned block, no result cache) | `1` | no | tool_/tool_find_memory.py | no | — |
| `CLACOTO_MEMORY_SIMILARITY` | the memory.similarity cosine floor: how close a stored outcome must be to a new query to answer it by meaning (the shared encoder); <= 0 — matching by meaning off; a non-number — the default | `0.70` | no | tool_/outcome/outcome_match.py | no | — |
| `CLACOTO_SEARCH_FOUND_MIN_PERCENT` | the search.found_min_percent top-hit confidence floor: from this percent of the perfect hit for the query a search line reads found (the hook shows a check); below it the weak band offers numbered choices and below the weak floor the search is not found; a non-number — the default | `80.0` | no | tool_/tool_find_score.py | no | — |
| `CLACOTO_SEARCH_WEAK_MIN_PERCENT` | the search.weak_min_percent weak-band confidence floor: the lower edge of the yellow ? band below the found floor, where the agent reranks the numbered choices; 0 — no weak band (everything below found is a miss); a non-number — the default | `50.0` | no | tool_/tool_find_score.py | no | — |
| `CLACOTO_SEARCH_AMBIGUOUS_MARGIN` | the search.ambiguous_margin lead ratio: when the top hit is below this multiple of the runner-up weight the search is ambiguous and the hook lists choices; a non-number — the default | `1.5` | no | tool_/tool_find_choices.py | no | — |
| `CLACOTO_SEARCH_CHOICES_K` | the search.choices_k count: how many top candidates the hook lists as numbered choices on a weak or ambiguous search; a non-number — the default | `3` | no | tool_/tool_find_choices.py | no | — |
| `CLACOTO_SEARCH_CHOICE_LINK_MINUTES` | the search.choice_link_minutes window: how many minutes after a choice closes as none_fit the same session stays open for a later tool.run of an offered candidate; a non-number — the default | `15` | no | tool_/tool_find_choices.py | no | — |
| `CLACOTO_SEARCH_CHOICE_LINK_CALLS` | the search.choice_link_calls window: how many observed tool calls after a shown search stay inside its choice link window; a non-number — the default | `5` | no | tool_/tool_find_choices.py | no | — |
| `CLACOTO_MEMORY_POOL_DIR` | the machine pool of universal learned outcomes (an outcome solved with layer tools, shareable across projects); empty — ~/.cache/clacoto/memory/universal | `(empty)` | no | tool_/outcome/outcome_match.py | no | — |
| `TOOL_MISSING_FILE` | the missing-tools report file | `(empty)` | no | tool_/tool_missing.py | no | — |
| `TOOL_RECIPE` | the recipe search block | `1` | no | tool_/recipe.py | no | — |
| `TOOL_RECIPE_DIR` | override the legacy .recipe folder read (tests); saved recipes live in the project outcome store | `(empty)` | no | tool_/recipe.py | no | — |
| `TOOL_STATS_REPORTS_DIR` | where tool-stats reports are written | `(empty)` | no | tool_/tool_stats.py | no | — |
| `CLACOTO_STATS_REFRESH` | the stats report self-refresh spawn: 0 — off (the age check stays readable); unset — on, a stale report refreshes itself in a detached low-priority child on the next prompt | `(empty)` | no | clacoto/clacoto_stats_cache.py | no | — |
| `CLACOTO_JOURNAL_DIR` | the event journal directory | `~/.cache/clacoto/journal` | no | clacoto/clacoto_journal.py | no | — |
| `CLACOTO_JOURNAL_FILE` | the live event journal segment file | `(empty)` | no | clacoto/clacoto_journal.py | no | — |
| `CLACOTO_JOURNAL_KEEP` | rotated event journal segments to keep | `40` | no | clacoto/clacoto_journal.py | no | — |
| `CLACOTO_JOURNAL_MAX_BYTES` | the live segment size that triggers rotation | `8388608` | no | clacoto/clacoto_journal.py | no | — |
| `CLACOTO_JOURNAL_DAYS` | the age cap in days for rotated event journal segments | `90` | no | clacoto/clacoto_journal.py | no | — |
| `CLACOTO_JOURNAL_READ` | the cut-over readers read the unified journal; 0 — legacy files only | `1` | no | clacoto/clacoto_journal.py | no | — |
| `CLACOTO_JOURNAL_STRICT` | a record mismatch raises after the append; 1 — strict (tests) | `0` | no | clacoto/clacoto_journal.py | no | — |
| `CLACOTO_SETTINGS_FILE` | redirect the settings store file (a test points it at a scratch file); empty — ~/.config/clacoto/settings.json | `~/.config/clacoto/settings.json` | no | config_/config_setting.py | no | — |
| `CLACOTO_TESTS_TRIGGER` | who launched the pytest session for the tests.run event: integrate / precheck / manual; unset — manual | `manual` | no | tests_/tests_isolation.py | no | — |
| `CLACOTO_TESTS_BENCH` | run the bench-level tests inside a full run (1 — on); unset — they skip out of the default run unless `-m clacoto_bench` asks | `(empty)` | no | tests_/tests_isolation.py | no | — |
| `CLACOTO_TESTS_FAST` | the run is a `code_deps_tests` selection — `deploy_integrate` fast test step or the sandbox budget plan (`tests_budget`) sets it (1 — on): the tests.run/tests.memory events carry `fast: true`; unset — a plain run. Set only when the selected paths reached the command, not on a FULL fallback | `(empty)` | no | tests_/tests_isolation.py | no | — |
| `CODE_OVERENGINEERING_PHP_VENDOR` | the php vendor dir the overengineering check reads | `(empty)` | no | code_/code_overengineering_php.py | no | — |
| `MYSQL_HOST` | the project database host | `mysql` | no | mysql_/mysql_.py | no | — |
| `MYSQL_PORT` | the project database port | `3306` | no | mysql_/mysql_.py | no | — |
| `MYSQL_PORT_HOST` | the host-side port the test database maps to | `(empty)` | no | tests_/tests_db.py | no | — |
| `MYSQL_USER` | the project database user | `developer` | no | mysql_/mysql_.py | no | — |
| `MYSQL_PASSWORD` | the project database password | `password` | yes | mysql_/mysql_.py | no | — |
| `MYSQL_DATABASE` | the project database name | `project` | no | mysql_/mysql_.py | no | — |
| `MYSQL_LOG_QUERIES` | log every query | `1` | no | mysql_/mysql_.py | no | — |
| `MYSQL_LOG_POOL` | log the connection pool | `1` | no | mysql_/mysql_.py | no | — |
| `REDIS_URL` | the redis address | `redis://redis:6379` | no | redis_/redis_.py | no | — |
| `OPENSEARCH_STRATEGY` | the opensearch index strategy | `(empty)` | no | opensearch_/opensearch_.py | no | — |
| `OPENSEARCH_INDEX_FMT` | the opensearch index name format | `(empty)` | no | opensearch_/opensearch_logwatch.py | no | — |
| `OPENSEARCH_LOGWATCH_KNOWN` | the known-issues file of the log watch | `(empty)` | no | opensearch_/opensearch_logwatch.py | no | — |
| `CIRCLE_TOKEN` | the CircleCI api token | `(empty)` | yes | circleci_/circleci_api.py | no | — |
| `CIRCLECI_BOARD_PREFIX` | the board prefix the circleci board reads | `gh/AcmeCorp/` | no | circleci_/circleci_board.py | no | — |
| `CRONICLE_URL` | the Cronicle server address | `(empty)` | no | cronicle_/cronicle_api.py | no | — |
| `CRONICLE_API_KEY` | the Cronicle api key | `(empty)` | yes | cronicle_/cronicle_api.py | no | — |
| `GOOGLE_DRIVE_KEY` | the google drive service-account key path | `(empty)` | yes | google_drive_ | no | — |
| `JIRA_URL` | the Jira base url | `(empty)` | no | jira_/jira_api.py | no | — |
| `JIRA_EMAIL` | the Jira account email | `(empty)` | no | jira_/jira_api.py | no | — |
| `JIRA_API_TOKEN` | the Jira api token | `(empty)` | yes | jira_/jira_api.py | no | — |
| `JIRA_KEY_ALIASES` | the Jira custom-field key aliases | `(empty)` | no | jira_/jira_api.py | no | — |
| `JIRA_FORWARD_STATUSES` | the Jira statuses a forward moves through | `(empty)` | no | jira_/jira_api.py | no | — |
| `SENTRY_API_TOKEN` | the Sentry api token | `(empty)` | yes | sentry_/sentry_api.py | no | — |
| `TELEGRAM_API_ID` | the Telegram api id | `(empty)` | yes | telegram_/telegram_ask.py | no | — |
| `TELEGRAM_API_HASH` | the Telegram api hash | `(empty)` | yes | telegram_/telegram_ask.py | no | — |
| `TELEGRAM_PHONE` | the Telegram account phone | `(empty)` | yes | telegram_/telegram_ask.py | no | — |
| `TELEGRAM_SESSION` | the Telegram session string | `(empty)` | yes | telegram_/telegram_ask.py | no | — |
| `TELEGRAM_BOT_TOKEN` | the Telegram bot token | `(empty)` | yes | telegram_/telegram_stars.py | no | — |
| `LANGUAGETOOL_URL` | the LanguageTool grammar server address | `http://localhost:8010` | no | text_/text_grammar.py | no | — |
| `DISPLAY` | the X display the desktop tools drive | `(empty)` | no | x11/x11.py | no | — |
| `XAUTHORITY` | the X authority file the desktop tools read | `(empty)` | no | x11/x11.py | no | — |
| `USER` | the current user name the desktop tools answer with | `(empty)` | no | x11/x11.py | no | — |
| `SHELL` | the login shell the session switch invokes | `(empty)` | no | claude_/session.py | no | — |
| `HOME` | the home directory (the OS variable expanduser resolves) | `(empty)` | no | (os) | no | — |
| `XDG_DATA_HOME` | the freedesktop data home; the plugin cache trash lives under its Trash folder | `~/.local/share` | no | (os) | no | — |
| `XDG_CACHE_HOME` | the freedesktop cache home; the machine-event cursor lives under its clacoto folder | `~/.cache` | no | (os) | no | — |
| `XDG_CONFIG_HOME` | the freedesktop config home; the installed user unit files live under its systemd/user folder | `~/.config` | no | (os) | no | — |
| `PATH` | the executable search path (the OS variable) | `(empty)` | no | (os) | no | — |
| `TMPDIR` | the temporary directory the stray-file hook blesses | `(empty)` | no | src/clacoto/hook_/claude_hook/ | no | — |
| `ANDROID_HOME` | the Android SDK home the emulator search reads | `(empty)` | no | adb_/adb_emu.py | no | — |
| `ANDROID_SDK_ROOT` | the Android SDK root the emulator search reads | `(empty)` | no | adb_/adb_emu.py | no | — |
| `PLAYWRIGHT_BROWSERS_PATH` | where the playwright browsers are installed | `(empty)` | no | web_/web_shot.py | no | — |
| `WIREPROXY_BIN` | the wireproxy binary the wireguard net tool runs | `(empty)` | no | net_/net_wireguard.py | no | — |
| `WHATSAPP_HOME` | the whatsapp data home | `~/.local/share/clacoto` | no | whatsapp | no | — |
| `WHATSAPP_DATA_DIR` | the whatsapp drafts directory | `~/.local/share/clacoto/whatsapp_drafts` | no | whatsapp | no | — |
| `HF_HUB_OFFLINE` | the huggingface hub offline switch the qdrant tests set | `(empty)` | no | qdrant | no | — |
| `HF_HUB_DISABLE_SYMLINKS_WARNING` | silence the huggingface symlinks warning | `(empty)` | no | qdrant | no | — |
| `HF_HOME` | the huggingface home; the test guard redirects it into the temporary home | `(empty)` | no | tests_/tests_model_guard.py | no | — |
| `HF_HUB_CACHE` | the huggingface hub model cache; the test guard redirects it into the temporary home | `(empty)` | no | tests_/tests_model_guard.py | no | — |
| `TRANSFORMERS_CACHE` | the transformers model cache; the test guard redirects it into the temporary home | `(empty)` | no | tests_/tests_model_guard.py | no | — |
| `TREE_SITTER_LANGUAGE_PACK_CACHE_DIR` | where the grammar pack keeps its parsers; tests read the ones already on the machine instead of downloading | `(empty)` | no | tests_/tests_isolation.py | no | — |
| `PYTEST_CURRENT_TEST` | the running pytest node id — the tools detect a test run by it | `(empty)` | no | tool_/tool_catalog.py | no | — |
| `CLACOTO_TESTS_NO_REAL_MODEL` | the test-session switch forbidding a real model load (1 — on); set by the isolation plugin, inherited by subprocesses, lifted by the clacoto_real_encoder marker | `(empty)` | no | tests_/tests_model_guard.py | no | — |
| `CLACOTO_TESTS_ALLOW_REAL_HOME` | the whole-run escape hatch of the live-HOME guard (1 — the audit hook records nothing, for a deliberate machine-facing run); the per-test allowance is the clacoto_real_env mark instead | `(empty)` | no | tests_/tests_live_home_guard.py | no | — |
| `CLACOTO_SERVICE_RUNTIME` | the runtime environment directory the live service rules read instead of ~/.claude/plugins/data/clacoto*/venvs/current | `(empty)` | no | release_rule_/release_rule_generation.py | no | — |
| `CLACOTO_SERVICE_UNIT_DIR` | the systemd user unit directory the live service rules read instead of ~/.config/systemd/user | `~/.config/systemd/user` | no | release_rule_/release_rule_generation.py | no | — |
| `LLM_*_API_URL` | per-role local server address (the role word stands for <SIZE>) | `(empty)` | no | ai_/ai_local.py | no | `[A-Za-z]+\d+_*` |
| `LLM_*_API_KEY` | per-role local server key | `(empty)` | yes | ai_/ai_local.py | no | — |
| `LLM_*_MODEL` | per-role served model name | `(empty)` | no | ai_/ai_local.py | no | — |
| `LLM_*_TIMEOUT` | per-role request timeout | `(empty)` | no | ai_/ai_local.py | no | — |
| `*_API_URL` | a model provider base url (the provider name uppercased) | `(empty)` | no | ai_/provider.py | no | — |
| `*_API_KEY` | a model provider key (the provider name uppercased) | `(empty)` | yes | ai_/provider.py | no | — |
| `MYSQL_*_HOST` | a named database profile host | `(empty)` | no | mysql_/mysql_query.py | no | — |
| `MYSQL_*_PORT` | a named database profile port | `(empty)` | no | mysql_/mysql_query.py | no | — |
| `MYSQL_*_USER` | a named database profile user | `(empty)` | no | mysql_/mysql_query.py | no | — |
| `MYSQL_*_PASSWORD` | a named database profile password | `(empty)` | yes | mysql_/mysql_query.py | no | — |
| `MYSQL_*_DATABASE` | a named database profile database | `(empty)` | no | mysql_/mysql_query.py | no | — |
| `MYSQL_*_SSL` | a named database profile ssl flag | `(empty)` | no | mysql_/mysql_query.py | no | — |
| `MYSQL_*_WIREGUARD` | a named database profile wireguard tunnel | `(empty)` | no | mysql_/mysql_query.py | no | — |
| `PROJECT_AI_*` | the legacy PROJECT_AI_* fallback of the CLACOTO_* names | `(empty)` | no | project/project.py | no | `CLACOTO_*` |
