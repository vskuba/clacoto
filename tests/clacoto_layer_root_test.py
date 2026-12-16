"""The layer-root guard: `parents[n>=2]` outside the bootstrap guards is the wheel bug class.

In a checkout `src/clacoto/<pkg>/<mod>.py` climbs three floors to the repo root; in a wheel
install the same arithmetic lands in `<venv>/lib/python3.X` and sweeps all site-packages into
whatever walks that "root" (the tool inventory ranked garbage, a project suite took 820 s
instead of 115 s). The layer root is computed by `config_root_layer_up` (the package root in both
layouts) or `config_root_layer_checkout` (the checkout root, None in a wheel) instead. This test
holds the rule statically so the bug class cannot return; the bootstrap guards
(`if __package__ in (None, ''):`) are exempt — they only run from a checkout by path.
"""
import ast
from pathlib import Path

# The repo root is explicit: this file lives in `tests/`, one floor under the root.
LAYER_SRC = Path(__file__).resolve().parents[1] / 'src' / 'clacoto'

# Legit `parents[n>=2]` outside a bootstrap guard, each with its reason. Empty — the rule is clean.
ALLOWLIST: dict[str, str] = {}


def test_no_parents_climb_outside_bootstrap_guards():
    found = []
    for path in sorted(LAYER_SRC.rglob('*.py')):
        if path.name.endswith('_test.py'):
            continue
        rel = path.relative_to(LAYER_SRC).as_posix()
        if rel in ALLOWLIST:
            continue
        for line, n in _parents_hits(path):
            found.append(f'{rel}:{line} — parents[{n}]')
    assert not found, ('layer root climbed by parents[n>=2] outside a bootstrap guard '
                       '(use config_root_layer_up / config_root_layer_checkout):\n' + '\n'.join(found))


def test_guard_scanner_catches_the_bug_and_spares_the_bootstrap(tmp_path):
    """The scanner itself: a bare climb is caught, the same climb inside a guard is not."""
    bad = tmp_path / 'bad.py'
    bad.write_text('from pathlib import Path\nROOT = Path(__file__).resolve().parents[3]\n',
                   encoding='utf-8')
    assert _parents_hits(bad) == [(2, 3)]
    guarded = tmp_path / 'guarded.py'
    guarded.write_text(
        'from pathlib import Path\n'
        "if __package__ in (None, ''):\n"
        '    import sys\n'
        '    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))\n',
        encoding='utf-8')
    assert _parents_hits(guarded) == []
    fixed = tmp_path / 'fixed.py'
    fixed.write_text('from pathlib import Path\n'
                     'ROOT = Path(__file__).resolve().parents[config_root_layer_up(__file__)]\n',
                     encoding='utf-8')
    assert _parents_hits(fixed) == []


def _package_guard(test) -> bool:
    """The `if __package__ in (None, ''):` path-bootstrap test."""
    return (isinstance(test, ast.Compare) and isinstance(test.left, ast.Name)
            and test.left.id == '__package__'
            and any(isinstance(op, ast.In) for op in test.ops))


def _bootstrap_spans(tree: ast.Module) -> list:
    """Line spans of the path-bootstrap guards: a climb inside one only runs from a checkout."""
    return [(node.lineno, node.end_lineno or node.lineno)
            for node in ast.walk(tree)
            if isinstance(node, ast.If) and _package_guard(node.test)]


def _parents_hits(path: Path) -> list:
    """`parents[<constant n>=2]` in real code outside the bootstrap guards: [(line, n), …].

    Only code is read (the syntax tree): a `parents[2]` in a docstring or a comment is prose,
    not a climb; a `parents[config_root_layer_up(__file__)]` is the fix itself, not a constant climb.
    """
    try:
        tree = ast.parse(path.read_text(encoding='utf-8'))
    except (SyntaxError, UnicodeDecodeError, OSError):
        return []
    spans = _bootstrap_spans(tree)
    hits = []
    for node in ast.walk(tree):
        if not (isinstance(node, ast.Subscript) and isinstance(node.value, ast.Attribute)
                and node.value.attr == 'parents'):
            continue
        index = node.slice
        if not (isinstance(index, ast.Constant) and isinstance(index.value, int)
                and index.value >= 2):
            continue
        if any(start <= node.lineno <= end for start, end in spans):
            continue
        hits.append((node.lineno, index.value))
    return hits
