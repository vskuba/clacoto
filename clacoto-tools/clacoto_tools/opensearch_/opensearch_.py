"""
OpenSearch via Google SSO: queries through Dashboards over the SAML session, no REST credentials.

Search: OpenSearch through Google SSO SAML, Dashboards queries without REST credentials, OpenSearch search filters count.
Documentation: opensearch

The module was born on a deployment (2026-11) where the cluster REST turned out to be closed from
outside, and the entrance — only SAML through Google. The map of pitfalls is in the docstring, it
is half of the module's value.

## Config — everything from your own `.env.local` (or from the process environment)

The common layer knows neither hosts nor paths: the project sets them itself.

* `OPENSEARCH_URL` — the Dashboards address; no default, missing — a clear refusal.
* `OPENSEARCH_COOKIE` / `OPENSEARCH_COOKIE_SAML` — the pair of session cookies (Copy as cURL).
* `OPENSEARCH_STRATEGY` — the search strategy id; every installation has its own, the known
  deployment used `opensearch-with-long-numerals`.
* `OPENSEARCH_INDEX_FMT` — the index template for `opensearch_logwatch`
  (`myapp-{env}-fpm-*`).

By default the config is read from the project's `.env.local` (`config` computes the root);
a file somewhere else — `opensearch_env(env_file=…)` or `--env-file`.

## Map of pitfalls (verified on a live installation, OSD 3.9)

* **REST is closed, `api/console/proxy` too (404).** The only live path to the data is
  `POST /internal/search/<strategy>`. The strategy cannot be guessed: the standard
  `opensearch-dashboards` answers «Search strategy not found» (500), and the working id is set
  by the project setting (`OPENSEARCH_STRATEGY`). The error is mistaken for an authorization
  failure — it is the found endpoint, just not that strategy.
* **BOTH cookies are needed**: `security_authentication` and `security_authentication_saml1`.
  With only the first — 401 and a forced wipe (`Set-Cookie …Max-Age=0`), which looks like a
  «fake cookie», but in fact the second half of the session is missing.
* **Rotation**: the server hands out a new `security_authentication` in the response, the old
  value dies with time. The module picks up `Set-Cookie` and writes the update into the env
  file — the session lives its own life, do not touch it by hand.
* **`/api/authtypes`, `api/authtoken/keep_alive` — 404**: in this OSD version they do not
  exist, there is nothing to renew the session with. Do not look for them.
* **A 401 like `{"statusCode":401}` comes from the proxy (Node/nginx), not from the
  cluster** — tell them apart by the body format: the cluster answer contains
  `error.type`/`status`.
* **The session dies together with the TTL of the SAML assertion** (hours, not days). The sign
  of death: 401 on everything again. The cure: browser → F12 → Network → any
  `/internal/search/` request → right button → Copy as cURL → the two cookie values into the
  env file (the module updates the file itself, see above — but only when the session is still
  alive).

## What is here

The transport — `opensearch_env`, `opensearch_search`, `opensearch_filters` with the cookie
rotation — lives in the leaf `opensearch_transport.py` and stays reachable from this module
under the same names. Here:

* `opensearch_env` — the access config: the project's `.env.local` (resolves `config`), an
  explicit `env_file`, and if there is no file — only `os.environ`.
* `opensearch_search` — POST into `/internal/search/...`, gives back `rawResponse`, on the way
  it rewrites the expired cookies into the env file.
* `opensearch_hits` — the hits as one list (index/id/ts/_source), handy in a pipe.
* `opensearch_count` — only the hit count.
* `opensearch_agg_run` (the `opensearch_agg.py` file) — terms breakdowns and date_histogram;
  `.keyword` is appended to text fields by itself. `opensearch_agg_report` — the same rows for
  the CLI: an empty result is named (`0 documents for the query…`), a silent zero is gone from
  agg for good.

CLI (the index pattern — your own, from the project settings):

    # 300 fresh logs by traceId (sort by time ascending)
    python -m opensearch_.opensearch_ search 'myapp-prod-app-*' all \\
        --filter jsonPayload.traceId=4cba6a6a-... --sort timestamp --size 300

    # only the counter
    python -m opensearch_.opensearch_ count 'myapp-prod-app-*' all \\
        --filter jsonPayload.traceId=4cba6a6a-...

    # breakdown: service x severity over a window (rows: counter, path...)
    python -m opensearch_.opensearch_ agg 'myapp-prod-app-*' all \\
        --group jsonPayload.serviceName --group severity \\
        --time-from 2026-11-07T17:00:00Z --time-to 2026-11-09T17:00:00Z

    # an hourly feed (the timestamp field is date, .keyword does not touch it)
    python -m opensearch_.opensearch_ agg 'myapp-prod-app-*' all \\
        --hist timestamp --interval 1h --group severity

    # a Lucene string instead of JSON — goes into query_string
    python -m opensearch_.opensearch_ count 'myapp-prod-app-*' \\
        'jsonPayload.message:*nack* AND NOT jsonPayload.logLevel:INFO'

    # your own JSON whole (the _search body)
    python -m opensearch_.opensearch_ search 'myapp-prod-app-*' '{"aggs": …}' --raw

⚠ WARNING (PCI): `jsonPayload.message` can carry foreign data — masks, phones, full PANs. keep
the results in /tmp, do not dump them into git/repository files.
"""
from __future__ import annotations

import argparse
import datetime
import json
import sys

from clacoto_tools.cli_.cli_argparse import ToolArgumentParser
# The transport — env config, the query POST, the filter fragment, cookie rotation — lives in
# the leaf `opensearch_transport`: `opensearch_agg` stands on the same primitives, and pulling
# them from here (whose CLI imports the agg late) would close the ring. The historical
# `opensearch_*` addresses stay here through this re-export, so consumers do not change imports.
from clacoto_tools.opensearch_.opensearch_transport import (DEFAULT_ENV_FILE, DEFAULT_STRATEGY, UA,
                                                      _parse_set_cookie, _persist_cookies,
                                                      _query_clause,
                                                      opensearch_transport_env as opensearch_env,
                                                      opensearch_transport_search
                                                      as opensearch_search,
                                                      opensearch_transport_filters
                                                      as opensearch_filters)


def opensearch_count(index: str, query: str = "all", env: dict | None = None, **kw) -> int:
    """The number of documents matching the query.

    Search: number of documents matching a query, count of hits without fetching them, how many logs match
    """
    ns = argparse.Namespace(filter=kw.get("filter"), sort=None, size=0,
                            fields=None, time_field=kw.get("time_field", "timestamp"),
                            time_from=kw.get("time_from"), time_to=kw.get("time_to"))
    r = opensearch_search(_build_body(index, query, ns), env)
    return r["hits"]["total"]["value"] if isinstance(r["hits"]["total"], dict) else r["hits"]["total"]


def opensearch_hits(index: str, query: str = "all", env: dict | None = None, **kw) -> list:
    """The hits as a list [{index,id,ts,_source}] — for pipes and in-memory aggregations.

    Search: hits as a list for pipes and in memory aggregations, fetch log hits from opensearch, documents matching a query as rows
    """
    ns = argparse.Namespace(filter=kw.get("filter"), sort=kw.get("sort", "timestamp"),
                            size=kw.get("size", 100), fields=kw.get("fields"),
                            time_field=kw.get("time_field", "timestamp"),
                            time_from=kw.get("time_from"), time_to=kw.get("time_to"))
    r = opensearch_search(_build_body(index, query, ns), env)
    return [{"index": h["_index"], "id": h["_id"],
             # with --fields timestamp it drops out of _source — take it from sort (epoch ms)
             "ts": h["_source"].get("timestamp") or h["_source"].get("@timestamp")
                   or _iso((h.get("sort") or [None])[0]),
             "_source": h["_source"]} for h in r["hits"]["hits"]]


def main() -> None:
    """CLI: python -m opensearch_.opensearch_ search|count|agg — the index pattern and the query as arguments.

    Search: opensearch search from the command line, query logs of an index as cli, run the opensearch tool
    """
    ap = ToolArgumentParser(prog="opensearch_", description=__doc__.splitlines()[1])
    ap.add_argument("--env-file", default=DEFAULT_ENV_FILE,
                    help="the env file; by default the project's .env.local, no file — the process environment")
    sub = ap.add_subparsers(dest="cmd", required=True)

    def common(sp):
        sp.add_argument("index", help="the index pattern, e.g. myapp-prod-app-*")
        sp.add_argument("query", help="all | JSON of the query (query_clause) | a Lucene string (query_string)")
        sp.add_argument("--filter", action="append", metavar="FIELD=VALUE",
                        help="match_phrase, repeatable")
        sp.add_argument("--time-field", default="timestamp")
        sp.add_argument("--time-from", help="ISO, e.g. 2026-11-01T00:00:00Z")
        sp.add_argument("--time-to", help="ISO")

    sp = sub.add_parser("search")
    common(sp)
    sp.add_argument("--size", type=int, default=100)
    sp.add_argument("--sort", help="the field; a - prefix = desc")
    sp.add_argument("--fields", help="csv list inclusion into _source")
    sp.add_argument("--raw", action="store_true", help="the raw rawResponse instead of NDJSON")
    spc = sub.add_parser("count")
    common(spc)

    spg = sub.add_parser("agg", help="terms breakdowns (.keyword by itself) + date_histogram")
    common(spg)
    spg.add_argument("--group", action="append", default=[], metavar="FIELD",
                     help="a terms level, repeatable; the levels are nested")
    spg.add_argument("--hist", metavar="FIELD", help="date_histogram over a date field (timestamp)")
    spg.add_argument("--interval", default="1h",
                     help="the interval: in words (hour/day) calendar, or with a suffix (6h/30m) fixed")
    spg.add_argument("--top", type=int, default=20, help="buckets per level")
    spg.add_argument("--raw", action="store_true", help="the raw rawResponse instead of rows")

    args = ap.parse_args(_join_sort(sys.argv[1:]))
    env = opensearch_env(args.env_file)
    if args.cmd == "agg":
        if not (args.group or args.hist):
            ap.error("at least one --group or --hist is needed")
        # the import is late: this branch alone pulls the agg module; the seam is one-way —
        # the agg takes the transport from the leaf `opensearch_transport`, not from this file
        from clacoto_tools.opensearch_.opensearch_agg import opensearch_agg_report, opensearch_agg_run
        if args.raw:
            print(json.dumps(opensearch_agg_run(args.index, groups=args.group, hist=args.hist,
                                                interval=args.interval, query=args.query,
                                                filters=args.filter, time_from=args.time_from,
                                                time_to=args.time_to, time_field=args.time_field,
                                                top=args.top, env=env, raw=True)))
        else:
            # report, not rows: an empty agg must name the reason, not stay silent
            for line in opensearch_agg_report(args.index, groups=args.group, hist=args.hist,
                                             interval=args.interval, query=args.query,
                                             filters=args.filter, time_from=args.time_from,
                                             time_to=args.time_to, time_field=args.time_field,
                                             top=args.top, env=env):
                print(line)
        return
    if args.cmd == "count":
        print(opensearch_count(args.index, args.query, env, filter=args.filter,
                               time_field=args.time_field, time_from=args.time_from,
                               time_to=args.time_to))
        return
    if args.raw:
        ns = argparse.Namespace(filter=args.filter, sort=None, size=args.size,
                                fields=args.fields, time_field=args.time_field,
                                time_from=args.time_from, time_to=args.time_to)
        print(json.dumps(opensearch_search(_build_body(args.index, args.query, ns), env)))
        return
    for h in opensearch_hits(args.index, args.query, env, filter=args.filter,
                             sort=args.sort, size=args.size, fields=args.fields,
                             time_field=args.time_field, time_from=args.time_from,
                             time_to=args.time_to):
        print(json.dumps(h, ensure_ascii=False, default=str))



def _iso(ms):
    """epoch-milliseconds from sort into ISO; a non-number (no sorting) — as is."""
    if isinstance(ms, bool) or not isinstance(ms, (int, float)):
        return ms
    return datetime.datetime.fromtimestamp(ms / 1000, datetime.timezone.utc).isoformat()




def _build_body(index: str, query: str, args) -> dict:
    fs = opensearch_filters(query, args.filter, args.time_from, args.time_to, args.time_field)
    body: dict = {"query": {"bool": {"filter": fs}} if len(fs) > 1 else fs[0],
                  "size": args.size, "version": True}
    if args.sort:
        order = "desc" if args.sort.startswith("-") else "asc"
        body["sort"] = [{args.sort.lstrip("-"): {"order": order, "unmapped_type": "boolean"}}]
    if args.fields:
        body["_source"] = {"includes": args.fields.split(",")}
    return {"params": {"index": index, "body": body}}


def _join_sort(argv: list) -> list:
    """argparse takes `-timestamp` for a flag — glue `--sort -x` into `--sort=-x`."""
    out, i = [], 0
    while i < len(argv):
        if argv[i] == "--sort" and i + 1 < len(argv):
            out.append(f"--sort={argv[i + 1]}")
            i += 2
            continue
        out.append(argv[i])
        i += 1
    return out


if __name__ == "__main__":
    main()
