---
name: tool-new
description: Create a new tool in the shared layer — "create a tool", "add a function to the layer", "make this available in other projects", after /clacoto:find found nothing and the thing is needed for a long time. The project vs universal decision, names, a test, a check that it is findable.
---

# Create a tool: /clacoto:tool-new <what it should do>

0. First `/clacoto:find` with the same idea: the second variant of an existing function
   is written because the first one was not found. An empty search output — only then here.

1. **Pick the place.** Will it survive a move to a foreign project without edits — universal
   (`.clacoto/core/<topic>_/`), tied to this project's addresses — project
   (`.clacoto/tools/<topic>_/`). In doubt — project; common mechanics with addresses are shared:
   the mechanics into the layer, the fine wrapper with the addresses into the project.

2. **Where to edit.** A universal tool — only in the git copy of the layer (the project's submodule
   or the repository checkout): the cache of the installed plugin is read-only and changes
   on update. In a project with a submodule: `cd .clacoto/core && git checkout master && git pull`
   — the edit, the test, the commit; the push and `git add .clacoto/core` in the project — with the human's consent
   (the repository is public: this project's addresses, keys and names do not get into the layer).

3. **File and name.** `<topic>_<deed>.py` in the `<topic>_/` folder (a new folder needs
   an `__init__.py`), the public function `<topic>_<deed>()` — the file name = the function prefix,
   in Latin, the rules — the layer's `docs/code_rules.md`. The first line of the docstring — what
   it does; below the line "Search: …" with the phrases by which the tool will be called.

4. **A test next to it:** `<topic>_<deed>_test.py` (in the layer — `pytest -q -n 4 <folder>`, in
   the project — `.venv/bin/python -m pytest .clacoto clacoto`). The test must not require
   the network, keys or a live database.

5. **Check that it is findable:** `cct find "<a phrase from the docstring>"` (in the project —
   `cct find`) — the new tool in the first line. Not found — fix the
   inventory in the docstring, not the search.
