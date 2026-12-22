# Naming rules: the trailing underscore on layer packages

A layer package under `src/clacoto/` carries a trailing underscore (`mysql_`, `redis_`)
when its bare name would collide with a name a consumer already owns. The underscore is
a collision guard, not decoration: a project's `.clacoto/tools/<pkg>_` and an installed
library keep their bare names, and the layer steps aside. This page is the underscore half
of the tool pattern; the whole shape and its machine check (`code_lint`) — `docs/rule/pattern_tool.md`.

The underscore follows one rule in both directions: **drop it only where the bare name is
provably free; add it back where a bare name turns out to be taken.** When in doubt, the
underscore stays.

## The rules (a name keeps its underscore if any holds)

1. **Keyword** — the bare name is a Python keyword (`async`).
2. **Stdlib** — the bare name is in `sys.stdlib_module_names` (`code`, `datetime`, `email`,
   `html`, `http`, `json`, `logging`, `queue`).
3. **Installed or required here** — the bare name is a top-level import name of any
   third-party package installed in the layer venv or any project venv
   (`importlib.metadata.packages_distributions()` per venv), or required by any
   `requirements*.txt` / `pyproject.toml` / Dockerfile pip line in the layer or the projects
   (distribution → import name: `python-telegram-bot`→`telegram`, `python-docx`→`docx`,
   `PyGithub`→`github`, `python-socketio`→`socketio`, `mysql-connector-python`→`mysql`,
   `docker`→`docker`, `jira`→`jira`, `systemd-python`→`systemd`, `slackclient`→`slack`,
   `panel`→`panel`, `web.py`→`web`, `x402`→`x402`, `cloudflare`→`cloudflare`).
4. **Well-known PyPI name** — even if not installed here, a real distribution owns that
   top-level import name. Checked against `https://pypi.org/pypi/<name>/json`: HTTP 200 means
   the name is taken (keep the underscore), 404 means free. Any risk of a conflict keeps it.
5. **`tests_`** — many sdists install a top-level `tests` package; the name stays.

**Project packages** in `.clacoto/tools/` ALWAYS keep the underscore — they are top-level
names that collide with libraries by design; only layer packages under `src/clacoto/` are
candidates for dropping it.

**Safety rule:** `src/clacoto` itself is NEVER on `sys.path` (only `src`). Otherwise a bare
layer name on the path could shadow a stdlib module or an installed library. The alias finder
offers a bare layer name only when no project package or installed library owns it. A runtime
guard and a test enforce this.

## Renamed (13) — bare name free of keyword / stdlib / installed / required / PyPI

Every bare name below was re-checked against `https://pypi.org/pypi/<name>/json` and returns
**404** (no distribution owns it).

| old | new | why free |
|---|---|---|
| `browser_` | `browser` | no PyPI `browser`, not stdlib/keyword, in no venv |
| `gnome_` | `gnome` | no PyPI `gnome` |
| `gpu_` | `gpu` | no PyPI `gpu` |
| `jetbrains_` | `jetbrains` | no PyPI `jetbrains` |
| `person_` | `person` | no PyPI `person` |
| `project_` | `project` | no PyPI `project`, not stdlib/keyword, in no venv |
| `qdrant_` | `qdrant` | the client imports `qdrant_client`, not `qdrant`; no PyPI `qdrant` |
| `symfony_` | `symfony` | no PyPI `symfony` (a PHP framework) |
| `tiktok_` | `tiktok` | no PyPI `tiktok` (TikTokApi imports `TikTokApi`) |
| `tmux_` | `tmux` | the lib imports `libtmux`; no PyPI `tmux` |
| `video_` | `video` | no PyPI `video` |
| `whatsapp_` | `whatsapp` | no PyPI `whatsapp` |
| `x11_` | `x11` | python-xlib imports `Xlib`; no PyPI `x11` |

For each, the package dir, its namesake module (`<n>_/<n>_.py` → `<n>/<n>.py`) and its
namesake test (`<n>__test.py` → `<n>_test.py`) rename; every other file name stays
(`mysql_query.py`-style compound names are untouched). Function names never change.

## Renamed to underscore (5) — the bare name is taken on PyPI

These were already bare after the migration; re-checking against
`https://pypi.org/pypi/<name>/json` showed a real distribution owns each bare name (HTTP 200),
so the underscore is added. The old bare short name keeps working through the alias finder
(`config.config` → `clacoto_tools.config_.config_`), so consumers that `import config` are unaffected.

| old | new | PyPI HTTP | note |
|---|---|---|---|
| `ai` | `ai_` | 200 | the `ai_*` modules inside keep their names |
| `config` | `config_` | 200 | namesake `config.py` → `config_.py`; imported widely by short name |
| `microphone` | `microphone_` | 200 | namesake `microphone.py` → `microphone_.py` |
| `state` | `state_` | 200 | namesake `state.py` → `state_.py`; `state_watch.py` keeps its name |
| `translator` | `translator_` | 200 | namesake `translator.py` → `translator_.py`; later consolidated into `translate_/translate_engine.py` (`translate_text` kept, the `translator_` namespace retired) |

## Moved under another package (1) — `tests_e2e` → `tests_/e2e`

The e2e harness is test infrastructure, so it moved under `tests_` and its files kept their
names (`tests_e2e/tests_e2e_run.py` → `tests_/e2e/tests_e2e_run.py`), the way
`claude_/session/claude_session_*.py` does. The new address is `clacoto_tools.tests_.e2e.tests_e2e_run`.
The old spellings keep answering through the alias finder — `CLACOTO_PATH_RENAMED` maps
`tests_e2e` → `tests_.e2e`, so both `tests_e2e.tests_e2e_run` and
`clacoto.tests_e2e.tests_e2e_run` alias the same module object. A consumer's `tests_e2e/`
yaml case folder is data, not a package: the namespace portion stays and the submodule
still falls through to the harness.

## Kept (73) — bare name owned by a keyword, stdlib, library or PyPI

The table records the naming decisions, not the current package list: `html_`, `css_` and
`font_` have since graduated to clacoto-patterns (`docs/guide/ecosystem.md`), and `panel_` is a
tombstone no longer present in the base. The count stays the count of decisions.

| package | bare | reason |
|---|---|---|
| `async_` | `async` | Python keyword |
| `code_` | `code` | stdlib |
| `datetime_` | `datetime` | stdlib |
| `email_` | `email` | stdlib |
| `html_` | `html` | stdlib (graduated to clacoto-patterns) |
| `http_` | `http` | stdlib |
| `json_` | `json` | stdlib |
| `logging_` | `logging` | stdlib |
| `queue_` | `queue` | stdlib |
| `sqlite3_` | `sqlite3` | stdlib (the former misspelling `sqllite3` corrected to `sqlite3_`) |
| `tests_` | `tests` | top-level `tests` installed by sdists (several consumer venvs) |
| `auth_` | `auth` | installed (a consumer venv) |
| `github_` | `github` | PyGithub, installed + required (a consumer venv) |
| `mcp_` | `mcp` | installed (several consumer venvs) |
| `mysql_` | `mysql` | mysql-connector-python, installed (a consumer venv) |
| `redis_` | `redis` | installed (several consumer venvs) |
| `tool_` | `tool` | installed (a consumer venv) |
| `uvicorn_` | `uvicorn` | installed (9 venvs) |
| `telegram_` | `telegram` | python-telegram-bot (well-known import name) |
| `docx_` | `docx` | python-docx |
| `socketio_` | `socketio` | python-socketio |
| `docker_` | `docker` | docker SDK |
| `jira_` | `jira` | jira |
| `systemd_` | `systemd` | systemd-python |
| `slack_` | `slack` | slackclient |
| `panel_` | `panel` | panel (a deliberate tombstone — no longer in the base) |
| `web_` | `web` | web.py |
| `x402_` | `x402` | x402 |
| `cloudflare_` | `cloudflare` | cloudflare |
| `comfyui_` | `comfyui` | real PyPI distribution (HTTP 200) — reverted from a bare rename |
| `sentry_` | `sentry` | real PyPI distribution, the old server imports `sentry` (HTTP 200) — reverted |
| `setting_` | `setting` | real PyPI distribution (HTTP 200) — reverted |
| `ssh_` | `ssh` | real PyPI distribution, the old paramiko fork imports `ssh` (HTTP 200) — reverted |
| `text_` | `text` | real PyPI distribution (HTTP 200) — reverted |
| `adb_` | `adb` | PyPI adb 1.3.0 (3 releases) |
| `apk_` | `apk` | PyPI apk 0.0.6 (5) |
| `circleci_` | `circleci` | PyPI circleci 1.2.2 (5) |
| `claude_` | `claude` | PyPI claude 0.4.11 (13) |
| `commit_` | `commit` | PyPI commit 0.1.0 (3) |
| `confluence_` | `confluence` | PyPI confluence 0.1 (1) |
| `cronicle_` | `cronicle` | PyPI cronicle 0.4.0 (1) |
| `crypto_` | `crypto` | PyPI crypto 1.4.1 (16) |
| `css_` | `css` | PyPI css 0.1 (1) (graduated to clacoto-patterns) |
| `data_` | `data` | PyPI data 0.4 (3) |
| `deploy_` | `deploy` | PyPI deploy 1.9.1 (14) |
| `dictionary_` | `dictionary` | PyPI dictionary 1.0 (1) |
| `event_` | `event` | PyPI event 0.4.3 (3) |
| `evm_` | `evm` | PyPI evm 0.1.2 (3) |
| `file_` | `file` | PyPI file 0.3.0 (4) |
| `font_` | `font` | PyPI font 1.1.1 (3) (graduated to clacoto-patterns) |
| `function_` | `function` | PyPI function 1.2.0 (2) |
| `geo_` | `geo` | PyPI geo 1.0.1 (3) |
| `google_drive_` | `google_drive` | PyPI google_drive 0.5.1 (13) |
| `i18n_` | `i18n` | PyPI i18n 0.2 (2) |
| `image_` | `image` | PyPI image 1.5.34 (51) |
| `insta_` | `insta` | PyPI insta 1.0.0 (1) |
| `journal_` | `journal` | PyPI journal 0.4.0 (4) |
| `js_` | `js` | PyPI js 1.0 (1) |
| `mail_` | `mail` | PyPI mail 2.1.0 (2) |
| `net_` | `net` | PyPI net 2.4 (6) |
| `opensearch_` | `opensearch` | PyPI opensearch 0.9.2 (7) |
| `osint_` | `osint` | PyPI osint 0.5 (5) |
| `page_` | `page` | PyPI page 0.3 (6) |
| `pdf_` | `pdf` | PyPI pdf 2020.11.12 (22) |
| `phone_` | `phone` | PyPI phone 0.4.5 (7) |
| `proc_` | `proc` | PyPI proc 1.0 (30) |
| `rabbitmq_` | `rabbitmq` | PyPI rabbitmq 0.2.0 (2) |
| `round_` | `round` | PyPI round 0.9.9 (18) |
| `sql_` | `sql` | PyPI sql 2022.4.0 (6) |
| `thread_` | `thread` | PyPI thread 2.0.6 (15) |
| `translate_` | `translate` | PyPI translate 3.8.1 (18) |
| `useragent_` | `useragent` | PyPI useragent 0.1.1 (2) |
| `worker_` | `worker` | PyPI worker 2018.4.1 (12) |

Single-release PyPI names (`confluence`, `css`, `dictionary`, `insta`, `js`, `cronicle`)
look like squats, but "when in doubt keep" — the underscore stays until a release history
proves the name genuinely free.

## Already bare (0) — none left

No package is left on this list. The names listed here earlier moved: `ai`, `config`, `microphone`,
`state`, `translator` collided with PyPI and took the underscore above; `tests_e2e` moved under
`tests_/e2e/` as a subpackage; the misspelling `sqllite3` was corrected to `sqlite3_` (the bare
`sqlite3` is the stdlib, so it keeps the underscore — see Kept above).

It is safe because `src/clacoto` stays off `sys.path` and the alias finder defers to any
project package or installed library — the layer never offers a bare name that a consumer
already owns.
