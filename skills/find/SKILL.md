---
name: find
description: Find a ready-made tool in the Clacoto shared layer before writing your own code — "find a tool", "is there something ready", "how to send a telegram/screenshot/a query to a database", any idea for which you would want to write or google something. Also when a new helper, script, or wrapper appears in a project.
---

# Find the ready-made: /clacoto:find <words>

The argument is what you need done, short and in your own words — **query in English; translate
the user's words first** (`/clacoto:find capture a page screenshot`). Empty — ask the human one
phrase.

1. Before searching, split the need into atomic actions yourself — one action per step; mark your own work (editing code, reasoning) as agent work; send the steps in one cct find call.

   Run the search (the plugin entry point is in PATH; in a project set up via `cct_setup` the
   same result is from `cct find`):

   ```bash
   cct find "<phrase>"
   cct find "<first action>" "<second action>" "agent: edit the report generator"
   ```

   One short question by a word from the description, without noisy words: "commit-message",
   not "check the commit-message" — two extra words smear the ranking.

2. Read the candidate's docstring fully: half of the "not the right ones" turn out to be the
   right ones. Found almost what you need — refine what you found, don't write a second one
   beside it.

3. An empty answer is not "there is no ready-made", but "I asked with the wrong words":
   `cct find --map` shows the map of namespaces — ask by it.

4. Nothing found and the tool is truly needed — `/clacoto:tool-new` (first the project's
   `.clacoto/`, the layer's `.clacoto/core/` — if it will survive a move to another project).

⚠ A plugin install is a read-only cache of the repository: universal tools here cannot be
edited, only read. In a project with the submodule `.clacoto/core/` edits go into the submodule.