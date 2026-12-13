"""Cyrillic guard: a whole-repo scan of docstrings, comments and strings against the allowlist.

The scan is advisory for now — marked xfail with the reason "enabled after translation";
the allowlist (tool_find_cyrillic_allow.txt) records the areas and files where Russian is
kept on purpose. When every file is translated, drop the mark and the guard becomes a gate.
"""
import fnmatch
from pathlib import Path

import pytest

from tool_.tool_find import tool_find_cyrillic_lines

REPO = Path(__file__).resolve().parents[3]
ALLOW = Path(__file__).with_name('tool_find_cyrillic_allow.txt')


def allow_patterns(path):
    """Glob patterns from an allowlist file: comments and blank lines are skipped."""
    lines = [raw.split('#', 1)[0].strip() for raw in Path(path).read_text(encoding='utf-8').splitlines()]
    return [line for line in lines if line]


def test_helper_lists_cyrillic_lines(tmp_path):
    """One "path:line: text" per Cyrillic docstring/comment/string line; .md files are out of scope."""
    good = tmp_path / 'good.py'
    good.write_text('def f():\n    """Does a thing."""\n    return 1\n', encoding='utf-8')
    bad = tmp_path / 'bad.py'
    bad.write_text('def f():\n    """Делает дело."""  # комментарий\n    x = "строка"\n    return x\n',
                   encoding='utf-8')
    other = tmp_path / 'notes.md'
    other.write_text('Кириллица в markdown — вне охвата.\n', encoding='utf-8')
    hits = tool_find_cyrillic_lines([good, bad, other])
    assert any(h.startswith(str(bad)) for h in hits)
    assert not any(h.startswith(str(good)) for h in hits)
    assert not any(h.startswith(str(other)) for h in hits)


def test_helper_skips_broken_file(tmp_path):
    """A file that will not tokenize is skipped silently — the guard is a hint, not a gate."""
    broken = tmp_path / 'broken.py'
    broken.write_text('x = """Битый файл без конца\n', encoding='utf-8')
    assert tool_find_cyrillic_lines([broken]) == []


def test_allow_patterns_skips_comments(tmp_path):
    """A pattern with a trailing comment survives; blank lines do not."""
    allow = tmp_path / 'allow.txt'
    allow.write_text('# заголовок\n\ntools/web/*   # веб-инструменты\n', encoding='utf-8')
    assert allow_patterns(allow) == ['tools/web/*']


@pytest.mark.xfail(reason='enabled after translation', strict=False)
def test_repo_has_no_cyrillic_outside_allowlist():
    """Whole-repo scan: every Cyrillic line is translated or covered by an allowlist pattern."""
    roots = [REPO / r for r in ('tools', 'hooks', 'scripts', 'plugins') if (REPO / r).is_dir()]
    paths = [p.relative_to(REPO) for r in roots for p in sorted(r.rglob('*.py')) if p.is_file()]
    hits = tool_find_cyrillic_lines(paths)
    patterns = allow_patterns(ALLOW)
    stray = [h for h in hits if not any(fnmatch.fnmatch(str(h), pat) for pat in patterns)]
    assert not stray, f'{len(stray)} Cyrillic lines outside the allowlist, e.g. {stray[:5]}'