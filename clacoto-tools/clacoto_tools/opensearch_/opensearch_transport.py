"""Transport over the cluster search strategy: the access config, the query POST, the filter fragment.

Search: opensearch access config env file, post query body opensearch, bool filter fragment lucene clause, cookie rotation persist env
Documentation: opensearch

A leaf of the opensearch_ package. `opensearch_` answers with hits and counters on top of these
primitives, `opensearch_agg` builds breakdowns on top of them too, and the CLI of `opensearch_`
pulls the agg module late, in the `agg` branch only — if the agg module imported `opensearch_`
back, the ring would close. `opensearch_` keeps every name at its historical `opensearch_*`
address through the re-export there, so consumers do not change their imports.

⚠ WARNING (PCI): the answers can carry foreign data — masks, phones, full PANs. Keep results
in /tmp, do not dump them into git/repository files.
"""
from __future__ import annotations

import json
import os
import pathlib
import re
import ssl
import urllib.error
import urllib.request

from clacoto_tools.config_.config_ import ENV_LOCAL_PATH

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


def opensearch_transport_env(env_file: str = DEFAULT_ENV_FILE) -> dict:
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


def opensearch_transport_search(body: dict, env: dict | None = None, timeout: int = 90) -> dict:
    """POST a query into the search strategy; gives back the cluster's rawResponse.

    Search: post a query to the opensearch strategy, raw response of a cluster search, run an opensearch body

    The body — the already assembled `{"params": {"index": …, "body": {…}}}`. The cookie
    rotation is handled silently: the fresh value from the response goes into the env file.
    """
    env = env or opensearch_transport_env()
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


def opensearch_transport_filters(query: str = "all", filters=(), time_from: str | None = None,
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
