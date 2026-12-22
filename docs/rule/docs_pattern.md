# Documentation pattern — the one shape of a page

> A page lives next to the code it describes, in one of four folders, answers one question and is
> found by its keywords. What breaks this shape does not land.

Search: write documentation, where to put a page, documentation template, page structure, split a long page

## 1. Before writing

1. **Search first:** `cct find --docs "<the question the page answers>"`.
2. A page on this question exists → extend it. A second page means two versions of one rule, and
   the reader cannot tell which one is right.
3. Nothing fits → choose the place (§ 2, § 3) and start from the template:
   `cct docs_.docs_lint --new <folder> <name>`.

## 2. Which repository

The page lives in the repository of the code it describes, in `docs/` at the root. Code and page
then change in one commit; in different repositories they drift apart.

| The page is about | It lives in |
|-------------------|-------------|
| a rule every package follows | the core, `clacoto/docs/` |
| a universal tool | `clacoto/clacoto-tools/docs/` |
| a plugin or a library | the `docs/` of its own repository |
| one project, one machine | that project; never a public repository |

Other repositories link to a page and never copy it. The build puts `docs/` into the pip package,
so search finds the page where no checkout exists.

**Not documentation**, and not kept in `docs/`: `README.md`, `CLAUDE.md`, skill files, plans,
drafts, reports.

## 3. Which folder

The folder is the question the reader came with:

| Folder | The question | One page is |
|--------|--------------|-------------|
| `guide/` | How do I do it? | one job, from the first command to the check |
| `rule/` | What is right, and why? | one topic; the shape of a file (`<kind>_pattern.md`) belongs here too |
| `tool/` | How does this tool work? | one module |
| `reference/` | Where do I look up a value? | one table or list |

`docs/` itself holds only `readme.md`. There are no other folders and no nesting: a deeper path is
one more place to guess.

A page that answers two of these questions is two pages. Steps go to `guide/`, the reasons behind
them to `rule/`, and each links to the other.

## 4. File name

- Lowercase `snake_case`, Latin letters, `.md`.
- The topic comes first, so pages of one topic stand together: `deploy_env.md`, `deploy_ship.md`.
- The folder is not repeated in the name: `rule/testing.md`, not `rule/testing_rules.md`.
- A `tool/` page carries the full namespace of its module:
  `clacoto_tools/image_/body_/body_.py` → `tool/image_body.md`.

## 5. The head of a page

Every page starts the same way, because search and the contents table read exactly these lines:

```markdown
# <Title> — <what it is about, in one line>

> <The main point in one or two sentences: enough for a reader with no time.>

Search: <phrase>, <phrase>, <phrase>

## 1. <Section>
```

| Part | Requirement |
|------|-------------|
| Title | one H1, with the explanation after the dash |
| Main point | the answer itself, not "this page describes…" |
| `Search:` | 3–8 phrases in the words of someone who does **not** know the page: the task or the symptom, not the file name |
| Sections | numbered `## 1.`, `### 1.1`; the heading says what is inside, because search returns it as `file § number` |

## 6. The body, by folder

| Folder | Required | Order |
|--------|----------|-------|
| `guide/` | numbered steps with commands; how to check the result; what to do when a step fails | before you start → steps → check → if it fails |
| `rule/` | a reason for every rule; ❌ and ✅ side by side where a mistake is likely | the rule → the reason → an example |
| `tool/` | purpose; how to run it; known problems | purpose → commands → how it works → known problems |
| `reference/` | one line on how to read the table; for a generated page, the command that renders it | the note → the table |

A `tool/` page does not list functions: their contract is in the docstrings, next to the code. The
page tells what a docstring cannot: the order of calls, why it is built this way, where it breaks.

## 7. Text

1. **A rule with its reason.** Without a reason it is broken at the first inconvenience.
2. **Present tense, what is true today.** "The schema lives in one file", not "should live". History
   is in git.
3. **Short sentences, plain words.** "It is important to note" and the like are deleted.
4. **A table for similar items**, a list for steps, a paragraph for a reason.
5. **Gaps are named.** What is not built or not checked is said plainly, otherwise an incident
   finds it.
6. **The language of the repository.** Clacoto packages are written in English.

A page never contains secrets, not even expired or sample ones, nor personal data. A public
repository also holds no private names, domains or addresses.

## 8. Length

| Lines | What it means |
|-------|---------------|
| up to 200 | normal |
| 201–300 | a warning: look for a second topic |
| over 300 | does not land: split it |

Split by question (§ 3), not by "part 1" and "part 2". Generated pages have no limit.

## 9. One fact, one place

| What two pages share | Verdict |
|----------------------|---------|
| the same `Search:` phrase | stop: both claim to answer one question |
| a copied run of text (12 words in a row) | stop: keep it in one page, link from the other |
| many rare words | warning, with both pages named: a person decides |

Common words weigh little: two pages about releases both say "version" and are not duplicates. Code
blocks and generated pages are not compared.

## 10. What is checked

`cct docs_.docs_lint <file|folder>` runs after a page is written and again before a branch lands.

| Stops | Warns |
|-------|-------|
| a wrong folder or file name | over 200 lines |
| no title, main point, `Search:` or section numbers | many rare words shared with another page |
| a missing required section (§ 6) | traces of history: "previously", "no longer" |
| a broken link, or a `§` that does not exist | a page about code of another repository |
| over 300 lines; a duplicate (§ 9) | |

Old pages are debt, not a wall: their violations do not hold a landing, new ones do. The contents
table in `docs/readme.md` is rendered from the page heads and is not edited by hand.

A machine cannot see whether a page is clear, true and about one thing. Someone other than the
author reads every new page for that.

⚠ **Not built yet:** `docs_lint`, `cct find --docs`, the contents table made from page heads, and
`docs/` inside the pip package. Until then this page is checked by eye.

## 11. Keeping it true

- The code and its page change in one commit. "Later" does not come.
- A page that no longer matches the code is fixed or deleted: a stale page is worse than none,
  because it is believed.
- A tool with commands of its own ships with a `tool/` page. A small helper needs only docstrings.
- `CLAUDE.md` keeps one line about `cct find --docs` and the rules needed in every session; it does
  not list pages.
