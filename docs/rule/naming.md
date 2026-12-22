# Naming — the trailing underscore on layer packages

> A layer package (under `src/clacoto/` or `clacoto_tools/`) carries a trailing underscore
> when its bare name would collide with a name a consumer already owns. The underscore is a
> collision guard, not decoration: project packages keep their underscore, and an installed
> library keeps its bare name. When in doubt, the underscore stays.

Search: trailing underscore on layer packages, bare name collision guard, pypi name check for package, alias finder for old bare names, project packages keep underscore

This page is the underscore half of the tool pattern; the whole shape and its machine check
(`code_lint`) — [tool pattern](pattern_tool.md). `code_lint` checks it (`package_dir`): the
layer profile flags a bare directory that is a keyword or stdlib module; the project profile
requires the underscore always; a PyPI lookup a linter must not run decides the rest.

The underscore follows one rule in both directions: **drop it only where the bare name is
provably free; add it back where a bare name turns out to be taken.**

## 1. The rules (a name keeps its underscore if any holds)

1. **Keyword** — the bare name is a Python keyword (`async`).
2. **Stdlib** — the bare name is in `sys.stdlib_module_names` (`code`, `datetime`, `email`,
   `http`, `json`, `logging`, `queue`, `sqlite3`).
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
names that collide with libraries by design; only layer packages are candidates for dropping
it.

## 2. Safety: the alias finder and `sys.path`

`src/clacoto` and `clacoto_tools` themselves are never on `sys.path` (only the roots that
contain them). Otherwise a bare layer name on the path could shadow a stdlib module or an
installed library. The alias finder offers a bare layer name only when no project package or
installed library owns it. A runtime guard and a test enforce this.

## 3. Current bare layer names

Every bare name below is free of keyword, stdlib, installed, required and PyPI; checked
against `https://pypi.org/pypi/<name>/json` it returns **404** (no distribution owns it).

| package | why free |
|---|---|
| `browser` | no PyPI `browser`, not stdlib/keyword, in no venv |
| `gnome` | no PyPI `gnome` |
| `gpu` | no PyPI `gpu` |
| `jetbrains` | no PyPI `jetbrains` |
| `person` | no PyPI `person` |
| `project` | no PyPI `project`, not stdlib/keyword, in no venv |
| `qdrant` | the client imports `qdrant_client`, not `qdrant`; no PyPI `qdrant` |
| `symfony` | no PyPI `symfony` (a PHP framework) |
| `tiktok` | no PyPI `tiktok` (TikTokApi imports `TikTokApi`) |
| `tmux` | the lib imports `libtmux`; no PyPI `tmux` |
| `video` | no PyPI `video` |
| `whatsapp` | no PyPI `whatsapp` |
| `x11` | python-xlib imports `Xlib`; no PyPI `x11` |

`project` lives under `src/clacoto/`; the other bare names live under `clacoto_tools/`. No
package is left waiting to drop its underscore; these 13 are the current answer.

## 4. Current layer names that keep the underscore

| package | bare | reason |
|---|---|---|
| `adb_` | `adb` | PyPI distribution |
| `ai_` | `ai` | PyPI distribution |
| `apk_` | `apk` | PyPI distribution |
| `async_` | `async` | Python keyword |
| `auth_` | `auth` | installed or required in a consumer venv |
| `circleci_` | `circleci` | PyPI distribution |
| `claude_` | `claude` | PyPI distribution |
| `cli_` | `cli` | installed or required in a consumer venv |
| `cloudflare_` | `cloudflare` | well-known import name |
| `code_` | `code` | stdlib module |
| `comfyui_` | `comfyui` | PyPI distribution |
| `commit_` | `commit` | PyPI distribution |
| `config_` | `config` | PyPI distribution |
| `confluence_` | `confluence` | PyPI distribution |
| `cronicle_` | `cronicle` | PyPI distribution |
| `crypto_` | `crypto` | PyPI distribution |
| `data_` | `data` | PyPI distribution |
| `datetime_` | `datetime` | stdlib module |
| `deploy_` | `deploy` | PyPI distribution |
| `dictionary_` | `dictionary` | PyPI distribution |
| `docker_` | `docker` | well-known import name |
| `docs_` | `docs` | installed or required in a consumer venv |
| `docx_` | `docx` | well-known import name |
| `email_` | `email` | stdlib module |
| `event_` | `event` | PyPI distribution |
| `evm_` | `evm` | PyPI distribution |
| `file_` | `file` | PyPI distribution |
| `function_` | `function` | PyPI distribution |
| `geo_` | `geo` | PyPI distribution |
| `git_` | `git` | installed or required in a consumer venv |
| `github_` | `github` | installed or required in a consumer venv |
| `google_drive_` | `google_drive` | PyPI distribution |
| `http_` | `http` | stdlib module |
| `i18n_` | `i18n` | PyPI distribution |
| `image_` | `image` | PyPI distribution |
| `insta_` | `insta` | PyPI distribution |
| `jira_` | `jira` | well-known import name |
| `journal_` | `journal` | PyPI distribution |
| `js_` | `js` | PyPI distribution |
| `json_` | `json` | stdlib module |
| `logging_` | `logging` | stdlib module |
| `mail_` | `mail` | PyPI distribution |
| `mcp_` | `mcp` | installed or required in a consumer venv |
| `media_` | `media` | PyPI distribution |
| `microphone_` | `microphone` | PyPI distribution |
| `mysql_` | `mysql` | installed or required in a consumer venv |
| `net_` | `net` | PyPI distribution |
| `opensearch_` | `opensearch` | PyPI distribution |
| `osint_` | `osint` | PyPI distribution |
| `page_` | `page` | PyPI distribution |
| `pdf_` | `pdf` | PyPI distribution |
| `phone_` | `phone` | PyPI distribution |
| `php_` | `php` | PyPI distribution |
| `proc_` | `proc` | PyPI distribution |
| `queue_` | `queue` | stdlib module |
| `rabbitmq_` | `rabbitmq` | PyPI distribution |
| `redis_` | `redis` | installed or required in a consumer venv |
| `round_` | `round` | PyPI distribution |
| `sentry_` | `sentry` | PyPI distribution |
| `setting_` | `setting` | PyPI distribution |
| `slack_` | `slack` | well-known import name |
| `socketio_` | `socketio` | well-known import name |
| `sql_` | `sql` | PyPI distribution |
| `sqlite3_` | `sqlite3` | stdlib module |
| `ssh_` | `ssh` | PyPI distribution |
| `state_` | `state` | PyPI distribution |
| `systemd_` | `systemd` | well-known import name |
| `telegram_` | `telegram` | well-known import name |
| `tests_` | `tests` | top-level `tests` installed by sdists |
| `text_` | `text` | PyPI distribution |
| `thread_` | `thread` | PyPI distribution |
| `tool_` | `tool` | installed or required in a consumer venv |
| `translate_` | `translate` | PyPI distribution |
| `useragent_` | `useragent` | PyPI distribution |
| `uvicorn_` | `uvicorn` | installed or required in a consumer venv |
| `web_` | `web` | well-known import name |
| `worker_` | `worker` | PyPI distribution |
| `x402_` | `x402` | well-known import name |

Single-release PyPI names (`confluence`, `dictionary`, `insta`, `js`, `cronicle`) look like
squats, but "when in doubt keep" — the underscore stays until a release history proves the
name genuinely free. `translator_` is retired; `translate_/translate_engine.py` keeps
`translate_text`.

## 5. Old names still answer through the alias finder

The old spellings keep answering through the alias finder: `CLACOTO_PATH_RENAMED` maps old
to new, so `config.config` reaches `clacoto_tools.config_.config_`, `translator` reaches
`translator_` then `translate_`, and both `tests_e2e.tests_e2e_run` and
`clacoto.tests_e2e.tests_e2e_run` alias the same module object. A consumer's `tests_e2e/`
yaml case folder is data, not a package: the namespace portion stays and the submodule still
falls through to the harness.

## 6. What a package rename touches

A package rename touches the package directory, its namesake module
(`<n>_/<n>_.py` → `<n>/<n>.py`) and its namesake test (`<n>__test.py` → `<n>_test.py`); every
other file name stays (`mysql_query.py`-style compound names are untouched). Function names
never change.

## 7. Why

The underscore prevents a layer package from shadowing a stdlib or installed library; removing it when the bare name is free keeps the name short.

## 8. Example

❌ A layer folder `email/` that shadows the installed `email` package.
✅ `email_/` in the layer; a project package keeps its `_` too.
