"""The ordered list of the precheck rules, in `DEPLOY_PRECHECK_ORDER`.

Search: precheck rules list, ordered precheck checks, PRECHECK_RULES.
Documentation: deploy_precheck
"""
from clacoto.precheck_.precheck_rule_cyrillic import precheck_rule_cyrillic
from clacoto.precheck_.precheck_rule_lint import precheck_rule_lint
from clacoto.precheck_.precheck_rule_docs_lint import precheck_rule_docs_lint
from clacoto.precheck_.precheck_rule_lekalo14 import precheck_rule_lekalo14
from clacoto.precheck_.precheck_rule_deploy_lint import precheck_rule_deploy_lint
from clacoto.precheck_.precheck_rule_debt import precheck_rule_debt
from clacoto.precheck_.precheck_rule_env import precheck_rule_env
from clacoto.precheck_.precheck_rule_alias import precheck_rule_alias
from clacoto.precheck_.precheck_rule_docs import precheck_rule_docs
from clacoto.precheck_.precheck_rule_isolation import precheck_rule_isolation
from clacoto.precheck_.precheck_rule_api import precheck_rule_api
from clacoto.precheck_.precheck_rule_lock import precheck_rule_lock
from clacoto.precheck_.precheck_rule_layers import precheck_rule_layers
from clacoto.precheck_.precheck_rule_eco import precheck_rule_eco
from clacoto.precheck_.precheck_rule_channels import precheck_rule_channels
from clacoto.precheck_.precheck_rule_surface import precheck_rule_surface
from clacoto.precheck_.precheck_rule_tools_face import precheck_rule_tools_face
from clacoto.precheck_.precheck_rule_js import precheck_rule_js
from clacoto.precheck_.precheck_rule_migrations import precheck_rule_migrations
from clacoto.precheck_.precheck_rule_collate import precheck_rule_collate
from clacoto.precheck_.precheck_rule_pages import precheck_rule_pages
from clacoto.precheck_.precheck_rule_dead import precheck_rule_dead
from clacoto.precheck_.precheck_rule_instead import precheck_rule_instead
from clacoto.precheck_.precheck_rule_keys import precheck_rule_keys
from clacoto.precheck_.precheck_rule_smoke import precheck_rule_smoke
from clacoto.precheck_.precheck_rule_conflict import precheck_rule_conflict
from clacoto.precheck_.precheck_rule_private import precheck_rule_private
from clacoto.precheck_.precheck_rule_commits import precheck_rule_commits
from clacoto.precheck_.precheck_rule_test_removed import precheck_rule_test_removed
from clacoto.precheck_.precheck_rule_plugin import precheck_rule_plugin
from clacoto.precheck_.precheck_rule_hooks import precheck_rule_hooks
from clacoto.precheck_.precheck_rule_memory import precheck_rule_memory

# The order is `DEPLOY_PRECHECK_ORDER` (deploy_report); `conventions` is a report note
# section, not a rule, so it has no entry here.
PRECHECK_RULES = (
    ('cyrillic', precheck_rule_cyrillic),
    ('lint', precheck_rule_lint),
    ('docs_lint', precheck_rule_docs_lint),
    ('lekalo14', precheck_rule_lekalo14),
    ('deploy_lint', precheck_rule_deploy_lint),
    ('debt', precheck_rule_debt),
    ('env', precheck_rule_env),
    ('alias', precheck_rule_alias),
    ('docs', precheck_rule_docs),
    ('isolation', precheck_rule_isolation),
    ('api', precheck_rule_api),
    ('lock', precheck_rule_lock),
    ('layers', precheck_rule_layers),
    ('eco', precheck_rule_eco),
    ('channels', precheck_rule_channels),
    ('surface', precheck_rule_surface),
    ('tools_face', precheck_rule_tools_face),
    ('js', precheck_rule_js),
    ('migrations', precheck_rule_migrations),
    ('collate', precheck_rule_collate),
    ('pages', precheck_rule_pages),
    ('dead', precheck_rule_dead),
    ('instead', precheck_rule_instead),
    ('keys', precheck_rule_keys),
    ('smoke', precheck_rule_smoke),
    ('conflict', precheck_rule_conflict),
    ('private', precheck_rule_private),
    ('commits', precheck_rule_commits),
    ('test_removed', precheck_rule_test_removed),
    ('plugin', precheck_rule_plugin),
    ('hooks', precheck_rule_hooks),
    ('memory', precheck_rule_memory),

)
