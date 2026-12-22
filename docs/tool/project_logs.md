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
- `--since` accepts `1h`, `30m`, `2d`, or an ISO date; the default is `1h`.
- `--limit` caps the number of entries (default `100`).
- `--json` prints one JSON object per hit instead of a time-and-line text row.
- `--root` selects another project root.

Exit codes: `0` — at least one hit; `1` — no hits; `2` — a declaration or argument error.

## 3. How it works

`project_logs_search` loads the project's log source and resolves the environment and service
through the same registries as `project_db` and `project_doctor`. A file source filters lines by
the query and window; an OpenSearch source sends the query to the declared backend. The service
registry is used to find the service's index or path, and `project_env_key` supplies any declared
authentication key.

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

## 5. What goes wrong

| Symptom | Cause and fix |
|---------|---------------|
| `the log source is not declared` | Add a `LogSource` in `.clacoto/tools/clacoto_/clacoto_logs.py`; `cct init` lays a commented example. |
| Exit `1` with a count on stderr | The search worked and found nothing; widen `--since` or check the environment/service. |
| Exit `2` | A bad environment, service, or time window; the error names the accepted values. |
| A file search returns nothing but the line exists | The window is applied to the file's timestamps; widen `--since` or check the time zone. |
| An OpenSearch query behaves differently | File sources match substrings; OpenSearch uses Lucene syntax. |
| `--service` is rejected | Use a canonical service name or an alias from `clacoto_services.py`. |
