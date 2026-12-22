"""Tests for `file_replace`: literal pairs, all-or-nothing, backup and byte-exact writes.

Files are built in `tmp_path` as bytes, so CRLF and mode are under the test's
control; the motivating case (a sed line with \\x1b[33m, ${VAR} and Cyrillic)
is replayed literally. CLI is smoked through a subprocess with --pairs-json.
"""
import json
import os
import stat
import subprocess
import sys
from pathlib import Path

import pytest

from clacoto_tools.file_ import file_replace as mod
from clacoto_tools.file_.file_replace import file_replace

REPO = Path(__file__).resolve().parents[2]


# ————— counts and the all-or-nothing contract —————

def test_file_replace_unique_match_replaces_once(tmp_path):
    """One occurrence, default count=1: replaced, diff shown, backup path returned."""
    p = _put(tmp_path, 'cfg.sh', 'color=yellow\n')
    got = file_replace(str(p), [('yellow', 'green')])
    assert _read(p) == 'color=green\n'
    assert got['replaced'] == [1] and got['path'] == str(p)
    assert '-color=yellow' in got['diff'] and '+color=green' in got['diff']
    assert got['backup'] and Path(got['backup']).is_file()


def test_file_replace_missing_match_raises_and_writes_nothing(tmp_path):
    """Found 0, expected 1: the error names the pair and the count, no write, no backup."""
    p = _put(tmp_path, 'cfg.sh', 'color=yellow\n')
    with pytest.raises(ValueError, match=r'pair 1 .*found 0 .*exactly 1'):
        file_replace(str(p), [('magenta', 'green')])
    assert _read(p) == 'color=yellow\n' and not _backups(tmp_path)


def test_file_replace_ambiguous_match_raises_and_writes_nothing(tmp_path):
    """Found 2, expected 1: ambiguity is an error, the file stays untouched."""
    p = _put(tmp_path, 'cfg.sh', 'a=1\na=1\n')
    with pytest.raises(ValueError, match=r'found 2 .*exactly 1'):
        file_replace(str(p), [('a=1', 'a=2')])
    assert _read(p) == 'a=1\na=1\n' and not _backups(tmp_path)


def test_file_replace_count_zero_replaces_all(tmp_path):
    """count=0 — all occurrences, at least one required."""
    p = _put(tmp_path, 'cfg.sh', 'a=1\na=1\na=1\n')
    got = file_replace(str(p), [('a=1', 'a=2')], count=0)
    assert _read(p) == 'a=2\na=2\na=2\n' and got['replaced'] == [3]
    with pytest.raises(ValueError, match='found 0 .*at least 1'):
        file_replace(str(p), [('ghost', 'x')], count=0)


def test_file_replace_explicit_count_must_match_exactly(tmp_path):
    """count=2 with three occurrences is still an error: exactly means exactly."""
    p = _put(tmp_path, 'cfg.sh', 'x x x\n')
    with pytest.raises(ValueError, match='found 3 .*exactly 2'):
        file_replace(str(p), [('x', 'y')], count=2)
    assert _read(p) == 'x x x\n'


def test_file_replace_second_bad_pair_keeps_file_intact(tmp_path):
    """All-or-nothing across pairs: pair 1 valid, pair 2 missing — nothing written."""
    p = _put(tmp_path, 'cfg.sh', 'one two\n')
    with pytest.raises(ValueError, match='pair 2'):
        file_replace(str(p), [('one', 'ONE'), ('ghost', 'x')])
    assert _read(p) == 'one two\n' and not _backups(tmp_path)


def test_file_replace_pairs_apply_to_evolving_text(tmp_path):
    """Pair 2 targets what pair 1 produced: validation runs on the evolving text."""
    p = _put(tmp_path, 'cfg.sh', 'alpha\n')
    got = file_replace(str(p), [('alpha', 'beta'), ('beta', 'gamma')])
    assert _read(p) == 'gamma\n' and got['replaced'] == [1, 1]


def test_file_replace_empty_old_rejected(tmp_path):
    """An empty old would match everywhere — refused before any read/write."""
    p = _put(tmp_path, 'cfg.sh', 'body\n')
    with pytest.raises(ValueError, match='must not be empty'):
        file_replace(str(p), [('', 'x')])
    assert _read(p) == 'body\n' and not _backups(tmp_path)


# ————— literal strings: the statusline.sh case —————

def test_file_replace_backslashes_dollar_braces_cyrillic_are_literal(tmp_path):
    """The motivating sed line: \\x1b[33m, ${VAR} and Cyrillic swap without escaping."""
    line = r"sed 's/\x1b[33m/${VAR}/' # Greetings" + '\n'
    p = _put(tmp_path, 'statusline.sh', line)
    pairs = [(r'\x1b[33m', r'\x1b[32m'), ('${VAR}', '${NAME}'), ('Greetings', 'Hello')]
    got = file_replace(str(p), pairs)
    assert _read(p) == r"sed 's/\x1b[32m/${NAME}/' # Hello" + '\n'
    assert got['replaced'] == [1, 1, 1]


def test_file_replace_no_escape_processing(tmp_path):
    """r'\\x1b' matches the characters, not an ESC byte: a real ESC is not touched."""
    p = _put(tmp_path, 'esc.txt', '\x1b[33m' + r'\x1b[33m')
    got = file_replace(str(p), [(r'\x1b[33m', 'X')])
    assert _read(p) == '\x1b[33mX' and got['replaced'] == [1]


# ————— byte-exact writes: newlines, mode, backup —————

def test_file_replace_crlf_newlines_preserved(tmp_path):
    """CRLF and a lone LF in one file stay byte for byte after the write."""
    p = _put(tmp_path, 'win.cfg', 'a=1\r\nb=2\nc=3\r\n')
    file_replace(str(p), [('b=2', 'b=9')])
    assert p.read_bytes() == b'a=1\r\nb=9\nc=3\r\n'


def test_file_replace_mode_preserved(tmp_path):
    """An executable script keeps its mode through the atomic replace."""
    p = _put(tmp_path, 'run.sh', 'echo hi\n')
    os.chmod(p, 0o750)
    file_replace(str(p), [('hi', 'bye')])
    assert stat.S_IMODE(p.stat().st_mode) == 0o750


def test_file_replace_two_backups_in_one_second_get_two_names(tmp_path, monkeypatch):
    """The same timestamp does not overwrite the first backup: the second gets a suffix."""
    from datetime import datetime
    class Frozen:
        @classmethod
        def now(cls):
            return datetime(2026, 1, 2, 3, 4, 5)
    monkeypatch.setattr(mod, 'datetime', Frozen)
    p = _put(tmp_path, 'cfg.sh', 'a\n')

    first = file_replace(str(p), [('a', 'b')])
    second = file_replace(str(p), [('b', 'c')])

    assert first['backup'] != second['backup']
    assert Path(first['backup']).read_text(encoding='utf-8') == 'a\n'
    assert Path(second['backup']).read_text(encoding='utf-8') == 'b\n'


def test_file_replace_backup_keeps_content_mode_mtime(tmp_path):
    """Backup is the original byte for byte, with mode and mtime (copy2)."""
    p = _put(tmp_path, 'cfg.sh', 'old body\n')
    os.chmod(p, 0o640)
    os.utime(p, (1_600_000_000, 1_600_000_000))
    got = file_replace(str(p), [('old', 'new')])
    bak = Path(got['backup'])
    assert bak.name.startswith('cfg.sh.bak-') and bak.parent == tmp_path
    assert bak.read_bytes() == b'old body\n'
    assert stat.S_IMODE(bak.stat().st_mode) == 0o640
    assert int(bak.stat().st_mtime) == 1_600_000_000


def test_file_replace_no_backup_flag_skips_copy(tmp_path):
    """backup=False: replaced in place, no .bak file, backup field empty."""
    p = _put(tmp_path, 'cfg.sh', 'a\n')
    got = file_replace(str(p), [('a', 'b')], backup=False)
    assert _read(p) == 'b\n' and got['backup'] == '' and not _backups(tmp_path)


def test_file_replace_dry_run_writes_nothing(tmp_path):
    """dry_run: counts and diff returned, file bytes and directory unchanged."""
    p = _put(tmp_path, 'cfg.sh', 'a=1\n')
    before = p.read_bytes()
    got = file_replace(str(p), [('a=1', 'a=2')], dry_run=True)
    assert p.read_bytes() == before and not _backups(tmp_path)
    assert got['replaced'] == [1] and got['backup'] == ''
    assert '-a=1' in got['diff'] and '+a=2' in got['diff']
    assert sorted(x.name for x in tmp_path.iterdir()) == ['cfg.sh']


# ————— CLI —————

def test_file_replace_cli_pairs_json(tmp_path):
    """--pairs-json carries the awkward strings: diff and backup path printed."""
    p = _put(tmp_path, 'statusline.sh', r'\x1b[33m ${VAR} Greetings' + '\n')
    jf = _put(tmp_path, 'pairs.json', json.dumps(
        [[r'\x1b[33m', r'\x1b[32m'], ['${VAR}', '${NAME}'], ['Greetings', 'Hello']],
        ensure_ascii=False))
    proc = _cli(str(p), '--pairs-json', str(jf))
    assert proc.returncode == 0, proc.stderr
    assert _read(p) == r'\x1b[32m ${NAME} Hello' + '\n'
    assert 'backup: ' in proc.stdout and '-\\x1b[33m' in proc.stdout
    assert 'replaced: [1, 1, 1]' in proc.stdout
    assert len(_backups(tmp_path)) == 1


def test_file_replace_cli_old_new_dry_run(tmp_path):
    """--old/--new with --dry-run: diff printed, file untouched, no backup."""
    p = _put(tmp_path, 'cfg.sh', 'color=yellow\n')
    proc = _cli(str(p), '--old', 'yellow', '--new', 'green', '--dry-run')
    assert proc.returncode == 0, proc.stderr
    assert '+color=green' in proc.stdout and 'dry run' in proc.stdout
    assert _read(p) == 'color=yellow\n' and not _backups(tmp_path)


def test_file_replace_cli_missing_match_exits_nonzero(tmp_path):
    """A wrong count is exit 1 with the pair named on stderr, file untouched."""
    p = _put(tmp_path, 'cfg.sh', 'a\n')
    proc = _cli(str(p), '--old', 'ghost', '--new', 'x', '--no-backup')
    assert proc.returncode == 1
    assert 'found 0' in proc.stderr and _read(p) == 'a\n'


# ————— helpers —————

def _put(tmp_path, name, body):
    p = tmp_path / name
    p.write_bytes(body.encode('utf-8') if isinstance(body, str) else body)
    return p


def _read(p):
    return p.read_bytes().decode('utf-8')


def _backups(tmp_path):
    return list(tmp_path.glob('*.bak-*'))


def _cli(*args):
    return subprocess.run([sys.executable, '-m', 'clacoto_tools.file_.file_replace', *args],
                          cwd=REPO, env={'HOME': os.environ['HOME'], 'PYTHONPATH': str(REPO)},
                          capture_output=True, text=True, encoding='utf-8', timeout=60)