# Deploy Place — package root inside a repository with several plugins

> `deploy_place` answers where one plugin package lives: the git checkout around it, its
> package folder, its subdirectory, its name and the tag prefix. A single plugin at the git
> root keeps the old plain names and tags.

Search: package root inside repository, git root versus package folder, plugin subdirectory
tag prefix, marketplace source subdirectory, changed paths relative to package, multi plugin
checkout layout

## 1. Purpose

The deploy loop, release rows, checks and pins work with one package at a time. A git
repository can carry several plugin packages in subfolders, each with its own `pyproject.toml`
or `.claude-plugin/plugin.json`. `deploy_place(root)` resolves the folder boundary once so
callers do not compute it themselves.

## 2. Commands

```python
from clacoto.deploy_.deploy_place import deploy_place

place = deploy_place('.')
print(place['git_root'], place['package_root'], place['subdir'])
print(place['name'], place['tag_prefix'])
```

`root` may be the package root or any directory inside it. Without packaging markers the
directory itself is the package root; git is asked only when a marker search needs the
checkout boundary.

## 3. Folder layout

```
plugins/                              # git root and marketplace root
├── .claude-plugin/marketplace.json
├── alpha/
│   ├── pyproject.toml
│   ├── .claude-plugin/plugin.json
│   └── hooks/hooks.json
└── beta/
    ├── pyproject.toml
    ├── .claude-plugin/plugin.json
    └── hooks/hooks.json
```

The package root is the folder holding `pyproject.toml` or `.claude-plugin/plugin.json`.
The git root is the top of the checkout; `subdir` is the package root relative to it, empty
when the package stands at the git root.

## 4. One plugin at the root and several plugins

| What | One plugin at the git root | Several plugins |
|------|----------------------------|-----------------|
| Tag | `v<major>.<minor>.<patch>` | `<name>-v<major>.<minor>.<patch>` |
| Branch and worktree | `<checkout folder>-integrate` | `<package name>-integrate` |
| Marketplace | package or git-root manifest | package or git-root manifest; entry source `./<subdir>` |
| Changed paths | git-root-relative | package-root-relative; root files keep root paths |

For a root package `name` is the checkout folder name, even when `pyproject.toml` declares a
different project name; branch, worktree and log names therefore stay as before. In a
subfolder `name` is the pyproject project name, then the plugin manifest name, then the folder
name. `tag_prefix` is empty at the root and `<name>-` in a subfolder.

## 5. How it works

`deploy_place` returns a mapping with `git_root`, `package_root`, `subdir`, `name` and
`tag_prefix`; the other functions in `deploy_place.py` normalize marketplace and changed
paths. `deploy_place_marketplace` checks the package manifest first and falls back to the git
root; a plugin entry in the marketplace names its package with `"source": "./<subdir>"` and
id `<plugin>@<marketplace name>`. `deploy_place_relative` drops the subdirectory prefix from a
changed path inside the package while leaving root files and other packages root-relative;
`deploy_place_changed` applies it to a list and `deploy_place_git_relative` reverses it.

`deploy_tests_roots` treats sibling package roots as neighbours, including subfolders of the
same git repository. Installed package addresses carry `#subdirectory=<subdir>` when the
release row names a subpackage. Branch, worktree, log, clean copy, ship row, pin, stamp and
lekalo14 keys use the package name. One landing carries one plugin: a branch touching another
plugin's package folder is refused with the offending files; files at the git root stay
allowed.

Its tests are `deploy_place_test`, `deploy_place_release_test`, `deploy_place_plugin_test`,
`deploy_place_ship_test`, `deploy_place_landing_test`, `deploy_place_rehearsal_test`,
`deploy_place_audit_test`, with the shared synthetic checkout built by
`deploy_place_test_helpers`.

## 6. Known problems

- The package root is found by packaging markers, not by git status; a folder with neither
  `pyproject.toml` nor `.claude-plugin/plugin.json` is treated as its own package root.
- A root package uses its checkout folder name, so renaming the checkout changes branch and
  worktree names even when the declared project name is unchanged.
- A branch that edits two plugin folders in one commit is refused; land each plugin separately.
- The marketplace manifest is looked up in the package root and the git root only; manifests
  in unrelated folders are not searched.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          9f64ba77
deploy_place  06531d5a  unverified
deploy_place_test 1d6962c0  unverified
deploy_place_test_helpers 034aab80  unverified
-->
