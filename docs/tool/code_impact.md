# Code Impact — where a name stands, and what to remove with it

> `code_impact` lists every place a name occurs across code, markup, tests and docs;
> `code_strip` removes the entries that were whole and names the tails; `code_wording`
> finds the prose that still describes the old meaning.

Search: where a name is used across layers, impact of a rename, remove a feature and its tails, stale wording after a rename

## 1. What it is for

Removing or renaming a name leaves lines in four layers: Python code, JS and page
templates, tests, docs. One grep over one layer catches two of four. The tools answer the
same question in the order a change needs it: where does the name stand, what goes with
it, and what prose still tells the old story.

`code_wording` is about the second kind of stale text: the name is still live, but the
meaning moved. It lists where the name is described in words — comments, docstrings and
`.md` — and leaves the judgment "is this old already" to a human.

## 2. Commands

```bash
PYTHONPATH=src:. python3 -m clacoto.code_.code_impact companion_id --root .   # all layers
PYTHONPATH=src:. python3 -m clacoto.code_.code_impact companion_id --layer docs

PYTHONPATH=src:. python3 -m clacoto.code_.code_strip companion_id src/          # report only
PYTHONPATH=src:. python3 -m clacoto.code_.code_strip companion_id src/ --apply  # strike entries

PYTHONPATH=src:. python3 -m clacoto.code_.code_wording --root .                 # names from the diff
PYTHONPATH=src:. python3 -m clacoto.code_.code_wording send_every --root .      # named directly
```

`code_impact` exits 1 when the name was found nowhere. `code_strip` writes only with
`--apply`; without it the report says what would be removed. `code_wording` takes its
names from the leaving diff (`--base`, default `origin/master`) when none are passed.

## 3. How it works

`code_impact` searches a whole word across `.py`, `.js`, `.mjs`, `.jsx`, `.ts`, `.tsx`,
`.vue`, `.html`, `.htm`, `.css`, `.scss`, `.md`, `.sql`, `.json`, `.yml`, `.yaml`, `.toml`
and `.sh`. The shell files are there because projects embed Python in `deploy.sh`; without
them a working function looked dead to `code_dead`. Results are grouped by layer in editing
order: code, markup, tests, docs; the JS-family, page-template and style files
(`.js`, `.mjs`, `.jsx`, `.ts`, `.tsx`, `.vue`, `.html`, `.htm`, `.css`, `.scss`) are markup.

`code_strip` sits above `code_impact`'s findings. A line where the name was a whole entry
(a dict key, an argument, a constant) is removed together with the continuous comment
block above it; a line where the name is only part of a surviving line or prose stays for
the human and is named in the report. The removal is deliberately whole: half a comment
block without the neighbouring entry reads as a live explanation of what survived.

`code_wording` walks `.py` and `.md`, reads prose positions by parsing (so a code line
does not count), and reports `{name, kind, where, text}` with `kind` comment, docstring or
doc. The context around a diff hunk is looked at too (`-U3`): an edit scares not only the
new line but also what lies nearby.

## 4. Known problems

- **`code_impact` knows nothing about a concrete project**: the name is any, the root is
  passed by the caller.
- **Nested functions count** in the function view; a file with a syntax error is skipped
  silently.
- **`code_strip` is not a full cleanup.** Only whole entries and their comment blocks are
  removed; partial lines and prose stay and must be edited by hand.
- **`code_wording` is silent about callers** — that is `code_impact`'s job. It answers only
  where the name is described in words.
- **A code line does not count as prose**: `send_every = ...` lower in the file is code, not
  a description.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          510de493
code_impact   3c794722
code_strip    709c8eb0
code_wording  7b3d3ae8
-->
