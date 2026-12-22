# Project configuration — three env layers, one key convention, one interpreter

> The project has an app `.env`/`.env.local` pair, a machine file `.clacoto/.env`, and a process
> environment. The entry point picks its interpreter from `CLACOTO_PYTHON`; tools read keys through
> `config_get` or the project's `<PREFIX>_<ENV>_<FIELD>` convention. Put a value in the layer that
> matches who owns it.

Search: where project settings live, .clacoto/.env machine file, env layers and precedence, CLACOTO_PYTHON and CLACOTO_NAME, project key naming convention

## 1. Before you start

Decide who owns each value:

- **The application's values** — `.env` (working values for this installation, not committed) and
  `.env.local` (a developer's overlay, never committed). The app triad and its `.env.dist` rule
  are in [`../rule/env_config.md`](../rule/env_config.md).
- **This machine's settings** — `.clacoto/.env`, mode `0600`, gitignored. `cct setup` creates it
  from the layer registry with generic defaults; it holds the project name, browser profile, local
  model addresses, and other machine-specific values.
- **The process** — variables exported by the shell or the service manager.

The layer's own key example is `.env.example`; if the project already owns that name, the layer
writes `.clacoto/.env.example`. The machine file is not the app's `.env.local` and not the
project's credentials file.

## 2. Steps

1. Put machine-specific values in `.clacoto/.env`:
   ```dotenv
   # .clacoto/.env — this machine, this project
   CLACOTO_NAME=orders
   TOOL_FIND_ROOTS=/srv/shared/tools
   ```
2. Put developer-only overrides in `.env.local` with mode `0600`:
   ```dotenv
   # .env.local — the developer's overlay, mode 0600
   TOOL_FIND_SEMANTIC=0
   SHOP_STAGE_MYSQL_USER=reader
   ```
3. Export the interpreter in the shell before Python starts:
   ```bash
   # the shell — read before Python starts
   export CLACOTO_PYTHON="$PWD/.venv/bin/python"
   cct find "orders report"
   ```

Use the key convention for environment-specific credentials:
`<PREFIX>_<ENV>_<FIELD>` — for example `SHOP_STAGE_MYSQL_USER` and `SHOP_PROD_TOKEN`. One
template for all environments; a typo fails with "the key is missing", not with a silent empty
value. The registries that name the environments and services are in
[`../tool/project_env.md`](../tool/project_env.md).

## 3. Check

```bash
python -m clacoto.project.project_env
python -m clacoto.project.project_doctor --env stage
```

`project_env` prints the declared environments, hosts, databases, and key pattern; the doctor
checks keys, hosts, databases, the `.clacoto/.env` mode, and whether that file is tracked. A value
that is not in the expected layer shows up as a missing key or a wrong host. `cct setup --json`
also checks that the machine file exists and is closed.

## 4. How the layers resolve

When the layer's config package is imported, it merges the files into the process environment:

- `.env` fills variables that are not already set; it does not override the process.
- `.env.local` overrides both `.env` and the process environment — it is the developer's overlay.
- `.clacoto/.env` is applied after the app layers and fills only keys that were not present when
  the process started; it overrides `.env` and `.env.local`, but the process wins over it.
- The layer root's `.env`/`.env.local` fill keys the project did not set at all.

Readers that specifically ask for machine settings (`config_local_get`) use a simpler order:
process environment, then the machine file, then the default. `config_get` reads the merged
process environment, so the merge above is what it sees; tools import it as
`from clacoto_tools.config_.config_ import config_get`.

`CLACOTO_PYTHON` is the exception: the entry script reads it before Python starts, so it must be
in the shell, not only in a dotenv file. `CLACOTO_NAME` is the journal and signature label; it is
read after the config layers, so setting it in `.env` is enough, and the fallback is the project
directory's name.

## 5. If it fails

| Symptom | Cause and fix |
|---------|---------------|
| `cct` uses the system Python | `CLACOTO_PYTHON` is not exported in the shell, and no `.venv` is present. Export it or create the venv. |
| A machine value is ignored | The key is also set in the process, or the file is not at `.clacoto/.env` for this project root. |
| A value from `.env.local` is ignored | The key is not in the file, or the process that answered did not import the layer's config package. |
| `project_keys` cannot find a key that is in `.clacoto/.env` | Project keys are read from the **main checkout's** `.env`/`.env.local`; the machine file is not a key file. |
| A key error says "the key is missing" | The `<PREFIX>_<ENV>_<FIELD>` spelling differs from the registry, or the environment name is not declared. |
| The doctor reports `.clacoto/.env` as tracked or open | It must be mode `0600` and gitignored. Fix the mode, remove it from the index if it was committed, and keep secrets out of git. |
| A secret appears in `.env` | Secrets do not belong there; move it to `.env.local` or the machine file and rotate it. |
| `CLACOTO_NAME` is the folder name, not yours | Set it in `.clacoto/.env` or the process environment; the registry fallback is the directory name. |
