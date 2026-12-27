# Registry pattern — a package registers itself, the core knows no package by name

> Everything a package gives to the core is a list in a file of its own, registered through one
> entry-point group. The core reads the group and never names a package.

Search: registry pattern, plugin registry, how a package registers itself, one place where packages register, entry point group of a package

## 1. The six lists

| What | File in the package | List | Group |
|---|---|---|---|
| checks of the package | `check_/checks.py` | `CHECKS` | `clacoto.checks` |
| data files | `data_/data.py` | `DATA` | `clacoto.data` |
| settings | `settings_/settings.py` | `settings_registration()` | `clacoto.settings` |
| services | `service_/service.py` | `SERVICES` | `clacoto.services` |
| hooks | `hook_/hook.py` | `HOOKS` | `clacoto.hooks` |
| jobs | `job_/job.py` | `JOBS` | `clacoto.jobs` |

The core, the universal tools and every add-on use the same files and the same groups. Checks and
data are always there; the other lists only when the package has something to register.

## 2. The two lines

The file names its own registration, and the registration stands in `pyproject.toml`:

```python
"""The working checks of the package.

Registry: clacoto_example.check_.checks:CHECKS
"""
```

```toml
[project.entry-points."clacoto.checks"]
clacoto-example = "clacoto_example.check_.checks:CHECKS"
```

A package is found from the moment it is installed; nothing else has to be edited.

## 3. What holds it

The design pattern `registry` of `lekalo14` (`.lekalo14/design_patterns.yaml`, its files in
`.lekalo14/registry.yaml`). It stops when a list lies in the file without the line `Registry:`,
when `pyproject.toml` has no such registration, and when the checks or the data of a package are
missing. `lekalo14 map registry` shows the files.

The registrations of a kind are read by one function that also answers which package failed and
why, so a broken add-on is named and the others go on.
