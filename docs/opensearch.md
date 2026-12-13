# OpenSearch logs — the contract of CLI output: an empty agg and the environment in watch

> An empty result must name its reason, and a `watch` line with several environments must name the
> environment the signature was found in: a silent zero and an anonymous signature cost the agent
> six useless queries and a false "the query broke".

How the transport, cookie session and bucket parsing are built — in the docstrings of
`tools/data/opensearch_/opensearch_.py`, `opensearch_agg.py`, `opensearch_logwatch.py`;
here only the output contract the caller (a person or an agent) reads.

## 1. agg: emptiness is named

`agg … --group <field>` prints lines `counter\tpath…`; if there are no lines — instead of
silence, one explaining `# ` line (`opensearch_agg_report`):

| Situation | Line |
|---|---|
| 0 hits | `# 0 documents by the query (index acme-stage-fpm-*, window 2026-12-05T00:00:00Z…2026-12-05T12:00:00Z) — the cluster accepted the query, no matches; check the query and the field` |
| there are hits, no buckets | `# 145 documents, but the severity field is empty — wrong field?` |
| the same with several fields | `# N documents, but fields a, b are empty — wrong fields?` |

The index in parentheses is the environment itself: patterns like `acme-{env}-fpm-*` distinguish
environments by themselves. `count` prints a number always (a zero is `0`), `opensearch_timeline` —
a line `lines: N`; only agg stayed quiet until 2026-12-05.

## 2. watch: the environment in every signature

With `--envs` more than one, the count line carries the environment — `560  [stage acme-api-gateway]  …`;
one environment — the former compact `[svc]`. One signature found in two environments
gives two lines with separate counters (`new_by_env` in the
`opensearch_logwatch` result), "where it happened" reads out of the output.

## Rakes

1. **`agg` was silent at zero hits (defect 2026-12-05)** — the agent could not tell
   "no documents" from "a broken query/field" and repeated calls; now emptiness
   is named by a line with the index and the window.
2. **`watch` without env with several environments** — a stage-only error was searched by six
   queries across environments; a signature without an environment is not printed anymore.
3. **Empty buckets with live hits — that is not "no data"**, but a dead grouping
   field (for instance, terms over a field the documents do not have); the line
   directly offers to check the field, `.keyword` to text fields is substituted by itself.