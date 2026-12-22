# Symfony — run console commands in the project's php-fpm container

> Call `bin/console` from Python in the same php-fpm container and build as the application, with a one-off php84 path when needed.

Search: bin console from python, symfony console in php-fpm container, docker compose symfony console, php84 one-off run, console command from host python

## 1. What it is for

`symfony` runs Symfony console commands inside the project's php-fpm container. The container
and console path are arguments, with defaults for the payment-gateway stack. `symfony_project_root`
finds the project by `bin/console` and returns `(path, error)`; `symfony_console_run` runs a
console command; and `symfony_console_php84_run` runs one with a php84 image and explicit
ini/memory settings.

The point is to use the container's built config cache and libraries, not the host PHP.

## 2. How to call

```python
from clacoto_tools.symfony.symfony import symfony_project_root, symfony_console_run

root, err = symfony_project_root('/srv/app')
if err:
    raise RuntimeError(err)
result = symfony_console_run('cache:clear', cwd=root, timeout=120)
```

`symfony_console_run(args, cwd, timeout, container, console_bin, env)` passes the command to the
project's php-fpm container and returns `(rc, stdout, err)`; `err` is `None` on success.
`symfony_compose_run` runs an arbitrary command in the php-fpm service. `symfony_console_php84_run`
accepts `ini`, `memory_limit`, and `image`.

## 3. Worked example

Find the project root and run a console command in its container:

```python
from clacoto_tools.symfony.symfony import symfony_project_root, symfony_console_run

root, err = symfony_project_root('/srv/app')
if err:
    raise RuntimeError(err)
print(symfony_console_run('debug:container --env=test', cwd=root, timeout=120))
```

The console command uses the same container and build as the application, so the cached
container and services match.

## 4. Known problems

- Running `bin/console` on the host uses a different PHP and can fail with memory or xdebug
  errors. Use the container path.
- Compose v1 can fail when recreating a container with `KeyError: 'ContainerConfig'`. Prefer
  compose v2.
- A command that returns non-zero is returned in `(rc, stdout, err)`, not always raised. Check the
  answer.
- The default container name and console path belong to one stack. `symfony_console_run` takes
  `container` and `console_bin`; `symfony_compose_run` and the one-off path use the fixed
  `php-fpm` and console-bin constants, so a project with different names needs those constants
  respected or another call.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          f4f676b4
symfony       003e5b89
-->
