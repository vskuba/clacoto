"""The `env` precheck rule: one check, one answer.

Search: env precheck rule, env registry docs page drift.
Documentation: deploy_precheck
"""
from clacoto.deploy_.deploy_regen import deploy_regen_output
from clacoto.docs_.docs_paths import docs_paths_page
from clacoto_tools.config_.config_env import config_env_page_drift
from pathlib import Path
from clacoto.precheck_ import precheck_base
from clacoto.precheck_.precheck_base import DEPLOY_PRECHECK_STOP

def precheck_rule_env(base: Path, going) -> list[dict]:
    """The env registry docs page held to the registry: a drifted table misnames a variable.

    Search: env precheck rule, deploy precheck env check.

    ⚠ Like `smoke` and `plugin`, applicability depends on the **repository**, not the change:
    the check runs where the layer's `clacoto-tools/docs/reference/env_registry.md` lives and is skipped
    with a note elsewhere. The page is generated from `config_.config_env`; a hand edit or a
    registry change without a regenerate leaves the two out of sync, and the table then lies
    about a variable's default or owner. Deterministic and cheap, so a drift is `stop`.
    The page is compared with the registry of the tree under check, not of the running code:
    an integration checks a branch that may change both.
    """
    page = docs_paths_page(base, 'reference/env_registry.md')
    if page is None:
        return [precheck_base.precheck_base_note('env', 'no clacoto-tools/docs/reference/env_registry.md — skipped')]

    return [{'check': 'env', 'level': DEPLOY_PRECHECK_STOP,
             'where': precheck_base.precheck_base_short(base, one['where']), 'what': one['what']}
            for one in _env_page_drift(base, page)]

def _env_page_drift(base: Path, page: Path) -> list[dict]:
    """The drift findings of the env page, by the registry `base` itself carries when it has one."""
    if not (base / 'clacoto-tools' / 'clacoto_tools' / 'config_' / 'config_env.py').is_file():
        return config_env_page_drift(str(page))
    rc, want, err = deploy_regen_output(base, 'clacoto_tools.config_.config_env')
    if rc != 0:
        return [{'where': str(page), 'what': f'config_env --docs failed: {err.strip()[-300:]}'}]
    if page.read_text(encoding='utf-8') == want:
        return []
    return [{'where': str(page), 'what': 'the env registry docs page drifted from config_env — '
                                         'regenerate with `python -m clacoto_tools.config_.config_env --docs`'}]

