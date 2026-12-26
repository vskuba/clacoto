"""The `alias` precheck rule: one check, one answer.

Search: alias precheck rule, deprecated alias registry, alias sites without rows.
Documentation: deploy_precheck
"""
import re
from clacoto.clacoto.clacoto_alias import (clacoto_alias_expired, clacoto_alias_of,
                                            clacoto_alias_page_drift, clacoto_alias_rows,
                                            clacoto_alias_sites)
from clacoto.docs_.docs_paths import docs_paths_page
from clacoto_tools.config_.config_env import CONFIG_ENV_VARS
from clacoto_tools.file_.file_walk import file_walk
from pathlib import Path
from clacoto.precheck_ import precheck_base
from clacoto.precheck_.precheck_base import DEPLOY_PRECHECK_STOP, DEPLOY_PRECHECK_LOOK

def precheck_rule_alias(base: Path, going) -> list[dict]:
    """The deprecated-alias registry held to the tree: a site without a row, a row without a place.

    Search: alias precheck rule, deploy precheck alias check.

    ⚠ Like `env`, applicability depends on the **repository**: the check runs where the layer's
    `docs/reference/alias_registry.md` lives and is skipped with a note elsewhere. Four properties
    (deterministic, cheap, repository-wide — not change-scoped), `stop` except the constant-reuse
    site, which is advisory `look`:

    * the docs page drifted from `clacoto_alias.py` (regenerate with `--docs`);
    * a row's `where` no longer exists (the file is gone, or the line is past its end);
    * an alias site in the tree has no row (the AST scan `clacoto_alias_sites`: an `old = new`
      rebind, a re-export shim, an `import … as old` in a deprecated module). A `constant_reuse`
      site — an imported cross-prefix UPPER_CASE constant rebind — is a reuse, not a renamed old
      name, and is `look`, as in `code_lint` `alias_registration`;
    * a row's `remove_after` has passed (the alias may now be removed — the wall).

    A deprecated env entry (its purpose names a legacy/deprecated name, env or fallback) must
    carry `replaces` — the env rename is registered in `config_env` once, never left implicit.
    """
    page = docs_paths_page(base, 'reference/alias_registry.md')
    if page is None:
        return [precheck_base.precheck_base_note('alias', 'no docs/reference/alias_registry.md — skipped')]

    out = [{'check': 'alias', 'level': DEPLOY_PRECHECK_STOP,
            'where': precheck_base.precheck_base_short(base, one['where']), 'what': one['what']}
           for one in clacoto_alias_page_drift(str(page))]

    for row in clacoto_alias_rows():
        spot = _alias_where_path(base, row.where)
        if spot is None:
            out.append({'check': 'alias', 'level': DEPLOY_PRECHECK_STOP, 'where': row.where,
                        'what': f'row `{row.old}` points at a place that does not exist'})

    for row in clacoto_alias_expired():
        out.append({'check': 'alias', 'level': DEPLOY_PRECHECK_STOP, 'where': row.where,
                    'what': f'`{row.old}` is past its remove_after ({row.remove_after}) — '
                            f'remove it or push the date'})

    spots = [base / one for one in precheck_base.precheck_base_code_dir_names(base, *precheck_base.DEPLOY_PRECHECK_SRCS,
                                                    precheck_base.DEPLOY_PRECHECK_HOOKS, 'scripts')]
    root_py = base / 'clacoto_path.py'
    files = [one for spot in spots for one in file_walk(spot, ('.py',))]
    if root_py.is_file():
        files.append(root_py)
    for one in files:
        for site in clacoto_alias_sites(one, base):
            if clacoto_alias_of(site['old']) is None:
                # A constant reuse (an imported cross-prefix UPPER_CASE rebind) is a reuse, not a
                # renamed old name — advisory, never a wall, as in code_lint alias_registration.
                level = (DEPLOY_PRECHECK_LOOK if site['shape'] == 'constant_reuse'
                         else DEPLOY_PRECHECK_STOP)
                out.append({'check': 'alias', 'level': level,
                            'where': f'{precheck_base.precheck_base_short(base, one)}:{site["line"]}',
                            'what': f'alias site `{site["old"]}` ({site["shape"]}) has no registry row'})

    for var in CONFIG_ENV_VARS:
        if re.search(r'(legacy|deprecated)\b.*\b(name|env|fallback)', var.purpose, re.I) \
                and not var.replaces:
            out.append({'check': 'alias', 'level': DEPLOY_PRECHECK_STOP, 'where': var.owner,
                        'what': f'deprecated env `{var.name}` carries no `replaces` — '
                                f'register the rename in config_env'})
    return out

def _alias_where_path(base: Path, where: str):
    """Resolve a row's `where` (`package/module.py:line`) to a file.

    Core rows live under `base`, tools-owned rows live in the installed `clacoto-tools`
    distribution (`clacoto_tools/path.py` and the universal packages under `clacoto_tools/`).
    The row still names the one file that owns the alias, wherever that file now ships.

    Returns the Path when the file exists and the line (if given) is within it; None otherwise.
    """
    found = re.match(r'^(.*?):(\d+)$', where)
    rel, line = (found.group(1), int(found.group(2))) if found else (where, 0)
    spots = [base / rel, base / 'src' / 'clacoto' / rel]
    try:
        import importlib.util
        spec = importlib.util.find_spec('clacoto_tools.path')
        tools_pkg = Path(spec.origin).parent if spec and spec.origin else None
        tools_root = tools_pkg.parent if tools_pkg else None
    except Exception:  # noqa: BLE001 — a missing tools distribution leaves only core rows
        tools_pkg = tools_root = None
    if tools_pkg is not None:
        spots += [tools_pkg / rel, tools_root / rel, tools_root / 'src' / 'clacoto' / rel]
    for spot in spots:
        if spot.is_file():
            if line:
                try:
                    count = len(spot.read_text(encoding='utf-8').splitlines())
                except OSError:
                    return None
                if line > count:
                    return None
            return spot
    return None

