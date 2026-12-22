# Universal tools — what the clacoto-tools layer provides

> The packages of the `clacoto_tools` distribution by topic: storage and data, the AI
> framework, application wiring and utilities. The function contracts are in the docstrings
> and tool pages; this page keeps the topic map and the rules that cross modules.

Search: universal tools topics, clacoto_tools package map, storage ai wiring utilities, universal layer overview

<!-- pattern_lint: allow required — topic map, not a step-by-step job: its tool pages carry the commands and checks. -->

## 1. Storage and data

* `mysql_` — `mysql_get_db_async` (connection context manager), the pool (`mysql_pool_get` /
  `mysql_pool_close`), the repository base, backup/export,
  migrations, seed, one-off queries, schema reconnaissance and remote production queries over
  ssh. **Three ways to deliver SQL, three different questions:** migrations move the schema and
  remember what was applied, backup carries the whole state, seed lays the startup reference
  data once. `mysql_seed_up` applies the last seed file; the project passes the table that
  proves emptiness (`probe_table`). `mysql_host_address` answers the working address — inside
  the container network and outside it differs; `mysql_remote` reads credentials on the target
  machine. See [project_database.md](project_database.md) and the tool pages `mysql_sync`,
  `mysql_remote`, `mysql_repository`.
* `qdrant_` — vector storage (`qdrant_save`, `qdrant_search`, `qdrant_remove_by`); `redis_` —
  Redis connection and an RQ task queue (`redis_queue.py`); `queue_` — in-process memory queue;
  `state` — shared process state (`state_get` / `state_set`).
* `sqlite3_` — read-only opens of foreign apps' sqlite files: `sqlite3_connect_readonly`, the
  Firefox localStorage BLOB parser (`sqlite3_localstorage_read` / `sqlite3_kv_extract`), and a
  raw BLOB scan (`sqlite3_blob_scan`). The former names `sqlite3_read_localstorage` and
  `sqlite3_scan_blob` are gone.

## 2. AI framework

* `ai_/framework` — engine abstractions `AbstractAiFramework`, `AbstractAiFrameworkManager`,
  `AiFrameworkModel`, `AiFrameworkResult`; `ai_framework_dispatch_run` deals queued agent
  requests into free LLM slots.
* `ai_/provider` — clients for Claude, Gemini, OpenAI, OpenRouter, Groq, Cerebras, Huggingface
  and a local server, plus the registry `ai_provider_registry_get`.
* `ai_/ai_memory_short` — local short memory for the LLM:
  `ai_memory_short_message_add` / `ai_memory_short_messages` (formerly
  `sqllite3_llm_short_memory_*`).
* `ai_/vision/ai_vision` — `ai_vision_describe` (async) and `ai_vision_describe_wait` answer
  "what is in the picture" through any registry model; `ai_vision_normalize` turns a shot into
  a JPEG without alpha, because local mtmd servers reject RGBA/WebP with
  `400 Failed to load image or audio file`.
* `ai_/ai_face`, `ai_look`, `ai_landmark`, `ai_mask`, `ai_enhance` — the face pilot: crop, paste
  and score with a feathered ellipse (`ai_face_crop/_paste/_score`), frame measurements and
  patch fitting (`probe/prompt/fit/sharpen/anchor`), regeneration with cranked sampling
  (`comfyui_gen swap --denoise/--detail`), landmarks as data (`ai_landmark`,
  `ai_landmark_ellipse`), dense 106-point landmarks (`ai_landmark_dense`), the sewing mask
  (`ai_mask_face`: contour minus occlusion, feather in pixels), and batch centroid judging
  (`ai_face_centroid`). CLIs: `python3 -m clacoto_tools.ai_.ai_landmark <frame> --dense`,
  `python3 -m clacoto_tools.ai_.ai_mask <frame> --out mask.png --overlay eyes.png`,
  `python3 -m clacoto_tools.ai_.ai_enhance <frame> --out …`.
* `mcp_` — MCP server configuration: `mcp_config_get`, `mcp_config_save`,
  `mcp_config_tools_json_get`.

### 2.1 LLM reranker — `ai_/ai_llm_rerank`

A client of a standalone llama.cpp `--reranking` service (a Qwen3-Reranker-0.6B-type model). It
has nothing to do with Qdrant; search does not call it, and a caller may use it as an optional
accelerator.

| Setting | Meaning |
|---|---|
| `LLM_RERANK_API_URL` | base up to `/v1`; the code appends `/rerank`. Empty/not set — off |
| `LLM_RERANK_API_KEY` | optional; set — `Authorization: Bearer <key>` |
| `LLM_RERANK_TIMEOUT` | total request timeout in seconds, default 3; connect timeout 0.5 s |

Contract (sync `ai_llm_rerank` and async `ai_llm_rerank_async`): `ai_llm_rerank(query, texts,
top_n=None)` returns `[(index, score), …]` sorted by descending score, at most `top_n` (`None` —
all); indices outside `[0, len(texts))` and duplicates are dropped. An empty candidate list
returns `[]` without an HTTP call. The module never throws: disabled, marked down or any error
answers `None`, and the caller keeps its order.

**LAN-only down marker.** A network error or timeout writes
`~/.cache/ai_llm_rerank/down-<address hash>` (unix time); for `AI_LLM_RERANK_DOWN_TTL` (300 s)
calls are skipped silently, so an outside-LAN search does not wait for a timeout each time. A
successful answer removes the marker. A refusal outside the LAN is logged once per down period
via `logger_info`; an unexpected answer is `logger_exception`. Check enabledness with
`ai_llm_rerank_enabled()`.

Raise your own service with `llama-server -m qwen3-reranker-0.6b-q8_0.gguf --reranking --port 8080`
(the model, for example the HF repo `ggml-org/Qwen3-Reranker-0.6B-Q8_0-GGUF`).

## 3. Application wiring

* `config_` — `config_get` reads `.env` / `.env.local` from the project root; keys the project
  did not set fall back to the layer's own root. A standalone checkout is its own project; a
  checkout borrowed by another project (`PYTHONPATH` or an editable install) answers for the
  consumer found by cwd markers. `config_update_and_save` writes a value; the config readers
  accept an explicit `env` mapping for a neighboring checkout, without touching the process
  environment.
* `setting_` — settings from the table: `setting_get`, `setting_set`, `setting_delete`
  (async).
* `logging_` — `logger_info`, `logger_exception` (error with a traceback, called from under
  `except`), initialization, request/response bodies, trace-id reset.
* `event_` — `event_subscribe`, `event_emit`; `auth_` — `auth_password_hash`,
  `auth_token_new` (a 43-character `secrets.token_urlsafe(32)` token, not 36),
  `auth_token_user`, and `auth_token_of` (Bearer or `X-API-KEY`, Bearer prefix optional).
* `uvicorn_` — the application's base path and one validation-error format; `i18n_` —
  `i18n_text_resolve`, `i18n_languages_parse`; transliteration per Cabinet of Ministers rule
  No. 55: `i18n_translit` (Cyrillic → ASCII; Ye, Yi, Y, Yu and Ya by position in the word; CLI
  `python3 -m clacoto_tools.i18n_.i18n_`).

## 4. Utilities

* `project_` — the project environment: `project_root` / `project_main_root` (the second for
  everything the project remembers by directory), `project_python`, `project_env`;
  `project_run_python` runs code once without a compound command (see
  [project_runtime.md](project_runtime.md)); `project_probe_ssh` runs domain code inside the
  container on that host.
* `datetime_` — `datetime_now`, `datetime_utc_now`, and `datetime_offset_apply` into the
  configured timezone. `json_` — `json_from_string` tolerant parsing (an LLM answer with text
  around it, a fenced `json` wrapper, garbage at the edges).
* `file_` — `file_check` says whether a file is whole (empty stub, stub, swapped head,
  size/hash against the expected; `is_file()` ≠ whole); `file_kind` answers what format is in
  the file by its first bytes and which name suits it. See
  [file_check.md](../../clacoto-tools/docs/tool/file_check.md).
* `image_` — tone and geometry of pictures: `image_measure`, `image_match`, `image_audit`,
  `image_seam`, `image_rect_seams`, `image_diff_zones`, `image_literals`, `image_stroke`,
  `image_expose`, `image_contract`, `image_frac`, `image_scan`, `image_fix`, `image_frames`,
  `image_layout`, `image_hotspot`, `image_arrow`, `image_svg`. The package pages carry the
  contracts; `python3 -m clacoto_tools.image_.image_hotspot` and
  `python3 -m clacoto_tools.image_.image_arrow` have their own CLIs.
* `async_` — event loop and waits (`async_loop_init`, `async_waiting_*`); `thread_` —
  `thread_with_callback`, a background thread with a callback.

## 5. What to read nearby

| Question | File |
|---|---|
| One-off code and database queries | [project_runtime.md](project_runtime.md), [project_database.md](project_database.md) |
| Containers, restart, logs, did-it-arrive | [project_containers.md](project_containers.md) |
| External services and device automation | [external_services.md](external_services.md) |
| The layer's base, packaging and pitfalls | [clacoto.md](clacoto.md) |
