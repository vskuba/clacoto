# Project environment — one registry for hosts, databases, services, and keys

> `project_env` declares environments and key names; `project_services` declares services and
> their fields; `project_keys` reads `<PREFIX>_<ENV>_<FIELD>` from the main checkout's `.env` and
> `.env.local`. Read them in this order before a tool reaches outward.

Search: project environment registry, hosts databases and key names, project service registry, project keys by prefix env field, where project credentials live

## 1. What it is for

| Module | Job |
|--------|-----|
| `project_env` | the `EnvRegistry`: environments, hosts, databases, key prefix, production flag |
| `project_services` | the `ServiceRegistry`: canonical service names, aliases, fields such as `repo`, `database`, `vhost`, `kind`, `log_filter` |
| `project_keys` | read one key or the whole key dictionary from the main checkout |

The declarations live in `.clacoto/tools/clacoto_/clacoto_env.py` and
`.clacoto/tools/clacoto_/clacoto_services.py`; `cct init` lays commented examples. Tools such as
`project_db`, `project_logs`, and `project_doctor` read the same registries.

## 2. Commands

```bash
python -m clacoto.project.project_env [--root DIR]
python -m clacoto.project.project_services [--root DIR]
```

`project_env` prints the environment names, the production name and its read-only flag, host
roles, databases, and the key pattern. It exits `1` when no environment registry is declared.
`project_services` prints each service with its fields, or says the registry is empty; it exits
`1` when no service registry is declared.

`project_keys` and `project_key` have no CLI:

```python
from clacoto.project.project_env import project_env_key
from clacoto.project.project_keys import project_key, project_keys

project_keys()                                   # all keys of the main checkout
project_key('shop', 'stage', 'mysql_user')       # one key by convention
project_env_key(registry, 'stage', 'mysql_password')
```

## 3. How it works

`EnvRegistry` fields: `envs`, `hosts`, `http_roles`, `databases`, `key_prefix`, `prod_name`
(default `prod`), `prod_read_only` (default `True`), and `env_prefix`. Host templates use `{env}`
for the environment prefix (`stage-`, empty for production), `{name}` for the environment name, and
`{prefix}` for the same prefix; a database template such as `orders_{name}` uses `{name}` too.
`project_env_host`, `project_env_database`, and `project_env_key` validate the environment and,
for host and database, the role or service; an unknown environment, role, or service raises
`ValueError` listing the known ones, while a missing key names the key and the root. `project_env_check`
reports the whole environment — hosts, databases, and the prod flag — and `project_env_is_prod` is
the single test tools use instead of comparing strings.

`ServiceRegistry` maps canonical names to fields (`repo`, `database`, `vhost`, `kind`,
`log_filter`, and other free-form fields) and keeps `repo_prefix`. `project_service` unfolds any
of a service's names — for example `orders`, `shop-service-orders`, `orders_db`, or
`api.shop.example` — into one record; `project_service_field` returns one field.

`project_keys` reads only `.env` and `.env.local` of the **main checkout**; it does not merge the
process environment and does not read `.clacoto/.env`. The key root is found through git, so a
worktree uses the main checkout's files. `project_key` raises with the key name and the root, never
with the value.

## 4. Worked example

Uncomment the example in `.clacoto/tools/clacoto_/clacoto_env.py`, fill in your names, then:

```bash
python -m clacoto.project.project_env
python -m clacoto.project.project_services
```

```python
from clacoto.project.project_env import project_env_database, project_env_host
from clacoto.project.project_env import project_env_registry

reg = project_env_registry('.')
print(project_env_host(reg, 'stage', 'api', scheme=True))
print(project_env_database(reg, 'stage', 'orders'))
```

The tools that use these facts are [`project_db.md`](project_db.md), [`project_logs.md`](project_logs.md),
and [`project_doctor.md`](project_doctor.md).

## 5. Known problems

| Symptom | Cause and fix |
|---------|---------------|
| `the environment registry is not declared` | Uncomment and fill `.clacoto/tools/clacoto_/clacoto_env.py`; `cct init` put the example there. |
| `there is no environment 'stage'` | The name is not in `envs`; the error lists the declared names. |
| `there is no service 'orders'` | The name is not canonical or an alias in `clacoto_services.py`. |
| A key is missing | It is not in the main checkout's `.env`/`.env.local`, or the prefix/environment/field spelling differs. The error names the key and the root. |
| A value in `.clacoto/.env` is ignored by `project_keys` | That file is the machine settings layer, not the project key file. Put credentials in the main checkout's `.env.local`. |
| Production accepts an edit | The registry's `prod_read_only` was set to `False`; tools read that flag, not the environment name. |

<!-- docs_lint:synced — written by docs_lint, do not edit
page          566959eb
project_env   cccb91cd
project_keys  3eafcf3b
project_services fa56c151
-->
