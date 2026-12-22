# OpenSearch logs — the CLI output contract: an empty agg and the env in watch

> An empty result must name the reason, and a `watch` line with several envs — the
> env where the signature was found: a silent zero and a nameless signature cost the
> agent six useless queries and a false "the query is broken".

The transport's internals, cookie sessions, and bucket parsing — in the docstrings of
`clacoto_tools/opensearch_/opensearch_.py`, `opensearch_transport.py`, `opensearch_agg.py`,
`opensearch_logwatch.py`; here only the output contract that the caller (a human or an agent) reads.

## 1. agg: the emptiness is named

`agg … --group <field>` prints rows `count\tpath…`; if there are no rows — instead of
silence one explanatory `# `-line (`opensearch_agg_report`):

| Situation | Line |
|---|---|
| 0 hits | `# 0 documents for the query (index acme-stage-fpm-*, window 2026-12-05T00:00:00Z…2026-12-05T12:00:00Z) — the cluster took the query, no matches; check the query and field` |
| hits are there, no buckets | `# 145 documents, but the severity field is empty — wrong field?` |
| the same with several fields | `# N documents, but the fields a, b are empty — wrong fields?` |

The index in parentheses is itself the env: patterns like `acme-{env}-fpm-*` tell the
envs apart on their own. `count` always prints the number (zero is `0`),
`opensearch_timeline` — a row `rows: N`; only agg stayed silent until 2026-12-05.

## 2. watch: the env in every signature

With `--envs` more than one, the count line carries the env — `560  [stage acme-api-gateway]  …`;
one env — the former compact `[svc]`. One signature found in two envs gives two rows
with separate counters (`new_by_env` in the `opensearch_logwatch` result), "where it
happened" is read from the output.

## Pitfalls

1. **`agg` was silent at zero hits (the 2026-12-05 defect)** — the agent could not
   tell "no documents" from "a broken query/field" and repeated the calls; now the
   emptiness is named by a line with the index and window.
2. **`watch` without env with several envs** — a stage-only error was sought with six
   queries across envs; a signature without the env is not printed anymore.
3. **Empty buckets with live hits — this is not "no data"** but a dead grouping field
   (for example, terms on a field the documents do not have); the line directly
   suggests checking the field, `.keyword` on text fields is substituted by itself.
