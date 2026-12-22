# Docs Rules — documentation format

> Documentation is written for whoever opens the file to **get a task done**, not to
> admire the architecture. A rule enters the file after someone stepped on the rake —
> together with the explanation of why it is a rake.

## 1. Folder separation

| Folder | Contents | Test |
|-------|-----------|---------|
| `docs-common/` | universal rules | copied into a new project without edits |
| `docs/` | the specific project's device | contains table, port, file names |

**Portability test:** if the project specifics cannot be removed from a file without losing
meaning — the file is project-specific. General rules say not "`migrations/20260101000000_initial_schema.sql`" but "the single
DDL file"; not a container name but "the application container".

The reverse holds too: a general rule is not duplicated in project documentation. A project file
**references** the general one and describes only how the project differs from the rule.

## 2. File structure

```markdown
# <Title> — <subheading in one line>

> The essence in one or two sentences. Read instead of the whole file when there is no time.

## 1. <Section>
...

## Rakes
1. **<Symptom>** — <cause/consequence>
```

Mandatory elements:

- **H1 with a subheading** — so the contents line already says what the file is about
- **a blockquote summary** right after the H1 — the file's main rule
- **numbered sections** — convenient to reference in discussion
- **a "Rakes" section** — the reason the file was written at all
- **a checklist** where there is a repeating procedure
- **check commands**, if the rule can be checked by machine

## 3. Tone

1. **Rule + reason.** A rule without a reason is broken at the first inconvenience. One phrase
   "otherwise X will happen" holds better than the word "mandatory".
2. **Assertively, in the present tense.** "The schema lives in one file", not "the schema
   should be placed".
3. **Show ❌ and ✅ as a pair.** A wrong example next to a right one reads faster
   than a paragraph of explanations.
4. **A table instead of enumerating the homogeneous.** Files, fields, statuses, correspondences — into
   a table.
5. **Honest about gaps.** Not implemented, not verified, a known problem — written
   plainly. A silenced gap is found during an incident.
6. **No padding.** "It is important to note", "as is well known", "in modern development" — delete.

## 4. What documentation does not contain

- **Secrets**: passwords, tokens, keys — not even "sample" ones, not even expired ones
- **Domains, IPs, internal addresses** — in general rules at all, in project ones — only if
  unavoidable
- **Personal data** and real user data in examples
- **Code retelling**: enumerating all of a module's functions goes stale within a week; what is
  described is purpose, contract and the non-obvious
- **Duplication**: one rule lives in one place, the rest reference it
- **Change history** — it is in git

## 5. File naming

Check the existing pattern in the target folder **before** creating the file (the same rule is
first in `code_rules.md`). Within one folder names are homogeneous: either all with a suffix, or
all without.

- lowercase, `snake_case`, extension `.md`
- **a tool doc's name — the module's full namespace**: `clacoto_tools/setting_/setting_state.py` →
  `clacoto-tools/docs/setting_state.md`, `clacoto_tools/image_/body_/body_.py` → `clacoto-tools/docs/image_body.md`; namespaces — only
  existing folders, invent nothing
- one file — one topic; the guideline is ~200 lines, exceeding it is a signal to split
- an index file (`readme.md`) with a contents table — so the folder reads without `ls`;
  the layer has two: `docs/readme.md` for the core and `clacoto-tools/docs/readme.md` for the
  universal tools

## 6. Keeping current

0. **Before a commit, prose is checked with the tool.** A second of work; the output must be
   clean:

   ```bash
   PYTHONPATH=. python3 -m clacoto.tool_.tool_typo
   ```

   It catches traces of a bad edit — a swapped letter from another alphabet (`косинуc` with
   a Latin `c`, invisible to the eye), words glued during insertion (`вcwd`, `иTokenizer`),
   a word repeated in a row. ⚠ **A clean output means "no mechanical traces", not
   "the text is error-free"**: it does not check spelling or agreement — for those
   there is `--prose` and a live reader. Details and limits — `tool_typo.md`.

1. **The behavior edit and the documentation edit — one commit.** Separated in time, they
   never meet.
2. **A stale file is worse than a missing one**: a missing one makes you read the code,
   a stale one makes you believe a lie.
3. A file that lost relevance is **deleted**, not left "just in case".
4. The index holds only existing files. A line in the index for a file not yet created is allowed
   only as an explicitly marked plan.
5. The "Rakes" section grows as things happen: stepped on twice — written down.

## 7. A new tool brings its own page

A tool without a page is found only by reading code — and reading code is exactly what
documentation exists to avoid. Therefore **a new namespace or tool ships as a set**, and the set
goes in one commit:

| What | Where | Why |
|-----|------|-------|
| docstrings of public functions | next to the code | the call contract; format — `code_rules.md`, §7 |
| the page `<name>.md` | `clacoto-tools/docs/` for code in `clacoto-tools/clacoto_tools/`; `docs/` for core code | the module's device, work order, rakes; the page lives with the package that owns the code it describes |
| a line in the folder's `readme.md` | `clacoto-tools/docs/readme.md` for a tools page; `docs/readme.md` for a core page | without it the page is not found |
| a line in the root `CLAUDE.md` table | repository root | what to read before editing the namespace |

Separated across commits, the code and the documentation never meet (§6.1).
A universal tool page stays in the core `docs/` only when it describes the core itself; the
precheck `docs` check stops a page whose name matches a module, or is listed in the index of the
other folder.

**A page is mandatory for what is called by hand**: there is a CLI, there are modes, there is a call
order. A wrapper of three functions without rakes gets by with docstrings — giving it a file
means breeding an index with nothing to fill it.

### 7.1 The boundary between a docstring and a page

They answer different questions — this is a division of labor, not duplication:

- **a docstring** — the contract of one function: what it accepts, what it returns, what you can trip on;
- **a page** — the module's device: what it is built of, in what order to call, why so.

That is why retelling the function list on a page stays forbidden (§4): it goes stale
within a week, while a docstring lives next to the code and is edited with it.

```text
❌ "Function image_tone_rows(path, rect, chan) returns a list of tuples (y, median)"
✅ "Tone is measured by rows, not by area: a band gives itself away by a jump of the
    g-b median, and the jump's threshold is the only thing tuned here"
```

## Rakes

1. **Project specifics in general rules** — the file cannot be moved, the rule dies
2. **A rule without a reason** — broken at the first inconvenience
3. **Documentation as a separate "later" commit** — "later" never arrives
4. **Code retelling** — goes stale faster than it is written
5. **One rule in three files** — three versions of the rule, two wrong
6. **A secret "for example"** — forever in the git history
7. **A silenced gap** — discovered by an incident, not by reading
8. **A swapped letter from another alphabet** — never caught by eye, only by machine
   (`tool_typo.md`); in a docstring it lives for years and pollutes the search corpus