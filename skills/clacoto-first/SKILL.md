---
name: clacoto-first
description: Ask the shared Clacoto layer whether something ready exists — before writing any new function, helper, wrapper, script, utility or namespace, and before reaching for grep. Also for tasks about screenshots, adb and phones, images and video, mysql, http and retries, browsers, pdf, ssh, docker, comfyui, config and .env, telegram: almost all of it already lives in the layer.
---

# First search for something ready in clacoto

The shared layer has nearly five hundred functions; it has no registry and no single entry point. **A second variant of an existing function is usually written not from laziness, but because the first one was not found.**

There is one entrance: say in words what needs to be done.

## 1. Ask

```bash
PYTHONPATH=.clacoto/core python -m tool_.tool_find "take a phone screenshot"   # from the project
PYTHONPATH=.          python -m tool_.tool_find "take a phone screenshot"   # from clacoto itself
```

A task of several actions — as a chain, one step per action; a step carries 2–3
phrasings joined by `|`, they vote. Look at both finds of the step, `⚠ weak` — ask again:

```bash
PYTHONPATH=.clacoto/core python -m tool_.tool_find_steps \
  "rewrite the report in plain language | humanize the text, then assemble a PDF, then send it over WhatsApp | draft for the client"
```

A second and a half. The inventory is gathered by walking the tree on the fly — there is no index on disk,
nothing to go stale: a function renamed yesterday is visible today already.

The layer is not in place (`ModuleNotFoundError: No module named 'tool_'`) — it means the project
connects it as a submodule and it is not checked out: `git submodule update --init --recursive`.

## 2. Ask briefly

The search is **lexical**, it catches morphology, not meaning. Hence the rules of the question:

- one short intention, not a sentence;
- a word from the inventory: `«commit message»`, not `«check the commit message»`;
- two noisy words already blur the ranking — better two separate questions than one
  long one.

The words gave nothing — `--map` will show the map of the namespaces and topics, search further by it:

```bash
PYTHONPATH=.clacoto/core python -m tool_.tool_find --map
```

## 3. Read the answer

The output is of two kinds, and they answer different questions:

| | what it is | why |
|---|---|---|
| 🔧 | a public function, the path and the first line of the docstring | **what does it do** |
| 📄 | a topic from `docs/` | **how it is built and what people already tripped on** |

People usually come for the second, but call the first, so both halves lie in the inventory. The `[CLI]`
mark means the module has an entry point: `python -m <module> --help`.

Found — open the file and read the docstring whole (the `⚠` block there is about the pitfalls), and the topic
from `docs/` — read before calling. The import is short, without the layer folder prefix
(`clacoto.`): `from config.config import config_get`.

## 4. When there is truly nothing

Only then write your own — by `docs/code_rules.md`: the function prefix = the file namespace,
privates at the bottom, the docstring is mandatory. A new tool of common use goes into the layer, not
into the project — the rules of editing the layer are in `.clacoto/core/CLAUDE.md`.

⚠ The function was found by search, but the project does not have it (the project's `.clacoto/core/` does not have its file) —
this is a lagging submodule pointer, not the absence of the function. It is cured by moving the pointer,
not by rewriting: in the project `git -C clacoto fetch && git -C clacoto merge
--ff-only origin/master`, then `git commit -- Clacoto` as a separate commit.
