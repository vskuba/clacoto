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

| Editing | Read (`docs/` or `clacoto-tools/docs/`) |
|---------|------|
| `adb_` | `clacoto-tools/docs/mobile_hardware.md`, `clacoto-tools/docs/mobile_device.md`, `clacoto-tools/docs/mobile_rec.md`, `clacoto-tools/docs/mobile_control.md`, `clacoto-tools/docs/mobile_steps.md`, `clacoto-tools/docs/mobile_emulator.md` |
| `pdf_/`, `docx_/` | `clacoto-tools/docs/pdf_tooling.md`, `clacoto-tools/docs/pdf_report.md`, `clacoto-tools/docs/docx.md` |
| `web_/`, `mail_wait` | `clacoto-tools/docs/web_shot.md`, `clacoto-tools/docs/web_peek.md`, `clacoto-tools/docs/web_signup_flow.md`, `clacoto-tools/docs/web_gallery.md`, `clacoto-tools/docs/web_grab.md` |
| `image_/`, `insta_`, `tiktok_`, `video` | one `image_*.md` page per module, plus `clacoto-tools/docs/insta.md`, `clacoto-tools/docs/tiktok.md`, `clacoto-tools/docs/video.md` |
| `js_/` | `clacoto-tools/docs/js_check.md`, `clacoto-tools/docs/js_test_skip.md`, `clacoto-tools/docs/js_mask.md` |
| `browser/` | `clacoto-tools/docs/browser_control.md`, `clacoto-tools/docs/browser_page.md`, `clacoto-tools/docs/browser_scenario.md` |
| `cloudflare_`, `font_/` | `clacoto-tools/docs/cloudflare.md`, `docs/font_tooling.md`, `clacoto-tools/docs/image_font_pick.md` |
| `ai_/`, `ai_thread` | `clacoto-tools/docs/comfyui_gen.md` §3, `clacoto-tools/docs/ai_mask.md`, `docs/llm_rules.md`, `clacoto-tools/docs/vision_llm.md` |
| `apk_`, `google_drive_/`, `comfyui_/` | `clacoto-tools/docs/apk_inspect.md`, `clacoto-tools/docs/google_drive.md`, `clacoto-tools/docs/comfyui_gen.md`, `clacoto-tools/docs/comfyui_trainer.md` |
| `whatsapp/`, `text_*` | `clacoto-tools/docs/whatsapp.md`, `clacoto-tools/docs/text_humanize.md`, `clacoto-tools/docs/translate.md`, `clacoto-tools/docs/text_cyrillic.md`, `clacoto-tools/docs/text_emoji.md` |
| `http_/`, `ssh_/`, `net_/` | `clacoto-tools/docs/http_card.md`, `clacoto-tools/docs/http_graphql_drift.md`, `clacoto-tools/docs/ssh_fleet.md`, `clacoto-tools/docs/net_serve.md`, `clacoto-tools/docs/net_sockets.md`, `clacoto-tools/docs/net_sub.md`, `clacoto-tools/docs/net_who.md`, `clacoto-tools/docs/net_wireguard.md` |
| `page_/`, `panel`, `tests_panel` | `clacoto-tools/docs/page_slice.md`, `docs/panel.md`, `clacoto-tools/docs/tests_panel.md` |
| `git_/`, `journal_`, `round_`, `cli_`, `docker_`, `plugin` | `clacoto-tools/docs/git_conflict.md`, `clacoto-tools/docs/journal.md`, `clacoto-tools/docs/round.md`, `clacoto-tools/docs/cli_argparse.md`, `docker.md`, `docs/plugin.md` |
| `deploy_/` | `docs/deploy_rules.md`, `docs/deploy_integrate.md`, `docs/deploy_sha.md` |
| `sql_/`, `mysql_`, `qdrant/` | `docs/database_rules.md`, `docs/api_rules.md`, `docs/auth_rules.md`, `docs/new_project.md` |
| `project_/` | `docs/new_project.md`, `docs/deploy_rules.md`, `docs/project_probe_ssh.md`, `docs/project_runtime.md`, `docs/project_submodule.md`, `docs/project_test.md` |
| `tool_/` | `docs/tool_rules.md`, `docs/tool_cost.md`, `docs/tool_find.md`, `docs/tool_report.md`, `docs/tool_typo.md` |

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