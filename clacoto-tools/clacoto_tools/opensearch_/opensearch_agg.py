"""
Aggregations over the opensearch_ session: terms breakdowns and date_histogram.

Search: opensearch terms and date histogram aggregation, breakdown of logs by field, counts per value and per time bucket
Documentation: opensearch

The entry point is shared, `python -m opensearch_.opensearch_ agg …`; here only the query
body builder and the bucket flattener. Transport, cookie rotation and session death —
in `opensearch_transport.py`, do not duplicate.

## Grub (verified on a live application index, OSD 3.9)

* **Fields are text with a `.keyword` subfield** (`severity`, `jsonPayload.serviceName`, …).
  terms on the bare text the cluster refuses: «Text fields are not optimised…» —
  it arrives as HTTP 400 through OSD and gets mixed up with a broken query. Here it is
  lifted by itself: on such a refusal the query is repeated with `.keyword` on all
  grouping fields. The date field (timestamp) must not be touched — it has no `.keyword`.
* **Time is `timestamp`**, not `@timestamp` (see the opensearch_ docstring).
* **terms cuts off by `--top`**: the bucket counter is inside the branch, not over the
  whole window; the "rest" buckets silently do not make it. For the full picture —
  `count` in parallel.
* **interval of date_histogram comes in two kinds**: in words (`hour`, `day`) —
  into `calendar_interval`, and with a suffix (`6h`, `30m`) — into `fixed_interval`.
  The wrong key the cluster catches at parsing (`failed to parse field
  [calendar_interval]`); here the key is chosen by the value format.
* **`--filter` on a `.keyword` field — exact equality of the whole string** (the keyword
  is indexed as one term, match_phrase on a substring inside it is not searched).
  For substring search — on the ordinary text field without `.keyword`.
* Bucket keys in rawResponse are service ones `_g0`, `_g1`, `_hist` (key fields
  would break on dots in the field name); the real fields `opensearch_agg_rows` sees.
* **An empty `agg` does not stay silent** (defect 2026-12-05: the silent zero cost the agent
  four useless calls — "no documents" and "broken query/field"
  look the same). `opensearch_agg_report` always names the reason for the emptiness:
  0 hits — the row `# 0 documents for the query (index …, window …)`; hits exist,
  no buckets — `# N documents, but the field <f> is empty — the wrong field?`. `count` and
  `opensearch_timeline` always print the number, only agg used to stay silent.
"""
from __future__ import annotations

import re

# The transport comes from the leaf `opensearch_transport`, not from `opensearch_`: its CLI
# imports THIS module late, so reaching for it back would close the ring.
from clacoto_tools.opensearch_.opensearch_transport import (opensearch_transport_filters
                                                      as opensearch_filters,
                                                      opensearch_transport_search
                                                      as opensearch_search)

KEYWORD_RETRY_MARK = "not optimised"
FIXED_INTERVAL_RE = re.compile(r"^\d+[smhdw]$")


def opensearch_agg_run(index: str, groups=(), hist: str | None = None, interval: str = "1h",
                       query: str = "all", filters=(), time_from: str | None = None,
                       time_to: str | None = None, time_field: str = "timestamp",
                       top: int = 20, env: dict | None = None, raw: bool = False) -> list | dict:
    """Runs the terms chain (nested, by top per level) and/or date_histogram.

    Search: run nested terms aggregation with top per level, date histogram over a window, opensearch agg query

    Returns the rows [(doc_count, [path...])]; `raw=True` — the raw rawResponse
    whole. On the "Text fields are not optimised" refusal it repeats with `.keyword`
    on the grouping fields.
    """
    body = _agg_body(groups, hist, interval, query, filters, time_from, time_to, time_field, top)
    try:
        res = opensearch_search({"params": {"index": index, "body": body}}, env)
    except SystemExit as e:
        if KEYWORD_RETRY_MARK not in str(e):
            raise
        kw = [g if g.endswith(".keyword") else g + ".keyword" for g in groups]
        if kw == list(groups):
            raise
        body = _agg_body(kw, hist, interval, query, filters, time_from, time_to, time_field, top)
        res = opensearch_search({"params": {"index": index, "body": body}}, env)
    return res if raw else opensearch_agg_rows(res, groups, hist)


def opensearch_agg_rows(res: dict, groups=(), hist: str | None = None) -> list:
    """Flattens the rawResponse buckets into rows [(doc_count, [path...])].

    Search: flatten raw buckets into rows, aggregation buckets as count and path, buckets of a terms chain as a table
    """
    rows: list = []
    top_key = "_hist" if hist else ("_g0" if groups else None)
    if top_key is None:
        return rows
    # A zero-hit window answers without an `aggregations` block at all (the background
    # agg loop hit this on 2026-12-04): a missing block or node is an empty result, not a
    # KeyError. The reason for the emptiness is named by `opensearch_agg_report`.
    buckets = res.get("aggregations", {}).get(top_key, {}).get("buckets", [])
    _walk(buckets, -1 if hist else 0, [], rows)
    return rows


def opensearch_agg_report(index: str, groups=(), hist: str | None = None, interval: str = "1h",
                          query: str = "all", filters=(), time_from: str | None = None,
                          time_to: str | None = None, time_field: str = "timestamp",
                          top: int = 20, env: dict | None = None) -> list:
    """The agg report rows: buckets `count\\tpath…`, and an empty result — with an explicit reason.

    Search: aggregation report rows with reason for emptiness, why is the agg result empty, readable agg output

    Emptiness without an explanation is unreadable (empty query? dead field? cluster refusal?),
    so instead of buckets an explanatory `# ` row is printed:
    * 0 hits — `0 documents for the query (index …, window …)`;
    * hits exist, no buckets — `N documents, but the field <f> is empty — the wrong field?`.
    """
    res = opensearch_agg_run(index, groups=groups, hist=hist, interval=interval,
                             query=query, filters=filters, time_from=time_from,
                             time_to=time_to, time_field=time_field, top=top, env=env,
                             raw=True)
    rows = opensearch_agg_rows(res, groups, hist)
    if rows:
        return ["\t".join([str(c)] + [str(x) for x in p]) for c, p in rows]
    return ["# " + _empty_note(_total(res), groups, hist, index, time_from, time_to)]


def _walk(buckets: list, depth: int, path: list, rows: list) -> None:
    for b in buckets:
        p = path + [b.get("key_as_string") or b.get("key", "?")]
        # OpenSearch puts the nested agg right into the bucket by name; on other
        # clusters the same node lives under "aggregations" — take it where it is
        nxt = b.get("_g%d" % (depth + 1)) or b.get("aggregations", {}).get("_g%d" % (depth + 1))
        if nxt:
            _walk(nxt["buckets"], depth + 1, p, rows)
        else:
            rows.append((b["doc_count"], p))


def _agg_body(groups, hist, interval, query, filters, time_from, time_to, time_field, top) -> dict:
    body: dict = {"size": 0,
                  "query": {"bool": {"filter": opensearch_filters(query, filters,
                                                                  time_from, time_to, time_field)}}}
    aggs = _terms_chain(groups, top)
    if hist:
        key = "fixed_interval" if FIXED_INTERVAL_RE.match(interval) else "calendar_interval"
        hist_agg: dict = {"date_histogram": {"field": hist, key: interval,
                                            "min_doc_count": 1}}
        if aggs:
            hist_agg["aggs"] = {"_g0": aggs}
        body["aggs"] = {"_hist": hist_agg}
    elif aggs:
        body["aggs"] = {"_g0": aggs}
    return body


def _terms_chain(groups, top) -> dict | None:
    node = None
    for i in reversed(range(len(groups))):
        leaf: dict = {"terms": {"field": groups[i], "size": top}}
        if node is not None:
            leaf["aggs"] = {"_g%d" % (i + 1): node}
        node = leaf
    return node


def _total(res: dict) -> int:
    """The hit count from rawResponse: dict {value} (OS 2+) or a bare number (old ones)."""
    total = res.get("hits", {}).get("total", 0)
    return total.get("value", 0) if isinstance(total, dict) else int(total or 0)


def _empty_note(total: int, groups, hist, index: str,
                time_from: str | None, time_to: str | None) -> str:
    """Why the agg is empty: no documents — or the documents exist but the field is dead."""
    if not total:
        # an open bound stays empty so the separator is not doubled (`now-3m…`, not `now-3m……`)
        win = f"{time_from or ''}…{time_to or ''}" if (time_from or time_to) else "not set"
        return (f"0 documents for the query (index {index}, window {win}) — "
                "the cluster accepted the query, no matches; check the query and the field")
    fields = list(groups) + ([hist] if hist else [])
    if len(fields) == 1:
        return f"{total} documents, but the field {fields[0]} is empty — the wrong field?"
    return (f"{total} documents, but the fields {', '.join(fields)} are empty — "
            "the wrong fields? (for text fields terms goes through .keyword — does the field really exist?)")
