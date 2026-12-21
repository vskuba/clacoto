# A map of test-case ids in JS specs: duplicates, Cyrillic, levels

> `js_spec_ids_map(directory)` parses mocha/wdio/playwright specs statically and
> gives who carries the case id: file, line, level (`describe`/`it`), nesting,
> how the id is written. The tool is `clacoto_tools/js_/js_spec_ids.py`, CLI:
> `python3 -m clacoto_tools.js_.js_spec_ids <directory> [--json]`; return code 1 — there are anomalies.
> There is no domain knowledge here: the id template (`pattern`), the call registry (`calls`) and
> the level obliged to carry an id (`expected_level`) are parameters; a project wrapper
> (a TestRail layer and the like) passes its own values and adds its own output.

## 1. Which anomalies are visible

* **duplicates** — one id in several titles (`duplicates`: id → all places);
* **Cyrillic in an id** — `С` (U+0421) instead of `C` before digits: identical to the eye,
  the matcher does not find the id. The id is normalized by the `JS_SPEC_IDS_LOOKALIKES` table,
  and the `cyrillic` field and `raw_id` say where what is written is not what is seen;
* **the wrong level** — the id sits on a `describe` although the policy expects an `it`
  (and vice versa): `level_mismatches` + `levels_by_id` — which level carries what;
* **specs without ids** — a file with titles but without a single id (`files_no_id`);
* **the difference from an external list** — `js_spec_ids_compare` against an id file
  (`js_spec_ids_expected_read` understands a JSON array, `[{"case_id": …}]` and text
  line by line): what is not in the specs and what is not in the list.

## 2. How the parsing works

The "code / not code" mask (comments, strings, templates `${…}`, regexes) is built
by the scanner `_code_mask`; the calls `describe|context|it|test|specify|fit|xit` (plus
the suffixes `.only/.skip/.describe`) match only in code — an `it('x')` from
a comment or from a body string does not get into the map. The title — the first string
literal of the arguments; the call's range — paired brackets, nesting — by the overlap
of ranges (the chain is in `chain`).

## 3. Example

```bash
PYTHONPATH=.clacoto/core python3 -m clacoto_tools.js_.js_spec_ids specs --expected-level it
# files: 82, titles with an id: 57, unique ids: 56
# duplicates: C1411 (2 places)
# Cyrillic in ids: 4 (substitutions: С)
# ids outside the 'it' level: 50 (C1411, C1880 …)
# specs without ids: 25
```

`--json` gives the whole map (entries with `file:line`, chains and `raw_id`),
`--against ids.json` adds a comparison with an external list.

## 4. Rakes

* ⚠ a title from a variable (`describe(NAME, …)`) does not resolve statically —
  only literals and templates; an id from `${…}` in a template is cut out;
* ⚠ a call with a call at the module level (`foo.it(`) does not count — the name must
  stand in the call's place, not after a foreign object's dot (except `test.describe`
  and modifiers);
* ⚠ `code_cyrillic` nearby does NOT help: it judges python names via `ast`, while here
  the subject is string literals of a foreign language;
* ⚠ a `*.test.js` file without a single `describe/it` is not a spec, it does not fall into "no ids".