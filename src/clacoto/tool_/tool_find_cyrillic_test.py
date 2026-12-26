"""Cyrillic guard: a whole-repo scan of docstrings, comments and strings against the allowlist.

The prose translation is complete, so the scan is a real check: every Cyrillic line must be
covered by the allowlist (tool_find_cyrillic_allow.txt) — which lists only the files where
Russian is kept on purpose as data (Russian-by-design features) — or carry an inline
`# cyrillic-key: reason` mark with a non-empty reason. New Russian prose fails the scan:
translate it, do not widen the allowlist. A Russian example query dropped into a test of
language-agnostic logic is a finding, not "test data".
"""
import fnmatch
import io
import os
import tokenize
from functools import lru_cache
from pathlib import Path

from clacoto.tool_.tool_find import tool_find_cyrillic_lines
from clacoto.tool_.tool_typo import TOOL_TYPO_KEY_ALLOW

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


def repo_cyrillic_hits():
    """Every Cyrillic hit under the guarded roots — the scan both check tests share.

    The files are opened by absolute path and the hits come back relative to the repo:
    the scan answers the same whichever directory the suite was launched from.
    """
    roots = [REPO / r for r in ('src/clacoto', 'hooks', 'scripts', 'skills', 'docs')
             if (REPO / r).is_dir()]
    paths = [p for r in roots for p in sorted(r.rglob('*.py')) if p.is_file()]
    paths += sorted(REPO.glob('*.py'))
    prefix = str(REPO) + os.sep
    return [h[len(prefix):] if h.startswith(prefix) else h
            for h in tool_find_cyrillic_lines(paths)]


def test_repo_has_no_cyrillic_outside_allowlist():
    """Whole-repo scan: every Cyrillic line is translated or covered by an allowlist pattern."""
    hits = repo_cyrillic_hits()
    patterns = allow_patterns(ALLOW)
    stray = [h for h in hits
             if not any(fnmatch.fnmatch(str(h), pat) for pat in patterns) and not _hit_marked(h)]
    assert not stray, f'{len(stray)} Cyrillic lines outside the allowlist, e.g. {stray[:5]}'


def test_allowlist_has_no_dead_patterns():
    """Every allowlist pattern owns at least one real hit — a dead entry is a stale allowance."""
    hits = repo_cyrillic_hits()
    for pat in allow_patterns(ALLOW):
        assert any(fnmatch.fnmatch(str(h), pat) for h in hits), f'dead allowlist pattern: {pat}'


def test_cyrillic_key_mark_with_reason_owns_the_line(tmp_path, monkeypatch):
    """A reasoned `# cyrillic-key:` mark on the hit's line keeps it out of the stray set."""
    monkeypatch.setattr('clacoto.tool_.tool_find_cyrillic_test.REPO', tmp_path)
    _marked_lines.cache_clear()
    src = tmp_path / 'kept.py'
    src.write_text("data = {'ключ': 1}  # cyrillic-key: a protocol field on the far side\n",
                   encoding='utf-8')
    hits = tool_find_cyrillic_lines([src])
    assert hits, 'the fixture must carry a Cyrillic hit'
    assert all(_hit_marked(h) for h in hits)


def test_cyrillic_key_mark_without_reason_stays_a_finding(tmp_path, monkeypatch):
    """A bare `# cyrillic-key:` (no reason) is "shut up", not an owner — the hit stays stray."""
    monkeypatch.setattr('clacoto.tool_.tool_find_cyrillic_test.REPO', tmp_path)
    _marked_lines.cache_clear()
    src = tmp_path / 'bare.py'
    src.write_text("data = {'ключ': 1}  # cyrillic-key:\n", encoding='utf-8')
    hits = tool_find_cyrillic_lines([src])
    assert hits
    assert not any(_hit_marked(h) for h in hits)


def test_cyrillic_key_mark_inside_multiline_string_owns_the_hit(tmp_path, monkeypatch):
    """A multi-line string is reported at its start line; a reasoned mark on the inner Cyrillic
    line still owns it (the chain fixtures write their Russian docstrings inside such strings)."""
    monkeypatch.setattr('clacoto.tool_.tool_find_cyrillic_test.REPO', tmp_path)
    _marked_lines.cache_clear()
    _multiline_spans.cache_clear()
    src = tmp_path / 'fixture.py'
    src.write_text("write('''\n    def f():\n        \"\"\"Делает дело.\"\"\"  # cyrillic-key: chain fixture data\n''')\n",
                   encoding='utf-8')
    hits = tool_find_cyrillic_lines([src])
    assert hits, 'the fixture must carry a Cyrillic hit'
    assert all(_hit_marked(h) for h in hits)


@lru_cache(maxsize=None)
def _marked_lines(path):
    """Line numbers of `path` carrying a `# cyrillic-key: <reason>` mark with a non-empty reason.

    The reason is required: a bare `# cyrillic-key:` is "shut up", not an owner, and stays a
    finding (the same rule tool_typo applies). The mark covers the line it stands on.
    """
    try:
        lines = (REPO / path).read_text(encoding='utf-8').splitlines()
    except OSError:
        return frozenset()
    out = set()
    for num, line in enumerate(lines, 1):
        said = TOOL_TYPO_KEY_ALLOW.search(line)
        if said and said.group('why').strip():
            out.add(num)
    return frozenset(out)


@lru_cache(maxsize=None)
def _multiline_spans(path):
    """Start-line -> end-line of every multi-line STRING token, so a mark inside owns the hit.

    The helper reports a multi-line string at its START line; the reasoned mark may stand on
    any line of the token (the Cyrillic line itself), not only the opener.
    """
    try:
        text = (REPO / path).read_text(encoding='utf-8')
        return {tok.start[0]: tok.end[0]
                for tok in tokenize.generate_tokens(io.StringIO(text).readline)
                if tok.type == tokenize.STRING and tok.end[0] > tok.start[0]}
    except (OSError, tokenize.TokenError, IndentationError, SyntaxError):
        return {}


def _hit_marked(hit):
    """Is this `path:line: text` hit owned by a reasoned cyrillic-key mark within its token?"""
    path, lineno, _ = hit.split(':', 2)
    try:
        start = int(lineno)
    except ValueError:
        return False
    marked = _marked_lines(path)
    end = _multiline_spans(path).get(start, start)
    return any(num in marked for num in range(start, end + 1))
