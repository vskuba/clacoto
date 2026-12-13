---
name: code-map
description: Code visualization — build an HTML page from a code folder, where the logic is visible as diagrams for a human who does not read the code (what each function does in simple words, steps with arrows and "yes/no" branches, problems on the steps), and publish it as a link. Call it at /code-map <folder> and at requests "show the code logic", "code flowchart", "code visualization", "code into a picture", "what does this folder do", "code map".
---

# /code-map <folder> — code visualization

The argument is a path to a folder (or files) with code; you may add `--no-describe` (without model descriptions),
`--title <name>`. Empty — ask for the path.

1. Build the page with one command:

   ```bash
   code-map <folder>                 # → ~/code-maps/<folder name>/index.html and artifact.html
   ```

   ⚠ A new folder — minutes (the local model gx10 writes the function descriptions, ~15 s per function,
   cache `~/.cache/code_map/describe.json`); a repeat — seconds. A folder that is not in
   `~/code-maps/` — launch it in the background (`run_in_background`) and tell the human in one line that
   the first run is going and roughly how long to wait; wait for the notification, do not poll.
2. The last line of the output — the path to `index.html`; above it — the number of files, scenarios and findings.
   A "no such path" error — ask for the path again.
3. Publish `artifact.html` from the same directory with the Artifact tool (the first time — with `icon: "map"`;
   the same folder again — the same file path, the link will be saved).
4. Answer the human: the link, how many files and functions were analyzed, how many findings and the heaviest
   of them in one line (the file and what is wrong). Without retelling the whole page.

How the page is built and what the findings mean — `docs/code_map.md` of the shared layer (`clacoto`).
