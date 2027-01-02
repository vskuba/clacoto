---
name: setup
description: Spread the shared Clacoto layer into this project — "connect clacoto", "install the layer into the project", "make cct find available here", "set up the Claude Code checkpoints in the project". One cct_setup command with an explanation of the steps and a readiness check.
---

# Spread the layer into the project: /clacoto:setup

The plugin gives the search and the checkpoints for the whole machine, but the project's tools and its `.env` live
in the project: connect the layer here. The layer is a git submodule, so step 0 is about it.

1. If the submodule `.clacoto/core/` (or the old `clacoto/`, `py_modules/`) is not connected yet — **ask for
   permission** and add it (a change of the repository composition — not silently):

   ```bash
   git submodule add https://github.com/vskuba/clacoto .clacoto/core
   ```

   If the project already has the layer under another name or as an ordinary directory — do not reconnect,
   say it as it is and move on with it.

2. Run the setup from the project root (if the binary is not in PATH — `.clacoto/core/src/clacoto/project/bin/cct_setup`):

   ```bash
   cct_setup --claude-hooks
   ```

   It creates `.clacoto/`: the `cct` entry point, `src/` with an example tool,
   an `.env` skeleton, a section in `CLAUDE.md`; on bare python it creates `.venv` and installs
   `requirements-tools.txt`.
   If the clacoto plugin is enabled, `--claude-hooks` will say itself "the hooks are not needed" and skip
   the settings.json write — this is normal, the plugin already brought them.

3. Read the output checklist: the ❌ lines — the list of what is not ready yet (keys in
   `.env.local`, permissions), each with a fix command. Repeat `cct_setup` until the ❌ run
   out.

4. The `Semantic search` line (➖ `missing: …`) is a suggestion, not a failure: search by
   words already works. When it says missing, tell the human what it gives — search by
   meaning, recognising the same request in other words — and what it costs: about
   720 MB, once per machine, everything runs locally. **Ask for permission**, and only
   after a yes run:

   ```bash
   cct tool_.tool_semantic_deps --apply
   ```

   On a no, go on: search by words works, and the line stays ➖ until the download happens.

5. Check: `cct find "page screenshot"` should return candidates.

6. Optional, asked and never done by itself: the test sandbox. When the project has a pytest suite,
   offer to connect it — one command adds the import-guarded isolation block to the root conftest,
   the package to the development dependencies, and installs it into the project's interpreter:

   ```bash
   python -m clacoto_tools.tests_.tests_connect --apply
   python -m clacoto_tools.tests_.tests_connect --check
   ```

   On a yes, run `--apply` and then `--check`; on a no, say nothing more. Details —
   `clacoto-tools/docs/guide/connect_test_sandbox.md` of the layer.

Details — `docs/guide/getting_started.md` and `docs/guide/plugin.md` of the layer (the link in the plugin cache:
`${CLAUDE_PLUGIN_ROOT}/docs/`).
