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
Before editing **any** code, read `docs/rule/code.md` (naming, constants), `docs/rule/code_layout.md` (privates at the
bottom), `docs/rule/code_structure.md` (file splitting), `docs/guide/clacoto.md` (layer boundaries, double import), `docs/rule/llm_tool.md` §1,
`docs/rule/pattern_docs.md` if `docs/` is edited. Then the doc of what you edit, if one exists:

| Editing | Read (`docs/` or `clacoto-tools/docs/`) |
|---------|------|
| `adb_` | `clacoto-tools/docs/tool/adb_hardware.md`, `clacoto-tools/docs/tool/adb_device.md`, `clacoto-tools/docs/tool/adb_rec.md`, `clacoto-tools/docs/tool/adb_control.md`, `clacoto-tools/docs/tool/adb_step.md`, `clacoto-tools/docs/tool/adb_emulator.md` |
| `pdf_/`, `docx_/` | `clacoto-tools/docs/tool/pdf_tooling.md`, `clacoto-tools/docs/tool/pdf_report.md`, `clacoto-tools/docs/tool/docx_tooling.md` |
| `web_/`, `mail_wait` | `clacoto-tools/docs/tool/web_shot.md`, `clacoto-tools/docs/tool/web_peek.md`, `clacoto-tools/docs/tool/web_signup_flow.md`, `clacoto-tools/docs/tool/web_gallery.md`, `clacoto-tools/docs/tool/web_grab.md` |
| `image_/`, `insta_`, `tiktok_`, `video` | one `image_*.md` page per module, plus `clacoto-tools/docs/tool/insta_profile.md`, `clacoto-tools/docs/tool/tiktok_profile.md`, `clacoto-tools/docs/tool/video_frames.md` |
| `js_/` | `clacoto-tools/docs/tool/js_check.md`, `clacoto-tools/docs/tool/js_test_skip.md`, `clacoto-tools/docs/tool/js_mask.md` |
| `browser/` | `clacoto-tools/docs/tool/browser_control.md`, `clacoto-tools/docs/tool/browser_page.md`, `clacoto-tools/docs/tool/browser_scenario.md` |
| `cloudflare_`, `font_/` | `clacoto-tools/docs/tool/cloudflare.md`, `clacoto-tools/docs/tool/image_font_pick.md` |
| `ai_/`, `ai_thread` | `clacoto-tools/docs/tool/comfyui_gen.md` §3.3, `clacoto-tools/docs/tool/ai_mask.md`, `docs/rule/llm.md`, `clacoto-tools/docs/tool/ai_vision.md` |
| `apk_`, `google_drive_/`, `comfyui_/` | `clacoto-tools/docs/tool/apk_inspect.md`, `clacoto-tools/docs/tool/google_drive_files.md`, `clacoto-tools/docs/tool/comfyui_gen.md`, `clacoto-tools/docs/tool/comfyui_trainer.md` |
| `whatsapp/`, `text_*` | `clacoto-tools/docs/tool/whatsapp_send.md`, `clacoto-tools/docs/tool/text_humanize.md`, `clacoto-tools/docs/tool/translate_proofread.md`, `clacoto-tools/docs/tool/text_cyrillic.md`, `clacoto-tools/docs/tool/text_emoji.md` |
| `http_/`, `ssh_/`, `net_/` | `clacoto-tools/docs/tool/media_http_card.md`, `clacoto-tools/docs/tool/http_graphql_drift.md`, `clacoto-tools/docs/tool/ssh_fleet.md`, `clacoto-tools/docs/tool/net_serve.md`, `clacoto-tools/docs/tool/net_sockets.md`, `clacoto-tools/docs/tool/net_sub.md`, `clacoto-tools/docs/tool/net_who.md`, `clacoto-tools/docs/tool/net_wireguard.md` |
| `page_/`, `panel`, `tests_panel` | `clacoto-tools/docs/tool/page_slice.md`, `dashboard/README.md`, `clacoto-tools/docs/tool/tests_panel.md` |
| `git_/`, `journal_`, `round_`, `cli_`, `docker_`, `plugin` | `clacoto-tools/docs/tool/git_conflict.md`, `clacoto-tools/docs/tool/journal.md`, `clacoto-tools/docs/tool/round_runner.md`, `clacoto-tools/docs/tool/cli_argparse.md`, `docker.md`, `docs/guide/plugin.md` |
| `deploy_/` | `docs/guide/deploy_ship.md`, `docs/rule/deploy.md`, `docs/rule/deploy_env.md`, `docs/tool/deploy_integrate.md`, `docs/tool/deploy_precheck.md`, `docs/tool/deploy_sha.md`, `docs/rule/deploy_blue_green.md` |
| `sql_/`, `mysql_`, `qdrant/` | `docs/rule/database.md`, `docs/rule/api.md`, `docs/rule/auth.md`, `docs/guide/new_project.md` |
| `project_/` | `docs/guide/new_project.md`, `docs/rule/deploy_blue_green.md`, `docs/tool/project_probe_ssh.md`, `docs/guide/project_runtime.md`, `docs/tool/project_submodule.md`, `docs/tool/project_test.md` |
| `tool_/` | `docs/rule/llm_tool.md`, `docs/tool/tool_cost.md`, `docs/tool/tool_find.md`, `docs/tool/tool_report.md`, `docs/tool/tool_typo.md` |

From the code rules, most often missed:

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
one exists it re-exports the public names. Purposes — `docs/guide/clacoto.md` §4.

- Imports are short: `from mysql_ import mysql_query`, never `from clacoto.mysql_ import …`.
- Foundations (`config_`, `logging_`) sit below every namespace. `project_root()` comes from the
  module's own location; module CLIs: `tool_catalog --cli`, `cct list`.