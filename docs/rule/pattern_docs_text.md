# Documentation text — the body, the words and the length of a page

> After the head, the body carries the parts its folder requires, in the order a reader needs them.
> It is written in the present tense and English, gives a reason with every rule, stays within 200
> lines, and keeps one fact in one place.

Search: page body rules, documentation text style, page length limit, one fact one place, body by folder

The head, the folder and the rule table are on [`pattern_docs.md`](pattern_docs.md); the tie to a
tool is on [`pattern_docs_tie.md`](pattern_docs_tie.md).

## 1. What it is for

A reader who came for one question should find the answer, the reason and the example without
guessing what the page means. The body rules make the page usable: the folder decides which parts
come first, the text rules make the claims checkable, the length limit keeps one page to one
question, and the duplicate rules keep one fact in one place.

## 2. What counts as one

The body is everything after the head. Its required parts and order depend on the folder; its text
is present tense, English, short, and gives a reason with every rule; its length is at most 200
lines (201–300 is a warning, over 300 is a stop); and it does not repeat a 12-word run or a
`Search:` phrase from another page. A table of similar items, a list of steps and a paragraph of
reason are the natural forms.

## 3. Where it lives

These are the rules of the body that `docs_lint` enforces. The rule rows are in § 5 of this page; page shape is on
`pattern_docs.md` § 5 and the tie on `pattern_docs_tie.md` § 5. Generated
pages and generated blocks are exempt from the length and duplicate checks; code blocks and
generated pages are not compared for duplicated text.

## 4. The shape

Required parts and their order by folder:

| Folder | Required | Order |
|--------|----------|-------|
| `guide/` | numbered steps with commands; how to check the result; what to do when a step fails | before you start → steps → check → if it fails |
| `rule/` | a reason for every rule; ❌ and ✅ side by side where a mistake is likely | the rule → the reason → an example |
| `tool/` | purpose; how to run it; known problems | purpose → commands → how it works → known problems |
| `reference/` | one line on how to read the table; for a generated page, the command that renders it | the note → the table |

A `tool/` page does not list functions: their contract is in the docstrings, next to the code. The
page tells what a docstring cannot: the order of calls, why it is built this way, where it breaks.

Text:

1. **A rule with its reason.** Without a reason it is broken at the first inconvenience.
2. **Present tense, what is true today.** "The schema lives in one file", not "should live".
   History is in git.
3. **Short sentences, plain words.** "It is important to note" and the like are deleted.
4. **A table for similar items**, a list for steps, a paragraph for a reason.
5. **Gaps are named.** What is not built or not checked is said plainly, otherwise an incident
   finds it.
6. **The language of the repository.** Clacoto packages are written in English.

A page never contains secrets, not even expired or sample ones, nor personal data. A public
repository also holds no private names, domains or addresses.

Length:

| Lines | What it means |
|-------|---------------|
| up to 200 | normal |
| 201–300 | a warning: look for a second topic |
| over 300 | does not land: split it |

Split by question (the folder table), not by "part 1" and "part 2". Generated pages have no limit.

One fact, one place:

| What two pages share | Verdict |
|----------------------|---------|
| the same `Search:` phrase | stop: both claim to answer one question |
| a copied run of text (12 words in a row) | stop: keep it in one page, link from the other |
| many rare words | warning, with both pages named: a person decides |

❌ The page was changed; previously it said the old rule.

✅ The page says what the rule is today and why.

## 5. The rules

| Rule | Level | Checked | What is right | Why |
|------|-------|---------|---------------|-----|
| `required` | stop | lint | the page carries every part its folder requires, in order | a reader of one folder meets the same parts in the same order and knows what is missing |
| `length` | stop | lint | the body stays within 200 lines; 201–300 is a `look`; over 300 stops; generated pages are exempt | a page over 200 lines holds a second topic, and over 300 does not land |
| `cyrillic` | stop | `lekalo14` | Clacoto pages are written in English | Clacoto packages are written in English |
| `history` | look | lint | history lives in git, not in the page | history is in git |
| `duplicate_text` | stop | lint | a 12-word run belongs to one page; link from the other | one fact belongs in one place |
| `rare_words` | look | lint | two pages sharing many rare words are flagged for a person | two pages with the same rare vocabulary are probably copies |

## 6. Exceptions

- Generated pages and generated blocks are exempt from the length and duplicate checks; never edit
  a generated block by hand.
- Code blocks and generated pages are not compared for duplicated text; a 12-word run in prose is.
- A rare-word warning is for a person to decide, not a stop; a copied 12-word run is a stop.
- Clarity and truth are not checked by the linter: a human reader judges them.
- The Cyrillic-prose rule is held by `lekalo14` as `page_cyrillic`; a false Cyrillic finding is
  silenced in `.lekalo14/exceptions.yaml` with a reason, as described on `pattern_docs.md` § 6.
  The other linter rules have no page exception: fix the page or ask a reviewer.

## 7. Moving old ones

Split a page over 300 lines by the question it should have answered: one page per folder question,
links between them. Replace history with present tense; turn a copied paragraph into a link; give
every rule its reason. Refresh the generated contents table with
`python -m clacoto.docs_.docs_blocks --docs`, and keep code and page in one commit.
