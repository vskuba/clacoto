"""Running a page's module on node the way the browser sees it.

Search: run a page module on node the browser way, js imports absolute static paths, call a frontend js function from python
Documentation: js_static

Pages include shared modules by an absolute path — `/static/js/notification.js`.
That is enough for the browser: the panel's serving finds the file in two
directories (its own and the shared submodule), and the path resolves into a URL.

But node walks the **file system** and knows nothing of `/static/`: it takes the
path as absolute from the disk root and answers `ERR_MODULE_NOT_FOUND`. A test
checking a page module fails — even though the module works in the browser.

## ⚠⚠ Why exactly this way, not symlinks and not relative paths

Three options, and two are bad:

* **symlinks** of shared files into the project directory — an extra entity in
  git, and there are none on Windows;
* **relative paths** (`'../notification.js'`) node understands, but then the file
  must lie on the project's disk — meaning a shared submodule never exists.

What is left is teaching node the same map the serving has: `/static/<path>` is
searched in the listed directories, in the same order — own first, then shared.

## ⚠ The hook is installed via `register`, not `--import`

`--import` executes the file in the same thread, and a resolve interception from
it **does not work** (verified: `ERR_MODULE_NOT_FOUND` as if there were no hook).
The loader must register through `node:module`.`register` — it moves to a
separate thread, and only then is its `resolve` called.
"""

import json
import os
import shutil
import subprocess
import tempfile

# Under what path pages include statics. ⚠ The same value as the serving's
# (`panel_/panel_static.py`): if they diverge, the test would look somewhere
# other than where the server serves.
JS_STATIC_PREFIX = '/static/'

# How long we wait for node. Running a module takes fractions of a second; a
# minute is a margin for a cold start and an import chain.
JS_STATIC_TIMEOUT = 60.0

# The loader's body. ⚠ Lives as a string, not a file in the repository: a file
# would have to be found relative to the caller, and the caller can be anywhere.
_LOADER = '''
import { pathToFileURL } from 'node:url';
import { existsSync } from 'node:fs';
import path from 'node:path';

const ROOTS = JSON.parse(process.env.JS_STATIC_ROOTS || '[]');
const PREFIX = process.env.JS_STATIC_PREFIX || '/static/';

export function resolve(spec, ctx, next) {
  if (spec.startsWith(PREFIX)) {
    const tail = spec.slice(PREFIX.length);
    for (const root of ROOTS) {
      const full = path.join(root, tail);
      if (existsSync(full)) {
        return {url: pathToFileURL(full).href, shortCircuit: true};
      }
    }
  }
  return next(spec, ctx);
}
'''


def js_static_run(script: str, roots, prefix: str = JS_STATIC_PREFIX,
                  timeout: float = JS_STATIC_TIMEOUT) -> subprocess.CompletedProcess:
    """Run an ESM script on node, resolving `/static/…` through the serving directories.

    Search: run an esm script on node resolving static paths, node run of a browser module, call a page js function from python

    Args:
        script: the module's body — the same that would go to `node --input-type=module -e`.
        roots: the static directories **in search order**: the project's own, then the shared one.
        prefix: under what path the statics are included.
        timeout: how long we wait for node.

    Returns:
        `CompletedProcess` as is — with `returncode`, `stdout` and `stderr`.
        ⚠ A failure is **not raised**: the test itself decides what a nonzero
        code means and shows `stderr` to the person — the reason lies in it.

    Raises:
        FileNotFoundError: there is no `node` itself. ⚠ A separate error, not a
            quiet skip: "the test found no node" and "the module is broken" are
            different news.

    ```python
    done = js_static_run("const m = await import('/static/js/x.js');"
                         "console.log(JSON.stringify(Object.keys(m)));",
                         roots=[own_public, 'dashboard'])
    assert done.returncode == 0, done.stderr
    ```
    """
    if not shutil.which('node'):
        raise FileNotFoundError('node not found: nothing to run a page module with')

    wanted = [str(one) for one in roots if one]

    with tempfile.TemporaryDirectory() as tmp:
        loader = os.path.join(tmp, 'loader.mjs')
        register = os.path.join(tmp, 'register.mjs')

        with open(loader, 'w', encoding='utf-8') as fh:
            fh.write(_LOADER)

        # ⚠ A separate registrar file: the hook must be installed via `register`,
        # not execute itself — see ⚠ in the module header.
        with open(register, 'w', encoding='utf-8') as fh:
            fh.write("import { register } from 'node:module';\n"
                     "import { pathToFileURL } from 'node:url';\n"
                     f'register({json.dumps(loader)}, pathToFileURL("./"));\n')

        env = {**os.environ,
               'JS_STATIC_ROOTS': json.dumps(wanted),
               'JS_STATIC_PREFIX': prefix}

        return subprocess.run(
            ['node', '--input-type=module', f'--import={register}', '-e', script],
            capture_output=True, text=True, timeout=timeout, env=env)
