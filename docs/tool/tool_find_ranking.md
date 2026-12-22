# Tool Find Ranking — how the search scores and how to tune it

> A finding has a weight and a confidence percent. The verdict, the choices and the statistics all
> read the same scoring law. Tune the corpus first, the knobs second: a word missing from a
> docstring is invisible to every layer below.

Search: how search ranks, confidence percent, word matching in search, synonyms table, search score, search verdict, search benchmark

## 1. Purpose and commands — word matching

The match is lexical, not literal: the words of the query and the inventory are counted as kin.

```bash
cct find "capture the phone screen"
```
English words are lowercased and reduced to a stem: one longest ending from `TOOL_FIND_EN_ENDINGS`
(`ing`, `ed`, `es`, `s`) is cut, but only one after which at least `TOOL_FIND_EN_MIN_ROOT` (3)
letters remain — `captures`, `capturing` and `captured` all compare with `capture`. The stem is cut
by an endings list, not a stemmer: the inventory is a dictionary of terms, not live speech; what the
list did not cut is compared by the legacy ways.

| Kinship | Example | Cost |
|---------|---------|------|
| same word | `capture` ↔ `capture` | 1.0 |
| same stem | `screenshots` ↔ `screenshot` | 1.0 |
| shared prefix | `capture` ↔ `capturing` | `TOOL_FIND_PREFIX` (0.85) |
| mid-word fragment | `view` inside `preview` | `TOOL_FIND_FRAGMENT` (0.45) |

The last degree is deliberately cheap: a fragment in the middle of a word often matches by chance,
and an output assembled only from such findings must admit that it is weak.

A Russian query is allowed and does not fall out of the ranking: every Cyrillic word is translated
by the dictionary `tool_find_ru_en.txt` (`russian -> english words`, one line per word), the CLI
answers with one hint line — `translated query: one-off database query; for best results ask in
English` — and scoring uses groups of the original word and its translation, so coverage counts
concepts, not words. Unmatched words are kept as they are. For the fallback path Russian words are
stemmed by the same endings-list idea with a longer minimum root, `TOOL_FIND_MIN_ROOT` (4).

What endings do not bind, the synonym table `tool_find_synonyms.txt` binds (a line `a; b; c` is a
group, `#` a comment): "stuck" finds "not responding", `chrome` finds `browser`. A match by synonym
is counted with a discount `TOOL_FIND_SYNONYM` (0.9) and only when the direct kinship did not fire —
one's own, direct, is always dearer than another's. A row of words that neither form nor synonym
helps, the docstring adds by the line `Search: phrases, comma-separated`; it is indexed under
`TOOL_FIND_WEIGHT['search']` (8.0), the biggest weight. The legacy Russian marker for "search words"
is still indexed too. The other weights are name 5.0, summary 3.0, where 3.0 and text 1.0.

The rank is weight multiplied by coverage, not a sum. Otherwise one word that hit the function name
outweighs three words that hit the topic description. The ordering key is `weight`; the candidate
line prints `confidence`, the weight as a percent of a perfect hit for the same query, so "67%
third after 64%" still reads as a broken sort. The raw weight is printed only under `--verbose`.
Equal weights are ordered by root, path, line and name, so one query on one tree has one answer.

Each match's contribution is also weighted by the rarity of the query word in the inventory
(`_idf`: about 1 for a word living in √N records, ceiling `TOOL_FIND_RARE` = 1.5): a frequent word
is background, a rare one is a sign. The rarity is of the word, not of the form: counted once per
word by the total frequency of all its forms and synonyms, and the same for everyone who matched
that word. Demonstrative pronouns ("they", "this", "that", …) are in the stop list and are not
search words.

## 2. Score, confidence and verdict

The raw weight is a product of query-term weights and corpus coverage. It is a diagnostic: the
verdict uses the normalized confidence percent, not the raw number. Two settings are the floors:

| Setting | Default | Meaning |
|---------|---------|---------|
| `search.found_min_percent` | `80.0` | at or above this a hit is confident |
| `search.weak_min_percent` | `50.0` | below this the verdict is `none` |
| `search.ambiguous_margin` | `1.5` | top/runner-up lead below this is ambiguous |

The scoring leaf (`tool_find_score.py`) is used by the CLI, the hook, the journal and the statistics.
It owns the word kernel, the Russian fold, the stop list and the record predicates that remove test
functions and the search's own module. Do not copy its tokenizer into a consumer.

The verdict is `confident` at or above the found floor when coverage is at least
`TOOL_FIND_CONFIDENT_COVERAGE` (0.8), or partial coverage at least
`TOOL_FIND_CONFIDENT_MIN_COVERAGE` (0.5) with a lead of `TOOL_FIND_CONFIDENT_MARGIN` (1.5) over the
runner-up; a one-word query needs `TOOL_FIND_CONFIDENT_SOLO_MARGIN` (1.1). Otherwise it is `weak`
(numbered choices are shown) or `none` (`not found ⚠`, the map is suggested). `tool_find_verdict` renders this law for the CLI; the raw ratio is `top_weight` against `runner_up_weight`;
the hook renders the same law in the journal line. `tool_find_score_confidence` is the leaf behind
`tool_find_confidence`: below the weak floor the search is not found; in the weak band it is
`[NOT SURE]`; at or above the found floor coverage and lead decide. The raw weight grows with query
length, so the floor is normalized, never absolute. A zero-result search has no affinity and stays
`none`; a confident hit is not announced when the query is a one-word cover with no lead.

## 3. Synonyms from weak queries

`tool_find_grow` reads the usage journal, finds orphan query words that are absent from tool names
and summaries, asks the local model for synonyms from the catalog's own words, and prints the rows.
Nothing is written until `--apply`; an installed layer is read-only, so accepted rows go to the
writable cache under `~/.cache/clacoto/`. The search reads shipped and cached rows as one table.

```bash
PYTHONPATH=. python3 -m clacoto.tool_.tool_find_grow --days 30 --limit 50
PYTHONPATH=. python3 -m clacoto.tool_.tool_find_grow --query "make a pdf" --apply
```

A proposal is accepted only after `tool_find_bench` stays green. The move: words of the query that
are not in the inventory (orphans) → the local model picks words for them from the inventory list
(invented ones are discarded) → the line is measured on the live output through a temporary copy of
the table → it goes into the proposal if the coverage grew by 0.1 or the first changed. The module
does not see ambiguity: "screenshot" of the inventory is known when it is mentioned by the wrong
tool's docstring, so there are no orphans; fix that by hand with a group line or a `Search:` line.
A line useful to one query can break its neighbours (`screen` pulled the capture where it was not
needed); accept the proposal by hand and check the chain measurement, not one query. Never edit the
shipped table to make one query pass; fix the docstring or add the synonym through this path.

## 4. Known problems

1. **A high raw weight with low coverage is not a confident answer.** Read the confidence percent.
2. **One common word drags the list.** Remove it from the query or add the specific word to the
   tool's `Search:` line.
3. **The semantic branch is not a replacement for the lexical one.** If the lexical index misses
   the word, `--sem` may still find it, but the normal call will not.
4. **An affinity tie is not a recommendation.** It only breaks a near tie between areas.
5. **A green bench is only as good as its expected lines.** They name real tools; do not rewrite
   a line to hide a regression.
6. **The encoder may be unavailable.** The search answers lexically; check `--status` before
   debugging the ranking.
7. **A typo in the `Search:` line hides the tool.** `tool_catalog --typos` catches it.
8. **A function without a docstring is invisible**, and the first line "Returns X" describes
   nothing searchable.

## 5. Check

```bash
PYTHONPATH=. python3 -m clacoto.tool_.tool_find_bench
PYTHONPATH=. python3 -m clacoto.tool_.tool_find_semantic_measure --project clacoto --top 3
PYTHONPATH=. python3 -m clacoto.tool_.tool_semantic_encoder --status
PYTHONPATH=. python3 -m pytest src/clacoto/tool_/tool_find_test.py src/clacoto/tool_/tool_find_verdict_test.py -q
PYTHONPATH=. python3 -m pytest src/clacoto/tool_/tool_find_semantic_test.py -q
PYTHONPATH=. python3 -m pytest src/clacoto/tool_/tool_find_bench_test.py src/clacoto/tool_/tool_find_grow_test.py -q
PYTHONPATH=. python3 -m pytest src/clacoto/tool_/tool_find_affinity_test.py src/clacoto/tool_/tool_semantic_encoder_test.py -q
```

<!-- docs_lint:synced — written by docs_lint, do not edit
page          a3539882
tool_find_grow 26ab2dba  unverified
tool_find_score 7cb5dfab  unverified
tool_find_verdict 8db00bcf  unverified
-->
