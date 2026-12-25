"""The smell registry: the five smells of roadmap step 2 — ids, thresholds, languages, severities.

Search: smell catalog registry, code smell thresholds registry, long parameter list god class feature envy registry
Documentation: code_smell

    from clacoto_tools.code_.smell.code_smell_catalog import CODE_SMELL_CATALOG

The registry is data only — one place that says which smells exist, what each measures,
which languages it covers and the thresholds it fires at. The detection logic lives in
`code_smell.py` keyed by the same ids, and `code_smell_catalog_test.py` keeps the two in step:
unique ids, non-empty names and descriptions, languages from `CODE_SMELL_LANGUAGES`, positive
numeric thresholds, every catalog id with a detector and every detector in the registry.
Ids never change once shipped — a report from an older run still names the same smells.

| id | what it measures | thresholds |
|---|---|---|
| `long_parameter_list` | declared parameters of functions and methods (`self`/`cls` and promoted constructor parameters included) | `max_params` — flagged above |
| `god_class` | a class with at least the threshold number of methods **and** at least the threshold number of distinct other classes referenced from its body | `min_methods`, `min_fan_out` |
| `feature_envy` | a class method whose member uses on other receivers outnumber its own `self`/`this` member uses | `min_foreign_uses` |
| `shotgun_surgery` | a module whose `git log` co-change count over a bounded commit window crosses the threshold — bulk, merge and rename-only commits excluded, pairs must persist | `min_co_changes`, `git_window_commits`, `max_files_per_commit`, `bulk_files_max`, `min_persist` |
| `duplicated_key_families` | a dict/array/object key set repeated in several files (key sets compared order-free) | `min_keys`, `min_files` |

Every smell covers `CODE_SMELL_LANGUAGES` — Python, PHP, JavaScript and TypeScript — except
`shotgun_surgery`, which is language-agnostic (git history) and ties its evidence to the
files the walk parsed, so a folder outside a git repository simply shows no findings of it.

Severity is one rule for all smells (`code_smell_detect.code_smell_detect_severity`): the measured number
over its threshold — at or above `CODE_SMELL_SEVERITY_HIGH_RATIO` is `high`, at or above
`CODE_SMELL_SEVERITY_MEDIUM_RATIO` is `medium`, the rest is `low`. A smell without evidence is
not shown: every finding the detectors produce carries a file, a line, the measured number
and the threshold it crossed.
"""

CODE_SMELL_LANGUAGES = ('python', 'php', 'javascript', 'typescript')

CODE_SMELL_SEVERITIES = ('high', 'medium', 'low')
CODE_SMELL_SEVERITY_HIGH_RATIO = 2.0
CODE_SMELL_SEVERITY_MEDIUM_RATIO = 1.5

CODE_SMELL_CATALOG = (
    {
        'id': 'long_parameter_list',
        'name': 'Long Parameter List',
        'desc': 'A function or method that takes more parameters than the threshold: every '
                'extra parameter is one more thing the caller must know and one more axis the '
                'signature must grow. Counts declared parameters of functions and methods, '
                '`self`/`cls` and promoted constructor parameters included.',
        'languages': CODE_SMELL_LANGUAGES,
        'thresholds': {'max_params': 5},
    },
    {
        'id': 'god_class',
        'name': 'God Class',
        'desc': 'A class that does too much: at least the threshold number of methods and at '
                'least the threshold number of distinct other classes referenced from its body '
                '(heritage, `new`, static calls, type hints). Both dimensions must cross their '
                'thresholds — a big class that touches nothing is not a god.',
        'languages': CODE_SMELL_LANGUAGES,
        'thresholds': {'min_methods': 10, 'min_fan_out': 5},
    },
    {
        'id': 'feature_envy',
        'name': 'Feature Envy',
        'desc': 'A class method that uses members of other objects more than its own: member '
                'accesses on a non-`self`/`this` receiver against member accesses on '
                '`self`/`this`. The heuristic is receiver-based — a member use on another '
                'receiver counts as foreign without resolving the receiver type; static calls '
                'are class references, not member uses.',
        'languages': CODE_SMELL_LANGUAGES,
        'thresholds': {'min_foreign_uses': 4},
    },
    {
        'id': 'shotgun_surgery',
        'name': 'Shotgun Surgery Candidate',
        'desc': 'A module whose changes co-occur with many other modules: `git log` co-change '
                'counts over a bounded commit window, counting only commits that carry a real '
                'coupling signal — bulk commits (more than `bulk_files_max` files), merge '
                'commits and rename-only commits are excluded, and a pair of files counts only '
                'when it co-changes in at least `min_persist` of the remaining commits. '
                'Language-agnostic — the evidence ties to the files the walk parsed, so a '
                'folder outside a git repository simply shows no findings of this smell.',
        'languages': CODE_SMELL_LANGUAGES,
        'thresholds': {'min_co_changes': 8, 'git_window_commits': 300, 'max_files_per_commit': 100,
                       'bulk_files_max': 10, 'min_persist': 2},
    },
    {
        'id': 'duplicated_key_families',
        'name': 'Duplicated Key Family',
        'desc': 'The same set of dict/array/object keys repeated in several files: a literal '
                'whose key set appears in at least the threshold number of distinct files. Key '
                'sets are compared as sets (order-free), string, identifier and integer keys '
                'alike.',
        'languages': CODE_SMELL_LANGUAGES,
        'thresholds': {'min_keys': 3, 'min_files': 2},
    },
)

CODE_SMELL_CATALOG_BY_ID = {entry['id']: entry for entry in CODE_SMELL_CATALOG}