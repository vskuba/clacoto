"""
The project log search: LogSource decides where to look in an environment, the backends are foreign (opensearch_, files).

Search: project log search over declared sources, logsource decides where to look, logs from opensearch or files
Documentation: project_logs

"Find the order errors in the stage logs" used to have its answer in three places: the OpenSearch
index in one script, the file path in another, the cookie in a third. `LogSource` describes a log
source once in `.clacoto/clacoto_/clacoto_logs.py` (which environment, where it lies, how to
authorize, how to filter by service), and `project_logs_search` only asks it and delegates to the
shared backend: `opensearch_.opensearch_hits` for OpenSearch, reading a file for `kind='file'`. The
layer starts no Dashboards clients or file parsers of its own.

    cct project_.project_logs "order AND timeout" --env stage --service orders
    cct project_.project_logs "5xx" --env prod --since 2h --limit 20

The cookie of a session behind SSO is not refreshed by hand: the browser "Copy as cURL" →
`project_logs_curl_cookie(curl_text)` parses the text into url/headers/cookies; the module never
prints values outward.

`kind='command'` is an extension point: the layer has no executor, the file
`.clacoto/clacoto_/clacoto_logs.py` declares one (see the `LogSource` docstring).
"""
import argparse
import json
import os
import re
import sys
import dataclasses
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path

from clacoto.project.project import project_entry_shown
from clacoto.project.project_env import project_env_host, project_env_registry
from clacoto.project.project_keys import project_key
from clacoto.project.project_services import project_service, project_service_registry
from clacoto.project.project_tools import (PROJECT_TOOLS_LOGS_FILE, PROJECT_TOOLS_NS,
                                    project_tools_declaration, project_tools_load)

# The Dashboards host role in EnvRegistry: where the url comes from when no template is set.
PROJECT_LOGS_ROLE = 'opensearch'
# `1h`, `30m`, `2d`, `45s` — the search window for files; OpenSearch understands them itself as `now-…`.
PROJECT_LOGS_DURATION = re.compile(r'^(\d+)([smhd])$')
_PROJECT_LOGS_UNIT = {'s': 1, 'm': 60, 'h': 3600, 'd': 86400}
# What counts as "no filter": the same placeholders for a file and for Lucene.
PROJECT_LOGS_WILDCARD = ('all', '*', '')


@dataclass(frozen=True)
class LogSource:
    """A log source: where to look in an environment, how to authorize and how to cut by service.

    Args:
        kind: `'file'` (read a file), `'opensearch'` (delegate to `opensearch_`),
            `'command'` — an extension point, the layer does not execute it.
        env: which environment this source covers; empty — any one (it matches last).
        path: `file`: the path, the `{env}` and `{name}` (service) templates.
        index_template: `opensearch`: the index, the `{env}`/`{name}` templates.
        url_template: `opensearch`: the Dashboards address, the `{env}` template; empty — the
            `opensearch` role from the environment registry.
        auth_key: `opensearch`: the cookie key field by the `<PREFIX>_<ENV>_<field>` convention;
            empty — the default config of the backend itself (`.env.local`).
        auth_saml_key: `opensearch`: the field of the second half of a SAML session, if the
            installation needs a cookie pair.
        service_filter: `file`: a substring of a log line; `opensearch`: a Lucene fragment
            with `{name}` (`serviceName:"{name}"`). Taken from `ServiceRegistry.log_filter`.
    """
    kind: str = 'file'
    env: str = ''
    path: str = ''
    index_template: str = ''
    url_template: str = ''
    auth_key: str = ''
    auth_saml_key: str = ''
    service_filter: str = ''


def project_logs_search(query: str, env: str, service: str = '', since: str = '1h',
                        limit: int = 100, sources=None, env_reg=None,
                        services=None, root: str = '.') -> list[dict]:
    """
    Find entries in the logs of an environment: LogSource says where, a foreign backend gives the data.

    Search: find errors in the stage logs; the service logs over an hour; a log search.

    Args:
        query: a substring for `file` (case-insensitive), a Lucene string for `opensearch`;
            `all`/`*` — no filter.
        env: the environment.
        service: the service by any of its names (`project_service`); empty — all services.
        since: the window: `1h`/`30m`/`2d`, `now-…`, an ISO date, or empty.
        limit: no more entries (for a file — the tail).
        sources: a list of `LogSource`; empty — load them from `.clacoto/clacoto_/clacoto_logs.py`.
        env_reg: the environment registry (urls/keys); empty — from `.clacoto/clacoto_/clacoto_env.py`.
        services: the service registry; empty — from `.clacoto/clacoto_/clacoto_services.py`.
        root: the project root.

    Returns:
        list[dict]: hits as in `opensearch_hits` — `{index, id, ts, _source}`; for a file
            `_source` is `{'line': …}`; ordered from old to new, `limit` taken from the tail.

    Raises:
        ValueError: the source of the environment was not found, the file is missing, the url/key
            did not assemble, `service` is not in the service registry (the known names are listed),
            or `kind='command'` (the extension is on the project side).
    """
    if service:
        reg = services if services is not None else project_service_registry(root)
        if reg is not None:
            service = project_service(reg, service)['name']
    sources = sources if sources is not None else project_logs_sources(root)
    source = _project_logs_pick(sources, env)
    if source.kind == 'file':
        return _project_logs_file_hits(source, env, service, query, since, limit)
    if source.kind == 'opensearch':
        return _project_logs_os_hits(source, env, service, query, since, limit,
                                     env_reg, root)
    raise ValueError(f"the layer does not execute kind {source.kind!r}: 'command' is an "
                     f"extension point, the executor is declared by the file {PROJECT_TOOLS_LOGS_FILE} itself")


def project_logs_sources(root: str = '.') -> list[LogSource]:
    """
    The log sources from `.clacoto/clacoto_/clacoto_logs.py`, in declaration order; no file — [].

    Search: log sources in declaration order, where to look for logs in this project, read the logs declaration

    Args:
        root: the project root.

    Returns:
        list[LogSource]: the `LogSource` instances from the module namespace.
    """
    module = project_tools_load(project_tools_declaration(Path(root), PROJECT_TOOLS_LOGS_FILE),
                                f'{PROJECT_TOOLS_NS}clacoto_logs')
    if module is None:
        return []
    # isinstance does not work: under the dispatcher the module lives in two copies (`__main__`
    # and an import), and the declared instance was built by the import copy — fields are compared.
    return [value for value in vars(module).values()
            if type(value).__name__ == 'LogSource'
            and {f.name for f in dataclasses.fields(value)} >= {'kind', 'env', 'path'}]


def project_logs_curl_cookie(curl_text: str) -> dict:
    """
    Parse the browser "Copy as cURL" into a url, headers and cookies — a session behind SSO.

    Search: pull the cookies out of curl; refresh the dashboard session from a
    browser; parse copy as curl.

    Args:
        curl_text: the command text from F12 → Network → Copy as cURL; the quotes `'`, `"`,
            `$'…'` and the backslash line continuations are parsed.

    Returns:
        dict: `{'url', 'headers', 'cookies'}`; headers are lowercase, cookies are pairs from the
            `Cookie:` header and the `-b`/`--cookie` arguments. A jar file under `-b` is not read —
            it is simply absent from the result.
    """
    tokens = _project_logs_shell_words(curl_text)
    url, headers, cookies = '', {}, {}
    for word, nxt in zip(tokens, tokens[1:] + ['']):
        if word in ('-H', '--header'):
            name, _, value = nxt.partition(':')
            name = name.strip().lower()
            headers[name] = value.strip()
            if name == 'cookie':
                cookies.update(_project_logs_cookie_pairs(value))
        elif word in ('-b', '--cookie') and '=' in nxt:
            cookies.update(_project_logs_cookie_pairs(nxt))
        elif word in ('--url',) and nxt.startswith('http'):
            url = nxt
        elif not url and nxt.startswith('http'):
            url = nxt.strip('\'"')
    return {'url': url, 'headers': headers, 'cookies': cookies}


# ------------------------------------------------------------------- the parses

def _project_logs_pick(sources: list, env: str):
    """The source of an environment: the first with a matching env; with no env set — any one without an env."""
    for src in sources:
        if src.env == env:
            return src
    for src in sources:
        if not src.env:
            return src
    known = ', '.join(sorted({s.env or 'any' for s in sources})) or 'none'
    raise ValueError(f'there is no log source for the environment {env!r}; declared: {known} '
                     f'({PROJECT_TOOLS_LOGS_FILE})')


def _project_logs_file_hits(source, env, service, query, since, limit) -> list[dict]:
    """A file: lines with the query substring and the service filter, fresher than `since`, the tail of limit."""
    path = Path(source.path.format(env=env, name=service)).expanduser()
    if not path.is_file():
        raise ValueError(f'there is no log file: {path} (the kind=file source of the environment {env!r})')
    needle = '' if query in PROJECT_LOGS_WILDCARD else query.casefold()
    filter_str = (source.service_filter.format(name=service).casefold()
                  if source.service_filter and service else '')
    window = _project_logs_window(since)
    cutoff = None if window is None else datetime.now() - timedelta(seconds=window)
    hits = []
    for line in path.read_text(errors='replace').splitlines():
        if needle and needle not in line.casefold():
            continue
        if filter_str and filter_str not in line.casefold():
            continue
        ts = _project_logs_line_ts(line)
        if cutoff and ts and ts < cutoff:
            continue
        hits.append({'index': str(path), 'id': '', 'ts': ts.isoformat() if ts else '',
                     '_source': {'line': line}})
    return hits[-limit:] if limit else hits


def _project_logs_os_hits(source, env, service, query, since, limit, env_reg, root) -> list[dict]:
    """OpenSearch: the index and url from the source, the delegate is `opensearch_.opensearch_hits`."""
    from clacoto_tools.opensearch_.opensearch_ import opensearch_hits  # late: not everyone needs the layer

    env_reg = env_reg if env_reg is not None else project_env_registry(root)
    cookies = {}
    if source.auth_key:
        cookies['security_authentication'] = _project_logs_auth(env_reg, env, source.auth_key, root)
    if source.auth_saml_key:
        cookies['security_authentication_saml1'] = _project_logs_auth(
            env_reg, env, source.auth_saml_key, root)
    if cookies:
        if source.url_template:
            url = source.url_template.format(env=env)
        elif env_reg is not None:
            url = project_env_host(env_reg, env, PROJECT_LOGS_ROLE, scheme=True)
        else:
            raise ValueError(f'there is nowhere to take the Dashboards url: set the source url_template '
                             f'or an environment registry with the role {PROJECT_LOGS_ROLE!r}')
        cfg = {'file': '', 'url': url.rstrip('/'), 'strategy': _project_logs_strategy(),
               'cookies': cookies}
    else:
        cfg = None                                       # the default config of the backend
    fragment = (source.service_filter.format(name=service)
                if source.service_filter and service else '')
    if fragment and query not in PROJECT_LOGS_WILDCARD:
        query = f'({query}) AND {fragment}'
    elif fragment:
        query = fragment
    time_from = f'now-{since}' if PROJECT_LOGS_DURATION.match(since) else since
    index = source.index_template.format(env=env, name=service)
    return opensearch_hits(index, query, env=cfg, time_from=time_from or None, size=limit)


def _project_logs_strategy() -> str:
    """The id of the search strategy — an installation setting, not a secret; taken from the environment."""
    return os.environ.get('OPENSEARCH_STRATEGY', '')


def _project_logs_auth(env_reg, env: str, field: str, root) -> str:
    """The cookie by the `<PREFIX>_<ENV>_<field>` convention; without a registry — the field as a full name."""
    if env_reg is not None:
        return project_key(env_reg.key_prefix, env, field, root=str(root) if root != '.' else '')
    from clacoto.project.project_keys import project_keys
    value = str(project_keys(str(root) if root != '.' else '').get(field.upper(), ''))
    if not value:
        raise ValueError(f'there is no key {field.upper()} in the .env/.env.local files')
    return value


def _project_logs_window(since: str):
    """The window in seconds: `1h`/`now-1h`/an ISO date; unparsed — None (do not filter)."""
    text = str(since or '').strip()
    if text.startswith('now-'):
        text = text[4:]
    if m := PROJECT_LOGS_DURATION.match(text):
        return int(m.group(1)) * _PROJECT_LOGS_UNIT[m.group(2)]
    try:
        return (datetime.now() - datetime.fromisoformat(text)).total_seconds()
    except ValueError:
        return None


_PROJECT_LOGS_TS = re.compile(r'^(\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2})')


def _project_logs_line_ts(line: str):
    """The timestamp of a log line from the start of the line; none — None (the line is not dropped)."""
    if m := _PROJECT_LOGS_TS.match(line):
        try:
            return datetime.fromisoformat(m.group(1).replace(' ', 'T'))
        except ValueError:
            return None
    return None


def _project_logs_cookie_pairs(blob: str) -> dict:
    """`a=1; b=2` → {a: '1', b: '2'}; parts without `=` are skipped (a jar path is not a pair)."""
    pairs = {}
    for part in blob.split(';'):
        name, sep, value = part.partition('=')
        if sep and name.strip():
            pairs[name.strip()] = value.strip()
    return pairs


_PROJECT_LOGS_WORD = re.compile(
    r"\$'(?P<dq>(?:[^'\\]|\\.)*)'"
    r"|'(?P<sq>(?:[^'\\]|\\.)*)'"
    r"|\"(?P<dq2>(?:[^\"\\]|\\.)*)\""
    r"|(?P<plain>[^\s'\"$]+)"
    r'|(?P<dollar>\$[^\s]*)'
    r'|(?P<ch>\S)')


def _project_logs_shell_words(text: str) -> list:
    """The tokens of a curl command: the backslash line continuations are folded, the quotes removed."""
    text = re.sub(r'\\+\n\s*', ' ', text)
    words = []
    for m in _PROJECT_LOGS_WORD.finditer(text):
        if m.group('dq') is not None:
            words.append(_project_logs_unescape(m.group('dq')))
        elif m.group('sq') is not None:
            words.append(m.group('sq').replace("'\\''", "'"))
        elif m.group('dq2') is not None:
            words.append(_project_logs_unescape(m.group('dq2')))
        elif m.group('plain') is not None:
            words.append(m.group('plain'))
        elif m.group('dollar') is not None:
            words.append(m.group('dollar'))
        else:
            words.append(m.group('ch'))
    return words


def _project_logs_unescape(text: str) -> str:
    """The escapes of `$'…'` and `"…"`: \\n, \\r, \\t, \\', \\", \\\\."""
    return (text.replace('\\n', '\n').replace('\\r', '\r').replace('\\t', '\t')
                .replace("\\'", "'").replace('\\"', '"').replace('\\\\', '\\'))


def _main(argv=None) -> int:
    """CLI: find the query in the logs of an environment and print the hits; 0 — found, 1 — empty, 2 — an error."""
    parser = argparse.ArgumentParser(
        prog=f'{project_entry_shown()} project_.project_logs',
        description='the project log search: the source and environment come from LogSource, the backend is opensearch_/a file')
    parser.add_argument('query', nargs='?', default='all', help='a substring (file) or Lucene (opensearch)')
    parser.add_argument('--env', default='', help='the environment from the log source')
    parser.add_argument('--service', default='', help='the service from the service registry')
    parser.add_argument('--since', default='1h', help='the window: 1h / 30m / 2d / an ISO date')
    parser.add_argument('--limit', type=int, default=100, help='the maximum number of entries')
    parser.add_argument('--json', action='store_true', help='the whole hits, as JSON lines')
    parser.add_argument('--root', default='.', help='the project root')
    ns = parser.parse_args(argv)
    try:
        hits = project_logs_search(ns.query, ns.env, service=ns.service, since=ns.since,
                                   limit=ns.limit, root=str(Path(ns.root).resolve()))
    except ValueError as exc:
        print(exc, file=sys.stderr)
        return 2
    for hit in hits:
        if ns.json:
            print(json.dumps(hit, ensure_ascii=False))
        else:
            line = hit['_source'].get('line') or hit['_source'].get('message', '')
            print(f"{hit['ts']}  {line or hit['_source']}")
    print(f'— {len(hits)} entries', file=sys.stderr)
    return 0 if hits else 1


if __name__ == '__main__':
    sys.exit(_main())
