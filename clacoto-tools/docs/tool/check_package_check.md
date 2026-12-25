# check_package_check — package working checks and the old-reads-new data proof

> The declaration types and discovery for package checks and data live in the universal tools.
> A package lists its working checks and its kept data in its own declaration files, and the
> release runner executes them in temporary homes.

Search: check_package_check declarations, checks_record discovery functions, checks_record_data_discover, deploy_package_checks runner

## 1. Purpose

`checks_record` owns the frozen `CheckRecord` and `DataRecord` types, their validation, and the two
discovery functions used by the core release check. The core's `deploy_package_checks` imports
these types and runs the records; this package does not execute a release itself.

## 2. Commands

```bash
PYTHONPATH=clacoto-tools python -c "from clacoto_tools.check_.checks_record import checks_record_package_discover; print(checks_record_package_discover())"
```

The command prints the discovered check and data records for the installed packages. The two
group names are `clacoto.checks` and `clacoto.data`; each package declares one list in
`check_/checks.py` and `data_/data.py` and registers it through the matching entry point.

## 3. Known problems

- A wrong entry-point spelling, an import failure, or a CHECKS/DATA value of another type is
  reported for that package; the release stops instead of skipping it.
- A record's command must start with an installed console script. An interpreter, a shell, an
  absolute path or a `.py` file is rejected when the record is built.
- A data record's relative paths cannot leave its `home` or `project` root; an absolute path or a
  `..` component is rejected. The real store is only read by the check; the runner writes a copy.
- A previous release without this declaration cannot prove its data; the check row reports
  `no baseline yet` by data name instead of a green result.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          f65af094
checks        eb5e22f8  unverified
checks_record 77180c13  unverified
data          60a77cdd  unverified
-->
