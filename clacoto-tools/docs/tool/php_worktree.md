# PHP worktree — run phpunit, behat, phpcs, or psalm against a worktree copy

> Mount the worktree into a php-fpm container, borrow the main checkout's gitignored files, run the suite, and clean up root-owned artifacts.

Search: phpunit on git worktree, behat suite in copy, phpcs and psalm on worktree, php-fpm container over worktree, php suite with main vendor

## 1. What it is for

`php_worktree` runs a PHP suite against a `git worktree` copy instead of the main checkout. It
finds the PHP service in the main compose file, assembles a one-off `docker run --rm` with the
copy at the code root, mounts `vendor/` and cache dirs from the main checkout read-only, stages
the gitignored config files, attaches the compose networks and environment, and runs the suite.
Afterwards a container sweeps root-owned run artifacts so the worktree can be removed.

`php_worktree_test` is the suite entry; `php_worktree_run` runs an arbitrary argv;
`php_worktree_up` raises the main checkout's stack for the suite.

## 2. Commands

```bash
PYTHONPATH=clacoto-tools python -m clacoto_tools.php_.php_worktree /srv/repo --worktree /srv/copy --suite phpunit --filter ExamplePay
PYTHONPATH=clacoto-tools python -m clacoto_tools.php_.php_worktree /srv/repo --worktree /srv/copy --suite behat --path behat/features/x
PYTHONPATH=clacoto-tools python -m clacoto_tools.php_.php_worktree /srv/repo --worktree /srv/copy --suite phpcs --path src
```

`--suite` accepts `phpunit`, `behat`, `phpcs`, or `psalm`. `--filter` maps to phpunit `--filter`
or behat `--name`; `--path` selects the feature or suite path; `--timeout` sets the run ceiling.
`phpcs` and `psalm` check the `.php` files changed against merge-base, not the whole tree; when
there are no changed files the call returns `ok` with a note and starts no container.

## 3. Worked example

Run one PHPUnit filter against a copy:

```bash
PYTHONPATH=clacoto-tools python -m clacoto_tools.php_.php_worktree /srv/repo --worktree /srv/copy --suite phpunit --filter ExamplePay
```

The container sees the copy's code and the main checkout's `vendor/`. The output is the suite
result; the copy can then be removed.

## 4. Known problems

- A plain `docker compose exec php-fpm` runs the main checkout, not the copy. The copy's edits
  never enter the run.
- The compose project is found by the main checkout, not the copy directory. Running compose
  from the copy can build a foreign image name and network.
- `APP_ENV=test` must come from the main checkout so Symfony reads `.env.test`. The module sets
  it.
- Root-owned `var/` artifacts stop `git worktree remove`. The cleanup container is part of the
  run, not optional.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          25f1bfeb
php_worktree  50d40aa5
-->
