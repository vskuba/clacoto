"""Every event declaration, write site and named kind in a project.

Search: event_scan validator, check event_scan, event_scan helper
"""
from .event_records import event_records

# One answer per project root for the life of this module; the engine loads
# helpers fresh for each check, so nothing survives into the next check.
_CACHE = {}


def event_scan(file, kinds=frozenset()):
    """Return the package's declarations, write sites and the literals equal to a kind.

    Search: event_scan validator, check event_scan, event_scan helper
    """
    key = (str(file.root.resolve()), _prefix(file), frozenset(kinds))
    if key not in _CACHE:
        _CACHE[key] = _scan(file, kinds)
    return _CACHE[key]


def _prefix(file):
    try:
        parts = (file.root / file.path).resolve().relative_to(file.root.resolve()).parts
    except ValueError:
        return ''
    if len(parts) > 1 and parts[0] in ('src', 'clacoto-tools'):
        return f'{parts[0]}/{parts[1]}/'
    return ''


def _scan(file, kinds):
    files = sorted(rel for rel in file.files(f'{_prefix(file)}**/*.py')
                   if not _hidden(rel) and not _test(rel))
    declarations, sites, literals = [], [], set()
    for rel in files:
        try:
            found = event_records(file.open(rel), kinds)
        except (OSError, ValueError):
            continue
        for declaration in found['declarations']:
            declarations.append({'file': rel, **declaration})
        for site in found['sites']:
            sites.append({'file': rel, **site})
        literals.update(found['literals'])
    return {'declarations': tuple(declarations), 'sites': tuple(sites),
            'literals': frozenset(literals)}


def _hidden(rel):
    return any(part.startswith('.') for part in rel.split('/'))


def _test(rel):
    name = rel.rsplit('/', 1)[-1]
    return name.endswith('_test.py') or name.startswith('test_')
