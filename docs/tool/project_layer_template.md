# Project layer template — render and check a plugin's layer-bootstrap kit

> `project_layer_template` renders the canonical four-file kit that lets a plugin find the Clacoto
> layer: the resolver module, `hooks/hook.sh`, `scripts/clacoto_root.sh`, and `conftest.py`. The
> default mode compares the files in a plugin root with the template and exits `1` on any drift;
> `--write` renders them.

Search: canonical layer bootstrap template, plugin layer resolver generator, hook launcher, bootstrap kit drift check

## 1. What it is for

Use it when a plugin depends on clacoto and must resolve the layer root the same way everywhere.
The kit is parameterized by the plugin distribution name, the environment prefix, the floor
directory, the environment policy, the cache stamp, and the dispatcher path. Regenerate the kit
from this tool instead of copying the files by hand.

The order is: run the check, read the findings, run with `--write`, then run the check again.

## 2. Commands

```bash
python -m clacoto.project.project_layer_template --root DIR --name <dist> --prefix <PREFIX>
    [--floor DIR] [--env-policy caller|env] [--stamp-cache] [--dispatcher PATH]
    [--page PAGE] [--write]
```

- `--name` is the plugin distribution name, lowercase words joined by dashes (for example
  `clacoto-demo`); the `clacoto-` floor is dropped for the short name.
- `--prefix` is the environment prefix of the plugin root pointer, uppercase (`[A-Z][A-Z0-9_]*`).
- `--floor` is the directory of the resolver module; empty means `src/<import name>`. It must be
  relative and stay inside the plugin root.
- `--env-policy` is `caller` (the caller reads the root and passes it) or `env` (the module reads
  the pointer variable itself). The default is `caller`.
- `--stamp-cache` adds the root cache stamp; `--dispatcher` names the dispatcher file relative to
  the plugin root; empty means `hooks/<import name>/hook.py`.
- `--page` is the plugin's documentation page name, lowercase snake_case without a folder or
  extension; the renderer writes it as the resolver module's `Documentation:` line. Empty omits
  the line.
- Without `--write` the tool checks; with `--write` it writes the rendered files and prints each
  path.

Exit codes: `0` — clean or written; `1` — one or more files are missing or differ from the
template; `2` — an argument error from argparse. A bad name, prefix, floor, dispatcher, or
page raises `ValueError` and exits `1` with a traceback; an absolute floor or dispatcher, or
one that leaves the plugin root with `..`, is refused.

## 3. How it works

The renderer produces `src/<import>/<slug>_layer.py`, `hooks/hook.sh`,
`scripts/clacoto_root.sh`, and `conftest.py` (or the module path selected by `--floor`). The
resolver module is the single place that knows the layer root; the shell files call it, and the
test bootstrap puts the floors in the right order. The check mode is a byte comparison: an edited
or renamed file is a finding that names the file; the `project_layer_template_drift` helper adds
the regenerate command.

The environment policy changes who reads the pointer: with `caller`, the caller passes
`env_root`; with `env`, the module reads the pointer variable itself. The stamp cache is optional
and only avoids re-resolving the root.

## 4. Worked example

```bash
python -m clacoto.project.project_layer_template \
  --root ../my-plugin --name clacoto-my-plugin --prefix MY_PLUGIN --env-policy caller \
  --page my_plugin
# read the findings, then:
python -m clacoto.project.project_layer_template \
  --root ../my-plugin --name clacoto-my-plugin --prefix MY_PLUGIN --env-policy caller \
  --page my_plugin --write
```

Run the check once more after writing; it should print nothing and exit `0`.

## 5. Known problems

| Symptom | Cause and fix |
|---------|---------------|
| `a plugin name must be lowercase words joined by dashes` | `--name` is not in the accepted form; use `clacoto-my-plugin`. |
| `the env prefix must be uppercase words` | `--prefix` must match `[A-Z][A-Z0-9_]*`. |
| The check reports a missing file | The plugin root has no kit yet, or `--floor`/`--dispatcher` points elsewhere. Run with `--write`. |
| The check reports a differing file | The file was edited by hand or the parameters changed. Regenerate with the same parameters. |
| `--write` overwrote an edit | The tool writes the rendered files without a merge. Commit or back up local edits before writing. |
| The resolver reads the wrong pointer | Use `--env-policy env` if the module should read the pointer itself; otherwise pass the root from the caller. |

<!-- docs_lint:synced — written by docs_lint, do not edit
page          43a0e65e
project_layer_template 3f559013
-->
