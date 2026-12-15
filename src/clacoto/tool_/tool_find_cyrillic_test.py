"""Cyrillic guard: a whole-repo scan of docstrings, comments and strings against the allowlist.

The prose translation is complete, so the scan is a real gate: every Cyrillic line must be
covered by the allowlist (tool_find_cyrillic_allow.txt), which records the files and patterns
where Russian is kept on purpose as data. New Russian prose fails the scan — translate it,
do not widen the allowlist.
"""
import fnmatch
from pathlib import Path

from clacoto.tool_.tool_find import tool_find_cyrillic_lines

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
    """A file that will not tokenize is skipped silently — a broken file is not a prose finding."""
    broken = tmp_path / 'broken.py'
    broken.write_text('x = """Битый файл без конца\n', encoding='utf-8')
    assert tool_find_cyrillic_lines([broken]) == []


def test_allow_patterns_skips_comments(tmp_path):
    """A pattern with a trailing comment survives; blank lines do not."""
    allow = tmp_path / 'allow.txt'
    allow.write_text('# comment\n\ntools/web/*   # web tools\n', encoding='utf-8')
    assert allow_patterns(allow) == ['tools/web/*']


def test_helper_catches_cyrillic_identifier(tmp_path):
    """A Cyrillic identifier is caught, uppercase included — case and token class do not matter.

    The bad source is spelled with escapes so that this test file itself stays clean.
    """
    bad = tmp_path / 'names.py'
    name = ''.join(chr(c) for c in (0x41F, 0x410, 0x420, 0x410))  # a Cyrillic word, spelled by code
    bad.write_text('\u041F\u0410\u0420\u0410 = 1\n\u041F\u0410\u0420\u0410_SUFFIX = 2\n', encoding='utf-8')
    hits = tool_find_cyrillic_lines([bad])
    assert len(hits) == 2, hits
    assert all(name in h for h in hits), hits
    assert all('names.py' in h for h in hits)


def test_repo_has_no_cyrillic_outside_allowlist():
    """Whole-repo scan: every Cyrillic line is translated or covered by an allowlist pattern."""
    roots = [REPO / r for r in ('src/clacoto', 'hooks', 'scripts', 'skills', 'docs')
             if (REPO / r).is_dir()]
    paths = [p.relative_to(REPO) for r in roots for p in sorted(r.rglob('*.py')) if p.is_file()]
    paths += sorted(p.name for p in REPO.glob('*.py'))
    hits = tool_find_cyrillic_lines(paths)
    patterns = allow_patterns(ALLOW)
    stray = [h for h in hits if not any(fnmatch.fnmatch(str(h), pat) for pat in patterns)]
    assert not stray, f'{len(stray)} Cyrillic lines outside the allowlist, e.g. {stray[:5]}'