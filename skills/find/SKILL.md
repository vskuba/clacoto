---
name: find
description: Search for a ready tool in the shared Clacoto layer before writing your own code — "find a tool", "is there something ready", "how to send telegram/a screenshot/a query to a database", any idea for which you would write something or google it. Also when a new helper, script or wrapper appears in the project.
---

# Find something ready: /clacoto:find <words>

The argument — what needs to be done, short and in your own words (`/clacoto:find take a page
screenshot`). Empty — ask the human for one phrase.

1. Run the search (the plugin entry point is in PATH; in a project spread through `cct_setup`,
   the same result is at `cct find`):

   ```bash
   cct find "<phrase>"
   ```

   One short question with a word from the description, without noisy words: "commit message", not
   "check the commit message" — two extra words blur the ranking.

2. Read the candidate's docstring whole: the "wrong" half turns out to be the right one.
   Found almost what you need — polish the found one, do not write a second one next to it.

3. An empty answer — not "nothing is ready", but "I asked with the wrong words":
   `cct find --map` will show the map of the namespaces, ask by it.

4. Nothing was found and the tool is truly needed — `/clacoto:tool-new` (first the
   project `.clacoto/`, the layer `.clacoto/core/` — if it will survive a move to another project).

⚠ The plugin install is a read-only cache of the repository: universal tools have nowhere to be
edited here, only read. In a project with the submodule `.clacoto/core/` the edits go into the submodule.
