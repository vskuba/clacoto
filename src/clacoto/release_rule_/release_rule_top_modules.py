"""The top_modules_unique release rule: one specification, findings when it does not hold.

Search: top_modules_unique rule, deploy lint top_modules_unique, release rule top_modules_unique.
Documentation: deploy_lint
"""
from clacoto.release_rule_.release_rule_base import _lint_finding

def release_rule_top_modules(context):
    """No top module lives in two of our packages (`src/` and the tools member).
    Search: release_rule_top_modules release rule, deploy lint release_rule_top_modules.
    """
    root = context['repo']
    owners = {}
    found = []
    for base, label in ((root / 'src', 'src'), (root / 'clacoto-tools', 'clacoto-tools')):
        try:
            children = sorted(base.iterdir())
        except OSError:
            continue
        for child in children:
            if child.is_dir() and (child / '__init__.py').is_file():
                name = child.name
            elif child.suffix == '.py':
                name = child.stem
            else:
                continue
            if name in owners and owners[name] != label:
                found.append(_lint_finding(
                    str(child),
                    f'top module {name!r} lives in {owners[name]} and in {label}',
                    'keep each top module in one package; the other imports it'))
            else:
                owners.setdefault(name, label)
    return found
