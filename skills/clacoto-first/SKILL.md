---
name: clacoto-first
description: Ask the Clacoto shared layer whether something ready exists — before writing any new function, helper, wrapper, script, utility, or namespace, and before reaching for grep. Also for tasks about screenshots, adb and phones, images and video, mysql, http and retries, browser, pdf, ssh, docker, comfyui, config and .env, telegram: almost all of this already exists in the layer.
---

# Search the ready-made in clacoto first

The shared layer has no registry or entry point. **A second
variant of an existing function is usually written not from laziness, but because the first one
was not found.**

One entry: say in words what you need. **Query in English — translate the user's words first.**

## 1. Ask

Before searching, split the need into atomic actions yourself — one action per step; mark your own work (editing code, reasoning) as agent work; send the steps in one cct find call.

```bash
PYTHONPATH=.clacoto/core python -m tool_.tool_find "capture the phone screen"   # from a project
PYTHONPATH=.          python -m tool_.tool_find "capture the phone screen"   # from clacoto itself
```

A task of several actions — send the steps in order, one positional argument per action; mark
your own work as an agent step. Look at both findings of a step; `⚠ weak` — ask again:

```bash
PYTHONPATH=.clacoto/core python -m tool_.tool_find \
  "rewrite the report in plain language" "agent: edit the report generator" "assemble a PDF" "send it via WhatsApp"
```

A second and a half. The inventory is built on the fly by walking the tree — there is no index
on disk and nothing can go stale: a function renamed yesterday is visible today.

The layer is not in place (`ModuleNotFoundError: No module named 'tool_'`) — it is connected in
the project as a submodule and not checked out: `git submodule update --init --recursive`.

## 2. Ask short

The search is **lexical**: it catches morphology, not meaning. Hence the rules of the question:

- one short intent, not a sentence;
- a word from the inventory: `"commit-message"`, not `"check the commit-message"`;
- two noisy words already smear the ranking — better two separate questions than one long one.

The words gave nothing — `--map` shows the map of namespaces and topics; search by it:

```bash
PYTHONPATH=.clacoto/core python -m tool_.tool_find --map
```

## 3. Read the answer

Two kinds of output, answering different questions:

| | what it is | why |
|---|---|---|
| 🔧 | a public function, the path and the first line of its docstring | **what does it do** |
| 📄 | a topic from `docs/` | **how it is built and what already tripped people up** |

People usually come for the second and call the first, so the inventory holds both halves. The
`[CLI]` mark means the module has an entry point: `python -m <module> --help`.

Found — open the file and read the docstring fully (the `⚠` block there is about pitfalls); a
topic from `docs/` — read before calling. The import is short, without the layer folder prefix
(`clacoto.`): `from config.config import config_get`.

## 4. When there is truly nothing

Only then write your own — per `docs/code_rules.md`: function prefix = the file's namespace,
privates at the bottom, docstring is mandatory. A generally useful tool goes into the layer, not
into the project — the layer-edit rules are in `.clacoto/core/CLAUDE.md`.

⚠ The function was found by search, but it is not in the project (its file is not in the
project's `.clacoto/core/`) — this is a stale submodule pointer, not a missing function. It is
cured by moving the pointer, not by rewriting: in the project
`git -C clacoto fetch && git -C clacoto merge --ff-only origin/master`, then
`git commit -- Clacoto` as a separate commit.