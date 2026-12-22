---
name: tool-new
description: Create a new tool in the shared layer — "create a tool", "add a function to the layer", "make this available in other projects", after /clacoto:find found nothing and the thing is needed for the long run. Project vs universal decision, names, a test, a check that it is found.
---

# Create a tool: /clacoto:tool-new <what it should do>

0. First `/clacoto:find` with the same idea: a second variant of an existing function is written
   because the first one was not found. An empty search output — only then come here.

1. **Choose the place.** Will it survive a move to another project without edits — universal
   (`.clacoto/core/<topic>_/`); tied to this project's addresses — project
   (`.clacoto/tools/<topic>_/`). In doubt — project; shared mechanics with addresses are split:
   mechanics into the layer, the thin wrapper with addresses into the project.
   ⚠ `loop.create_mode` (auto by default) lets the creation hook tell the agent to create a
   matured project tool directly; `loop.universal_create_mode=auto` grants the same for a
   universal (layer) tool in maintainer mode (ask by default). The two permissions are
   independent. In either auto mode commit in that checkout and report after; universal auto
   never pushes or publishes — publishing the public repository stays a manual step.

2. **Where to edit.** A universal tool — only in the git copy of the layer (the project's
   submodule or a repository checkout): the installed plugin cache is read-only and changes on
   update. In a project with the submodule: `cd .clacoto/core && git checkout master && git pull`
   — edit, test, commit. A universal auto creation commits in the maintainer checkout and never
   pushes or publishes; publishing the public repository, a push and `git add .clacoto/core` in
   the project stay manual steps with the human's consent (the repository is public: addresses,
   keys, and names of this project do not get into the layer).

3. **File and name.** `<topic>_<matter>.py` in the `<topic>_/` folder (a new folder needs an
   `__init__.py`) — the file's name carries objects only, never the deed; when the topic alone is
   the subject, the file is `<topic>_.py`. The public function = the file's stem (its trailing `_`
   not part of it) plus the deed: `note_book/note_book_page.py` → `note_book_page_take()`. Latin
   letters; the grammar and the order — the layer's `docs/rule/code.md`, the whole assembled
   shape — `docs/rule/tool_pattern.md`. The first line of the module docstring — what it does; below
   it a "Search: …" line with the phrases the tool will be called by (3–8 English phrases,
   comma-separated); the same line in every public function's docstring.

4. **A test beside it:** `<file>_test.py` next door — `note_book_page_test.py` beside
   `note_book_page.py` (in the layer — `pytest -q -n 4 <folder>`, in
   the project — `.venv/bin/python -m pytest .clacoto clacoto`). The test must not require a
   network, keys, or a live database.

5. **Check that it is found:** `cct find "<phrase from the docstring>"` (in the project —
   `cct find`) — the new tool on the first line. Query in English; translate the user's words
   first. Not found — fix the inventory in the docstring, not the search.

6. **Check the shape:** `cct code_.code_lint <file>` must exit 0 (`--fix` moves what drifted).
   The file is new, so every rule is a stop for it — no debt is granted to fresh code.