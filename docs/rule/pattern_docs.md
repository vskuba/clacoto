# Documentation pattern — the one shape of a page

> A page lives next to the code it describes, in one of four folders, answers one question and is
> found by its keywords. What breaks this shape fails the tests.

Search: write documentation, where to put a page, documentation template, page structure, split a long page

The body, text style and length are on [`pattern_docs_text.md`](pattern_docs_text.md); the tie between a
tool and its page is on [`pattern_docs_tie.md`](pattern_docs_tie.md). This page owns the shape of the
page and the rule table.

## 1. What it is for

A reader arrives from search with one question. A page that answers one question, in the folder
named by that question, is found and believed; two pages on one question are two versions of one
rule and the reader cannot tell which is right. Search first, extend the existing page, and write a
new one only when no page answers the question.

## 2. What counts as one

A page is a markdown file under `docs/` (or `clacoto-tools/docs/`) in one of four folders; `docs/`
itself holds only `readme.md` and there is no nesting. The folder is the question the reader came
with:

| Folder | The question | One page is |
|--------|--------------|-------------|
| `guide/` | How do I do it? | one job, from the first command to the check |
| `rule/` | What is right, and why? | one topic; a file-shape page (`pattern_<kind>.md`) belongs here |
| `tool/` | How does this tool work? | one module, or one group of modules used together |
| `reference/` | Where do I look up a value? | one table or list |

The folder also decides the tie: a `tool/` page is tied to a tool through `Documentation:`
(`pattern_docs_tie.md`); `guide/`, `rule/` and `reference/` are general pages and no tool may name
them in `Documentation:`. A general page mentions tools in its text and links to a tool page; neither
is the tie. Steps go to `guide/`, the reasons behind them to `rule/`, and each links to the other.

File names are lowercase Latin `snake_case` with `.md`; the topic comes first, so pages of one topic
stand together, and the folder is not repeated (`rule/testing.md`, not `rule/testing_rules.md`). A
`tool/` page starts with the namespace of one of its tools. A page has a title, a main point, a
`Search:` line, and numbered sections; the exact head is in § 4.

**Not documentation**, and not kept in `docs/`: `CLAUDE.md`, `README.md`, `SKILL.md`, `CHANGELOG.md`,
licences, vendored packages (`node_modules`, vendor folders, `VENDORED.md`) and `plans/`. Any other
tracked `.md` outside `docs/` is an error: move it into `docs/<folder>/`. A `docs/` folder below the
repository root (`plugins/<name>/docs/`) counts as outside; the one exception is a package with its own
`pyproject.toml` (`clacoto-tools/docs/`).

## 3. Where it lives

The page lives in the repository of the code it describes, in `docs/` at the root, so code and page
change in one commit; in different repositories they drift apart.

| The page is about | It lives in |
|-------------------|-------------|
| a rule every package follows | the core, `clacoto/docs/` |
| a universal tool | `clacoto/clacoto-tools/docs/` |
| a plugin or a library | the `docs/` of its own repository |
| a tool of one project, one machine | the `docs/` of that project; never a public repository |

One pattern, no exceptions: a project's own tools and pages follow this page to the letter — the
same folders, names, head, `Documentation:` line, lint and search. Other repositories link to a page
and never copy it. The pip build ships `docs/` inside the package, so `cct find --docs "<question>"`
finds the pages of the project, the core, the universal tools and every installed plugin.

The contents table in `docs/readme.md` is generated from the page heads by
`python -m clacoto.docs_.docs_blocks --docs --root <repo>` for any repository with
`docs/readme.md` and the `docs-toc` marker; never edit the generated block by hand. The block
has one numbered table per non-empty folder (empty folders are skipped, numbers stay
consecutive), a page link with its title explanation and the main point cut to one line of at
most 160 characters. Text outside the block stays by hand: the title, the main point and
`Search:`; nothing else is required. Sections of your own go after the block and continue its
numbers. The `contents` rule is a stop when the readme is missing, lacks the marker, the block is
not current, or the section numbers are not 1, 2, 3… (a second table repeats them); `docs_lint --new` creates the readme with the
marker when missing. The rule rows are split by topic: page shape here, body and text on
`pattern_docs_text.md` § 5, tie on `pattern_docs_tie.md` § 5. `cct docs_.docs_lint` checks all
three.

## 4. The shape

A complete sample page:

```markdown
# Sample pattern — one page that answers one question

> A short answer a reader can act on without reading further.

Search: sample page head, one question one page, seven section pattern

## 1. What it is for

The question this page answers.

## 2. What counts as one

The boundary of the thing.

## 3. Where it lives

The files and folders it belongs to.

## 4. The shape

The complete sample and the parts a reader copies.

## 5. The rules

The rule table.

## 6. Exceptions

What is allowed and what is not checked.

## 7. Moving old ones

The steps for an existing page.
```

| Part | Requirement |
|------|-------------|
| Title | one H1, with the explanation after the dash: `# <Title> — <what it is about>` |
| Main point | a blockquote before the first section, the answer itself, not "this page describes…" |
| `Search:` | 3–8 phrases in the words of someone who does not know the page: the task or symptom, not the file name |
| Sections | numbered `## 1.`, `### 1.1`; the heading says what is inside, because search returns it as `file § number` |

The body, the required parts for each folder, the text rules and the length table are on
[`pattern_docs_text.md`](pattern_docs_text.md).

## 5. The rules

| Rule | Level | Checked | What is right | Why |
|------|-------|---------|---------------|-----|
| `folder` | stop | lint | a page lives only in `guide/`, `rule/`, `tool/` or `reference/` | the folder is the question the reader came with, so a wrong folder is a wrong question |
| `name` | stop | lint | page names are lowercase Latin `snake_case` and do not repeat the folder word | the topic comes first so pages of one topic stand together; a repeated folder word is noise |
| `nesting` | stop | lint | no subfolders below the four folders | a deeper path is one more place to guess |
| `root_page` | stop | lint | the docs root holds only `readme.md` | the root is the index; pages live by question in the four folders |
| `title` | stop | lint | title is `# Name — explanation` on one line | search and the contents table read exactly these lines |
| `main_point` | stop | lint | a blockquote before the first section states the main point | enough for a reader with no time |
| `search` | stop | lint | `Search:` lists 3 to 8 phrases | the reader who does not know the page asks with these words |
| `search_duplicate` | stop | lint | one `Search:` phrase belongs to one page only | both pages claim to answer one question |
| `sections` | stop | lint | sections are numbered 1, 2, 3 and subsections 1.1, 1.2 | search returns a heading as `file § number` and the reader must recognize it |
| `link` | stop | lint | relative links point to existing files | a reader follows a link instead of searching; a dead one ends the way |
| `anchor` | stop | lint | an anchor names a heading that exists | the browser opens the top of the page and the reader does not see the miss |
| `section_ref` | stop | lint | a `§` reference names a section that exists | numbers move when a page is edited, and an old number sends the reader to another rule |
| `sibling_link` | stop | lint | a link into a configured sibling repository names a page that exists in its local checkout | another repository's page drifts without this repository noticing; the check is offline and reads only the configured checkout |
| `sibling_anchor` | stop | lint | the anchor or `§` section in such a link exists in that page | a heading there is renumbered or renamed without this repository noticing |
| `sibling_unchecked` | look | lint | a configured sibling with no local checkout, or an ambiguous or unresolved bare page, is reported as not checked | an unchecked link is not a working link, but a missing checkout is not proof of a dead page |
| `allow` | stop | lint | an exception names a rule and a non-empty reason, and silences a finding | a false alarm is silenced in the page with a reason; a marker that silences nothing is a hole |
| `command` | stop | lint | a command names an existing module and a known long option | readers and agents copy commands as they stand |
| `outside_docs` | stop | lint | a tracked `.md` stands in `docs/`, except the files listed in § 2 | a page outside `docs/` is found by no search and checked by nobody |
| `contents` | stop | lint | `docs/readme.md` exists, carries the `docs-toc` block, the block is current and the section numbers run 1, 2, 3… | one generated contents page answers where a page lives; a hand-maintained table drifts |
| `search_rank` | stop | lint | a page is among the first three `cct find --docs` results for each of its own `Search:` phrases | a phrase that does not lead back to its page is a search promise the page breaks |

Known sibling repositories come from the linted repository's `pyproject.toml`, never from a list
in the linter; the configuration and the offline checkout rule are in [`docs_lint`](../tool/docs_lint.md).

## 6. Exceptions

A false alarm is silenced in the page itself with a reason:

```html
<!-- pattern_lint: allow <rule> — <why> -->
```

The `docs_lint:` spelling is accepted too. A marker with no reason, or one that silences no finding
on its page, is itself a stop. The rule may be a family alias: `search`, `duplicates`,
`duplication`, `links`, `commands`, `sections` or `length`. Every run prints how many exceptions
there are; an invented sample uses the same marker (`allow command`).

The linter is a test, not a landing step or a hook ([`pattern.md`](pattern.md) § 6). It is switched on
per repository: `docs_lint_switch` is true only when every docs root holds nothing but `readme.md` and
the four folders. While the switch is off the run prints the counts and never fails; when it is on, any
`stop` finding in the whole tree fails the tests.

The linter checks the contents page and the search rank of every page: a page that does not
lead its own `Search:` phrases back to itself stops with `search_rank`. A page must still be
read by someone other than its author for clarity and truth.

## 7. Moving old ones

1. Search the question first; extend the page that already answers it, or choose the folder and start
   from the template (`cct docs_.docs_lint --new <folder> <name>`).
2. Move the page to the right folder and name, give it the head from § 4 and number its sections; replace
   history with present tense.
3. Fix broken links and `§` references; keep a copied rule in one page and link to it from the other.
4. If the body carries a second topic, split it by question into a linked page; body, text and length
   rules are on `pattern_docs_text.md`.
5. Keep code and page in one commit; a page whose code is gone is fixed or deleted with its last tool.
   `CLAUDE.md` names the rules, never the list of pages; the generated contents table is refreshed with
   `python -m clacoto.docs_.docs_blocks --docs --root <repo>`.
