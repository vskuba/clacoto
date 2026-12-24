# Project logs — search a declared log source in one command

> `project_logs` finds a query in the logs of one environment. The project declares where the logs
> live; the tool chooses the file or OpenSearch backend, applies the time window and service
> filter, and prints the hits.

Search: project log search over declared sources, logsource decides where to look, logs from opensearch or files

## 1. What it is for

Use `project_logs` after the project has declared its log sources in
`.clacoto/tools/clacoto_/clacoto_logs.py` (`LogSource`). It is the project-aware door: the
environment, service, and backend are declared once. For a backend that is already known by an
explicit address, use the universal `opensearch_` or file tools instead.

The order is: declare the `LogSource`, run the search, narrow with `--env`, `--service`, and
`--since`.

## 2. Commands

```bash
python -m clacoto.project.project_logs [query] [--env ENV] [--service SERVICE]
    [--since WINDOW] [--limit N] [--json] [--root DIR]
```

- `query` is a substring for a file source or a Lucene query for OpenSearch; the default is `all`.
- `--env` names an environment from the log source.
- `--service` names a service from the service registry (canonical name or alias).
- `--since` accepts `1h`, `30m`, `2d`, `45s`, `now-<window>`, or an ISO date; the default is
  `1h`. For a file source an unparsed value leaves the window open.
- `--limit` caps the number of entries (default `100`).
- `--json` prints one JSON object per hit instead of a time-and-line text row.
- `--root` selects another project root.

Exit codes: `0` — at least one hit; `1` — no hits; `2` — a declaration, missing file, auth/url,
or argument error.

## 3. How it works

`project_logs_search` loads the project's log source and resolves the environment and service
through the same registries as `project_db` and `project_doctor`. A `LogSource` declares `kind`
(`file`, `opensearch`, or `command`), `env` (empty matches last), `path`, `index_template`,
`url_template`, `auth_key`, `auth_saml_key`, and `service_filter`. In `path` and
`index_template`, `{env}` is the raw environment name and `{name}` is the service name — neither is
the host prefix; `url_template` uses `{env}` as well. `service_filter` is a file substring or a
Lucene fragment with `{name}`, taken from the service registry's `log_filter`.

A file source filters lines by the query and window; an OpenSearch source sends the query to the
declared backend. OpenSearch delegates wholly to
`clacoto_tools.opensearch_.opensearch_.opensearch_hits`; the layer sets up no Dashboards client of
its own. `auth_key` and `auth_saml_key` name fields of the `<PREFIX>_<ENV>_<field>` keys read
from the main checkout's `.env`/`.env.local`; the cookie is not printed. An environment with no matching source raises
`ValueError` listing the declared sources. `kind='command'` is an extension point: the layer has
no executor, and the project's declaration file itself declares one.

`project_logs_curl_cookie(curl_text)` parses the browser's F12 → Network → Copy as cURL into
`{url, headers, cookies}`, handling `'`, `"`, `$'…'`, and backslash continuations. It reads cookies
from the `Cookie:` header and `-b`/`--cookie` arguments; a jar file under `-b` is not read.

The tool prints the hits to stdout and the count to stderr. A file hit prints its timestamp and
line; a JSON hit is the whole source record. Nothing is written to the run journal by this module
unless it is launched through `cct`; `cct` records the run.

## 4. Worked example

After uncommenting the log source example:

```bash
python -m clacoto.project.project_logs 'timeout' --env stage --service api --since 2h --limit 20
```

The same search as JSON, for a script:

```bash
python -m clacoto.project.project_logs 'status=500' --env prod --service api \
  --since 30m --json > hits.jsonl
```

If the source is OpenSearch, the query is Lucene, not a shell substring:

```bash
python -m clacoto.project.project_logs 'level:ERROR AND service:api' --env stage --since 1h
```

## 5. Known problems

| Symptom | Cause and fix |
|---------|---------------|
| `the log source is not declared` | Add a `LogSource` in `.clacoto/tools/clacoto_/clacoto_logs.py`; `cct init` lays a commented example. |
| Exit `1` with a count on stderr | The search worked and found nothing; widen `--since` or check the environment/service. |
| Exit `2` | A bad environment, missing source or file, auth/url failure, command source, or a bad service when a service registry exists; without a registry the raw service value stays. An unparsed `--since` for a file source is not rejected. |
| A file search returns nothing but the line exists | The window is applied to the file's timestamps; widen `--since` or check the time zone. |
| An OpenSearch query behaves differently | File sources match substrings; OpenSearch uses Lucene syntax. |
| `--service` is rejected | Use a canonical service name or an alias from `clacoto_services.py`. |
| `the layer does not execute kind 'command'` | `kind='command'` is only an extension point; the project's log declaration must supply the executor. |

<!-- docs_lint:synced — written by docs_lint, do not edit
page          85a084bc
project_logs  254eecc5
-->
