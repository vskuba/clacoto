# OpenSearch logs — the CLI output contract: an empty agg and the env in watch

> An empty aggregation names its reason, and a watch line with several environments names the environment where the signature was found.

Search: opensearch agg empty result reason, watch signature environment, opensearch logwatch output, query logs by env, opensearch timeline rows

## 1. What it is for

`opensearch_` queries through a Dashboards SAML session. `opensearch_agg` builds terms
breakdowns and date histograms, `opensearch_logwatch` finds unfamiliar error signatures over a
window, `opensearch_timeline` prints one log line per row, and `opensearch_transport` owns the
session. The output contract matters: a silent zero and a nameless signature cost useless
queries and a false "the query is broken". The transport internals, cookie sessions, and bucket
parsing are in the docstrings of `opensearch_.py`, `opensearch_transport.py`, `opensearch_agg.py`,
and `opensearch_logwatch.py`.

## 2. Commands

```bash
PYTHONPATH=clacoto-tools python -m clacoto_tools.opensearch_.opensearch_ agg 'app-prod-*' all --group severity --top 20
PYTHONPATH=clacoto-tools python -m clacoto_tools.opensearch_.opensearch_ count 'app-prod-*' 'level:ERROR'
PYTHONPATH=clacoto-tools python -m clacoto_tools.opensearch_.opensearch_logwatch --window 1h --envs prod,stage
PYTHONPATH=clacoto-tools python -m clacoto_tools.opensearch_.opensearch_timeline 'app-prod-*' 'level:ERROR' --filter resource.labels.pod_name=app-7
```

`opensearch_` takes `--env-file`; without it the project's `.env.local` is used. `agg` accepts
`--filter`, `--time-from`, `--time-to`, `--hist`, and `--raw`. `opensearch_timeline` accepts
`--trace`, `--controller`, and `--not-info`.

## 3. agg: the emptiness is named

`agg ... --group <field>` prints rows `count<TAB>path...`. If there are no rows,
`opensearch_agg_report` prints one explanatory `#` line instead of silence. Before this, `agg`
was silent at zero hits, and the caller could not tell "no documents" from "a broken query or
field".

| Situation | Line |
|-----------|------|
| 0 hits | `# 0 documents for the query (index ..., window ...) — the cluster accepted the query, no matches; check the query and the field` |
| hits, no buckets | `# 145 documents, but the field <f> is empty — the wrong field?` |
| hits, several fields | `# N documents, but the fields a, b are empty — the wrong fields? (for text fields terms goes through .keyword — does the field really exist?)` |

The index in parentheses is itself the environment. A pattern such as `app-{env}-fpm-*` tells
environments apart. `count` always prints a number, including `0`; `opensearch_timeline` ends
with a `rows: N` line.

## 4. watch: the env in every signature

With `--envs` more than one, the count line carries the environment: `560  [stage app-api]  ...`.
With one environment, the compact `[svc]` form remains. `opensearch_logwatch` returns `new`
(merged), `new_by_env` (the same signatures kept separately per environment), `known`, and
`samples`. One signature found in two environments produces two rows with separate counters, so
"where it happened" is read from the output. The CLI exits 3 when `new` is non-empty, 0 when
clean.

## 5. Worked example

Check whether an error query has documents before grouping them:

```bash
PYTHONPATH=clacoto-tools python -m clacoto_tools.opensearch_.opensearch_ count 'app-prod-*' 'level:ERROR'
PYTHONPATH=clacoto-tools python -m clacoto_tools.opensearch_.opensearch_ agg 'app-prod-*' 'level:ERROR' --group service --top 10
```

If `count` returns zero, the empty `agg` line names the index and window. If `count` is non-zero
but the grouping field is empty, the line suggests checking the field. `.keyword` on a text field
is substituted automatically.

## 6. Pitfalls

- An empty `agg` is not always "no data". Hits with empty buckets mean a dead grouping field.
- A `watch` line without an environment is not printed when several environments are requested.
  A stage-only error must not be read as a prod one; one such error was sought with six requests
  across environments before the environment was named.
- `opensearch_logwatch` needs `OPENSEARCH_INDEX_FMT` or `--index-fmt`; both environment
  variables (`OPENSEARCH_INDEX_FMT`, `OPENSEARCH_LOGWATCH_KNOWN`) are read at call time
  through `config_get` (the project's `.env.local` over the process environment), and without
  a template it refuses.
- `opensearch_logwatch` takes at most `--size` hits per index (1500 by default); with more
  events in the window the unseen part is silently left out, so narrow the window or raise
  `--size`.
- `--sql` keeps DEBUG SQL lines in the timeline; without it they are hidden.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          c7a3611c
opensearch    c080d401
opensearch_agg 28cc3b1e
opensearch_logwatch 6cd77bfd
opensearch_timeline 7401f80e
opensearch_transport 72aff0b8
-->
