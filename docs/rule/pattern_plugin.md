# Plugin pattern — the shape of a Claude Code plugin repository

> A plugin is a repository with a `.claude-plugin/plugin.json` manifest, a Python package folder
> named after the plugin, and matching names and versions in the manifest and `pyproject.toml`.
> The manifest is the door; the package, the skills and the hooks are what the plugin ships.

Search: plugin repository shape, plugin manifest fields, plugin package folder, plugin name and version, plugin skills and hooks, plugin base dependency

The manifest, project file, package folder, skills and hooks sit at the repository root. The
`lekalo14` check holds the manifest pattern and its validators; this page is their description.
The skills a plugin ships have their own page: [`pattern_skill.md`](pattern_skill.md).

## 1. What it is for

A plugin repository is a distribution, not just a package. Without one shape, the manifest name
and the Python project name drift apart, the version in `plugin.json` disagrees with the one in
`pyproject.toml`, a skill folder has no `SKILL.md`, and a hook command points to a file nobody
copied. A reader then cannot tell which name to use or which version is being shipped.

## 2. What counts as one

A repository counts as a plugin when its root has `.claude-plugin/plugin.json`. The manifest is the
file that matches the kind; the rules read the manifest and the repository around it.

A Python library without `.claude-plugin/plugin.json` is not a plugin, even if it is imported by
one. It is a library, and these rules do not apply to it. A repository with a manifest but no
package folder is still a plugin and gets a finding; the manifest says what it claims to be.

## 3. Where it lives

At the repository root: `.claude-plugin/plugin.json`, `pyproject.toml` and the package folder
`src/<snake_case name>/__init__.py`. Skills live under `skills/<name>/SKILL.md`; hooks live under
`hooks/` and their commands are listed in `hooks/hooks.json`. The `lekalo14` pattern is `plugin` and
its validators are in `.lekalo14/validators/`; this page describes the kind.

## 4. The shape

The manifest carries the fields the official plugin reference names and the fields every plugin in
our set already shares:

> "`name` is the only required key." `claude plugin validate` reports "a missing `version`,
> `description`, or `author`" as a warning.
> — [Plugin manifest reference](https://code.claude.com/docs/en/plugins/manifest-reference)

Our rule is stricter than that reference: `name`, `version`, `description`, `author`, `repository`
and `keywords` are all required, because all our manifests already carry them. The package folder is
the snake_case form of the manifest name under `src/`, and its `__init__.py` must exist. The manifest
name must start with `clacoto` and equal the `pyproject.toml` `[project] name`; the manifest version
must equal the `pyproject.toml` `[project] version`. An add-on names the base plugin in `dependencies`
and carries `clacoto.min_api_level` and `clacoto.min_base_version`; the base plugin `clacoto` carries
neither.

The first line of each block names the file; copy the rest. The sample is a complete repository:

```toml
# file: pyproject.toml
[project]
name = "sample-plugin"
version = "0.1.0"
```

```json
# file: .claude-plugin/plugin.json
{
  "name": "sample-plugin",
  "version": "0.1.0",
  "description": "A sample plugin repository.",
  "author": {"name": "Sample Author"},
  "repository": "https://example.com/sample-plugin",
  "keywords": ["sample", "plugin"],
  "dependencies": ["clacoto@clacoto"],
  "clacoto": {
    "min_api_level": 1,
    "min_base_version": "0.1.0"
  }
}
```

```python
# file: src/sample_plugin/__init__.py
"""The sample plugin package."""
```

## 5. The rules

| Rule | Level | Checked | What is right | Why |
|------|-------|---------|---------------|-----|
| package folder (`internal.file_exists`) | stop | `lekalo14` | `src/<snake_case name>/__init__.py` exists | the package folder is the importable part the plugin ships |
| manifest name (`internal.value_found`) | stop | `lekalo14` | the manifest name starts with `clacoto` and equals the `pyproject.toml` `[project] name` | two names for one plugin make the install ambiguous |
| manifest version (`internal.value_found`) | stop | `lekalo14` | the manifest version equals the `pyproject.toml` `[project] version` | a release must not ship two versions |
| `plugin_hooks` | stop | `lekalo14` | every skill is `skills/<name>/SKILL.md` and every hook command target exists | a missing skill page or hook file breaks the plugin at run time |
| `plugin_base` | stop | `lekalo14` | an add-on names `clacoto@clacoto` and carries both base bounds; the base carries neither | an add-on without bounds accepts a base it was never tested with |
| `plugin_fields` | stop | `lekalo14` | the manifest carries the required official name and the fields all our plugins share | a manifest without its metadata is hard to list, install and trust |

## 6. Exceptions

An exception is an entry in `.lekalo14/exceptions.yaml`, as described in
[`pattern.md`](pattern.md) § 6. The manifest is JSON and has no comments, so an exception is the
only way to silence a finding there; it names the manifest, the fault and the reason.

```yaml
.claude-plugin/plugin.json:
  plugin_hooks: the hook target is shipped by an installed add-on
```

The entry names the reason and the end of the exception; a reason that hides a real mismatch is
still the reviewer's question.

## 7. Moving old ones

1. Add `.claude-plugin/plugin.json` with the shared fields and the base dependency.
2. Put the package at `src/<snake_case name>/__init__.py`.
3. Make the manifest name and version equal to `pyproject.toml`.
4. Put every skill under `skills/<name>/SKILL.md` and every hook target under the path named in
   `hooks/hooks.json`.
5. Run `lekalo14 check .` and move the findings to zero.
