# CLAUDE.md

Guidance to Claude Code in this repo. Docs, docstrings, commits and this file are
English; identifiers Latin.

## What this repository is

`clacoto` is a **shared library layer** wired as a submodule into every project at
`<project root>/.clacoto/core`; no application or entry point — projects import the namespace
folders directly. **An edit here is an edit of all projects at once, and their tests
do not run here.** A new parameter with a default is safe; **changing a public signature is not**.
Project-specific knowledge never comes here. Edits, `docs/` included, are committed **here**; in
the project only the submodule pointer moves.

## Rules that must be followed

The digest of universal rules lives in `docs/` — the **single source**; projects get it via
`.claude/docs-common -> ../.clacoto/core/docs`; contents — `docs/readme.md`.
Before editing **any** code, read `docs/code_rules.md` (naming, privates at the bottom, file
splitting), `docs/clacoto.md` (layer boundaries, double import), `docs/tool_rules.md` §1,
`docs/docs_rules.md` if `docs/` is edited. Then the doc of what you edit, if one exists:

| Editing | Read (in `docs/`) |
|---------|------|
| `adb_` | `mobile_hardware.md`, `mobile_device.md`, `mobile_rec.md`, `mobile_control.md`, `mobile_steps.md`, `mobile_emulator.md` |
| `pdf_/`, `docx_/` | `pdf_tooling.md`, `pdf_report.md`, `docx.md` |
| `web_/`, `mail_wait` | `web_shot.md`, `web_peek.md`, `web_signup_flow.md`, `web_gallery.md`, `web_grab.md` |
| `image_/`, `insta_`, `tiktok_`, `video` | one `image_*.md` page per module, plus `insta.md`, `tiktok.md`, `video.md` |
| `js_/` | `js_check.md`, `js_test_skip.md`, `js_mask.md` |
| `browser/` | `browser_control.md`, `browser_page.md`, `browser_scenario.md` |
| `cloudflare_`, `font_/` | `cloudflare.md`, `font_tooling.md`, `image_font_pick.md` |
| `ai_/`, `ai_thread` | `comfyui_gen.md` §3, `ai_mask.md`, `llm_rules.md`, `vision_llm.md` |
| `apk_`, `google_drive_/`, `comfyui_/` | `apk_inspect.md`, `google_drive.md`, `comfyui_gen.md`, `comfyui_trainer.md` |
| `whatsapp/`, `text_*` | `whatsapp.md`, `text_humanize.md`, `translate.md`, `text_cyrillic.md`, `text_emoji.md` |
| `http_/`, `ssh_/`, `net_/` | `http_card.md`, `http_graphql_drift.md`, `ssh_fleet.md`, `net_serve.md`, `net_sockets.md`, `net_sub.md`, `net_who.md`, `net_wireguard.md` |
| `page_/`, `panel`, `tests_panel` | `page_slice.md`, `panel.md`, `tests_panel.md` |
| `git_/`, `journal_`, `round_`, `cli_`, `docker_`, `plugin` | `git_conflict.md`, `journal.md`, `round.md`, `cli_argparse.md`, `docker.md`, `plugin.md` |
| `deploy_/` | `deploy_rules.md`, `deploy_precheck.md`, `deploy_integrate.md`, `deploy_sha.md` |
| `sql_/`, `mysql_`, `qdrant/` | `database_rules.md`, `api_rules.md`, `auth_rules.md`, `new_project.md` |
| `project_/` | `new_project.md`, `deploy_rules.md`, `project_probe_ssh.md`, `project_runtime.md`, `project_submodule.md`, `project_test.md` |
| `tool_/` | `tool_rules.md`, `tool_cost.md`, `tool_find.md`, `tool_report.md`, `tool_typo.md` |

From `docs/code_rules.md`, most often missed:

- A public function's name starts with its file's namespace stem; a `_`-suffixed namespace
  keeps the underscore (`mysql_query`, `file_walk`). A module docstring carries a `Search:`
  line — 3–8 English phrases; a function with no docstring is invisible to `tool_find`.
  Privates below all publics; a file splits by responsibility at ~300–500 lines; tests
  beside the code (`<module>_test.py`), one-line docstring on every test.
- Commit checklist: `python -m tool_.tool_typo` on text edits; commit
  `<module>: <what changed and why>`, one module per commit where it splits; never push.
  Latin and English everywhere — Cyrillic in code only in a data dictionary.

## Search for something ready first

The layer has no registry or entry point — **a second variant of an existing function is usually
written not from laziness, but because the first one was not found.** **Query in English**:

```bash
PYTHONPATH=. python -m tool_.tool_find "user avatar upload"   # layer; `cct find` = project tools
```

Read the top hits before writing; **adding to the layer makes it findable**.

## Commands

```bash
PYTHONPATH=src python -m pytest -q                   # the layer's suite, tests next to the code
python -m tool_.tool_typo                            # traces of a failed edit
python -m clacoto.docs_.docs_blocks --docs           # regenerate the docs tables
```

## Architecture

`src/clacoto/<namespace>/` — one flat folder per namespace; most end with `_` (`async_`, `file_`,
`code_` — keyword or common-word collisions), a smaller group does not (`browser`, `project`,
`qdrant`, `video`, …). A namespace folder is a PEP 420 package — no `__init__.py` needed; where
one exists it re-exports the public names. Purposes — `docs/clacoto.md`, §3.

- Imports are short: `from mysql_ import mysql_query`, never `from clacoto.mysql_ import …`.
- Foundations (`config_`, `logging_`) sit below every namespace. `project_root()` comes from the
  module's own location; module CLIs: `tool_catalog --cli`, `cct list`.