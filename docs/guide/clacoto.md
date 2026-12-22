# clacoto — the common layer of libraries for all projects

> A separate repository, connected as a submodule into all projects at once. Inside — what
> everyone needs: database access, journals, config, time, queues, the AI framework's base.
> **It knows nothing about any concrete project** and must not know: an edit arrives into all
> projects that connect it.
>
> Where to write new code — into the library or into the project's tools — is decided by `rule/llm_tool.md`,
> §1. Here: what already exists, how to use it and where people stumble.

## 1. Why it is needed

There are several projects, and each needs MySQL access, a journal with tracing, `.env` reading,
work with time in the configured timezone. Written anew in every project, it diverges within
a month: somewhere the pool is closed, somewhere not; somewhere time in UTC, somewhere local.

So such code lives once and is connected as an external dependency. The sign by which
code lands here: **it is explainable without the project context**. "Qdrant client" —
here; "fact search for the profile" — into the project.

This decision has one downside, and it is serious: **a change in the library is a
change in all projects at once**, and their suites are not run in the current project. Hence
caution with signatures and names (§5).

## 1.1 The four layers and the nine rules

The base repository is **core**; the **universal tools** are the separate `clacoto-tools`
distribution it depends on, kept in this same checkout as the workspace member `clacoto-tools/`.
Everything domain-specific lives in extensions.
Four layers, one-way dependency arrow (owner, 2026-12-18):

| Layer | Where | May depend on |
|---|---|---|
| **core** | this repository: the nested `clacoto.clacoto.*` plus the core-in-place packages | universal tools |
| **universal tools** | the installed `clacoto-tools` distribution (its regular `clacoto_tools` package, `clacoto_tools/<pkg>/` in the `clacoto-tools/` member of this checkout) | each other, top-down floors only; nothing else |
| **plugins** | extensions on top of the base (`clacoto-dsh`, `-session`, `-dashboard`, `-patterns`, …) | core + universal tools; never another plugin by import |
| **project tools** | a consumer app's `.clacoto/tools/` | universal tools; core only via its public API; never a plugin |

The **core package list is stated once** in `docs/guide/ecosystem.md` §1 (the nested namespace
plus `tool_`, `project`, `code_`, `deploy_`, `cct`, `commit_`, `claude_`, `docs_`
and the `claude_hook`/`claude_plugin` floors — core-in-place during the transition).
`code_deps.CODE_DEPS_CORE` is its mechanical mirror; keep the three in step. The universal
packages are the regular `clacoto_tools` import package and the path bootstrap is
`clacoto_tools.path`; both come from the `clacoto-tools` distribution. The base repository
no longer carries their source. The core stays the regular `clacoto` package — two separate
import names, no shared namespace.

The nine rules:

1. **Core** → may use universal tools.
2. **Universal tools** → depend only on each other, on nothing else.
3. **Plugins** → depend on the core and may use universal tools.
4. **Project tools** → universal tools, and the core only through its public API; never a plugin.
5. **Plugin ↔ plugin**: no imports; only extension points; the link is soft.
6. **Reverse direction**: the core names no plugin or project; universal tools know none of them.
7. **No cycles**: universal tools depend on each other only top-down.
8. **Placement**: hooks, the journal, the extension registry and the stats schedule are core; the
   shared test isolation is a universal tool.
9. **Not only imports**: files, env variables, HTTP ports and command calls follow rules 1–8, each
   with one owner.

`code_deps --layers` enforces the inward boundary (a universal tool reaching into the core
is `stop` when new, `look` when existing debt; the precheck promotes a production reach to
`stop` always and keeps tests `look`; a consumer crossing only frozen public names
of §5 stands on the face and is silent); the ecosystem guard
(`tests/clacoto_ecosystem_test.py`) enforces the reverse rule that the base never names a
graduated extension; the channel guard (`code_channel`, the precheck `channels` line) enforces
rule 9 on literals — a path or port of another owner, an env read the registry does not know
(`docs/guide/ecosystem.md` §3.6). The full contract, the extension points and the versioning are in
`docs/guide/ecosystem.md`; the rules are drawn in `docs/reference/clacoto_about.html` (slide "Layers").

## 2. How it is connected

The submodule `.clacoto/core/` — inside `.clacoto/`: the layer takes only this folder, and
everything else around it is project stuff, tools — in `.clacoto/tools/<topic>_/`,
plus a catalog in the import paths:

```bash
git submodule update --init --recursive     # the first pull
```

| Where | How it is set |
|-----|--------------|
| application container | `PYTHONPATH=/app:/app/.clacoto/core` (the image installs `clacoto-tools`, e.g. `requirements-tools.txt`) |
| tests | `pythonpath = [".", ".clacoto/core"]` in `pyproject.toml` |

Both paths in `PYTHONPATH` are not by chance: the root is needed for the project's code, `.clacoto/core` — so
the layer's path bootstrap (`clacoto_tools.path`, installed from `clacoto-tools`) lays out the core `src/` and the hook floors. The canonical universal import is
`from clacoto_tools.mysql_.mysql_ import …`; the core keeps its own
`from clacoto.<core>.<mod> import …`. The short `from mysql_.mysql_ import …` still
works during the transition and resolves to the very same module object (see below).
In not-yet-migrated projects the submodule may still lie at the root as `clacoto/` or
`py_modules/` — the layer understands all three paths; the move: `cct migrate` (`--apply`).

### ⚠️ Import in one way

The canonical address for a universal tool is `clacoto_tools.<pkg>.<mod>`; core modules
stay under their own regular `clacoto` package (`clacoto.<core>.<mod>`, for example
`clacoto.project.project`). During the transition the short names (`mysql_.mysql_`) and the
former `clacoto.<moved pkg>.<mod>` spelling still import. The core's alias finder maps the
old `clacoto.<moved pkg>` path to the very same object as `clacoto_tools.<pkg>` and emits a
`DeprecationWarning` naming the new import; the old group is removed in the next major
release:

```python
from clacoto_tools.mysql_.mysql_ import mysql_get_db_async   # the canonical form for tools
from mysql_.mysql_ import mysql_get_db_async                 # the short form — still works, same object
from clacoto.mysql_.mysql_ import mysql_get_db_async         # deprecated alias — warns, same object
```

This is not style. Python would otherwise count them as **different modules**: two objects, two
sets of module variables, two singletons. `mysql_` has `pool` at the module level —
which means two independent connection pools instead of one, and the database's connection
limit is spent twice. The alias finder prevents that; it is checked with one line:

```python
import mysql_.mysql_ as a, clacoto_tools.mysql_.mysql_ as b
assert a is b, 'module loaded twice — different state'
```

**New code writes the canonical `clacoto_tools.` form for universal tools and the
`clacoto.` form for core modules.** The short and former-package forms are kept for one
minor release so the projects and plugins that have not migrated yet keep working; the
alias finder is removed in the next major. Importing the regular `clacoto` package installs
the compatibility finder; the tools package itself is plain and knows nothing of core.

### pip install — the layer as a package

This is about a **project's** environment. The machine's runtime environment, versions and
releases — [`tool/deploy_integrate.md`](../tool/deploy_integrate.md).

The submodule mode above stays; a venv can also take the base as a pip package — the same
runtime, no `PYTHONPATH` lines. The base declares `clacoto-tools>=1.0,<2`; the two
distributions install as two regular packages with their own import names. The tools ship in
this repository too (the workspace member `clacoto-tools/`), so both halves come from one
checkout — from a clone, or straight from the git URL with a subdirectory for the tools:

```bash
pip install "clacoto-tools @ git+https://github.com/vskuba/clacoto@<sha>#subdirectory=clacoto-tools" \
            "clacoto @ git+https://github.com/vskuba/clacoto@<sha>"                     # a pin, like the submodule sha
pip install "clacoto-tools @ git+https://github.com/vskuba/clacoto@<sha>#subdirectory=clacoto-tools" \
            "clacoto[tools] @ git+https://github.com/vskuba/clacoto@<sha>"             # with the agent-tools extra
```

| What lands | What it does |
|-----|--------------|
| `site-packages/clacoto/` | the regular core package: the base's 8 core packages (the nested `clacoto/`, `claude_`, `code_`, `commit_`, `deploy_`, `docs_`, `project`, `tool_`) plus `cct.py`, installed by `clacoto` as an ordinary src-layout package |
| `site-packages/clacoto_tools/` | the regular tools package with its own import name: the 84 universal packages plus `path.py` (the path bootstrap) and `api.py` (the frozen tools face), installed by `clacoto-tools`; it registers itself through the `clacoto.collections` entry-point group |
| `<venv>/bin/cct` | the console twin of `bin/cct` (`clacoto.cct:cct_main`): finds the project by cwd, puts the project root FIRST on `sys.path` (a console script has no cwd there — otherwise the layer's `config` would win), runs `clacoto.project.project_tools`; the plugin's `bin/cct` in a pip project — without `.clacoto/core` — execs this script; when it is missing, or outside a project, the fallback runs the layer only on an interpreter that imports `clacoto_tools` ([`tool/deploy_integrate.md`](../tool/deploy_integrate.md) § 4), else exits 2 with one install hint |

The extras map to the `clacoto-tools` extras: `[tools]`, `[doc]`, `[vision]`, `[rerank]`; the
tools runtime floor (Pillow, numpy, cryptography, pycryptodome) installs with every
`clacoto-tools` install, and core's own requirements add `httpx>=0.28`. The project root under pip comes
from cwd — `CLACOTO_PROJECT_ROOT` override, then the `.clacoto/` and `.git` markers up the tree,
never a directory inside site-packages (`clacoto.project.project_root()`).

Each wheel is a **plain package**: no `clacoto.pth`, no `sitecustomize.py`, no floors, and no
shared PEP 420 namespace. Importing `clacoto.<core>.<mod>` or `clacoto_tools.<pkg>.<mod>`
works directly; the core's hook/plugin floors (`hooks/`, `scripts/`) and the repo
docs/config stay in the checkout and are not part of the pip distribution. A top-level
`sitecustomize` in site-packages would hijack (or race) the system one in every interpreter of
the machine, so it never ships; the checkout keeps it for the `PYTHONPATH`/submodule mode.

**Dev mode — a checkout, not a wheel.** The standard editable install works natively now that
the layer is a plain src-layout package (PEP 660):

```bash
pip install -e <checkout>          # edits live at the next start, no reinstall
```

The checkout is a uv workspace: the tools are a member at `clacoto-tools/`, declared in
`[tool.uv.workspace]` and pinned to the member itself by `clacoto-tools = { workspace = true }`
in `[tool.uv.sources]`, so one `uv sync --extra tools` fills the venv from this checkout — no
second repository, no revision pin. With plain pip, take the member from the same checkout:
`pip install ./clacoto-tools .` (add `-e ./clacoto-tools` to keep tools edits live too).
Universal tool edits go to `clacoto-tools/` in this checkout.

The tests are excluded from the distribution: it is built sdist-first (`setup.py sdist`, then
`pip wheel <sdist>`), and `MANIFEST.in`'s `global-exclude *_test.py` drops them from the sdist the
wheel is built from. The requirements files stay in the repository — a project's docker still
installs them by path (`-r .clacoto/core/requirements.txt`), and they resolve to `clacoto-tools`
plus its extras.

## 3. What is inside

The universal modules listed in this section now ship in the `clacoto-tools` package (a member of this repository) and are
installed from its distribution; the base owns the core packages named in §1.1. The tables below
describe the shared tools layer's public topics and remain the reference for their module names.

### Storage and data

| Module | What it gives |
|--------|----------|
| `mysql_` | `mysql_get_db_async` (connection context manager), the pool (`mysql_pool_get`/`mysql_pool_close`), `MysqlRepository` — the base for the project's repositories, dump and restore (`mysql_backup`), table export to SQL (`mysql_export`), running migrations (`mysql_migration_up`), startup data for an empty database (`mysql_seed_up` — applies the last seed file; what to check emptiness with is known to the project and passed as `probe_table`); a one-off query around the application — `mysql_host_address` (the working address: inside the containers' network and outside it differs) and `mysql_query_run` with a CLI, and "did it arrive" (did the row update after the pass) — `mysql_query_await` with the same reading query, see `guide/project_runtime.md`; schema reconnaissance of this database without guesses — `mysql_schema` (`tables`/`columns`/`find`), see `clacoto-tools/docs/tool/mysql_sync.md`; the same questions asked **on production via ssh** (credentials are read on that machine) — `mysql_remote` (`sql`/`tables`/`columns`/`find`), see `clacoto-tools/docs/tool/mysql_remote.md`. **Three ways to deliver SQL and three different questions:** migrations move the schema and remember what was applied, backup carries the whole state, seed lays the startup reference data once |
| `qdrant_` | vector storage: `qdrant_save`, `qdrant_search`, `qdrant_remove_by` |
| `redis_` | connection to Redis and an RQ task queue over it (`redis_queue.py`) |
| `sqlite3_` | read-only opens of foreign apps' sqlite files: `sqlite3_connect_readonly`, the Firefox localStorage BLOB parser (`sqlite3_read_localstorage`/`sqlite3_kv_extract`), raw BLOB scan (`sqlite3_scan_blob`) |
| `queue_` | in-process memory queue |
| `state` | `state_get` / `state_set` — shared process state |

### AI framework

| Module | What it gives |
|--------|----------|
| `clacoto_tools/ai_/framework` | engine abstractions: `AbstractAiFramework`, `AbstractAiFrameworkManager`, `AiFrameworkModel`, `AiFrameworkResult` |
| `clacoto_tools/ai_/provider` | provider clients: Claude, Gemini, OpenAI, OpenRouter, Groq, Cerebras, Huggingface, Local (a server of the machine) — and the registry `ai_provider_registry_get` |
| `clacoto_tools/ai_/framework/ai_framework_dispatch` | `ai_framework_dispatch_run` — the dispatcher loop dealing queued agent requests into free LLM slots |
| `clacoto_tools/ai_/ai_memory_short` | local short memory for the LLM: `ai_memory_short_message_add` / `ai_memory_short_messages` (formerly `sqllite3_llm_short_memory_*`) |
| `clacoto_tools/ai_/ai_llm_rerank` | reranking of results by a separate LLM service: `ai_llm_rerank` (sync) and `ai_llm_rerank_async` — `(index, score)` pairs by descending relevance; `None` when the service is off or unavailable, throws no exceptions; details below |
| `clacoto_tools/ai_/vision/ai_vision` | vision: `ai_vision_describe` (async) and `ai_vision_describe_wait` — "what is in the picture" by any model from the registry; `ai_vision_normalize` — JPEG without alpha, without it local mtmd servers reject RGBA/WebP shots with `400 Failed to load image or audio file`; CLI: `python3 -m clacoto_tools.ai_.vision.ai_vision describe <file>` |
| `clacoto_tools/ai_/ai_face` + `clacoto_tools/ai_/ai_look` + `clacoto_tools/ai_/ai_landmark` + `clacoto_tools/ai_/ai_mask` + `clacoto_tools/ai_/ai_enhance` | the pilot's face: cropping and sewing the patch with an ellipse by points with a feather (`ai_face_crop/_paste/_score`), frame measurements and patch fitting (`probe/prompt/fit/sharpen/anchor` — the swap dispatcher `comfyui_gen` uses the same), points as data (`ai_landmark`, `ai_landmark_ellipse` — kps/box/ellipse in one line instead of heredoc), tuning face details without a farm (crop → Lanczos ×scale → unsharp to the frame's sharpness → back with a feather; regeneration with cranked sampling — `comfyui_gen swap --denoise/--detail`), dense points and face contour from 106 antelopev2 points (`ai_landmark_dense` — shell over all points plus the forehead: the semantics of 2d106 indices is not promised), the sewing mask (`ai_mask_face` — contour MINUS occlusion: a strand across the cheek and fingers at the chin differ from the eyebrow and lips by connectivity, they extend past the oval's boundary; the feather in PIXELS, not fractions of the side), the batch centroid as a judge instead of one anchor (`ai_face_centroid` — together with the `coherence` ceiling: above it not even real photos of the person jump); CLI: `python3 -m clacoto_tools.ai_.ai_landmark <frame> --dense`, `python3 -m clacoto_tools.ai_.ai_mask <frame> --out mask.png --overlay eyes.png`, `python3 -m clacoto_tools.ai_.ai_enhance <frame> --out …` |
| `mcp_` | MCP server configuration: `mcp_config_get`, `mcp_config_save`, `mcp_config_tools_json_get` |

The **base** lies here, and the concrete scenario engine — in the project: it knows its tables,
steps and variables. The boundary runs by the same sign.

#### LLM reranker — `clacoto_tools/ai_/ai_llm_rerank`

Client of a standalone reranking service (llama.cpp with `--reranking`, a Qwen3-Reranker-0.6B-type
model). It has nothing to do with Qdrant: it is a common LLM client that any caller puts
over its own results. Search no longer calls it — the Claude Code agent is the only reranker
of search and picks from the hook's numbered choices (`docs/tool/tool_find.md`, §6.5); this client
stays as an optional accelerator for other callers and nothing in search imports it.

| Setting | Meaning |
|-----------|-------|
| `LLM_RERANK_API_URL` | base up to `/v1` (for example `http://127.0.0.1:8080/v1`); the code appends `/rerank` itself. Empty/not set — reranking is off |
| `LLM_RERANK_API_KEY` | optional; set — the request goes with `Authorization: Bearer <key>` |
| `LLM_RERANK_TIMEOUT` | overall request timeout in seconds, default 3; the connection is cut at 0.5 c so an unreachable LAN host does not hold the caller |

Contract (the same for the sync and async variants): `ai_llm_rerank(query, texts, top_n=None)`
returns `[(index, score), …]`, sorted by descending score, no more than `top_n`
(`None` — all); indices outside `[0, len(texts))` and duplicates are dropped. An empty list of
candidates — an empty result without an HTTP call. The module throws no exceptions, never.

**Works without a farm:** settings not set — immediately `None`, the caller keeps its own
order of results; reranking is then optional, not mandatory with a rollback.

**Lives only in the LAN** — hence the down marker: a network error or timeout writes
`~/.cache/ai_llm_rerank/down-<address hash>` (unix time), and the next 300 seconds (`AI_LLM_RERANK_DOWN_TTL`)
calls are skipped silently — outside the LAN every search does not wait for a timeout anew. A refusal outside the LAN
is logged once per down period via `logger_info` (an expected situation, not an exception);
an unexpected answer from an available server — `logger_exception`. A successful answer removes the marker.
Check enabledness: `ai_llm_rerank_enabled()`.

Your own service is raised with one command (the model — HF `ggml-org/Qwen3-Reranker-0.6B-Q8_0-GGUF`):

```bash
llama-server -m qwen3-reranker-0.6b-q8_0.gguf --reranking --port 8080
```

### Application wiring

| Module | What it gives |
|--------|----------|
| `config` | `config_get` — reading `.env` with a default; the `.env`/`.env.local` files are looked for in the **project root** to which clacoto is connected as a submodule, and keys the project did not set — a fallback layer from clacoto's own root (a separate clacoto clone is its own project); `config_env`/`config_setting` — the same about a **neighboring** checkout, without touching your own process environment; `config_update_and_save` |
| `setting_` | settings from the table: `setting_get`, `setting_set`, `setting_delete` |
| `logging_` | `logger_info`, `logger_exception` (error with a traceback, called from under `except`), initialization, request/response bodies, trace-id reset |
| `event_` | subscription and broadcasting: `event_subscribe`, `event_emit` |
| `auth_` | `auth_password_hash`, access tokens (`auth_token_new`, `auth_token_user`) |
| `uvicorn_` | the application's base path, a single validation-error format |
| `i18n_` | picking text by language: `i18n_text_resolve`, `i18n_languages_parse`; transliteration per Cabinet of Ministers rule No. 55: `i18n_translit` (Cyrillic → ASCII, Є/Ї/Й/Ю/Я by position in the word, `python3 -m clacoto_tools.i18n_.i18n_`) |

### Utilities

| Module | What it gives |
|--------|----------|
| `project_` | the project environment without guesses: `project_root` and `project_main_root` (the second — for everything the project remembers by directory), `project_python`, `project_env`; `project_run_python` — a one-off run of code in this environment instead of a compound command with `cd` and heredoc, see `guide/project_runtime.md`; domain code **inside the container on that host** — `project_probe_ssh`, see `tool/project_probe_ssh.md` |
| `datetime_` | `datetime_now`, `datetime_utc_now`, shift into the configured timezone (`datetime_offset_apply`) |
| `json_` | `json_from_string` — tolerant JSON parsing: an LLM answer with text around it, a ```` ```json ``` ```` wrapper, garbage at the edges |
| `file_` | a file without guesses: `file_check` — is the file whole (empty stub, stub, swapped head, size and hash against the expected; ⚠ `is_file()` ≠ "whole"); `file_kind` — the reverse question, what format is in the file by its first bytes and which name suits it (the magic table is shared); CLI for both, see `clacoto-tools/docs/tool/file_check.md` |
| `image_` | the tone of pictures: `image_measure` (background brightness — the color mode in a window, with `spread` and `--top`), `image_match` (a batch against a reference with piecewise-linear levels; with `backup` edits from the original — idempotent; keeps the alpha), `image_audit` (is the frame's background uniform — zones, edges, brightness clusters), `image_seam` (is the patch visible by its edge on the shot; `best` — finds the strip itself, with a share of agreeing probes), `image_rect_seams` (all four sides of a rectangle at once), `image_diff_zones` (two frames zone by zone), `image_literals` (HTML/CSS color inventory with brightnesses), `image_stroke` (stroke: position, width and color of the stroke on the four sides, arc seating radius, hint in vw), `image_expose` (color transfer between frames by reference windows), `image_contract` (the tone contract of markup literals: a "file+window" comment against the picture's mode), `image_frac` (hotspots: pixels ↔ fractions and vw, cropping with a PIL box like in `.crop(...)`), sibling modules of the package — `image_scan` (tone bands by a cut, rows and step, glyph metrics, tone bounding box over the frame `image_scan_bbox` with `chroma` tone, see `clacoto-tools/docs/tool/image_scan.md`), `image_fix` (erasing windows by linear interpolation from the edges, flat fill of a rounded window `image_fix_fill`, PII under frosted glass `image_fix_blur`, stroke by alpha from brightness; the source alpha RGBA/LA/P passes through, see `clacoto-tools/docs/tool/image_fix.md`), `image_frames` (scroll frames and animation: delta, canvas, drift, strip shift and speed, cycle period `image_frames_cycle`, see `clacoto-tools/docs/tool/image_frames.md`), `image_layout` (block geometry, indicators, SDF cutout, see `clacoto-tools/docs/tool/image_layout.md`), `image_hotspot` (hotspots: boxes over the shot and ready `<a>` markup in window percentages, `python3 -m clacoto_tools.image_.image_hotspot`), `image_arrow` (arrows with labels on a screenshot for a ticket: a box around the place `(x, y, w, h)` and an arrow to it with a plate, `python3 -m clacoto_tools.image_.image_arrow`), `image_svg` (`image_svg_render`: SVG to PNG of exact size — ImageMagick with supersampling and LANCZOS downscale, transparent background, see `clacoto-tools/docs/tool/image_svg.md`), … (the list is truncated) |
| `async_` | event loop and waits: `async_loop_init`, `async_waiting_*` |
| `thread_` | `thread_with_callback` — a background thread with a callback |

### External services

| Module | What it gives |
|--------|----------|
| `cronicle_` | the Cronicle scheduler from the disk side: `cronicle_log_prune` removes daily-rotation archives older than N days (Cronicle itself never removes them — hundreds of files pile up), `cronicle_log_sizes` and `cronicle_log_report` show both piles. It does not touch the run history: Cronicle cleans it itself by `job_data_expire_days`, and its size in the report — the only way to see whether this setting arrived. The directory comes as a parameter |
| `http_` | a foreign site without a browser: `http_shot` — an API "request → response" card in PNG for a ticket (secrets masked, long keys folded, `python3 -m clacoto_tools.http_.http_shot`); `http_heartbeat_*` — keeping an already obtained session with a hit on a timer (**one** long-lived client for all sessions, cookie per request, see `clacoto-tools/docs/tool/http_heartbeat.md`); `http_pool_client` — a one-off client over a shared pool for the places where a call has its own cookies: `async with http_pool_client(timeout=…) as client`, the transport under it gives `http_pool_transport` (its own for each trip outward). The client is built here, not by the caller, and **it is not closed**: one built by hand rides to `aclose()`, and that is the shared transport's `aclose()` — in a measurement of 5 requests to one address, 5 new TCP handshakes instead of one |
| `translate_/translate_engine` | `translate_text` — machine translation over Google Translate, minding the 5000-char limit and network errors (the former `translator_/translator_.py`, consolidated into the `translate_` namespace) |
| `microphone` | sound capture |
| `adb_` | an Android device via adb. To look — `adb_.adb_`: `adb_devices`, `adb_capture` (a shot right away as RGB-JPEG), `adb_screen_size`, `adb_screen_describe`, see `clacoto-tools/docs/tool/adb_device.md`. To control — `adb_ui` (a screen map with coordinates), `adb_input` (taps, gestures, input), `adb_app` (what is open, launch, pulling an APK to the machine — base and splits, `adb_app_pull_apk`; the data reset `adb_app_clear` only with `confirm=True` — resetting the WebView HTTP cache after reinstalling an APK, never on a user's phone), `adb_log` (journal and crashes), see `clacoto-tools/docs/tool/adb_control.md`. A step with a check — `adb_step` (action, screen quiet, a report "what changed"), measurement and comparison — `adb_state`, a cutout at natural size — `adb_crop`, see `clacoto-tools/docs/tool/adb_step.md`. An emulator without a phone — `adb_emu` (raise an AVD and wait for a real boot, keeping the screen from sleeping, see `clacoto-tools/docs/tool/adb_emulator.md`). WebView content from the inside — `adb_cdp` over the `adb_ws` transport (restarting the app with waiting for a live DevTools — `adb_cdp_restart`, see `clacoto-tools/docs/tool/adb_control.md`, § 8). Files on the device — `adb_file` (push/pull with a check, `ls` parsing, the most recent file), the system save dialog — `adb_doc` (see `clacoto-tools/docs/tool/adb_control.md`, § 9). A burst of shots with timestamps — `adb_burst` (see `clacoto-tools/docs/tool/adb_device.md`). Screen video — `adb_rec` (recording with a shell action in the middle, mp4 parsing into frames with an exact `-ss`, an overview sheet `adb_rec_sheet` and paired comparison of two recordings `adb_rec_compare`, system ffmpeg, see `clacoto-tools/docs/tool/adb_rec.md`). Every module has its own CLI: `python3 -m clacoto_tools.adb_.adb_ui map` |
| `web_` | rendering web pages outside the browser: `web_shot_capture` (headless Chrome screenshot: serves local HTML itself, waits for CSS transitions to finish counting, the state is opened by `inject_js`, a long frame is cut by `crop`), `web_shot_serve` (serve a directory for the duration of a block), `web_probe`/`web_probe_rects` (the page answers with numbers via `--dump-dom`: the probe's JSON in a hidden `<pre>`, selectors → getBoundingClientRect, seeding `localStorage` before the page's scripts — cheaper than CDP), `web_drive_eval` (the page under control via CDP: JS with `await`, waits, reading `localStorage`, collecting the console, feeding a file via DataTransfer, a screenshot — what `--dump-dom` and inject do not give because of asynchrony), `web_unit_run` (the page's inline `<script>` as a unit on node with DOM/FileReader/Image stubs); CLI: `python3 -m clacoto_tools.web_.web_shot`, `python3 -m clacoto_tools.web_.web_probe`, `python3 -m clacoto_tools.web_.web_drive`, `python3 -m clacoto_tools.web_.web_unit`, pitfalls — `clacoto-tools/docs/tool/web_shot.md` |
| `pdf_` | PDF: `pdf_info` (passport), `pdf_text`, `pdf_render`, `pdf_diff` (comparison against a reference, windows with the `"page"` key), `pdf_diff_multi` (a sheet and a bundle of zones in one render), `pdf_whiteout`, `pdf_print_html` (headless Chrome), `pdf_fonts_extract` (embedded fonts by bytes — a direct input for the font tools, an extension plugin), `pdf_spans_get` (words with coordinates in mm, size accounting for scale), `pdf_xobject_get` (pictures with their places via a stream walk with CTM), `pdf_build_toc` (TOC page numbers in two passes: the search text is taken from the TOC's own lines, no dictionary, see `clacoto-tools/docs/tool/pdf_tooling.md`), `pdf_contact_sheet` (pages as a grid into one PNG — by eye, without page-by-page reading); CLI: `python3 -m clacoto_tools.pdf_.pdf_`, spans, pictures, TOC and sheet have their own — `pdf_.pdf_spans`, `pdf_.pdf_xobject`, `pdf_.pdf_toc`, `pdf_.pdf_sheet` |
| `apk_` | an APK on the machine, without a phone: `apk_entries` (archive entries), `apk_dump` (resources and themes table, configuration filter), `apk_xml` (binary AXML into a readable tree), `apk_pathdata` (geometry of vector icons), `apk_extract` (files outward, webp→png); over `aapt2` from the SDK, which it finds itself; the chain: pull — `adb_app_pull_apk`, scale a vector — `image_svg_render`; CLI: `python3 -m clacoto_tools.apk_.apk_`, pitfalls — `clacoto-tools/docs/tool/apk_inspect.md` |
| `browser_` | **a whole service, not a set of functions**: Chromium with sessions-as-contexts (`browser_pool`), its HTTP handles in one router (`browser_router`), a live window, action recording, inspector. Scenarios — `browser_scenario*` (editing a foreign scenario with point operations — `browser_scenario_edit`, parsing a run with one command — `browser_scenario_trace`), questions to a live page — `browser_read` / `browser_capture` / `browser_watch` / `browser_console` / `browser_cookie` / `browser_file` / `browser_wait`. The project connects the pool raising and the router, see `clacoto-tools/docs/tool/browser_control.md`, `clacoto-tools/docs/tool/browser_scenario.md`, `clacoto-tools/docs/tool/browser_page.md`. A one-off action by hand — `python3 -m clacoto_tools.browser.browser read <url>`. Form entry and PNG of several pages with one command (creds — env key names, clicks after entry, arrows on elements by selector `--mark`, a frame by element `--crop`, PII under frosted glass `--blur` with a report `pii-report.md` — values only by a prefix ≤10 characters) — `browser_login_shots`. **The boundary with the neighbors:** a one-off frame or a page probe without a session — `web_`, keeping an already obtained session without a browser — `http_` |

### Documentation

`.clacoto/core/docs/` — those very universal rules that you are reading now. Here they
live **in a single copy**, and reach a project by symlink:

```bash
ln -s ../.clacoto/core/docs .claude/docs-common
```

Why here, and not as a copy in every project: copies diverge. Live, `rule/code.md`
diverged between two projects by 67 lines — an edit was made in one and not carried over.
A common submodule solves this the same way as for code: one source, an update
of the pointer.

The current list — always `ls .clacoto/core/`. The tables above name the purpose, not
enumerate everything down to the last function: signatures are looked at in the code.

### The `clacoto-first` skill

`.clacoto/core/skills/clacoto-first/` — a Claude Code skill: "before writing your own,
ask `tool_find`". The rule is the same as in `rule/code_reuse.md`, but the rule is read when already
the rules are open, and the skill fires **at the moment** — when you are about to write a function.

It is connected by symlink, and, unlike the documentation, **not into the project, but into the home** — from there
it is visible at once to all the projects of the machine:

```bash
# from the root of a separate checkout of the layer repository; the target — absolute,
# otherwise a symlink from ~/.claude/skills would point nowhere
ln -sfn "$PWD/skills/clacoto-first" ~/.claude/skills/clacoto-first
```

⚠ The symlink points to a **separate checkout**, not to the project's submodule — on purpose. The skill
carries one command, and the command must always work; a submodule, meanwhile, stands where it was
last moved by hand. Live: in four projects the pointer lagged by 69–150
commits, and `python3 -m clacoto.tool_.tool_find` in them answered `ModuleNotFoundError` — the tool
was recommended, but physically was not there.

## 3.1 The project's machine settings

Each project keeps what belongs to one machine in one gitignored file at its root:
`<project root>/.clacoto/.env` (the layer checkout is a project itself — its own
`<clone>/.clacoto/.env`). Rights `600`, secrets allowed; setup lays the file with every
key present and its default filled in — the defaults come from one key registry in
`config_/config_local.py`, and the loader's fallbacks and `cct doctor` read the same
registry, so template, code and diagnostics cannot drift. The loopback addresses in the
file are the defaults the code itself falls back to; stating a default is not choosing
it — through such a value an old machine's config still answers, a real edit wins. The
added `.clacoto/.env` line in the project's `.gitignore` keeps the file out of the
public history; a re-run of setup never edits a value — it appends only the missing
keys and names them in the report. The keys: `CLACOTO_NAME`,
`BROWSER_TAB_CHROME_PROFILE`, `LLM_LOCAL_BIN`, `LLM_MODEL`,
`LLM_LARGE_API_URL`, `LLM_VISION_API_URL`, `LLM_VISION_API_URL_FALLBACK`,
`LLM_RERANK_API_URL`, `LLM_API_KEY` (per-role variants keep the role word:
`LLM_<SIZE>_API_URL`). A variable only an extension reads is declared by the
extension itself (`docs/guide/ecosystem.md` §3.4), not by this registry.

Precedence is the same for every reader: the real environment > `.clacoto/.env` >
the deprecated fallbacks — the project's own `.env`/`.env.local` (for `CLACOTO_NAME`)
and the legacy machine env file with the old machine-prefixed names. `cct setup` creates
the file; `cct doctor` reports it missing, open to other readers, or tracked by git —
key names only, values never. The loader is `config_/config_local.py`, one for the
whole layer. It finds the project by an explicit `CLACOTO_PROJECT_ROOT` or by the
layer's own place (a checkout is its own project, a submodule points above itself, a
pip install finds the consumer by cwd, an editable install by the venv standing in the
consumer's folder) — never by a working directory that merely borrowed the layer, so a
test or tool launched from inside another project does not inherit that project's
machine settings.

## 4. Naming

The same rule as in all the code (`rule/code.md`, §2.2): **a public function's name starts
with its file's namespace**.

```
clacoto_tools/mysql_/mysql_.py       ->  mysql_get_db_async()
clacoto_tools/datetime_/datetime_.py ->  datetime_utc_now()
clacoto_tools/qdrant/qdrant_.py       ->  qdrant_search()
```

A trailing underscore in the file name does not enter the prefix — it is put only to not
conflict with a built-in module or package (`json_`, `datetime_`, `logging_`).

**Historical exceptions are not "fixed".** In several modules the prefix does not match the
file: `logger_info` (not `logging_info`), `translate_text`.
Renaming here breaks all the projects that call them — the price is above the benefit. New code
is written by the rule.

## 5. Editing the library is editing a foreign repository

The order of work:

1. An edit inside `.clacoto/core/` — **a commit to its own repository**, not to the project.
   This applies to both the code and `docs/`: a file opened through the symlink `.claude/docs-common`
   physically lies here.
2. In the project after that the submodule pointer changes — in a separate deliberate commit.
3. `M .clacoto/core` in the project's `git status` means a **moved pointer**, not file edits.
   It is not "a changed file, must be committed along the way".

What requires caution:

- **Signatures and names.** Neighboring projects call them the old way and will break silently — their
  tests are not run in this project. Extending with defaulted parameters is safe, changing
  the order and deleting — is not. The names an extension may import are frozen in
  `docs/guide/ecosystem.md` §4.1 (the plugin-facing stable surface) — the same caution applies to them.
- **Behavior defaults.** Changed the time format or the journal level — changed it
  everywhere.
- **Project knowledge.** One project detail — and the module stopped being portable
  for all the others. Both the common and the specific are needed: the common part stays here, the specific
  goes to the project and imports it.
- **Coherence between namespace folders.** The folders do not import each other: there is no common code,
  there are copies (`_stats` in `pdf_` and `_image_stats` in `font_` — the same calculation
  on different sides of the border). Duplication is cheaper than coherence, **but count the copies:
  a third — a signal to move out** into a separate common module, not to multiply a fourth.

## Pitfalls

1. **Double import** (`mysql_.mysql_` and `clacoto_tools.mysql_.mysql_` in one process) —
   two module objects, two connection pools, singletons do not work
2. **Committing a library edit into the project's repository** — the edit will not reach the neighbors, and
   the submodule pointer diverges from the content
3. **Project logic in the library** — it is not portable, and the other projects will find out
4. **Renaming a public function** — breaks the neighbors silently
5. **`M .clacoto/core` taken for a file edit** — the moved pointer gets committed, which
   nobody asked for
6. **Expecting that a library function becomes an LLM tool** — auto-discovery does not look here,
   see `rule/llm_tool.md`, §1

## What to read nearby

| Question | File |
|--------|------|
| Where to write: library or project tool | `rule/llm_tool.md`, §1 |
| A one-off run of code and a database query in the project environment | `guide/project_runtime.md` |
| Look at a phone screen: shot, vision, `scrcpy` | `clacoto-tools/docs/tool/adb_device.md` |
| Tap, type, launch an app on the phone | `clacoto-tools/docs/tool/adb_control.md` |
| A step with a check, screen measurement, cutout at natural size | `clacoto-tools/docs/tool/adb_step.md` |
| A coordinate slid: px/dp, viewer downsampling | `clacoto-tools/docs/tool/adb_hardware.md` |
| Raise an emulator instead of a phone | `clacoto-tools/docs/tool/adb_emulator.md` |
| PDF: inspection, comparison against a reference, printing HTML | `clacoto-tools/docs/tool/pdf_tooling.md` |
| Font: passport, coverage, subset comparison against the master — the tools live in the extension plugin | `guide/ecosystem.md` |
| Database schema, migrations; dump and restore | `rule/database.md`, `rule/backup.md` |
| How to start a new project on this layer | `guide/new_project.md` |
| Namespace, file splitting, private at the bottom | `rule/code.md`, `rule/code_structure.md`, `rule/code_layout.md` |
| Time storage and display timezone | `rule/datetime.md` |
| Journal, tracing, "a journal failure does not drop the process" | `rule/observability.md` |
| LLM providers, priority and fallback | `rule/llm.md` |
| A model that reads a picture: the `data:`-URI contract, the price of a frame | `clacoto-tools/docs/tool/ai_vision.md` |
| `.env`, secrets, the settings table | `rule/env_config.md` |