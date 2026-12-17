"""
OpenSearch via Google SSO: queries through Dashboards over the SAML session, no REST credentials.

Search: OpenSearch through Google SSO SAML, Dashboards queries without REST credentials, OpenSearch search filters count.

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
import os
import pathlib
import re
import ssl
import sys
import urllib.error
import urllib.request

from clacoto.config_.config_ import ENV_LOCAL_PATH
from clacoto.cli_.cli_argparse import ToolArgumentParser

# '' — the project's `.env.local`: config computes the root from itself (the parent of the
# Clacoto checkout), no file — only os.environ. The project passes its own path to the env
# file in opensearch_env(env_file=…) or --env-file; the cookie rotation writes there.
DEFAULT_ENV_FILE = ""
# An import must not bake the launching console's environment into the module: the value is
# read by `opensearch_env` at call time — from the env file first, from the process second.
# (A capture at import let a stray `OPENSEARCH_STRATEGY` in the launcher's environment answer
# for a file that did not name it — the refusal the missing key owes never arrived.)
DEFAULT_STRATEGY = ""
UA = "Mozilla/5.0 (X11; Ubuntu; Linux x86_64; rv:159.0) Gecko/20100101 Firefox/159.0"


def opensearch_env(env_file: str = DEFAULT_ENV_FILE) -> dict:
    """The access config: url, the pair of cookies, the strategy.

    Search: opensearch access config, url cookies and strategy, where does the cluster address come from

    Args:
        env_file: an explicit path — as before: a file exists — the values come from it
            (the cookie rotation writes back there), no file — os.environ. Empty (by
            default) — the project's `.env.local` through config, and if it is not
            there — only os.environ.
    """
    if env_file:
        p = pathlib.Path(env_file)
        kv = {} if p.is_file() else dict(os.environ)
    else:
        p = pathlib.Path(ENV_LOCAL_PATH)
        kv = dict(os.environ)
    if p.is_file():
        for line in p.read_text().splitlines():
            m = re.match(r"^([A-Z_][A-Z0-9_]*)=(.*)$", line.strip())
            if m:
                kv[m.group(1)] = m.group(2)
    env = {
        "file": str(p),
        "url": (kv.get("OPENSEARCH_URL") or "").rstrip("/"),
        "strategy": kv.get("OPENSEARCH_STRATEGY", DEFAULT_STRATEGY),
        "cookies": {
            "security_authentication": kv.get("OPENSEARCH_COOKIE", ""),
            "security_authentication_saml1": kv.get("OPENSEARCH_COOKIE_SAML", ""),
        },
    }
    where = str(p) if p.is_file() else "the process environment"
    if not env["url"]:
        raise SystemExit(f"OPENSEARCH_URL is empty in {where}: point at the Dashboards "
                         "cluster address — the layer has no default host")
    if not env["strategy"]:
        raise SystemExit(f"OPENSEARCH_STRATEGY is empty in {where}: the strategy id is "
                         "unique to every installation (the known ones — opensearch-with-long-numerals; "
                         "the standard opensearch-dashboards answers «Search strategy not found»)")
    if not env["cookies"]["security_authentication"]:
        raise SystemExit(f"OPENSEARCH_COOKIE is empty in {where}: the session is not set "
                         "up, see the module docstring (Copy as cURL from the browser)")
    return env


def opensearch_search(body: dict, env: dict | None = None, timeout: int = 90) -> dict:
    """POST a query into the search strategy; gives back the cluster's rawResponse.

    Search: post a query to the opensearch strategy, raw response of a cluster search, run an opensearch body

    The body — the already assembled `{"params": {"index": …, "body": {…}}}`. The cookie
    rotation is handled silently: the fresh value from the response goes into the env file.
    """
    env = env or opensearch_env()
    url = f"{env['url']}/internal/search/{env['strategy']}"
    cookie = "; ".join(f"{k}={v}" for k, v in env["cookies"].items() if v)
    req = urllib.request.Request(url, data=json.dumps(body).encode(), method="POST", headers={
        "Cookie": cookie,
        "Content-Type": "application/json",
        "Accept": "*/*",
        "User-Agent": UA,
        "osd-xsrf": "osd-fetch",
        "osd-version": "3.9.0",
        "Origin": env["url"],
        "Referer": f"{env['url']}/app/data-explorer/discover",
    })
    ctx = ssl.create_default_context()
    try:
        with urllib.request.urlopen(req, timeout=timeout, context=ctx) as resp:
            raw = resp.read()
            set_cookies = resp.headers.get_all("Set-Cookie") or []
    except urllib.error.HTTPError as e:
        set_cookies = e.headers.get_all("Set-Cookie") or []
        body_txt = e.read().decode(errors="replace")[:400]
        _persist_cookies(env, _parse_set_cookie(set_cookies))
        raise SystemExit(f"HTTP {e.code} from OpenSearch Dashboards: {body_txt}"
                         + (" — the session is dead, see the docstring (Copy as cURL)" if e.code == 401 else ""))
    _persist_cookies(env, _parse_set_cookie(set_cookies))
    doc = json.loads(raw)
    if "rawResponse" not in doc:
        raise SystemExit(f"unexpected answer (no rawResponse): {json.dumps(doc)[:400]}")
    return doc["rawResponse"]


def opensearch_filters(query: str = "all", filters=(), time_from: str | None = None,
                       time_to: str | None = None, time_field: str = "timestamp") -> list:
    """bool.filter filters: a query fragment + match_phrase FIELD=VALUE + a time range.

    Search: opensearch match phrase and time range filters, bool filter fragment for a query, filter logs by field and window

    `query` — `all`/`*`, a JSON query clause, or a Lucene string
    (`jsonPayload.message:*nack* AND NOT jsonPayload.logLevel:INFO`), which is wrapped
    into `query_string`. A string started with `{` counts as JSON — broken JSON falls with
    an error, rather than quietly going into Lucene.
    """
    parts: list = [_query_clause(query)]
    for f in filters or ():
        k, _, v = f.partition("=")
        parts.append({"match_phrase": {k: v}})
    if time_from or time_to:
        rng = {}
        if time_from:
            rng["gte"] = time_from
        if time_to:
            rng["lte"] = time_to
        parts.append({"range": {time_field: {**rng, "format": "strict_date_optional_time"}}})
    return parts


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
        # the import here: opensearch_agg calls this module, at the top it would be a ring
        from clacoto.opensearch_.opensearch_agg import opensearch_agg_report, opensearch_agg_run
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


def _persist_cookies(env: dict, fresh: dict) -> None:
    """Write the expired cookies back into the env file (the file is 0600, secrets do not go to stdout)."""
    p = pathlib.Path(env["file"])
    if not p.is_file():
        return
    key_by_name = {"security_authentication": "OPENSEARCH_COOKIE",
                   "security_authentication_saml1": "OPENSEARCH_COOKIE_SAML"}
    text = p.read_text()
    changed = False
    for name, var in key_by_name.items():
        new = fresh.get(name)
        if new and new != env["cookies"].get(name):
            env["cookies"][name] = new
            text, n = re.subn(rf"^{var}=.*$", f"{var}={new}", text, count=1, flags=re.M)
            changed = changed or n > 0
    if changed:
        p.write_text(text)


def _iso(ms):
    """epoch-milliseconds from sort into ISO; a non-number (no sorting) — as is."""
    if isinstance(ms, bool) or not isinstance(ms, (int, float)):
        return ms
    return datetime.datetime.fromtimestamp(ms / 1000, datetime.timezone.utc).isoformat()


def _parse_set_cookie(headers: list) -> dict:
    fresh = {}
    for line in headers:
        m = re.match(r"^(security_authentication(?:_saml1)?)=([^;]*)", line)
        if m and m.group(2):
            fresh[m.group(1)] = m.group(2)
    return fresh


def _query_clause(query: str) -> dict:
    """all/* -> match_all; `{…}` -> JSON clause; the rest -> query_string (Lucene)."""
    text = query.strip()
    if text in ("all", "*", ""):
        return {"match_all": {}}
    if text.startswith("{"):
        try:
            return json.loads(text)
        except json.JSONDecodeError as exc:
            raise SystemExit(f"query looks like JSON but does not parse: {exc}") from exc
    return {"query_string": {"query": text}}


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
