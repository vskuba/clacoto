# Setting pattern — one declaration file per package and every record checked

> A package declares every knob once in its package-root `settings_/settings.py`; the record
> names its owner, its default fits its kind, and no reader writes the default a second time.

Search: setting declaration file, ConfigSetting records, setting owner file, setting default bounds, one settings file per package, unused setting

The declaration files are `clacoto-tools/clacoto_tools/settings_/settings.py` and
`src/clacoto/settings_/settings.py`. The `lekalo14` pattern `settings` and its validators in
`.lekalo14/validators/` hold this shape; this page is their description. The registry and the
reading code are described on [`config_setting`](../../clacoto-tools/docs/tool/config_setting.md).

## 1. What it is for

A setting is a promise: a key, a default, a label and the file that reads it. When records are
spread over tool modules, two packages can declare the same key, a default can drift from the
reader's fallback, and an owner path can name a file that no longer holds the key. One
declaration file per package makes the records reviewable together; the checker reads the syntax
tree so it never imports a package to find out what it declares.

## 2. What counts as one

The kind is the file `settings_/settings.py` at the root of a Python package (the folder holding
the package `__init__.py`). A package has one such file; the records are its `ConfigSetting(...)`
calls. A Python file that calls `ConfigSetting(...)` outside that place is not a settings file;
the `settings` pattern owns only the package-root settings file.

The base package and an add-on are separate packages. A key must be declared once across the
package and its base; an add-on finds its base checkout through `CLACOTO_ROOT`. A file named
`settings_/settings.py` that is page code rather than declarations does not add records; rename
that page module before adopting the pattern.

## 3. Where it lives

The declaration file is `<package>/settings_/settings.py`; every row also places itself on
the settings page: a `tab` is a page of the dashboard menu, a `group` a tab of that page,
and `order` the place inside the whole page (`config_setting.CONFIG_SETTING_PAGE_TABS` and
`CONFIG_SETTING_PAGE_GROUPS` name the pages and their tabs); `short` is the label of the
page's left list, empty means `label`.
The core package owns `src/clacoto/settings_/settings.py`; the universal tools package owns
`clacoto-tools/clacoto_tools/settings_/settings.py`. The registry stays in
`clacoto-tools/clacoto_tools/config_/config_setting.py`; it keeps the `ConfigSetting` class, the
registry and the reading functions, and no records. The universal tools package is the lower
package: the registry imports `clacoto_tools.settings_.settings.SETTINGS` directly through a lazy
import, so its own rows work alone, without installed metadata and without a checkout around
them. The core and add-ons sit above the tools and register through the `clacoto.settings` entry
point. `lekalo14` owns the `settings` pattern; the validators sit in `.lekalo14/validators/`,
and this page describes the kind.

## 4. The shape

The sample is a complete repository. The owner file is relative to the package root and must
exist inside that same package; a path outside the package — absolute, climbing through `..`, or
spelled from the repository root with `clacoto-tools/` or `src/` — is a finding.

```toml
# file: pyproject.toml
[project]
name = "sample"
version = "0.1.0"
```

```python
# file: src/sample/__init__.py
```

```python
# file: src/sample/settings_/__init__.py
```

```python
# file: src/sample/settings_/settings.py
from clacoto_tools.config_.config_setting import ConfigSetting

SETTINGS = (
    ConfigSetting(
        key='sample.value',
        label='Sample value',
        short='',
        kind='int',
        default=1,
        bounds=(0, 10),
        help='A sample knob.',
        tab='local',
        group='temporary',
        order=10,
        owner='tool_/reader.py',
    ),
)
```

```python
# file: src/sample/tool_/__init__.py
```

```python
# file: src/sample/tool_/reader.py
from clacoto_tools.config_.config_setting import config_setting_get


def read_value() -> int:
    return int(config_setting_get('sample.value'))
```

## 5. The rules

| Rule | Level | Checked | What is right | Why |
|------|-------|---------|---------------|-----|
| `setting_place` | stop | `lekalo14` | the `settings` pattern owns only package-root `settings_/settings.py` | a record declared in a tool module is hidden from the one declaration review |
| `setting_key` | stop | `lekalo14` | the key is `<section>.<name>` and is declared once in the project | a duplicate key makes the registry silently pick one declaration |
| `setting_fields` | stop | `lekalo14` | every record fills `label`, `help` and `owner` | a record without metadata cannot be shown or followed to its reader |
| `setting_default` | stop | `lekalo14` | the literal default fits its kind and stands inside bounds and choices | a default that cannot pass the store's own validation makes the declaration a lie |
| `setting_owner` | stop | `lekalo14` | the owner file exists in the same package and carries the key as one whole string literal | a glued key, a missing owner file or an owner outside the package sends the reader to the wrong place |
| `setting_copy` | stop | `lekalo14` | no reader passes `default=` or `or`-s a fallback at the read of a declared key | a second default in the reader drifts from the declaration |
| `setting_unused` | look | `lekalo14` | at least one file outside the settings file and tests reads the key | an unread setting is debt the owner must remove or wire, never a silent deletion |

## 6. Exceptions

Where a rule is wrong for a real case, write the settings file, the fault and the explanation into
`.lekalo14/exceptions.yaml` ([`pattern.md`](pattern.md) § 6). An entry without a reason, or one
that covers nothing, fails the check. The table below shows right and wrong shapes.

The old duplicate check across the package and its base is a reviewer question: `.lekalo14` reads
only files inside the project.

| Rule | Wrong | Right |
|------|-------|-------|
| `setting_place` | `tool_/other.py` calls `ConfigSetting(...)` | only `settings_/settings.py` calls it |
| `setting_key` | `sample.value` declared twice, or `SampleValue` | `sample.value` declared once and lowercase dotted |
| `setting_fields` | `ConfigSetting(key='sample.value', label='Value', kind='int', default=1)` | the record also fills `help` and `owner` |
| `setting_default` | `kind='int', default=20, bounds=(0, 10)` | `kind='int', default=1, bounds=(0, 10)` |
| `setting_owner` | `owner='src/sample/tool_/reader.py'` or `KEY = 'sample.' + 'value'` in the owner file | `owner='tool_/reader.py'` with `KEY = 'sample.value'` in that same-package file |
| `setting_copy` | `config_setting_get('sample.value', default=1)` | `config_setting_get('sample.value')` |
| `setting_unused` | no file calls `config_setting_get('sample.value')` | `tool_/reader.py` calls it |

A wrong line hides a real mismatch; the right line makes the declaration and its reader agree.
For `setting_owner`, `tool_/reader.py` under `src/sample/settings_/settings.py` is right;
`src/sample/tool_/reader.py` and `../other/reader.py` are wrong even when the file carries the
key. The `setting_unused` rule is a look, not a stop: the owner decides whether to wire the key or
remove its declaration. It reads Python calls to `config_setting_get` and
`config_setting_state`, calls of a function in the same file that hands its first argument to
`config_setting_get`, and whole quoted keys in page code (`html`, `js`, `ts` and their
variants).

## 7. Moving old ones

1. Find the package root and create `settings_/settings.py` there with its `SETTINGS` tuple; the
   core and add-ons also export `settings_registration()` returning
   `{'contract': 1, 'settings': [row.to_dict() for row in SETTINGS]}`, while the universal tools
   package is read directly by the registry.
2. Move every `ConfigSetting(...)` call from tool modules into that file without changing the
   key, default, bounds, label, help or owner; leave only the class, registry and readers in
   `config_setting.py`.
3. Point the package's `clacoto.settings` entry point at the new registration and remove the old
   per-tool registrations. The universal tools package has no such entry point: the registry reads
   its `SETTINGS` directly.
4. Remove `default=` and `or` fallbacks at reads of moved keys; the registry default is the one
   default.
5. Make each owner file carry its key as one whole string literal in the same package and make
   each key lowercase dotted and unique across the package and its base.
6. Run `lekalo14 check .` and resolve the stop findings; list the `setting_unused` looks for the owner.
