# New project stack — folders, containers, settings, migrations, docs, deploy

> The application part of a new project is the same in every project: the folder layout, the
> compose services, the env triad, yoyo migrations, the shared docs symlink, and the deploy order.
> The domain is the only place where projects differ. The founding order is in
> [`new_project.md`](new_project.md).

Search: folder layout of a new project, docker compose services and ports, env files of the application, yoyo migrations, deploy archive and image build, docker address pools

## 1. The folder layout

```
<project>/
    CLAUDE.md                       the agent entry point: overview, run, key files, docs index
    main_uvicorn.py                 middleware, routers, static, migrations
    docker-compose.yml              services
    docker-compose.override.yml     local differences, not in git
    docker-compose.override.yml.dist  a sample for a new developer
    pyproject.toml                  dependencies and pytest settings
    deploy.sh                       deployment

    .claude/docs/                   this project's internals
    .claude/docs-common -> ../.clacoto/core/docs

    .clacoto/
        core/                       the shared layer submodule
        tools/
            clacoto_/               fixed declarations: search, registries, doctor, logs, report, release
            auth_/                  permissions catalog and thin auth
            uvicorn_/               HTTP routers, one file per subsystem
            mysql_/                 repositories over the shared base
            <domain>_/              domain logic
        .env                        machine settings, created by setup, not in git
        report/                     generated reports and artifacts

    dashboard/                      the panel pages submodule
    data/                           template, public, seeds, backups, logs
    migrations/                     yoyo SQL migrations, timestamp names
    scripts/                        one-off and service scripts
    docker/uvicorn/                 Dockerfile and requirements
    tests/                          the integration suite
```

`data/`, `logs/`, and `backups/` hold data, not code: their paths come from `DATA_DIR` and
`LOG_DIR`, so the container and the host use the same variables. The layer's machine file is
`.clacoto/.env`; the app's `.env` is a different file, described in section 4.

## 2. Steps

1. Create the tree from section 1, including empty `data/*` directories with `.gitkeep`.
2. Write `docker-compose.yml` and the local override with the project prefix on every service and
   volume, then resolve the file:
   ```bash
   docker compose config
   ```
3. Fill `.env` and `.env.dist` with the application variables; start the stack:
   ```bash
   docker compose up -d
   ```
4. Add the migrations, the `docs-common` symlink, and `deploy.sh`; rerun the checks in section 9.

## 3. Containers

| Service | Why |
|---------|-----|
| `<prefix>_uvicorn` | the application |
| `<prefix>_mysql` | the database |
| `<prefix>_phpmyadmin` | inspect the database |
| `<prefix>_redis` | queues and cache, if there is background work |
| `<prefix>_caddy` | HTTPS outward, if the project faces the internet |

Prefix every service and volume with the project name: on a shared server an unprefixed `mysql`
is a collision and may point at a foreign container. Use one base image for all projects
(`python:3.11-slim` in the reference skeleton) and the shared dependency set: `fastapi`,
`uvicorn`, `jinja2`, `python-multipart`, `python-dotenv`, `aiomysql`, `pymysql`, `yoyo-migrations`,
`bcrypt`, `cryptography`, `itsdangerous`, `httpx`, and `python-json-logger`. Only the front
project publishes ports outward; the others go through its reverse proxy, because two Caddies on
one host fight over 80/443.

## 4. Settings

The app's env triad follows [`../rule/env_config.md`](../rule/env_config.md):

| File | In git | Purpose |
|------|--------|---------|
| `.env` | no | working values of this installation |
| `.env.local` | no | local differences and credentials for tests |
| `.env.dist` | yes | the template with every key and empty/safe values |

Add a new variable to `.env` and `.env.dist` together; a production variable belongs in the CI
secret, not on the server. If a project keeps a `.env.prod`, it is not committed either; production
normally receives its `.env` from the CI secret. The variables every project has:

```bash
DATA_DIR=  LOG_DIR=
MYSQL_HOST=  MYSQL_PORT=  MYSQL_PORT_HOST=  MYSQL_USER=  MYSQL_PASSWORD=  MYSQL_DATABASE=
PHPMYADMIN_PORT=
SESSION_SECRET_KEY=  ADMIN_USERNAME=  ADMIN_PASSWORD=
```

`MYSQL_PORT` is the container port (3306); `MYSQL_PORT_HOST` is the one visible from the host. The
application in the container uses the internal one, scripts on the host use the external one.
`APP_ENV` (`local`/`prod`) appears when the first prod-only branch needs it. A project that calls a
neighbor adds `HUB_URL` and `HUB_TOKEN`; the token belongs to a narrow service account, not an
admin.

The layer's machine file `.clacoto/.env` and the project's `.env`/`.env.local` have different
owners and precedence. See [`project_config.md`](project_config.md) for the layer settings; do not
put app secrets into the machine file.

## 5. Database and migrations

Schema and data change only by yoyo migrations, applied at application startup. The file name is
a timestamp with seconds (`date +%Y%m%d%H%M%S`) plus a short description; sequential numbers
collide when two branches are worked in parallel, and two files with the same timestamp are applied
by yoyo in an undefined order. Sequential names such as `0001.sql` are historical; start with
`<stamp>_initial_schema.sql`, then
add edits on top. Every migration is idempotent: MySQL has no `ADD COLUMN IF NOT EXISTS`, so use
`information_schema` plus `PREPARE`, and guard an `UPDATE` with an already-applied marker.
Development data lives in `data/seeds/`, separate from the schema; backups are not seeds.

## 6. Documentation

The shared rules are connected, not copied:

```bash
ln -s ../.clacoto/core/docs .claude/docs-common
```

An edit through the symlink edits the shared repository: for example
`.claude/docs-common/rule/code.md` physically lies in the core checkout, so commit it there and
every project sees it. Project-specific internals live in `.claude/docs/`. `CLAUDE.md` is the entry point: project
overview, how to run, key files, and the index of `docs/` and `docs-common/`. Setup creates the
search-first section; extend that file, do not replace it.

## 7. Deploy

One order for all projects: archive → ssh → image build → raise → check. Copy the neighboring
`deploy.sh` and change names and addresses. Keep `.env` out of the archive: production has its own
and overwriting it erases production secrets. Do not drag `.git`, `logs`, `backups`, or
`node_modules`. Build the image before stopping containers; a failed build should fail on a
working project. After the raise, check a live response, not only that the command completed. A
project under a shared reverse proxy does not publish its ports outward.

## 8. Docker address pool

`docker compose up` failing with `all predefined address pools have been fully subnetted` is not
a project failure: the machine ran out of Docker networks. A daemon without `daemon.json` hands
out networks from `172.17.0.0/12` by `/16` (fifteen of them) and from `192.168.0.0/16` in pieces;
with dozens of projects side by side, no free ones remain. Expanding the daemon's
`default-address-pools` needs a full daemon restart and stops every container on the machine.
The cheaper fix is an explicit network address in the local override, not in the production file:

```yaml
networks:
  <project>-net:
    ipam:
      config:
        - subnet: 172.28.0.0/24
```

The `10.x` range is untouched by Docker's pools; check it is free with `ip route` before taking
it. `192.168.0.0/16` is often the host's real network, so seizing it can cut the host off.

## 9. Check

```bash
docker compose config
docker compose up -d
```

`docker compose config` must resolve every variable and service. `up` must leave the sign-in page
reachable; open it and every panel page in a browser. Check the startup log for the migration and
for missing variables. The suite is in [`new_project_tests.md`](new_project_tests.md).

## 10. If it fails

| Symptom | Cause and fix |
|---------|---------------|
| Service name collides on a shared server | Prefix the service and its volumes with the project name. |
| Two projects log each other out | They share `SESSION_SECRET_KEY` or the cookie name; make both project-specific. |
| Two reverse proxies fight over 80/443 | Only one project faces outward; route the other through it. |
| Production secrets disappeared after deploy | `.env` traveled in the archive; exclude it and restore from the CI secret. |
| The container cannot reach MySQL, or host scripts cannot | `MYSQL_PORT` and `MYSQL_PORT_HOST` are swapped. |
| `docs-common` diverges from the shared rules | It was copied, not symlinked. Replace it with the symlink. |
| The same fix is needed in two projects | The layer was copied instead of attached as a submodule; attach it. |
| A feature already exists in the layer | Search first; a second implementation will diverge at its first edit. |
| A migration failed halfway | The migration must be idempotent and applied in `lifespan`; inspect the startup log and the file name. |
| Docker address pool exhausted | Add a subnet in the local override; see section 8. |
