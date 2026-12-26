# English Style — docstrings, messages, and documentation

> The layer writes its text in English. This page is the single style contract for every
> file; a new file follows it from day one.

Search: english style for docstrings and messages, how a docstring opens, search line format, gate hook cli messages, what never changes in translation

## 1. What must be translated

Mandatory, in every area:

- **docstrings** of modules, classes, and public functions;
- **user-facing strings**: CLI output, warning lines, `stderr` notes, hook/check messages shown
  to a human, LLM prompts that produce user-visible text;
- **docs**: `docs/*.md` of the area;
- **comments** — the global rule requires English in code comments too.

Fixture data inside tests (query strings, expected tool names) may stay Russian — a test that
checks the ru→en fallback needs Russian input.

## 2. First line of a docstring

The first line answers "why to call it", not for beauty — it is the search corpus itself
([code docstring](code_docstring.md) §1.1). Rules:

- what the function does, imperative or third person, ending with a period:
  `Find a tool by intent, not by memory.` / `Finds the closest tool for a query.`
- no "Returns X" as the first line — those are words nobody searches by;
- keep the meaning exactly: translation is not rewriting — the first line must still be true
  and complete about the same behaviour.

## 3. The "Search:" line

Under the first line, a line of phrases a human would actually ask:

```python
def tool_find(query, limit=TOOL_FIND_LIMIT, root=None, roots=None, tests=False):
    """Find a tool by intent, not by memory.

    Search: find tool, search function by intent, locate helper, what tool for this
    """
```

- exactly the form `Search: phrase, phrase, phrase` — 3–8 English phrases, comma-separated,
  one line; the marker is matched case-insensitively by `tool_catalog`
  (`TOOL_CATALOG_SEARCH_ROW`);
- write phrases in the module's own words; common words only if they truly describe it —
  common words pull foreign queries (`docs/tool/tool_find_ranking.md`, §4, pitfall 2);
- a typo silently returns the line to ordinary prose ("Search phrase —", "Search -" are not
  indexed); `tool_catalog_search_typos` (`python3 -m clacoto.tool_.tool_catalog --typos [ROOT]`,
  exit 1 = lines the search will not see) catches it — run it over the area after translating;
- the older Cyrillic marker is still indexed; new docstrings use the English form.
  A docstring line starting with a bare "search" + punctuation trips the near-marker — keep
  the marker exact.

## 4. Keeping meaning and technical terms

- keep technical terms as they are: `bge-m3`, `ONNX`, `pickle`, `RRF`, `IDF`, `AST`, tool
  names, environment-variable names (`TOOL_FIND_ROOTS`, `TOOL_FIND_SEMANTIC`, …), CLI flags
  (`--sem`, `--all`, `--root`, …), file paths — never translate an identifier into prose;
- keep the meaning exactly: every number, threshold, date, and lesson of the original stays;
  translation is not summarising;
- keep examples runnable: a translated example command must actually work — translate the
  query inside it ("capture the phone screen"), keep the flags and module paths;
- guillemets «…» may remain as style punctuation around quoted queries and markers;
- a Russian example query inside an English docstring is fine when it illustrates the ru→en
  fallback (e.g. in `tool_find`, where a Cyrillic query is accepted and translated).

## 5. Hook, check, and CLI messages

Short and actionable — one line when possible, a maximum of two:

- say what happened and what to do next: `⚠ No fitting tool found for "…"` + a line telling
  the reader to take a namespace from the map and ask again;
- no decoration, no apology, no filler; the mark (`⚠`, `→`, `✓`, `↺`, `℞`) carries the mood;
- messages that an agent reads (hook `why` text, LLM prompts) must tell the agent the action
  to take: for search prompts — ask in English, translate the user's words first.

## 6. What never changes during translation

- code behaviour: the same call returns the same structure; only text and language change;
- identifiers: function names, keys, class names, module names;
- environment-variable names and CLI flags;
- the cache pickle format (`TOOL_CATALOG_CACHE_VERSION`), so an existing cache stays valid;
- `{{TOKENS}}` in layout templates (the dashboard's `report_/assets/tool_report.html`), the
  marks API used by other modules (`claude_hook_recipe_show_step_parts`), and the journal field
  names;
- regexes and data that are deliberately Russian: `TOOL_FIND_SPLIT`,
  `TOOL_RECIPE_SAVE_SLUG_SPLIT`, morphology suffix lists, stop-words, `tool_instead` marks —
  these match Russian input by design.

## 7. Tests move together with the message

A test that asserts message text is updated in the same commit as the message: exact output
strings, header lines, table headers, and CLI hints all change together with the code that
prints them. After translating a file, run its tests plus `tool_catalog_test.py` (the marker
regexes are shared) and `tool_typo` (mechanical traces of a hand edit).

## 8. Why

English text is the searchable, portable form for every file; mixed languages and stale markers hide the entry.

## 9. Example

❌ `"""Proverit zadachu."""` and a `Search:` line with a typo.
✅ `"""Check the task state and return the closed subtasks."""` and a clean `Search:` line.
