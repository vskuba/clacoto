# CLAUDE.md

Guidance to Claude Code when working in this repository. Documentation, docstrings,
commits and this file are English; identifiers are Latin.

## What this repository is

`clacoto` is a **shared library layer** wired as a submodule into every project at
`<project root>/.clacoto/core`. There is no application or entry point: projects import
the namespace folders directly. So:

> **An edit here is an edit of all projects at once, and their tests do not run here.**

- A new parameter with a default is safe; **changing a public signature is not** —
  neighbours call it the old way and break silently.
- Knowledge of a specific project (tables, roles, states) never comes here.
- Edits, `docs/` included, are committed **here**; in the project only the submodule
  pointer moves, by a separate conscious commit.

## Rules that must be followed

The digest of universal rules lives in `docs/` — the **single source**; projects get it via
`.claude/docs-common -> ../.clacoto/core/docs`; table of contents — `docs/readme.md`
(`new_project.md`, `frontend_rules.md`, `frontend_check_rules.md`, `deploy_rules.md` are
about a consumer project, not about editing here; `testing_rules.md` is the project's
integration suite — the layer's own suite lives here, see «Commands»).

Before editing **any** code, read: `docs/code_rules.md` (naming, privates at the bottom,
file splitting — mandatory), `docs/clacoto.md` (layer boundaries, double import, caution
with signatures), `docs/tool_rules.md` §1 (where to write code: shared library or project
tools), `docs/docs_rules.md` (documentation format, if `docs/` is edited).

Then the doc of what you edit: a «how this module is built and what people tripped on»
page may not exist — but if it does, reading it is mandatory, otherwise the pitfalls are
collected anew:

| Editing | Read (in `docs/`) |
|---------|------|
| any `adb_` with coordinates/pixels | `mobile_hardware.md` — px/dp, downsampling |
| `adb_` snapshot, passport, burst, rec | `mobile_device.md`, `mobile_rec.md` |
| `adb_ui`, `adb_input`, `adb_app`, `adb_log`, `adb_step`, `adb_state`, `adb_crop` | `mobile_control.md` (§8 — `adb_cdp`, WebView via CDP), `mobile_steps.md` |
| `adb_emu` | `mobile_emulator.md` |
| `pdf_/` (incl. `pdf_report`), `docx_/` | `pdf_tooling.md`, `pdf_report.md`, `docx.md` — child order in `w:pPr`/`w:sectPr` is schema-fixed: Word refuses where LibreOffice opens |
| `web_shot`, `web_probe`, `web_peek` | `web_shot.md`, `web_peek.md` |
| `web_signup`, `web_wall`, `web_ledger`, `mail_wait` | `web_signup_flow.md` |
| `web_gallery`, `web_grab`, `insta_`, `tiktok_`, `image_sbi` | `web_gallery.md`, `web_grab.md`, `insta.md`, `tiktok.md`, `image_sbi.md` |
| `js_/` | `js_check.md`, `js_test_skip.md`, `js_mask.md` |
| `browser_/` | `browser_control.md`, `browser_page.md`, `browser_scenario.md` |
| `cloudflare_` | `cloudflare.md` |
| `font_/` | `font_tooling.md`, `font_pick.md` |
| `image_/` (each module) | its page: `image_tooling.md`, `image_uri.md`, `image_scan.md`, `image_fix.md`, `image_frames.md`, `image_layout.md`, `image_svg.md`, `image_tone.md`, `image_glass.md`, `image_pair.md`, `image_grain.md`, `image_unique.md`, `image_body.md` (`body_/`) |
| `ai/` (`ai_face`, `ai_look`, `ai_landmark`, `ai_enhance`, `ai_mask`) | `comfyui_gen.md` §3, `ai_mask.md` |
| `ai/provider/`, `ai_thread`, `ai/vision/` | `llm_rules.md`, `vision_llm.md` |
| `apk_` | `apk_inspect.md` |
| `google_drive_/` | `google_drive.md` |
| `comfyui_/` (incl. `trainer/`) | `comfyui_gen.md` (§5 — collection acceptance), `comfyui_trainer.md` |
| `whatsapp_/` | `whatsapp.md` — unofficial channel; session keys = access to the number |
| `text_humanize`, `html_translate`, `text_cyrillic`, `text_emoji` | `text_humanize.md`, `html_translate.md`, `text_cyrillic.md`, `text_emoji.md` |
| `project_submodule`, `project_test`, `project_tools`, `project_setup` | `project_submodule.md`, `project_test.md`, `project_tools.md` §0 (`cct` entry point, `init`/`setup`) |
| `project_keys`, `project_env`, `project_services`, `project_db`, `project_run_artifact` | `project_tools.md` §7–8 |
| `project_report`, `project_release` | `project_tools.md` §17–18 |

From `code_rules.md`, the digest of what is violated most often (full text and
rationale — there):

- Public function prefix = the file's namespace (`adb_ui_find` in `adb_ui.py`); a trailing
  underscore in the file name is not part of the prefix. Privates (`_prefix`) — below all
  publics, at the end of the file. Constants — `UPPER_CASE` with the namespace prefix.
- **No Cyrillic in identifiers**; prose — English.
- A public function has a docstring whose first line says why to call it, in the words
  people search it by; a pitfall — a mandatory `⚠` block there.
- File ~150–200 lines; splitting — by GRASP + DDD, boundaries by domain.
- **Historic exceptions are not «fixed»** (renaming breaks neighbours): `logger_info`,
  `translate_text`, `add_text_to_image`, `auth_*` in `tools/web/auth_/auth_primitive.py`.
- Commit style — as in history: `<module>: <what changed and why>`.

## Search for something ready first, then write

About 1,600 public functions, no shared registry — so a second variant of an existing
function is written unnoticed, and with it the pitfalls are collected anew. **Before adding
a function, file or namespace — list what exists**; what is found: **extend, do not
duplicate; call by import, do not copy; if nothing exists, pick the layer first**
(universal here, project-specific stays in the project — `docs/tool_rules.md`, §1).

```bash
cct find "what needs to be done"                   # from a consumer project: its tools first, the layer below
PYTHONPATH=. python -m tool_.tool_find "what needs to be done"   # in the layer: functions and topics by intent
PYTHONPATH=. python -m tool_.tool_find --map       # words found nothing — namespace map
```

Heavy stack goes in lazily, inside the function; a new name takes the namespace prefix.

## Commands

The layer has its own suite (~7400 tests next to the code; `conftest.py` lays out the
paths, so a clean `python -m pytest` runs from the root):

```bash
.venv/bin/python -m pytest -q -p no:cacheprovider -n 8   # the whole suite; one file or package — without `-n`
PYTHONPATH=. .venv/bin/python -m ai.vision.ai_vision describe <file>  # a module CLI: the check of an edit
```

`-n auto` on many cores is slower — process startup eats it. ⚠️ Heavy packages are imported
**lazily, inside functions**, so an import does not check dependencies — check an edit of
`pdf_`, `font_`, `tools/dev/ai/` by a call of the function or CLI.

Recreate the layer venv: `python3 -m venv .venv && .venv/bin/pip install -r requirements-tools.txt`.
Requirements: `requirements.txt` (core — Pillow, numpy), `-vision` (pydantic-ai),
`-doc` (pdf_, font_), `-rerank` (optional search reranker and semantic top-up), `-tools` (everything for agent tools, without torch); in a project —
one line `-r .clacoto/core/requirements.txt` (details — `docs/readme.md`, §Dependencies).

Machine checks of the conventions (traces of a failed edit, private above public,
Cyrillic in names, a public function without a docstring) — `docs/code_rules.md`,
§"Automatic checks"; run `PYTHONPATH=. python -m tool_.tool_typo` before any commit of
text. Known mismatch: `tools/data/qdrant_/qdrant_.py` (private above public) — fixed at
the next edit of the file; «agreed exceptions» are not created.

## Architecture

**Imports — only the short form**, `from mysql_.mysql_ import ...`, never
`from clacoto.mysql_.mysql_ import ...`: both roots sit on `PYTHONPATH`, and under two
names the module loads twice — two module objects, two pools, dead singletons; the test —
`import mysql_.mysql_ as a, clacoto.mysql_.mysql_ as b; assert a is b`. Details —
`docs/clacoto.md`, §2.

**Layout:** `tools/<topic>/<namespace>_/` (six topics: data, web, media, service, system,
dev), `hooks/` (Claude Code hooks, the `claude_hook` package; the gates in
`hooks/claude_hook/gate/`), `scripts/` (plugin code, `claude_plugin`). A project puts only
the layer root on the path; `clacoto_path.py` (called from `sitecustomize.py`, the root
`conftest.py` and the hook wrappers) lays these floors out on `sys.path`, which is why
`PYTHONPATH=. python -m tool_.tool_find` works from the root. Plugins live outside the
layer, each in its own marketplace.

**The project root is computed from the module's location** (`project_.project_root()`),
not from cwd — the latter finds a foreign `.env` in the home directory. In a consumer it is
`<root>/.clacoto/core/tools/dev/project_/…` walked up; in this checkout the layer is the
root, so everything environment-dependent is checked inside a real project. Entry points
run by direct path fix their `sys.path` in the first lines. Details — `docs/project_runtime.md`.

**Dependencies between namespaces:** `config` and `logging_` are the foundation (everyone
imports them, no reverse dependency); above — independent namespace folders, no registry,
projects import what they need; heavy deps — lazy, inside functions. The current list —
`ls tools/*/`, not this file; purposes — `docs/clacoto.md`, §3.

`tools/dev/ai/` — providers as strategies behind a priority + fallback registry; `ai_thread`
— the dialogue thread, `ai/vision/` — frame recognition (`docs/llm_rules.md`, `docs/vision_llm.md`).
`tools/web/browser_/` — the only package a project **raises, not calls**: an edit here
restarts the service and kills all sessions; a new endpoint appears in all projects at once
(`docs/browser_control.md`).

One-off action in a project — through `project_` and `mysql_query`, not a composite
command with `cd` and a password in the arguments; two roots: `project_root()` — yours,
`project_main_root()` — what the orchestrator remembers by directory
(`docs/project_runtime.md`).

Module CLIs and functions — by inventory, not by table: `PYTHONPATH=. python -m tool_.tool_catalog --cli`
here, `cct list` in a project; each module answers `python -m <ns>.<module> --help`.
