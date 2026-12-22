"""
The log feed of one entry per row: `time under level message` — incident analysis by the pod.

Search: log feed of one entry per row, incident analysis by the pod, what happened a second before the failure
Documentation: opensearch

It was born during a DLQ consumer analysis (2026-11): to see what the consumer did a second
before the fall, the NDJSON from `opensearch_ search` was run six times through a homegrown
jq — cut the SQL noise, glue the doubled rows, pull out the stderr trace. Here the same in
one call.

## What is visible and what is hidden

* The row: `HH:MM:SS.mmm  <pod tail>  <level>  <message in one row>`.
  The pod tail — the last 5 characters of `resource.labels.pod_name` (the k8s replica
  suffix), that is enough to tell the replicas of one deployment apart.
* **The SQL DEBUG noise is hidden** (`Executing statement`, `Beginning/Committing
  transaction`); `Rolling back transaction` is left — it is a trace of the error.
  `--sql` returns everything.
* **Doubled rows are glued**: the same entry in a long-lived consumer
  can come twice (different `insertId`, the same time and text).
* **stderr traces are visible**: the console output has no `jsonPayload`, the text lies in
  `textPayload` — the level is printed `-`. That is exactly where `In EntityManagerClosed.php`
  and the rest of the finale of the fallen command; the empty rows of the trace are thrown out.
* `--not-info` leaves only NOTICE and above plus stderr — "what went wrong".

## Filters

`--pod`, `--controller` (`labels.logging.gke.io/top_level_controller_name`),
`--trace` (`jsonPayload.traceId`) — shorthands over `--filter FIELD=VALUE`
(match_phrase), you can add as many as you like. The window — `--time-from/--time-to`
on the `timestamp` field.

CLI:

    # what the consumer pod did for 3 minutes around the fall
    python -m opensearch_.opensearch_timeline 'myapp-prod-app-*' \
        --pod app-daemon-consumer.check-statusmxzhf \
        --time-from 2026-11-17T12:11:00Z --time-to 2026-11-17T12:13:00Z

    # all replicas of the deployment, only problems
    python -m opensearch_.opensearch_timeline 'myapp-prod-app-*' \
        --controller app-daemon-consumer.check-status \
        --time-from 2026-11-17T12:00:00Z --time-to 2026-11-17T12:20:00Z --not-info

⚠ PCI: the messages sometimes carry masks, phones and PAN — the output to /tmp, not to git.
"""
from __future__ import annotations

import argparse
import re

from clacoto_tools.opensearch_.opensearch_ import DEFAULT_ENV_FILE, opensearch_env, opensearch_hits

OPENSEARCH_TIMELINE_FIELDS = ("timestamp,resource.labels.pod_name,jsonPayload.logLevel,"
                              "jsonPayload.message,textPayload")
OPENSEARCH_TIMELINE_SQL_RE = re.compile(
    r"^(Executing (prepared )?statement|Executing query|Beginning transaction|Committing transaction)")
OPENSEARCH_TIMELINE_QUIET_LEVELS = ("INFO", "DEBUG")
OPENSEARCH_TIMELINE_POD_TAIL = 5
OPENSEARCH_TIMELINE_FILTER_ALIASES = {
    "pod": "resource.labels.pod_name",
    "controller": "labels.logging.gke.io/top_level_controller_name",
    "trace": "jsonPayload.traceId",
}


def opensearch_timeline(index: str, filters=(), time_from: str | None = None,
                        time_to: str | None = None, size: int = 500, query: str = "all",
                        sql: bool = False, not_info: bool = False,
                        env: dict | None = None) -> list:
    """The window records as feed rows (see `opensearch_timeline_rows`), by time ascending.

    Search: log records of a window as feed rows, timeline of logs ascending by time, fetch the incident log window

    Args:
        index: the index pattern (`myapp-prod-app-*`).
        filters: `FIELD=VALUE` (match_phrase), like `opensearch_ search --filter`.
        time_from, time_to: the ISO bounds on `timestamp`.
        size: how many records to take before filtering (the cluster limit — 10000).
        query: `all`, a JSON clause or a Lucene string.
        sql: True — do not hide the DEBUG SQL.
        not_info: True — only NOTICE+ and stderr.

    Returns:
        [{'ts','pod','level','message'}].
    """
    hits = opensearch_hits(index, query, env or opensearch_env(), filter=list(filters),
                           sort="timestamp", size=size, fields=OPENSEARCH_TIMELINE_FIELDS,
                           time_from=time_from, time_to=time_to)
    return opensearch_timeline_rows(hits, sql=sql, not_info=not_info)


def opensearch_timeline_rows(hits: list, sql: bool = False, not_info: bool = False) -> list:
    """`opensearch_hits` hits → feed rows: the noise is cut, the duplicates are glued.

    Search: hits to feed rows with noise cut, duplicates glued in a log feed, readable rows from opensearch hits

    Args:
        hits: [{'ts', '_source'}] in the time order.
        sql: True — keep the DEBUG SQL noise.
        not_info: True — throw out INFO/DEBUG (the stderr rows stay).

    Returns:
        [{'ts','pod','level','message'}]; the level `-` — a stderr row (textPayload).
    """
    rows, seen = [], set()
    for hit in hits:
        row = _row(hit)
        if not row["message"].strip():
            continue
        if not sql and OPENSEARCH_TIMELINE_SQL_RE.match(row["message"]):
            continue
        if not_info and row["level"] in OPENSEARCH_TIMELINE_QUIET_LEVELS:
            continue
        key = (row["ts"], row["pod"], row["level"], row["message"])
        if key in seen:
            continue
        seen.add(key)
        rows.append(row)
    return rows


def opensearch_timeline_format(row: dict, width: int = 300) -> str:
    """The feed row: `HH:MM:SS.mmm  pod  LEVEL  message` (the message is cut to width).

    Search: feed row with time pod level message, one log line for humans, format a timeline row
    """
    ts = str(row["ts"])
    clock = ts[11:23] if len(ts) >= 23 else ts
    return f"{clock}  {row['pod']:<5}  {row['level']:<8} {row['message'][:width]}"


def _row(hit: dict) -> dict:
    """A hit → {'ts','pod','level','message'}: jsonPayload or the stderr textPayload."""
    src = hit.get("_source") or {}
    payload = src.get("jsonPayload") or {}
    pod = (((src.get("resource") or {}).get("labels") or {}).get("pod_name") or "")
    if payload:
        level, message = payload.get("logLevel") or "?", payload.get("message") or ""
    else:
        level, message = "-", src.get("textPayload") or ""
    return {"ts": hit.get("ts") or src.get("timestamp") or "",
            "pod": pod[-OPENSEARCH_TIMELINE_POD_TAIL:],
            "level": level,
            "message": " ".join(str(message).split())}


def _main() -> None:
    ap = argparse.ArgumentParser(prog="opensearch_timeline", description=__doc__.splitlines()[1])
    ap.add_argument("index", help="the index pattern, e.g. myapp-prod-app-*")
    ap.add_argument("query", nargs="?", default="all", help="all | JSON | a Lucene string")
    ap.add_argument("--env-file", default=DEFAULT_ENV_FILE,
                    help="the env file; by default the project's .env.local, no file — the process environment")
    ap.add_argument("--filter", action="append", default=[], metavar="FIELD=VALUE")
    for alias, field in OPENSEARCH_TIMELINE_FILTER_ALIASES.items():
        ap.add_argument(f"--{alias}", help=f"= --filter {field}=…")
    ap.add_argument("--time-from", help="ISO, e.g. 2026-11-17T12:11:00Z")
    ap.add_argument("--time-to", help="ISO")
    ap.add_argument("--size", type=int, default=500)
    ap.add_argument("--width", type=int, default=300, help="the message cut, characters")
    ap.add_argument("--sql", action="store_true", help="do not hide the DEBUG SQL")
    ap.add_argument("--not-info", action="store_true", help="only NOTICE+ and stderr")
    args = ap.parse_args()
    filters = list(args.filter)
    for alias, field in OPENSEARCH_TIMELINE_FILTER_ALIASES.items():
        if getattr(args, alias):
            filters.append(f"{field}={getattr(args, alias)}")
    rows = opensearch_timeline(args.index, filters, args.time_from, args.time_to, args.size,
                               args.query, args.sql, args.not_info,
                               opensearch_env(args.env_file))
    for row in rows:
        print(opensearch_timeline_format(row, args.width))
    print(f"rows: {len(rows)}")


if __name__ == "__main__":
    _main()
