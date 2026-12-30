"""The one registry of every environment variable the layer reads: name, purpose, default, secret, owner.

Search: environment variable registry, declared env vars, which env vars the layer reads,
env var purpose and default, is this env var a secret, the .clacoto/.env keys, env docs table,
repo-local env declaration file, .clacoto/env.json.
Documentation: config_env

Variables used to sprawl: `CLACOTO_*`, `LLM_*`, `DSH_*`, `CLAUDE_HOOK_*_PASS`, `TOOL_USAGE_*`,
`CLAUDE_CODE_SESSION_ID`, `BROWSER_TAB_CHROME_PROFILE` and many more were read in dozens of
modules with no single place that said what each one is for, what it falls back to, whether it
is a secret, and who owns it. This module is that place. Every variable the layer reads is
declared here once; the machine-file template (`config_local`), the lint rule that flags an
undeclared read (`code_lint`), and the docs table (`clacoto-tools/docs/reference/env_registry.md`) all answer from it,
so the three cannot drift.

Two kinds of entry live in `CONFIG_ENV_VARS`:

* an **exact** name — a variable read by a fixed name (`MYSQL_HOST`, `TOOL_USAGE_FILE`);
* a **family** — a name carrying `*`, an open set derived at run time (`LLM_*_API_URL` for the
  per-role local server, `*_API_KEY` for the model providers, `MYSQL_*_HOST` for named database
  profiles, `PROJECT_AI_*` for the legacy fallback). A family is matched with `fnmatch`.

**A deprecated entry says when it dies.** An old name kept as a fallback carries `replaces` (the
rename it answers for), `renamed_on` (the day the rename landed) and `remove_after` (the day the
fallback may go). The three fields stand together or not at all: the deprecated-alias registry
derives its env rows from them, so a rename declared here without its dates is a bridge with no
end, and the wall (the precheck `alias` stop, the `code_lint` `alias_use` stop) has nothing to
bite on. The dates are read nowhere else — `clacoto_alias` no longer keeps an env date map.

`local=True` marks the keys that belong in the per-project machine file `.clacoto/.env`;
`config_local` builds its template from exactly those entries, so the file a consumer sees is
unchanged. `secret=True` marks a credential: its generic default stays empty and no value is
ever printed. The defaults here are the generic ones the code itself falls back to — loopback
addresses and empties — never a real machine's value.

This module is stdlib-only on purpose: `config_local` imports it, and a consumer venv without
python-dotenv must still load the registry. The one callable default (`CLACOTO_NAME` — the
project folder name) is inlined here as `Path(root or cwd).name` — no import back into
`config_local`, so the registry's import edge stays one-way.

**Extensions contribute their own variables.** A graduated domain lives in an extension
plugin, and its tools read variables the base never names (`docs/rule/ecosystem.md`). An
extension declares them two ways:

* the standard entry-point group `clacoto_env` — one entry point resolving to a sequence
  of `ConfigEnvVar` records (or a callable returning one); a pip-installed plugin uses it;
* a repo-local declaration file when the plugin has no package metadata to plug in by —
  it is checked out by path, so it has no entry points to register. The lint passes the
  root it lints to `config_env_known`, which reads `.clacoto/env.json` at that root (a
  JSON list of `{name, purpose, default, secret, owner}` records, `*` families allowed;
  `clacoto.env.json` at the tree root is the fallback for a repo whose `.gitignore` closes
  off `.clacoto/` whole — the declaration must be committed, unlike the machine files).

`config_env_known` consults the base registry first, then the extension slices, so the
lint (`code_lint`, the precheck `env` check) knows an extension's variables when it lints
the extension's own repo — with **no extension name anywhere in the base**. Discovery is
failure-soft (a missing, broken or throwing declaration just declares nothing), cached
per process (the file route per root), and never feeds the docs page — the committed
table is the base registry alone, identical on a machine with or without an extension.
"""
import fnmatch
import importlib.metadata
import json
import os
import re
from pathlib import Path
from typing import Callable, NamedTuple, Union


class ConfigEnvVar(NamedTuple):
    """One environment variable as the whole layer sees it.

    name: the variable name; a `*` makes it a family (an open, run-time-derived set).
    purpose: one line saying what the variable is for.
    default: the generic value the code falls back to; a callable takes the project root.
    secret: a credential — empty generic default, never printed, never committed.
    owner: the file (package/module.py) or package that reads it (the place to ask about it).
    local: whether it belongs in the per-project machine file `.clacoto/.env`.
    replaces: the rename this entry registers — for a deprecated old-name entry, the new name
        that supersedes it; for a new family with a shape fallback, the old shape it answers for.
        The deprecated-alias registry (the core's `clacoto_alias`) derives its env rows from
        this field, so an env rename is registered here once, never copied.
    renamed_on: the YYYY-MM-DD the rename of `replaces` landed (git log -S the new name). It is
        set together with `replaces`, on the deprecated entry: a rename declared without a date
        is a rename nobody can tell how long the old name has been answering.
    remove_after: the YYYY-MM-DD past which the deprecated name may be removed — the deadline of
        the fallback this entry reads. Both env dates live here, so an env row is dated in the
        same place it is declared (`clacoto_alias` derives the row and copies both fields).
        A passed date is a wall: the precheck `alias` check and `code_lint` `alias_use` stop on
        it — the removal wave either cuts the fallback or pushes the date with a reason.
    """

    name: str
    purpose: str
    default: Union[str, Callable[[str], str]] = ''
    secret: bool = False
    owner: str = ''
    local: bool = False
    replaces: str = ''
    renamed_on: str = ''
    remove_after: str = ''


# The usage-journal console and marker names (owner `tool_/tool_usage.py`). These constants are
# the single source of the names: the registry entries below are built from them, and the core
# reader (`tool_.tool_usage`) and the tool-side pytest isolation plugin (`tests_.tests_isolation`)
# import them from here. The names belong to the env registry, so a tool never reaches into the
# core reader to learn them — the boundary rule (`code_deps`) stays satisfied.
TOOL_USAGE_SESSION_ENV = ('CLAUDE_CODE_SESSION_ID', 'DSH_SESSION_ID')
TOOL_USAGE_PROBE_ENV = 'CLACOTO_USAGE_PROBE'
TOOL_USAGE_SYNTHETIC_ENV = 'TOOL_USAGE_SYNTHETIC'
TOOL_USAGE_DSH_SHELL_ENV = 'DSH_SHELL'

# The OS test-sandbox marker name and the value naming the bwrap shape (owner
# `tests_/tests_sandbox.py`). These constants are the single source of the name and of the
# shape word: the registry entry below is built from them, and the writer, the isolation
# plugin and the readers who check Chrome's own sandbox on the marker (`web_/web_shot.py`)
# import them from here, never copy them.
TESTS_SANDBOX_MARKER_ENV = 'CLACOTO_TESTS_SANDBOX'
TESTS_SANDBOX_MARKER_BWRAP = 'bwrap'


# The registry. Exact names first (grouped by owner), then the open families. The nine
# `local=True` entries are the machine-file keys: their purpose is the comment the template
# writes, their default is the generic fallback, so `config_local` reproduces the file as before.
# Variables only a graduated extension reads are declared by the extension itself (the
# `clacoto_env` entry point or its repo file, `docs/rule/extension_declarations.md` §1) — not listed here.
CONFIG_ENV_VARS = (
    # --- the per-project machine file (.clacoto/.env), owned by config_.config_local ---
    ConfigEnvVar('CLACOTO_NAME',
                 'the label journals and tools answer with; default — the project folder name',
                 default=lambda root: _config_env_folder_name(root), owner='config_/config_local.py',
                 local=True),
    ConfigEnvVar('BROWSER_TAB_CHROME_PROFILE',
                 'the chrome profile folder browser tabs open; empty — the newest home `.*-chrome` '
                 'folder, else `~/.chrome`', owner='browser/browser_tab.py', local=True),
    ConfigEnvVar('LLM_LOCAL_BIN',
                 'the local model binary, an absolute path to the wrapper over the server; empty — '
                 'the newest machine-shaped wrapper in `~/.claude/bin`', owner='ai_/ai_local.py', local=True),
    ConfigEnvVar('LLM_MODEL',
                 'the served model name the local server knows; empty — the registry name as is',
                 owner='ai_/ai_local.py', local=True),
    ConfigEnvVar('LLM_LARGE_API_URL',
                 'the address of the large local model, with the /v1 tail — the local server port '
                 'by default; per-role keys keep the role word: LLM_<SIZE>_API_URL, '
                 'LLM_<SIZE>_API_KEY, LLM_<SIZE>_MODEL',
                 default='http://127.0.0.1:8000/v1', owner='ai_/ai_local.py', local=True),
    ConfigEnvVar('LLM_VISION_API_URL',
                 'the vision server address, with the /v1 tail — one card answers all roles '
                 '(clacoto-tools/docs/tool/ai_vision.md)', default='http://127.0.0.1:8000/v1',
                 owner='ai_/vision.py', local=True),
    ConfigEnvVar('LLM_VISION_API_URL_FALLBACK',
                 'the spare vision machine, asked when the first goes silent mid-story; empty — no spare',
                 owner='ai_/vision.py', local=True),
    ConfigEnvVar('LLM_RERANK_API_URL',
                 'the optional reranker service address of the universal client, with the /v1 '
                 'tail, a local llama-server on http://127.0.0.1:8080/v1 by default; empty — '
                 'the universal client stays off (search never calls it)',
                 owner='ai_/ai_llm_rerank.py', local=True),
    ConfigEnvVar('LLM_API_KEY',
                 'the one key of the local server, shared by all roles',
                 secret=True, owner='ai_/ai_local.py', local=True),

    # --- config / project layout ---
    ConfigEnvVar('CLACOTO_PROJECT_ROOT', 'explicit claim of the project root the machine file and '
                 'app layers resolve against', owner='config_/config_root.py'),
    ConfigEnvVar('CLACOTO_PATH_ROOT', 'explicit base checkout root the tools path layout and '
                 'installed tools use to find the base layer', owner='config_/config_root.py'),
    ConfigEnvVar('CLACOTO_ROOT', 'the explicit base checkout pointer the project layer reads',
                 owner='project/project_layer_template.py'),
    ConfigEnvVar('CLACOTO_LOCAL_ENV', 'explicit path override of the machine file itself',
                 owner='config_/config_local.py'),
    ConfigEnvVar('CLACOTO_PYTHON', 'the interpreter the project tools run on', owner='project/project_venv.py'),
    ConfigEnvVar('CLACOTO_PLUGIN_BIN', 'the plugin bin directory placed on PATH', owner='project/project_setup.py'),
    ConfigEnvVar('CLACOTO_HOME_LINK_ALLOW', 'allow the setup to link the layer into the home dir',
                 owner='project/project_setup.py'),
    ConfigEnvVar('CLACOTO_PRIVATE_WORDS_FILE', 'the denylist words file code_private reads',
                 owner='code_/code_private.py'),
    ConfigEnvVar('CLACOTO_COMMIT_TRAILER', 'the trailer a project requires on every departing commit',
                 owner='deploy_/deploy_precheck.py'),
    ConfigEnvVar(TOOL_USAGE_PROBE_ENV, 'mark a search as a probe so it stays out of usage statistics',
                 owner='tool_/tool_usage.py'),
    ConfigEnvVar('CLACOTO_ALIAS_WARN', 'let the deprecated-alias warning speak under pytest (a test that pins it)',
                 owner='clacoto/clacoto_alias.py'),
    ConfigEnvVar('PROJECT_AI_NAME', 'legacy name of CLACOTO_NAME, still read as a fallback',
                 owner='project/project_tools.py', replaces='CLACOTO_NAME', renamed_on='2026-12-10',
                 remove_after='2027-01-15'),
    ConfigEnvVar('PROJECT_SETUP_VENV_REBOOT', 'setup re-creates the venv even when it exists',
                 owner='project/project_setup.py'),
    ConfigEnvVar('VIRTUAL_ENV', 'the active virtual environment the project detects', owner='project/project.py'),
    ConfigEnvVar('PYTHONPATH', 'the module search path the project and plugin lay out', owner='project/project.py'),

    # --- the app .env settings (read through config_get, uppercased) ---
    ConfigEnvVar('DATA_DIR', 'the app data directory (config_get data_dir)', owner='logging_/logging_.py'),
    ConfigEnvVar('LOG_DIR', 'the log subdirectory under DATA_DIR (config_get log_dir)', owner='logging_/logging_.py'),
    ConfigEnvVar('LLM', 'the default model name of the ai framework (config_get llm)', owner='ai_/framework.py'),
    ConfigEnvVar('MCP_DIR', 'the mcp config subdirectory under DATA_DIR (config_get mcp_dir)', owner='mcp_/mcp_.py'),
    ConfigEnvVar('DEMO_MCP_KEY', 'the api key the mcp demo server accepts when set; unset — the demo runs anonymous',
                 secret=True, owner='mcp_/mcp_demo.py'),
    ConfigEnvVar('SQLITE3_DIR', 'the sqlite subdirectory under DATA_DIR (config_get sqlite3_dir)',
                 owner='ai_/ai_memory_short.py'),
    ConfigEnvVar('SQLLITE3_DIR', 'legacy name of SQLITE3_DIR, still read as a fallback',
                 owner='ai_/ai_memory_short.py', replaces='SQLITE3_DIR', renamed_on='2026-12-17',
                 remove_after='2027-02-15'),
    ConfigEnvVar('BASE_PATH', 'the base path the uvicorn panel mounts under', owner='uvicorn_/uvicorn_base.py'),
    ConfigEnvVar('BASE_URL', 'the base url the panel and tests answer at',
                 default='http://localhost:8000', owner='uvicorn_/uvicorn_panel.py'),
    ConfigEnvVar('ADMIN_USERNAME', 'the panel admin login', default='admin', owner='uvicorn_/uvicorn_panel.py'),
    ConfigEnvVar('ADMIN_PASSWORD', 'the panel admin password', default='change-me', secret=True,
                 owner='uvicorn_/uvicorn_panel.py'),

    # --- ai / model services ---
    ConfigEnvVar('AI_VISION_MODEL_NAME', 'the model the vision call uses when none is passed',
                 owner='ai_/vision.py'),
    ConfigEnvVar('LLM_FAKE_API_URL', 'the fake provider base url used by the thinking-ban tests',
                 owner='ai_/provider.py'),
    ConfigEnvVar('LLM_FAKE_API_KEY', 'the fake provider key (the literal substitute, not a credential)',
                 default='fake', owner='ai_/provider.py'),
    ConfigEnvVar('LLM_RERANK_API_KEY', 'the optional key of the universal reranker client', secret=True,
                 owner='ai_/ai_llm_rerank.py'),
    ConfigEnvVar('LLM_RERANK_TIMEOUT', 'the universal reranker client request timeout in seconds',
                 default='3.0', owner='ai_/ai_llm_rerank.py'),

    # --- browser ---
    ConfigEnvVar('BROWSER_URL', 'the browser service address', default='http://browser:8000',
                 owner='browser/browser_http.py'),
    ConfigEnvVar('BROWSER_API_TOKEN', 'the token the browser service asks for', secret=True,
                 owner='browser/browser_api.py'),
    ConfigEnvVar('BROWSER_SECRET_KEY', 'the key that encrypts stored browser secrets', secret=True,
                 owner='browser/browser_secret.py'),
    ConfigEnvVar('BROWSER_DOWNLOAD_DIR', 'where browser downloads land', default='/tmp/browser_download',
                 owner='browser/browser_file.py'),
    ConfigEnvVar('BROWSER_STATE_DIR', 'where browser storage state is kept', default='/tmp/browser_state',
                 owner='browser/browser_cookie.py'),
    ConfigEnvVar('BROWSER_POOL_HEADLESS', 'run the pooled browser headless', default='1', owner='browser/browser_pool.py'),
    ConfigEnvVar('BROWSER_SESSION_LIMIT', 'the most browser sessions the pool keeps', default='25',
                 owner='browser/browser_pool.py'),
    ConfigEnvVar('BROWSER_SESSION_IDLE_MIN', 'minutes an idle browser session lives', default='60',
                 owner='browser/browser_pool.py'),
    ConfigEnvVar('BROWSER_LOGIN_CHECK_CDP', 'the CDP address the login check attaches to',
                 default='http://127.0.0.1:9223', owner='browser/browser_login_check.py'),
    ConfigEnvVar('BROWSER_LOGIN_CHECK_MIN_SEC', 'seconds between login checks', default='3600',
                 owner='browser/browser_login_check.py'),
    ConfigEnvVar('BROWSER_LOGIN_CHECK_STATE', 'the login-check state file',
                 default='~/.cache/browser_login_check.json', owner='browser/browser_login_check.py'),

    # --- claude / session / hooks ---
    ConfigEnvVar(TOOL_USAGE_SESSION_ENV[0], 'the Claude Code console session id the usage journal records',
                 owner='tool_/tool_usage.py'),
    ConfigEnvVar(TOOL_USAGE_SESSION_ENV[1], 'the subagent console session id (the DSH counterpart)',
                 owner='tool_/tool_usage.py'),
    ConfigEnvVar(TOOL_USAGE_DSH_SHELL_ENV, 'mark the shell as a DSH subagent console', owner='tool_/tool_usage.py'),
    ConfigEnvVar('CLAUDE_CONFIG_DIR', 'the Claude config directory the plugin deploy reads', owner='deploy_/deploy_plugin.py'),
    ConfigEnvVar('CLAUDE_PLUGIN_DATA', 'the plugin data directory handed to hook processes',
                 owner='scripts/claude_plugin.py'),
    ConfigEnvVar('CLAUDE_PLUGIN_OPTION_PYTHON', 'the userConfig python the plugin runs tools on',
                 owner='project/project_setup.py'),
    ConfigEnvVar('CLACOTO_PLUGIN_PYTHON', 'deprecated interpreter env the plugin still reads',
                 owner='scripts/claude_plugin.py', replaces='CLAUDE_PLUGIN_OPTION_PYTHON',
                 renamed_on='2026-12-12', remove_after='2027-01-15'),
    ConfigEnvVar('PROJECT_AI_PYTHON', 'legacy interpreter env the plugin still reads',
                 owner='scripts/claude_plugin.py', replaces='CLAUDE_PLUGIN_OPTION_PYTHON',
                 renamed_on='2026-12-12', remove_after='2027-01-15'),
    ConfigEnvVar('CLAUDE_PLUGIN_OPTION_EVERYWHERE', 'the userConfig option: checkpoints on in all folders',
                 owner='scripts/claude_plugin.py'),
    ConfigEnvVar('CLACOTO_PLUGIN_EVERYWHERE', 'deprecated everywhere env the plugin still reads',
                 owner='scripts/claude_plugin.py', replaces='CLAUDE_PLUGIN_OPTION_EVERYWHERE',
                 renamed_on='2026-12-12', remove_after='2027-01-15'),
    ConfigEnvVar('CLAUDE_RECIPE_SHOW_COLOR', 'color the recipe-show hook output', default='1',
                 owner='src/clacoto/hook_/claude_hook.py'),
    ConfigEnvVar('CLAUDE_SESSION_TRANSCRIPT_HOMES', 'the home globs whose transcripts the session reads',
                 default='~/projects/*,/srv/www/*,~/*',
                 owner='claude_/session/claude_session_transcript.py'),
    ConfigEnvVar('CLAUDE_HOOK_SPOT_DIR', 'where the hook keeps its checkpoint spots', owner='src/clacoto/hook_/claude_hook/'),
    ConfigEnvVar('CLAUDE_GATE_SPOT_DIR', 'deprecated CLAUDE_HOOK_SPOT_DIR spelling, still read as a fallback',
                 owner='src/clacoto/hook_/claude_hook/', replaces='CLAUDE_HOOK_SPOT_DIR', renamed_on='2026-12-26',
                 remove_after='2027-06-15'),
    ConfigEnvVar('CLAUDE_HOOK_CODE_REVIEW_PASS', 'release valve: skip the code-review hook once',
                 owner='src/clacoto/hook_/claude_hook/'),
    ConfigEnvVar('CLAUDE_GATE_CODE_REVIEW_PASS', 'deprecated CLAUDE_HOOK_CODE_REVIEW_PASS spelling, still read as a fallback',
                 owner='src/clacoto/hook_/claude_hook/', replaces='CLAUDE_HOOK_CODE_REVIEW_PASS', renamed_on='2026-12-26',
                 remove_after='2027-06-15'),
    ConfigEnvVar('CLAUDE_HOOK_DEPLOY_PASS', 'release valve: skip the deploy hook once (env or a prefix on the deploy segment)',
                 owner='src/clacoto/hook_/claude_hook/'),
    ConfigEnvVar('CLAUDE_GATE_DEPLOY_PASS', 'deprecated CLAUDE_HOOK_DEPLOY_PASS spelling, still read as a fallback',
                 owner='src/clacoto/hook_/claude_hook/', replaces='CLAUDE_HOOK_DEPLOY_PASS', renamed_on='2026-12-26',
                 remove_after='2027-06-15'),
    ConfigEnvVar('CLAUDE_HOOK_FIND_FIRST_PASS', 'release valve: skip the find-first hook once (env or a Bash command prefix)',
                 owner='src/clacoto/hook_/claude_hook/'),
    ConfigEnvVar('CLAUDE_GATE_FIND_FIRST_PASS', 'deprecated CLAUDE_HOOK_FIND_FIRST_PASS spelling, still read as a fallback',
                 owner='src/clacoto/hook_/claude_hook/', replaces='CLAUDE_HOOK_FIND_FIRST_PASS', renamed_on='2026-12-26',
                 remove_after='2027-06-15'),
    ConfigEnvVar('CLAUDE_HOOK_TOOL_EXISTS_CHECK_PASS', 'release valve: skip the tool-exists hook once',
                 owner='src/clacoto/hook_/claude_hook/'),
    ConfigEnvVar('CLAUDE_GATE_TOOL_EXISTS_CHECK_PASS', 'deprecated CLAUDE_HOOK_TOOL_EXISTS_CHECK_PASS spelling, still read as a fallback',
                 owner='src/clacoto/hook_/claude_hook/', replaces='CLAUDE_HOOK_TOOL_EXISTS_CHECK_PASS', renamed_on='2026-12-26',
                 remove_after='2027-06-15'),
    ConfigEnvVar('CLAUDE_HOOK_TOOL_SHADOW_PASS', 'release valve: skip the tool-shadow hook once',
                 owner='src/clacoto/hook_/claude_hook/'),
    ConfigEnvVar('CLAUDE_GATE_TOOL_SHADOW_PASS', 'deprecated CLAUDE_HOOK_TOOL_SHADOW_PASS spelling, still read as a fallback',
                 owner='src/clacoto/hook_/claude_hook/', replaces='CLAUDE_HOOK_TOOL_SHADOW_PASS', renamed_on='2026-12-26',
                 remove_after='2027-06-15'),
    ConfigEnvVar('CLAUDE_HOOK_RETRO_OUT_PASS', 'release valve: skip the retro OUT hook once',
                 owner='src/clacoto/hook_/claude_hook/'),
    ConfigEnvVar('CLAUDE_GATE_RETRO_OUT_PASS', 'deprecated CLAUDE_HOOK_RETRO_OUT_PASS spelling, still read as a fallback',
                 owner='src/clacoto/hook_/claude_hook/', replaces='CLAUDE_HOOK_RETRO_OUT_PASS', renamed_on='2026-12-26',
                 remove_after='2027-06-15'),
    ConfigEnvVar('CLAUDE_HOOK_LOOP_PASS', 'release valve: skip the creation-hook ask once',
                 owner='src/clacoto/hook_/claude_hook/'),
    ConfigEnvVar('CLAUDE_GATE_LOOP_PASS', 'deprecated CLAUDE_HOOK_LOOP_PASS spelling, still read as a fallback',
                 owner='src/clacoto/hook_/claude_hook/', replaces='CLAUDE_HOOK_LOOP_PASS', renamed_on='2026-12-26',
                 remove_after='2027-06-15'),
    ConfigEnvVar('CLAUDE_HOOK_OUTCOME_PASS', 'release valve: skip the outcome hook once',
                 owner='src/clacoto/hook_/claude_hook/'),
    ConfigEnvVar('CLAUDE_GATE_OUTCOME_PASS', 'deprecated CLAUDE_HOOK_OUTCOME_PASS spelling, still read as a fallback',
                 owner='src/clacoto/hook_/claude_hook/', replaces='CLAUDE_HOOK_OUTCOME_PASS', renamed_on='2026-12-26',
                 remove_after='2027-06-15'),
    ConfigEnvVar('CLACOTO_RETRO_OUT', 'the retro contract the OUT hook put on a shell channel\'s '
                 'command environment; empty — no configured channel marked the call',
                 owner='clacoto/clacoto_retro.py'),
    ConfigEnvVar('CLACOTO_HOOK_TIMING', 'the hook dispatcher timing: unset — journal the '
                 'hook.timing events (default on), 0 — off, any other value — also print '
                 'the timing line on stderr',
                 owner='clacoto/clacoto_hook.py'),
    ConfigEnvVar('CLACOTO_HOOK_PLUGINS', 'the plugin roots whose hooks one launch per event asks, '
                 '`:` between them; empty — the switched-on plugins, `:` alone — none',
                 owner='clacoto/clacoto_hook_event.py'),
    ConfigEnvVar('CLACOTO_HOOK_HOST', 'the host that started the process: empty — `claude` (an '
                 'add-on must be switched on), any other host needs only an installed package',
                 owner='clacoto/clacoto_hook_event.py'),
    ConfigEnvVar('CLACOTO_HOOK_RECORD_CAP_MS',
                 'wall-time ceiling of one record check in ms, 0 — no ceiling: a record must '
                 'never delay the tool it watches', owner='clacoto/clacoto_hook.py'),
    ConfigEnvVar('CLACOTO_HOOK_CANCEL_FILE', 'where the dispatcher remembers the calls a '
                 'cancel-once hook already stopped; empty — the cache home',
                 owner='clacoto/clacoto_hook.py'),
    ConfigEnvVar('CLACOTO_TOOL_USAGE_DETACH', 'the tool_usage recording: 0 — record in process; '
                 'unset — a detached child writes the journal, the caller answers at once '
                 '(under pytest the recording always stays in process)',
                 owner='clacoto/tool_/tool_usage_bash.py'),
    ConfigEnvVar('CLACOTO_DEPLOY_VERDICT_CACHE_DIR', 'the deploy verdict cache directory '
                 '(verdicts keyed by repo, HEAD tree and check version)',
                 default='~/.cache/clacoto/deploy-gate',
                 owner='src/clacoto/hook_/claude_hook/claude_hook_deploy.py'),
    ConfigEnvVar('CLACOTO_DEPLOY_GATE_CACHE_DIR', 'deprecated CLACOTO_DEPLOY_VERDICT_CACHE_DIR spelling, '
                 'still read as a fallback',
                 default='~/.cache/clacoto/deploy-gate',
                 owner='src/clacoto/hook_/claude_hook/claude_hook_deploy.py',
                 replaces='CLACOTO_DEPLOY_VERDICT_CACHE_DIR', renamed_on='2026-12-26',
                 remove_after='2027-06-15'),
    ConfigEnvVar('CLACOTO_DEPLOY_ROOT', 'the root of the deploy workdirs: land roots, scratch '
                 'and retained sandboxes; unset — `/tmp/<user>` when `/tmp` is on disk, '
                 'else `/var/tmp/<user>` when `/tmp` is tmpfs',
                 default='', owner='deploy_/deploy_workdirs.py'),

    # --- the test sandbox (tests_/tests_sandbox.py) ---
    ConfigEnvVar(TESTS_SANDBOX_MARKER_ENV,
                 'set inside a sandboxed test run — the marker the isolation plugin reads and '
                 'does not re-exec again; the value names the shape (bwrap or the opt-out), and '
                 'the bwrap word also tells a Chrome argv builder to add --no-sandbox',
                 owner='tests_/tests_sandbox.py, web_/web_shot.py'),
    ConfigEnvVar('CLACOTO_TESTS_SANDBOX_OFF',
                 'run the test command without the OS sandbox — the wrapper opt-out; the '
                 'sandboxed run fails closed when bubblewrap is missing',
                 owner='tests_/tests_sandbox.py'),
    ConfigEnvVar('CLACOTO_TESTS_SANDBOX_REAL_HOME',
                 'the real home a sandboxed test run must not write to — a proof test reads it',
                 owner='tests_/tests_sandbox.py'),
    ConfigEnvVar('CLACOTO_TESTS_SANDBOX_KEEP',
                 'how many newest failed test-sandbox trees the retention sweep keeps (the keep '
                 'cap) — outranks the stored tests.sandbox_keep_failed; the settings page shows '
                 'and changes the setting, this variable shadows it while it stands',
                 default='3', owner='tests_/tests_sandbox.py'),
    ConfigEnvVar('CLACOTO_TESTS_SANDBOX_MAX_AGE_HOURS',
                 'the age in hours past which the retention sweep removes a failed test-sandbox '
                 'tree even inside the keep cap — outranks the stored '
                 'tests.sandbox_keep_max_age_hours',
                 default='24', owner='tests_/tests_sandbox.py'),

    # --- the test run's budget (tests_/tests_budget.py) ---
    ConfigEnvVar('CLACOTO_TESTS_FULL',
                 "choose the whole suite over the tests_budget selection — the wrapper's --full "
                 'as an env switch; a FULL run takes a full-suite slot and derives its -n',
                 owner='tests_/tests_budget.py'),
    ConfigEnvVar('CLACOTO_TESTS_BUDGET_OFF',
                 'switch the test-run budget plan off entirely (no selection, no slots, no worker '
                 'rewrite) — the escape hatch for measuring the machine',
                 owner='tests_/tests_budget.py'),
    ConfigEnvVar('CLACOTO_TESTS_WORKERS',
                 'workers of one full test run — outranks the stored tests.workers; named when '
                 'the command asks no -n and the ceiling when it does, still bounded by cores '
                 'and active full runs',
                 default='8', owner='tests_/tests_budget.py'),
    ConfigEnvVar('CLACOTO_TESTS_MEMORY_LIMIT_MB',
                 'the MemoryMax of one full test run, MiB — outranks the stored '
                 'tests.memory_limit_mb and a repository pyproject [tool.clacoto.tests] '
                 'memory_mib; the integrate default, the precheck headroom and the test '
                 'sandbox read it',
                 default='3072', owner='tests_/tests_budget.py'),
    ConfigEnvVar('CLACOTO_TESTS_DIST',
                 'the xdist --dist mode a full run gets when the command names none — outranks '
                 'the stored tests.dist',
                 default='worksteal', owner='tests_/tests_budget.py'),
    ConfigEnvVar('CLACOTO_TESTS_FAST_DEFAULT',
                 'whether an ordinary whole-suite pytest run takes the fast test lane (1 — '
                 'on; unset — the whole suite unless --fast is passed) — outranks the stored '
                 'tests.fast; --full still forces the whole suite',
                 default='0', owner='tests_/tests_budget.py'),
    ConfigEnvVar('CLACOTO_TESTS_PROOF_TIMEOUT_S',
                 'seconds one integration check command may run before it is stopped as a '
                 'timeout — outranks the stored tests.check_timeout_s',
                 default='3600', owner='deploy_/deploy_integrate.py'),
    ConfigEnvVar('CLACOTO_TESTS_LOG_KEEP',
                 'how many newest integration check logs one repository keeps — outranks the '
                 'stored tests.log_keep',
                 default='5', owner='deploy_/deploy_integrate.py'),
    ConfigEnvVar('CLACOTO_TESTS_SLOTS',
                 'how many concurrent FULL-suite test runs one machine allows (the slot cap) — '
                 'outranks the stored setting beside the slot locks; the Tests page shows and '
                 'changes the setting, this variable shadows it while it stands',
                 default='2', owner='tests_/tests_budget.py'),
    ConfigEnvVar('CLACOTO_TESTS_SLOT_DIR',
                 'where the full-suite slot locks live — one machine-wide pool the base sandbox '
                 'contends for, under the base run dir; the slots setting file lives beside them',
                 default='~/.cache/clacoto/runs/full-suite', owner='tests_/tests_budget.py'),
    ConfigEnvVar('CLACOTO_TESTS_SLOT_WAIT',
                 'the seconds a full-suite run spent waiting for a slot — the budget wrapper marks '
                 'the child, the isolation plugin reads it into the tests.run event',
                 owner='tests_/tests_budget.py, tests_/tests_isolation.py'),

    ConfigEnvVar('CLAUDE_HOOK_TEST_SANDBOX_PASS', 'release valve: skip the test-sandbox hook once (env or a command prefix)',
                 owner='src/clacoto/hook_/claude_hook/'),
    ConfigEnvVar('CLAUDE_GATE_TEST_SANDBOX_PASS', 'deprecated CLAUDE_HOOK_TEST_SANDBOX_PASS spelling, still read as a fallback',
                 owner='src/clacoto/hook_/claude_hook/', replaces='CLAUDE_HOOK_TEST_SANDBOX_PASS', renamed_on='2026-12-26',
                 remove_after='2027-06-15'),
    ConfigEnvVar('CLAUDE_HOOK_SHARED_TMP_PASS', 'release valve: skip the shared-temp-delete hook once (env or a command prefix)',
                 owner='src/clacoto/hook_/claude_hook/'),
    ConfigEnvVar('CLAUDE_GATE_SHARED_TMP_PASS', 'deprecated CLAUDE_HOOK_SHARED_TMP_PASS spelling, still read as a fallback',
                 owner='src/clacoto/hook_/claude_hook/', replaces='CLAUDE_HOOK_SHARED_TMP_PASS', renamed_on='2026-12-26',
                 remove_after='2027-06-15'),

    # --- tool search / usage / catalog ---
    ConfigEnvVar('TOOL_USAGE_FILE', 'the usage journal file the tools append to', owner='tool_/tool_usage.py'),
    ConfigEnvVar('TOOL_USAGE_OFF', 'switch the usage journal off', owner='tool_/tool_usage.py'),
    ConfigEnvVar(TOOL_USAGE_SYNTHETIC_ENV, 'mark a run as synthetic so it is not attributed to a person',
                 owner='tool_/tool_usage.py'),
    ConfigEnvVar('TOOL_USAGE_DECISIONS_PENDING', 'the pending tool-decisions file', owner='tool_/tool_usage_decisions.py'),
    ConfigEnvVar('TOOL_USAGE_DECISIONS_STATE', 'the tool-decisions state file', owner='tool_/tool_usage_decisions.py'),
    ConfigEnvVar('TOOL_CATALOG_CACHE', 'the tool-catalog cache file; empty or 0 — cache off', owner='tool_/tool_catalog.py'),
    ConfigEnvVar('TOOL_CATALOG_CACHE_DIR', 'the directory the tool-catalog cache file lives in', owner='tool_/tool_catalog.py'),
    ConfigEnvVar('TOOL_CATALOG_MEMO', 'switch the in-process catalog memo off; 0 — off', owner='tool_/tool_catalog.py'),
    ConfigEnvVar('TOOL_CATALOG_STATIC', 'the trees the catalog memo may remember, os.pathsep — separated',
                 owner='tool_/tool_catalog.py'),
    ConfigEnvVar('TOOL_FIND_ROOTS', 'extra roots the tool search walks', owner='tool_/tool_find.py'),
    ConfigEnvVar('TOOL_FIND_SEMANTIC', 'the semantic top-up block of the tool search', default='1',
                 owner='tool_/tool_find_semantic.py'),
    ConfigEnvVar('TOOL_SEMANTIC_SERVICE', 'the shared semantic encoder service: 0 — every consumer '
                 'encodes in-process; unset — on, one service per machine spawned on first need '
                 '(the base clacoto plugin owns the model)', default='1',
                 owner='tool_/tool_semantic_encoder.py'),
    ConfigEnvVar('TOOL_SEMANTIC_SERVICE_IDLE_MIN', 'idle minutes before the encoder service exits',
                 default='15', owner='tool_/tool_semantic_encoder.py'),
    ConfigEnvVar('TOOL_SEMANTIC_SERVICE_SOCK', 'the service unix socket path (tests, overrides)',
                 owner='tool_/tool_semantic_encoder.py'),
    ConfigEnvVar('TOOL_SEMANTIC_SERVICE_PY', 'the interpreter the encoder service spawns from; '
                 'empty — the first candidate with onnxruntime and tokenizers (the encoder own venv first)',
                 owner='tool_/tool_semantic_encoder.py'),
    ConfigEnvVar('TOOL_SEMANTIC_SERVICE_WAIT', 'seconds a spawned encoder service gets to answer; '
                 'empty — 2 (bounded wait, then lexical-only with a note)',
                 owner='tool_/tool_semantic_encoder.py'),
    ConfigEnvVar('TOOL_FIND_JOURNAL_FILE', 'the search-journal file', owner='tool_/tool_find_journal.py'),
    ConfigEnvVar('CLACOTO_PROJECTS_FILE', 'the machine registry of installed projects',
                 owner='project/project_registry.py'),
    ConfigEnvVar('TOOL_FIND_MEASURE_DEV', 'the blind-dev measure file of the search', default='~/.cache/tool-find/blind-dev.json',
                 owner='tool_/tool_find_semantic_measure.py'),
    ConfigEnvVar('TOOL_FIND_MEASURE_ROOT', 'the root the search measure runs over', owner='tool_/tool_find_semantic_measure.py'),
    ConfigEnvVar('TOOL_FIND_CACHE_DIR', 'override the find result-cache directory (tests, measurement)',
                 owner='tool_/tool_find_memory.py'),
    ConfigEnvVar('TOOL_FIND_MEMORY', 'the search-memory read side (0 — no learned block, no result cache)',
                 default='1', owner='tool_/tool_find_memory.py'),
    ConfigEnvVar('CLACOTO_MEMORY_SIMILARITY', 'the memory.similarity cosine floor: how close a '
                 'stored outcome must be to a new query to answer it by meaning (the shared '
                 'encoder); <= 0 — matching by meaning off; a non-number — the default',
                 default='0.70', owner='tool_/outcome/outcome_match.py'),
    ConfigEnvVar('CLACOTO_SEARCH_FOUND_MIN_PERCENT', 'the search.found_min_percent top-hit '
                 'confidence floor: from this percent of the perfect hit for the query a search '
                 'line reads found (the hook shows a check); below it the weak band offers '
                 'numbered choices and below the weak floor the search is not found; '
                 'a non-number — the default',
                 default='80.0', owner='tool_/tool_find_score.py'),
    ConfigEnvVar('CLACOTO_SEARCH_WEAK_MIN_PERCENT', 'the search.weak_min_percent weak-band '
                 'confidence floor: the lower edge of the yellow ? band below the found floor, '
                 'where the agent reranks the numbered choices; 0 — no weak band (everything '
                 'below found is a miss); a non-number — the default',
                 default='50.0', owner='tool_/tool_find_score.py'),
    ConfigEnvVar('CLACOTO_SEARCH_AMBIGUOUS_MARGIN', 'the search.ambiguous_margin lead ratio: '
                 'when the top hit is below this multiple of the runner-up weight the search is '
                 'ambiguous and the hook lists choices; a non-number — the default',
                 default='1.5', owner='tool_/tool_find_choices.py'),
    ConfigEnvVar('CLACOTO_SEARCH_CHOICES_K', 'the search.choices_k count: how many top '
                 'candidates the hook lists as numbered choices on a weak or ambiguous search; '
                 'a non-number — the default', default='3', owner='tool_/tool_find_choices.py'),
    ConfigEnvVar('CLACOTO_SEARCH_CHOICE_LINK_MINUTES', 'the search.choice_link_minutes window: '
                 'how many minutes after a choice closes as none_fit the same session stays '
                 'open for a later tool.run of an offered candidate; a non-number — the default',
                 default='15', owner='tool_/tool_find_choices.py'),
    ConfigEnvVar('CLACOTO_SEARCH_CHOICE_LINK_CALLS', 'the search.choice_link_calls window: how '
                 'many observed tool calls after a shown search stay inside its choice link '
                 'window; a non-number — the default', default='5',
                 owner='tool_/tool_find_choices.py'),
    ConfigEnvVar('CLACOTO_MEMORY_POOL_DIR', 'the machine pool of universal learned outcomes (an '
                 'outcome solved with layer tools, shareable across projects); empty — '
                 '~/.cache/clacoto/memory/universal', owner='tool_/outcome/outcome_match.py'),
    ConfigEnvVar('TOOL_MISSING_FILE', 'the missing-tools report file', owner='tool_/tool_missing.py'),
    ConfigEnvVar('TOOL_RECIPE', 'the recipe search block', default='1', owner='tool_/recipe.py'),
    ConfigEnvVar('TOOL_RECIPE_DIR', 'override the legacy .recipe folder read (tests); saved recipes '
                 'live in the project outcome store', owner='tool_/recipe.py'),
    ConfigEnvVar('TOOL_STATS_REPORTS_DIR', 'where tool-stats reports are written', owner='tool_/tool_stats.py'),
    ConfigEnvVar('TOOL_STATS_CHANGES_LEDGER', 'the tool lifetime dates ledger file (hash, born, '
                 'changed by module address); empty — ~/.cache/clacoto/stats-tool-dates.json',
                 owner='tool_/tool_stats_changes.py'),

    # --- the cached stats report's self-refresh (clacoto/clacoto_stats_cache.py) ---
    ConfigEnvVar('CLACOTO_STATS_REFRESH', 'the stats report self-refresh spawn: 0 — off '
                 '(the age check stays readable); unset — on, a stale report refreshes itself '
                 'in a detached low-priority child on the next prompt',
                 owner='clacoto/clacoto_stats_cache.py'),

    # --- the unified event journal (clacoto/clacoto_journal.py) ---
    ConfigEnvVar('CLACOTO_JOURNAL_DIR', 'the event journal directory', default='~/.cache/clacoto/journal',
                 owner='clacoto/clacoto_journal.py'),
    ConfigEnvVar('CLACOTO_JOURNAL_FILE', 'the live event journal segment file', owner='clacoto/clacoto_journal.py'),
    ConfigEnvVar('CLACOTO_JOURNAL_KEEP', 'rotated event journal segments to keep', default='40',
                 owner='clacoto/clacoto_journal.py'),
    ConfigEnvVar('CLACOTO_JOURNAL_MAX_BYTES', 'the live segment size that triggers rotation', default='8388608',
                 owner='clacoto/clacoto_journal.py'),
    ConfigEnvVar('CLACOTO_JOURNAL_DAYS', 'the age cap in days for rotated event journal segments', default='90',
                 owner='clacoto/clacoto_journal.py'),
    ConfigEnvVar('CLACOTO_JOURNAL_READ', 'the cut-over readers read the unified journal; 0 — legacy files only',
                 default='1', owner='clacoto/clacoto_journal.py'),
    ConfigEnvVar('CLACOTO_JOURNAL_STRICT', 'a record mismatch raises after the append; 1 — strict (tests)',
                 default='0', owner='clacoto/clacoto_journal.py'),

    # --- the one settings store (config_/config_setting.py) ---
    ConfigEnvVar('CLACOTO_SETTINGS_FILE', 'redirect the settings store file (a test points it at '
                 'a scratch file); empty — ~/.config/clacoto/settings.json',
                 default='~/.config/clacoto/settings.json', owner='config_/config_setting.py'),

    # --- the test suite's run event (tests_/tests_isolation.py) ---
    ConfigEnvVar('CLACOTO_TESTS_TRIGGER', 'who launched the pytest session for the tests.run event: '
                 'integrate / precheck / manual; unset — manual', default='manual',
                 owner='tests_/tests_isolation.py'),
    ConfigEnvVar('CLACOTO_TESTS_BENCH', 'run the bench-level tests inside a full run (1 — on); '
                 'unset — they skip out of the default run unless `-m clacoto_bench` asks',
                 owner='tests_/tests_isolation.py'),
    ConfigEnvVar('CLACOTO_TESTS_FAST', 'the run is a `code_deps_tests` selection — `deploy_integrate`'
                 ' fast test step or the sandbox budget plan (`tests_budget`) sets it (1 — on): the '
                 'tests.run/tests.memory events carry `fast: true`; unset — a plain run. Set only '
                 'when the selected paths reached the command, not on a FULL fallback',
                 default='', owner='tests_/tests_isolation.py'),

    # --- code analysis ---
    # (Variables owned by graduated domain tools are declared by the extension itself
    # through the `clacoto_env` entry-point group — see the extension slice below.)
    ConfigEnvVar('CODE_OVERENGINEERING_PHP_VENDOR', 'the php vendor dir the overengineering check reads',
                 owner='code_/code_overengineering_php.py'),

    # --- databases / services ---
    ConfigEnvVar('MYSQL_HOST', 'the project database host', default='mysql', owner='mysql_/mysql_.py'),
    ConfigEnvVar('MYSQL_PORT', 'the project database port', default='3306', owner='mysql_/mysql_.py'),
    ConfigEnvVar('MYSQL_PORT_HOST', 'the host-side port the test database maps to', owner='tests_/tests_db.py'),
    ConfigEnvVar('MYSQL_USER', 'the project database user', default='developer', owner='mysql_/mysql_.py'),
    ConfigEnvVar('MYSQL_PASSWORD', 'the project database password', default='password', secret=True, owner='mysql_/mysql_.py'),
    ConfigEnvVar('MYSQL_DATABASE', 'the project database name', default='project', owner='mysql_/mysql_.py'),
    ConfigEnvVar('MYSQL_LOG_QUERIES', 'log every query', default='1', owner='mysql_/mysql_.py'),
    ConfigEnvVar('MYSQL_LOG_POOL', 'log the connection pool', default='1', owner='mysql_/mysql_.py'),
    ConfigEnvVar('REDIS_URL', 'the redis address', default='redis://redis:6379', owner='redis_/redis_.py'),
    ConfigEnvVar('OPENSEARCH_STRATEGY', 'the opensearch index strategy', owner='opensearch_/opensearch_.py'),
    ConfigEnvVar('OPENSEARCH_INDEX_FMT', 'the opensearch index name format', owner='opensearch_/opensearch_logwatch.py'),
    ConfigEnvVar('OPENSEARCH_LOGWATCH_KNOWN', 'the known-issues file of the log watch', owner='opensearch_/opensearch_logwatch.py'),

    # --- third-party credentials / addresses ---
    ConfigEnvVar('CIRCLE_TOKEN', 'the CircleCI api token', secret=True, owner='circleci_/circleci_api.py'),
    ConfigEnvVar('CIRCLECI_BOARD_PREFIX', 'the board prefix the circleci board reads', default='gh/AcmeCorp/',
                 owner='circleci_/circleci_board.py'),
    ConfigEnvVar('CRONICLE_URL', 'the Cronicle server address', owner='cronicle_/cronicle_api.py'),
    ConfigEnvVar('CRONICLE_API_KEY', 'the Cronicle api key', secret=True, owner='cronicle_/cronicle_api.py'),
    ConfigEnvVar('GOOGLE_DRIVE_KEY', 'the google drive service-account key path', secret=True, owner='google_drive_'),
    ConfigEnvVar('JIRA_URL', 'the Jira base url', owner='jira_/jira_api.py'),
    ConfigEnvVar('JIRA_EMAIL', 'the Jira account email', owner='jira_/jira_api.py'),
    ConfigEnvVar('JIRA_API_TOKEN', 'the Jira api token', secret=True, owner='jira_/jira_api.py'),
    ConfigEnvVar('JIRA_KEY_ALIASES', 'the Jira custom-field key aliases', owner='jira_/jira_api.py'),
    ConfigEnvVar('JIRA_FORWARD_STATUSES', 'the Jira statuses a forward moves through', owner='jira_/jira_api.py'),
    ConfigEnvVar('SENTRY_API_TOKEN', 'the Sentry api token', secret=True, owner='sentry_/sentry_api.py'),
    ConfigEnvVar('TELEGRAM_API_ID', 'the Telegram api id', secret=True, owner='telegram_/telegram_ask.py'),
    ConfigEnvVar('TELEGRAM_API_HASH', 'the Telegram api hash', secret=True, owner='telegram_/telegram_ask.py'),
    ConfigEnvVar('TELEGRAM_PHONE', 'the Telegram account phone', secret=True, owner='telegram_/telegram_ask.py'),
    ConfigEnvVar('TELEGRAM_SESSION', 'the Telegram session string', secret=True, owner='telegram_/telegram_ask.py'),
    ConfigEnvVar('TELEGRAM_BOT_TOKEN', 'the Telegram bot token', secret=True, owner='telegram_/telegram_stars.py'),
    ConfigEnvVar('LANGUAGETOOL_URL', 'the LanguageTool grammar server address', default='http://localhost:8010',
                 owner='text_/text_grammar.py'),

    # --- desktop / android / net / whatsapp ---
    ConfigEnvVar('DISPLAY', 'the X display the desktop tools drive', owner='x11/x11.py'),
    ConfigEnvVar('XAUTHORITY', 'the X authority file the desktop tools read', owner='x11/x11.py'),
    ConfigEnvVar('USER', 'the current user name the desktop tools answer with', owner='x11/x11.py'),
    ConfigEnvVar('SHELL', 'the login shell the session switch invokes', owner='claude_/session.py'),
    ConfigEnvVar('HOME', 'the home directory (the OS variable expanduser resolves)', owner='(os)'),
    ConfigEnvVar('XDG_DATA_HOME', 'the freedesktop data home; the plugin cache trash lives '
                 'under its Trash folder', default='~/.local/share', owner='(os)'),
    ConfigEnvVar('XDG_CACHE_HOME', 'the freedesktop cache home; the machine-event cursor lives '
                 'under its clacoto folder', default='~/.cache', owner='(os)'),
    ConfigEnvVar('XDG_CONFIG_HOME', 'the freedesktop config home; the installed user unit files '
                 'live under its systemd/user folder', default='~/.config', owner='(os)'),
    ConfigEnvVar('PATH', 'the executable search path (the OS variable)', owner='(os)'),
    ConfigEnvVar('TMPDIR', 'the temporary directory (the OS variable)', owner='(os)'),
    ConfigEnvVar('ANDROID_HOME', 'the Android SDK home the emulator search reads', owner='adb_/adb_emu.py'),
    ConfigEnvVar('ANDROID_SDK_ROOT', 'the Android SDK root the emulator search reads', owner='adb_/adb_emu.py'),
    ConfigEnvVar('PLAYWRIGHT_BROWSERS_PATH', 'where the playwright browsers are installed', owner='web_/web_shot.py'),
    ConfigEnvVar('WIREPROXY_BIN', 'the wireproxy binary the wireguard net tool runs', owner='net_/net_wireguard.py'),
    ConfigEnvVar('WHATSAPP_HOME', 'the whatsapp data home', default='~/.local/share/clacoto', owner='whatsapp'),
    ConfigEnvVar('WHATSAPP_DATA_DIR', 'the whatsapp drafts directory', default='~/.local/share/clacoto/whatsapp_drafts',
                 owner='whatsapp'),
    ConfigEnvVar('HF_HUB_OFFLINE', 'the huggingface hub offline switch the qdrant tests set', owner='qdrant'),
    ConfigEnvVar('HF_HUB_DISABLE_SYMLINKS_WARNING', 'silence the huggingface symlinks warning', owner='qdrant'),
    ConfigEnvVar('HF_HOME', 'the huggingface home; the test guard redirects it into the temporary home',
                 owner='tests_/tests_model_guard.py'),
    ConfigEnvVar('HF_HUB_CACHE', 'the huggingface hub model cache; the test guard redirects it into the temporary home',
                 owner='tests_/tests_model_guard.py'),
    ConfigEnvVar('TRANSFORMERS_CACHE', 'the transformers model cache; the test guard redirects it into the temporary home',
                 owner='tests_/tests_model_guard.py'),
    ConfigEnvVar('TREE_SITTER_LANGUAGE_PACK_CACHE_DIR', 'where the grammar pack keeps its parsers; tests read the '
                 'ones already on the machine instead of downloading', owner='tests_/tests_isolation.py'),
    ConfigEnvVar('PYTEST_CURRENT_TEST', 'the running pytest node id — the tools detect a test run by it',
                 owner='tool_/tool_catalog.py'),
    ConfigEnvVar('CLACOTO_TESTS_NO_REAL_MODEL', 'the test-session switch forbidding a real model load (1 — on); '
                 'set by the isolation plugin, inherited by subprocesses, lifted by the clacoto_real_encoder marker',
                 owner='tests_/tests_model_guard.py'),
    ConfigEnvVar('CLACOTO_TESTS_ALLOW_REAL_HOME', 'the whole-run escape hatch of the live-HOME guard '
                 '(1 — the audit hook records nothing, for a deliberate machine-facing run); '
                 'the per-test allowance is the clacoto_real_env mark instead',
                 owner='tests_/tests_live_home_guard.py'),

    # --- service record live rules ---
    ConfigEnvVar('CLACOTO_SERVICE_RUNTIME', 'the runtime environment directory the live service '
                 'rules read instead of ~/.claude/plugins/data/clacoto*/venvs/current',
                 owner='release_rule_/release_rule_generation.py'),
    ConfigEnvVar('CLACOTO_SERVICE_UNIT_DIR', 'the systemd user unit directory the live service '
                 'rules read instead of ~/.config/systemd/user',
                 default='~/.config/systemd/user', owner='release_rule_/release_rule_generation.py'),

    # --- open families: a name with `*` is matched with fnmatch, a run-time-derived set ---
    ConfigEnvVar('LLM_*_API_URL', 'per-role local server address (the role word stands for <SIZE>)',
                 owner='ai_/ai_local.py', replaces=r'[A-Za-z]+\d+_*', renamed_on='2026-12-15',
                 remove_after='2027-03-15'),
    ConfigEnvVar('LLM_*_API_KEY', 'per-role local server key', secret=True, owner='ai_/ai_local.py'),
    ConfigEnvVar('LLM_*_MODEL', 'per-role served model name', owner='ai_/ai_local.py'),
    ConfigEnvVar('LLM_*_TIMEOUT', 'per-role request timeout', owner='ai_/ai_local.py'),
    ConfigEnvVar('*_API_URL', 'a model provider base url (the provider name uppercased)', owner='ai_/provider.py'),
    ConfigEnvVar('*_API_KEY', 'a model provider key (the provider name uppercased)', secret=True, owner='ai_/provider.py'),
    ConfigEnvVar('MYSQL_*_HOST', 'a named database profile host', owner='mysql_/mysql_query.py'),
    ConfigEnvVar('MYSQL_*_PORT', 'a named database profile port', owner='mysql_/mysql_query.py'),
    ConfigEnvVar('MYSQL_*_USER', 'a named database profile user', owner='mysql_/mysql_query.py'),
    ConfigEnvVar('MYSQL_*_PASSWORD', 'a named database profile password', secret=True, owner='mysql_/mysql_query.py'),
    ConfigEnvVar('MYSQL_*_DATABASE', 'a named database profile database', owner='mysql_/mysql_query.py'),
    ConfigEnvVar('MYSQL_*_SSL', 'a named database profile ssl flag', owner='mysql_/mysql_query.py'),
    ConfigEnvVar('MYSQL_*_WIREGUARD', 'a named database profile wireguard tunnel', owner='mysql_/mysql_query.py'),
    ConfigEnvVar('PROJECT_AI_*', 'the legacy PROJECT_AI_* fallback of the CLACOTO_* names', owner='project/project.py',
                 replaces='CLACOTO_*', renamed_on='2026-12-10', remove_after='2027-01-15'),
)

# Exact names only — the families (a `*` in the name) are matched separately by fnmatch.
CONFIG_ENV_BY_NAME = {var.name: var for var in CONFIG_ENV_VARS if '*' not in var.name}
CONFIG_ENV_FAMILIES = tuple(var for var in CONFIG_ENV_VARS if '*' in var.name)

# The declared names a shell carries on its own — the operating system, the machine's tools,
# the interpreter's plumbing, the console and the layer's own switches — as opposed to what a
# project's settings inject (`config_env_injected`). A run that hides the launching project
# keeps every name here: `PATH` of a stranger would break every child command, and the
# console's markers belong to the isolation of the session, not to a project's identity.
CONFIG_ENV_MACHINE_CARRIED = (
    # the operating system and the login session;
    'PATH', 'HOME', 'SHELL', 'USER', 'TMPDIR', 'DISPLAY', 'XAUTHORITY',
    # the interpreter and the test runner;
    'PYTHONPATH', 'PYTHONHOME', 'VIRTUAL_ENV', 'PYTEST_CURRENT_TEST',
    # the machine's tool roots — installed once, not per project;
    'ANDROID_HOME', 'ANDROID_SDK_ROOT', 'PLAYWRIGHT_BROWSERS_PATH', 'WIREPROXY_BIN',
    'WHATSAPP_HOME', 'WHATSAPP_DATA_DIR', 'HF_HUB_OFFLINE', 'HF_HUB_DISABLE_SYMLINKS_WARNING',
    'PROJECT_SETUP_VENV_REBOOT', 'CODE_OVERENGINEERING_PHP_VENDOR',
    # the console and its hooks, the layer's own switches — dropped by the session isolation,
    # by their own law, not as a project's settings;
    'CLAUDE_CODE_SESSION_ID', 'DSH_SESSION_ID', 'DSH_SHELL', 'CLAUDE_CONFIG_DIR',
    'CLAUDE_PLUGIN_ROOT', 'CLAUDE_PLUGIN_DATA', 'CLAUDE_PLUGIN_OPTION_PYTHON',
    'CLAUDE_PLUGIN_OPTION_EVERYWHERE',
    'CLAUDE_RECIPE_SHOW_COLOR', 'CLAUDE_SESSION_TRANSCRIPT_HOMES',
    'CLAUDE_HOOK_SPOT_DIR', 'CLAUDE_HOOK_CODE_REVIEW_PASS', 'CLAUDE_HOOK_DEPLOY_PASS',
    'CLAUDE_HOOK_FIND_FIRST_PASS',
    'CLAUDE_HOOK_TOOL_EXISTS_CHECK_PASS', 'CLAUDE_HOOK_TOOL_SHADOW_PASS',
    'CLAUDE_HOOK_RETRO_OUT_PASS', 'CLAUDE_HOOK_LOOP_PASS', 'CLAUDE_HOOK_OUTCOME_PASS',
    'CLAUDE_HOOK_TEST_SANDBOX_PASS', 'CLAUDE_HOOK_SHARED_TMP_PASS',
    'CLAUDE_GATE_SPOT_DIR', 'CLAUDE_GATE_CODE_REVIEW_PASS', 'CLAUDE_GATE_DEPLOY_PASS',
    'CLAUDE_GATE_FIND_FIRST_PASS',
    'CLAUDE_GATE_TOOL_EXISTS_CHECK_PASS', 'CLAUDE_GATE_TOOL_SHADOW_PASS',
    'CLAUDE_GATE_RETRO_OUT_PASS', 'CLAUDE_GATE_LOOP_PASS', 'CLAUDE_GATE_OUTCOME_PASS',
    'CLAUDE_GATE_TEST_SANDBOX_PASS', 'CLAUDE_GATE_SHARED_TMP_PASS',
    'CLACOTO_TESTS_SANDBOX', 'CLACOTO_TESTS_SANDBOX_OFF', 'CLACOTO_TESTS_SANDBOX_REAL_HOME',
    'CLACOTO_TESTS_FULL', 'CLACOTO_TESTS_BUDGET_OFF', 'CLACOTO_TESTS_SLOTS',
    'CLACOTO_TESTS_WORKERS', 'CLACOTO_TESTS_MEMORY_LIMIT_MB', 'CLACOTO_TESTS_DIST',
    'CLACOTO_TESTS_FAST_DEFAULT', 'CLACOTO_TESTS_PROOF_TIMEOUT_S', 'CLACOTO_TESTS_LOG_KEEP',
    'CLACOTO_TESTS_SLOT_DIR', 'CLACOTO_TESTS_ALLOW_REAL_HOME',
    'TOOL_USAGE_FILE', 'TOOL_USAGE_OFF', 'TOOL_USAGE_SYNTHETIC', 'TOOL_USAGE_DECISIONS_PENDING',
    'TOOL_USAGE_DECISIONS_STATE', 'TOOL_CATALOG_CACHE', 'TOOL_CATALOG_CACHE_DIR',
    'TOOL_CATALOG_MEMO', 'TOOL_CATALOG_STATIC',
    'TOOL_FIND_ROOTS', 'TOOL_FIND_SEMANTIC', 'TOOL_FIND_JOURNAL_FILE',
    'TOOL_SEMANTIC_SERVICE', 'TOOL_SEMANTIC_SERVICE_IDLE_MIN', 'TOOL_SEMANTIC_SERVICE_SOCK',
    'TOOL_SEMANTIC_SERVICE_PY', 'TOOL_SEMANTIC_SERVICE_WAIT',
    'TOOL_FIND_MEASURE_DEV', 'TOOL_FIND_MEASURE_ROOT', 'TOOL_FIND_CACHE_DIR', 'TOOL_FIND_MEMORY',
    'CLACOTO_MEMORY_SIMILARITY', 'CLACOTO_MEMORY_POOL_DIR',
    'TOOL_MISSING_FILE', 'TOOL_RECIPE', 'TOOL_RECIPE_DIR',
    'TOOL_STATS_REPORTS_DIR', 'TOOL_STATS_CHANGES_LEDGER')

# The entry-point group through which an extension declares its own environment variables
# (docs/rule/ecosystem.md): an entry point resolves to a sequence of ConfigEnvVar records, or to
# a callable returning one. Like `clacoto.extensions`, the base names the group, never an
# extension. A declared name is an exact name or a family, the same two kinds as here.
CONFIG_ENV_EXTENSION_GROUP = 'clacoto_env'

# The repo-local declaration file for an extension that plugs in by path and so has no
# entry points to register (docs/rule/extension_declarations.md` §1). The lint passes the root it lints;
# the lookup starts there and walks up to the repository boundary. `.clacoto/env.json` is
# the documented home; `clacoto.env.json` at the tree root is the fallback for a repo
# whose `.gitignore` closes off `.clacoto/` whole — the setup guards ignore exactly
# `.clacoto/.env` and `.clacoto/dsh.json`, so the plain name commits; the folder-wide line
# needs `!.clacoto/`, `.clacoto/*`, `!.clacoto/env.json` (in that order) to allow it.
CONFIG_ENV_DECL_FILES = ('.clacoto/env.json', 'clacoto.env.json')

# A variable name the shape of which the registry accepts: UPPER words, digits, and a
# `*` family marker; anything else (spaces, lowercase, paths) is a broken record.
_CONFIG_ENV_NAME_SHAPE = re.compile(r'[A-Z0-9_*]+')

# The per-process discovery cache: entry-point scanning reads every distribution's
# metadata, and the lint calls `config_env_known` per env read. The reset hook exists for
# tests that swap the entry-point backend.
_EXTENSION_VARS: Union[tuple, None] = None

# The per-root cache of the repo declaration file: the lint walks the same tree per env
# read, and one read of one small json per root is all the tree ever deserves.
_REPO_VARS: dict = {}


def config_env_known(name: str, root: str = '') -> bool:
    """Whether a variable name is declared: base exact, base family, extension slices.

    Search: is this env var declared, env registry lookup, does the registry know this variable.

    Args:
        name: the variable name; case does not matter.
        root: the tree the lint is checking (file or directory). Given, a repo declaration
            file found at or above it (`CONFIG_ENV_DECL_FILES`) joins the known set — the
            route of a path-plugged extension without entry points (docs/rule/extension_declarations.md` §1).
            Empty — the base registry and the installed entry points only.
    """
    name = name.upper()
    if name in CONFIG_ENV_BY_NAME:
        return True
    if any(fnmatch.fnmatchcase(name, family.name) for family in CONFIG_ENV_FAMILIES):
        return True
    if any(name == var.name or ('*' in var.name and fnmatch.fnmatchcase(name, var.name))
           for var in config_env_extension_vars()):
        return True
    return any(name == var.name or ('*' in var.name and fnmatch.fnmatchcase(name, var.name))
               for var in config_env_repo_vars(root))


def config_env_injected(env=None, root: str = '') -> tuple:
    """The names of `env` that are the launching project's settings — what it injects into children.

    Search: env vars a project injects, caller project environment, drop registry vars from env

    A project runner puts its settings — the project label, the service addresses and keys —
    into the environment of every command it launches. A run of the layer's own checks or test
    suite must answer from the tree under test, not from whichever project launched it: these
    are the names such a run drops. The set is the registry's (`config_env_known`: exact names,
    families, extension and repo declarations) minus `CONFIG_ENV_MACHINE_CARRIED` — the machine
    and console plumbing that travels with a shell, not with a project.

    Args:
        env: the environment to read; empty — `os.environ`.
        root: the tree whose repo declaration file also counts (see `config_env_known`).

    Returns:
        tuple: the project setting names present in the environment, sorted.
    """
    return tuple(sorted(key for key in (os.environ if env is None else env)
                        if config_env_known(key, root) and key not in CONFIG_ENV_MACHINE_CARRIED))


def config_env_repo_vars(root: str) -> tuple:
    """The variables declared by the repo the root belongs to, via its declaration file.

    Search: repo env declaration file, .clacoto/env.json, env vars of a path-plugged extension.

    Args:
        root: a file or directory inside the repository being linted; empty — nothing.

    Returns:
        tuple[ConfigEnvVar]: normalized records in file order, deduplicated by name (the
        first declaration of a name wins; a name the base already declares is dropped — the
        base registry shadows). The lookup walks from the root up to the repository
        boundary (a folder holding `.git`), checking `CONFIG_ENV_DECL_FILES` at each step;
        the first file found is the declaration. Failure-soft: a missing, unreadable or
        malformed file declares nothing and never raises. Cached per root —
        `_config_env_repo_reset()` clears the cache.
    """
    if not root:
        return ()
    start = Path(root)
    start = start if start.is_dir() else start.parent
    key = str(start)
    if key not in _REPO_VARS:
        _REPO_VARS[key] = _config_env_repo_discover(start)
    return _REPO_VARS[key]


def config_env_extension_vars() -> tuple:
    """The variables declared by installed extensions, via the `clacoto_env` entry points.

    Search: extension env vars, declared variables of an installed plugin, lint env of an extension.

    Returns:
        tuple[ConfigEnvVar]: normalized records in discovery order, deduplicated by name
        (the first declaration of a name wins; a name the base already declares is kept
        once). Failure-soft: a missing, broken or throwing entry point declares nothing and
        never raises. Cached per process — `_config_env_extension_reset()` clears the cache.
    """
    global _EXTENSION_VARS
    if _EXTENSION_VARS is None:
        _EXTENSION_VARS = _config_env_extension_discover()
    return _EXTENSION_VARS


def config_env_names() -> tuple:
    """Every exact variable name the registry declares (families excluded), in registry order.

    Search: list declared env vars, all env var names, the env registry names.
    """
    return tuple(CONFIG_ENV_BY_NAME)


def config_env_local() -> tuple:
    """The entries marked for the per-project machine file `.clacoto/.env`, in registry order.

    Search: the .clacoto/.env keys, machine file entries, which env vars go in the local env file.
    """
    return tuple(var for var in CONFIG_ENV_VARS if var.local and '*' not in var.name)


def config_env_table() -> str:
    """The docs table: one row per entry — name, purpose, default, secret, owner, local, replaces.

    Search: env registry table, the env var docs table, generate the env docs rows.

    A callable default renders as `(project folder name)`; an empty default as `(empty)`.
    No real value is ever read or printed — the table is built from the registry alone.
    The `Replaces` column shows the rename the entry registers (`ConfigEnvVar.replaces`): the
    new name a deprecated old-name entry answers to, or the old shape a new family answers for.
    """
    lines = ['| Name | Purpose | Default | Secret | Owner | In `.clacoto/.env` | Replaces |',
             '|------|---------|---------|--------|-------|--------------------|----------|']
    for var in CONFIG_ENV_VARS:
        if callable(var.default):
            default = '(project folder name)'
        else:
            default = var.default or '(empty)'
        default = default.replace('|', '\\|')
        purpose = var.purpose.replace('|', '\\|')
        replaces = f'`{var.replaces}`' if var.replaces else '—'
        lines.append(f'| `{var.name}` | {purpose} | `{default}` | '
                     f'{"yes" if var.secret else "no"} | {var.owner} | '
                     f'{"yes" if var.local else "no"} | {replaces} |')
    return '\n'.join(lines)


def config_env_page() -> str:
    """The whole docs page `clacoto-tools/docs/reference/env_registry.md`: a header, the table, and the family note.

    Search: generate the env registry docs, the env var docs page, clacoto-tools/docs/reference/env_registry.md content.
    """
    exact = sum(1 for var in CONFIG_ENV_VARS if '*' not in var.name)
    families = len(CONFIG_ENV_FAMILIES)
    head = (
        '# Environment variable registry — every name, its default and its owner\n\n'
        '> Generated from `clacoto/config_/config_env.py` — do not edit by hand.\n'
        '> Regenerate with `python -m clacoto_tools.config_.config_env --docs`; the precheck\n'
        '> `env` drift check holds the page to the registry.\n\n'
        'Search: environment variable registry, which env names the layer declares, '
        'env default value and owner, open family of env names\n\n'
        '## 1. What this page is\n\n'
        f'The layer declares {exact} exact variables and {families} open families.\n'
        'A `*` in a name is a family: an open set derived at run time, matched with `fnmatch`.\n'
        '`In .clacoto/.env` marks the keys the per-project machine file carries; secrets keep an\n'
        'empty default and are never printed. Defaults are the generic fallbacks, never a real value.\n\n'
        '## 2. The columns\n\n'
        'A `Replaces` entry is a deprecated name kept as a fallback, or a family that answers for an\n'
        'old shape; its dates ride on the same entry (`renamed_on`, `remove_after`) and the dated\n'
        'view of them is `docs/reference/alias_registry.md`, the page of every deprecated name the layer\n'
        'still answers to. A passed date is a wall: the precheck `alias` stop, the `code_lint`\n'
        '`alias_use` stop.\n\n'
        'An extension declares its own variables through the `clacoto_env` entry-point group\n'
        'or, when it plugs in by path and has no package metadata, through a committed\n'
        '`.clacoto/env.json` at its repo root; the lint knows them at run time, but they are\n'
        'not listed here — this page is the base registry alone, identical with or without an\n'
        'extension installed (`docs/rule/ecosystem.md`).\n\n'
        '## 3. The registry\n\n'
    )
    return head + config_env_table() + '\n'


def config_env_page_drift(path: str) -> list:
    """Findings where the committed docs page differs from the registry-generated one.

    Search: env docs drift, is the env registry page in sync, check clacoto-tools/docs/reference/env_registry.md against the registry.

    Args:
        path: the docs page to check (`clacoto-tools/docs/reference/env_registry.md`).

    Returns:
        A list of one finding dict when the page is missing or differs, else empty.
    """
    spot = Path(path)
    want = config_env_page()
    if not spot.is_file():
        return [{'where': str(spot), 'what': 'the env registry docs page is missing'}]
    if spot.read_text(encoding='utf-8') != want:
        return [{'where': str(spot), 'what': 'the env registry docs page drifted from config_env — '
                                            'regenerate with `python -m clacoto_tools.config_.config_env --docs`'}]
    return []


def _config_env_extension_discover() -> tuple:
    """Load and normalize every `clacoto_env` entry point; a broken one declares nothing."""
    try:
        points = importlib.metadata.entry_points(group=CONFIG_ENV_EXTENSION_GROUP)
    except Exception:  # noqa: BLE001 — no metadata backend / broken install: base-only registry
        return ()
    out, seen = [], set(CONFIG_ENV_BY_NAME)
    for point in points:
        for record in _config_env_extension_records(point):
            var = _config_env_normalize(record)
            if var is None or var.name in seen:
                continue
            seen.add(var.name)
            out.append(var)
    return tuple(out)


def _config_env_extension_records(point) -> tuple:
    """One entry point's declared records: a sequence of records, or a single record."""
    try:
        obj = point.load()
        obj = obj() if callable(obj) else obj
    except Exception:  # noqa: BLE001 — a broken extension declares nothing, never a crash
        return ()
    if isinstance(obj, dict) or hasattr(obj, '_asdict'):
        return (obj,)                             # a single record, not a sequence of fields
    if isinstance(obj, (list, tuple)):
        if obj and all(_config_env_is_record(one) for one in obj):
            return tuple(obj)                     # a declared sequence of records
        return (obj,)                             # a bare field tuple — one record
    return ()


def _config_env_is_record(rec) -> bool:
    """Whether one object is a record (not a bare field of a record)."""
    if isinstance(rec, dict) or hasattr(rec, '_asdict'):
        return True
    return isinstance(rec, (tuple, list)) and bool(rec) and isinstance(rec[0], str)


def _config_env_normalize(record) -> Union[ConfigEnvVar, None]:
    """One declared record to a `ConfigEnvVar`; a wrong shape or name is dropped."""
    if isinstance(record, dict):
        fields = record
    elif isinstance(record, (tuple, list)) and record and isinstance(record[0], str):
        fields = dict(zip(ConfigEnvVar._fields, record))
    else:
        return None
    name = str(fields.get('name') or '').upper()
    if not _CONFIG_ENV_NAME_SHAPE.fullmatch(name):
        return None
    default = fields.get('default', '')
    if default is None:
        default = ''                              # an explicit json null means "no default"
    elif not callable(default) and not isinstance(default, str):
        default = str(default)
    return ConfigEnvVar(name, str(fields.get('purpose') or ''), default,
                        bool(fields.get('secret', False)),
                        str(fields.get('owner') or ''), bool(fields.get('local', False)))


def _config_env_extension_reset() -> None:
    """Drop the per-process extension cache (tests swapping the entry-point backend)."""
    global _EXTENSION_VARS
    _EXTENSION_VARS = None


def _config_env_repo_discover(start: Path) -> tuple:
    """The repo file at or above the starting folder; the first candidate found declares.

    The walk stops at the project root — the nearest `.clacoto/` or plugin manifest up to
    the git root, else the git root — so a stray file in a parent of the checkout never
    declares this repo and a plugin package keeps its own declarations.
    """
    from clacoto_tools.config_.config_root import config_root_project  # noqa: PLC0415
    try:
        stop = config_root_project(start)['project_root']
    except Exception:                    # noqa: BLE001 — a failed root probe keeps the git boundary
        stop = None
    folder = start
    while True:
        for rel in CONFIG_ENV_DECL_FILES:
            spot = folder / rel
            if spot.is_file():
                return _config_env_repo_records(spot)
        if ((stop is not None and folder == stop) or (folder / '.git').exists()
                or folder.parent == folder):
            return ()
        folder = folder.parent


def _config_env_repo_records(spot: Path) -> tuple:
    """One declaration file to records: a json list (or `{"vars": [...]}`); bad rows drop."""
    try:
        data = json.loads(spot.read_text(encoding='utf-8'))
    except (OSError, ValueError):      # unreadable or broken json: the file declares nothing
        return ()
    if isinstance(data, dict):
        data = data.get('vars', [])
    if not isinstance(data, list):
        return ()
    out, seen = [], set(CONFIG_ENV_BY_NAME)
    for record in data:
        var = _config_env_normalize(record)
        if var is None or var.name in seen:
            continue
        seen.add(var.name)
        out.append(var)
    return tuple(out)


def _config_env_repo_reset() -> None:
    """Drop the per-root declaration cache (tests over synthetic repos)."""
    _REPO_VARS.clear()


def _config_env_folder_name(root: str) -> str:
    """The CLACOTO_NAME generic default — the project folder name, inlined.

    The registry stays stdlib-only at load (config_local imports this module, so the registry
    must not import it back): the folder-name default is the one-liner `Path(root or cwd).name`
    itself — the root given, or the folder we stand in when the root is empty. It answers the
    same as `config_local.config_local_folder_name`, which keeps its own module-level import of
    this registry.
    """
    return Path(root or os.getcwd()).name


def _main(argv=None) -> int:
    """CLI: print the docs page, list names, or check a committed page for drift."""
    import argparse
    import sys

    ap = argparse.ArgumentParser(prog='config_env', description='The environment variable registry.')
    ap.add_argument('--docs', action='store_true', help='print the generated docs page')
    ap.add_argument('--names', action='store_true', help='print every exact variable name')
    ap.add_argument('--extensions', action='store_true',
                    help='print the variables declared by installed extensions')
    ap.add_argument('--repo', metavar='PATH', default='',
                    help='print the variables declared by the repo file at or above PATH')
    ap.add_argument('--check', metavar='PATH', default='', help='check a docs page for drift (exit 1 on drift)')
    ns = ap.parse_args(argv)

    if ns.names:
        print('\n'.join(config_env_names()))
        return 0
    if ns.extensions:
        for var in config_env_extension_vars():
            print(f'{var.name}\t{var.purpose}\t{var.owner}')
        return 0
    if ns.repo:
        for var in config_env_repo_vars(ns.repo):
            print(f'{var.name}\t{var.purpose}\t{var.owner}')
        return 0
    if ns.check:
        found = config_env_page_drift(ns.check)
        for one in found:
            print(f"{one['where']}: {one['what']}")
        if not found:
            print('env registry docs in sync')
        return 1 if found else 0
    sys.stdout.write(config_env_page())
    return 0


if __name__ == '__main__':
    raise SystemExit(_main())
