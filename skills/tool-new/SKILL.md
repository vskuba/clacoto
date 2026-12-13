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

2. **Where to edit.** A universal tool — only in the git copy of the layer (the project's
   submodule or a repository checkout): the installed plugin cache is read-only and changes on
   update. In a project with the submodule: `cd .clacoto/core && git checkout master && git pull`
   — edit, test, commit; push and `git add .clacoto/core` in the project — with the human's
   consent (the repository is public: addresses, keys, and names of this project do not get into
   the layer).

3. **File and name.** `<topic>__<deed>.py` in the `<topic>_/` folder (a new folder needs an
   `__init__.py`), public function `<topic>_<deed>()` — the file name = the function prefix, in
   Latin letters, rules — the layer's `docs/code_rules.md`. The first line of the docstring —
   what it does; below it a "Search: …" line with the phrases the tool will be called by
   (3–8 English phrases, comma-separated).

4. **A test beside it:** `<topic>_<deed>_test.py` (in the layer — `pytest -q -n 4 <folder>`, in
   the project — `.venv/bin/python -m pytest .clacoto clacoto`). The test must not require a
   network, keys, or a live database.

5. **Check that it is found:** `cct find "<phrase from the docstring>"` (in the project —
   `cct find`) — the new tool on the first line. Query in English; translate the user's words
   first. Not found — fix the inventory in the docstring, not the search.