"""Tests for `deploy_proof`: markers from the diff, marker search in the log, report — offline.

`git` and `docker logs` are not called: `subprocess` is a stand-in, the diffs and
the log output are texts. Only the CLI with a ready `--marker` and `--logs printf`
runs live.
"""
import os
import subprocess
import sys
import types
from pathlib import Path

import clacoto.deploy_.deploy_proof as proof_mod
from clacoto.deploy_.deploy_proof import (DEPLOY_PROOF_MIN, deploy_proof_format,
                                  deploy_proof_markers, deploy_proof_seen,
                                  deploy_proof_verify)

REPO = Path(__file__).resolve().parents[3]


# ————— literals of a line —————

def test_literals_grabs_both_quote_styles():
    """Both quote styles are gathered in order; an empty string is a literal too (an empty one)."""
    assert proof_mod._literals('x = "hello world" + \'foo bar\'') == ['hello world', 'foo bar']
    assert proof_mod._literals("'a' + '' + 'bbcc'") == ['a', '', 'bbcc']


def test_literals_without_quotes_or_unterminated_give_nothing():
    """No quotes — no markers; an unterminated quote is a break, not an invented literal."""
    assert proof_mod._literals('x = compute(1)') == []
    assert proof_mod._literals('x = "abc') == []


def test_literals_naive_parse_stops_at_stray_apostrophe():
    """Naive parsing (a change line is not valid python): an apostrophe in a comment mutes the rest."""
    assert proof_mod._literals('# don\'t use "SELECT x" here') == []


# ————— markers from the diff —————

def test_markers_take_long_literals_from_added_lines_only(monkeypatch):
    """A marker is a long literal from the **added** lines; removals and context do not count."""
    diff = '\n'.join([
        '--- a/app/worker.py',
        '+++ b/app/worker.py',
        '@@ -1 +1 @@',
        '     context = "unchanged literal"',
        '-    sql = "SELECT old_column FROM gone_table"',
        "+    name = 'tiny'",
        "+    sql = \"SELECT token_id FROM proofs WHERE stage = 'live_round'\"",
    ])
    _git_diffs(monkeypatch, first=diff)
    markers = deploy_proof_markers('.')
    assert markers == ["SELECT token_id FROM proofs WHERE stage = 'live_round'"]


def test_markers_min_length_boundary_and_dedup(monkeypatch):
    """Exactly `DEPLOY_PROOF_MIN` characters — a marker; one shorter — not; a repeat is not duplicated."""
    edge = '0' * DEPLOY_PROOF_MIN
    diff = '\n'.join([f"+x = '{edge}'", "+y = 'short lit'", f"+z = \"{edge}\""])
    _git_diffs(monkeypatch, first=diff)
    assert deploy_proof_markers('.') == [edge]


def test_markers_gathered_from_all_three_diffs(monkeypatch):
    """Commit, tree, and index — three diffs; markers are gathered from all, order is first-seen."""
    _git_diffs(monkeypatch, first="+a = 'first marker here'",
               head="+b = 'second marker there'", cached="+a = 'first marker here'")
    assert deploy_proof_markers('.') == ['first marker here', 'second marker there']


def test_markers_empty_when_diff_has_no_literals(monkeypatch):
    """A diff without literals — an empty list, not an error: the CLI itself says "no markers"."""
    _git_diffs(monkeypatch, first='--- a/x.py\n+++ b/x.py\n@@\n+x = 1')
    assert deploy_proof_markers('.') == []


# ————— a marker in the log —————

def test_seen_counts_lines_and_keeps_first_sample():
    """Count over log lines; the sample is the first line, cut to 160 characters."""
    logs = 'noise\n   SELECT token_id FROM x limit 10\nagain SELECT token_id FROM x more'
    got = deploy_proof_seen('SELECT token_id FROM x', logs)
    assert got['hits'] == 2 and got['sample'].startswith('SELECT token_id')


def test_seen_sample_cut_to_160_chars():
    """A spoiler sample does not bloat the report: 160 characters and that's all."""
    got = deploy_proof_seen('MK', 'MK' + 'x' * 200)
    assert got['hits'] == 1 and len(got['sample']) == 160


def test_seen_marker_absent_is_zero_and_no_sample():
    """Not in the log — zeros and an empty sample: "not visible at all", not "not checked"."""
    assert deploy_proof_seen('SELECT new_query', 'nothing here') == \
        {'marker': 'SELECT new_query', 'hits': 0, 'sample': ''}


# ————— verification by the log command —————

def test_verify_searches_stdout_and_stderr_together(monkeypatch):
    """The worker log reaches into both stdout and stderr — the marker is sought in the concatenation."""
    seen_cmd = []

    def fake_run(command, **kw):
        seen_cmd.append((command, kw.get('shell')))
        return types.SimpleNamespace(stdout='round start\n',
                                     stderr='... SELECT token_id FROM proofs ...\n',
                                     returncode=0)
    monkeypatch.setattr(proof_mod, 'subprocess', types.SimpleNamespace(run=fake_run))

    report = deploy_proof_verify(['SELECT token_id FROM proofs'], 'ssh host docker logs c')
    assert [one['hits'] for one in report] == [1]
    assert seen_cmd == [('ssh host docker logs c', True)]     # shell — deliberate, the operator's quotes


def test_verify_reports_each_marker_separately(monkeypatch):
    """A line per marker: one runs, the other is not visible — counted that way."""
    monkeypatch.setattr(proof_mod, 'subprocess', types.SimpleNamespace(
        run=lambda command, **kw: types.SimpleNamespace(
            stdout='runs SELECT live_pools every tick\n', stderr='', returncode=0)))
    report = deploy_proof_verify(['SELECT live_pools', 'SELECT gone_query'], 'docker logs c')
    assert [(one['marker'], one['hits']) for one in report] == \
        [('SELECT live_pools', 1), ('SELECT gone_query', 0)]


# ————— the report in words —————

def test_format_empty_report_doubts_the_diff():
    """Not a single marker — the report honestly doubts: did the change touch no literals?"""
    assert 'no markers' in deploy_proof_format([])


def test_format_running_marker_shows_sample_and_cut_marker():
    """Running — a check mark, a counter, and a sample line; the marker itself in the header is cut to 70."""
    text = deploy_proof_format([{'marker': 'M' * 90, 'hits': 3, 'sample': 'log line here'}])
    assert '✓' in text and 'running ×3' in text and 'log line here' in text
    assert 'M' * 70 in text and 'M' * 71 not in text


def test_format_missing_marker_is_cross_and_summary_counts():
    """Not visible — a cross and a straight statement; in the summary a counter of misses."""
    text = deploy_proof_format([{'marker': 'SELECT q', 'hits': 0, 'sample': ''}])
    assert '✗' in text and 'NOT VISIBLE' in text
    assert 'markers: 1, not visible: 1' in text and 'walk live' not in text


def test_format_all_seen_closes_with_reassurance():
    """All markers visible — the summary line ends with the verdict "the new rules walk"."""
    text = deploy_proof_format([{'marker': 'SELECT a', 'hits': 1, 'sample': 'x'}])
    assert 'not visible: 0 — the new rules walk live' in text


# ————— CLI without git —————

def test_cli_marker_seen_exits_zero():
    """CLI smoke: a ready marker is found in the `--logs` output — a report and code 0."""
    proc = _cli('--marker', 'HELLO_MARKER', '--logs', 'printf "x HELLO_MARKER y\\n"')
    assert proc.returncode == 0, proc.stderr
    assert 'running ×1' in proc.stdout


def test_cli_marker_missing_exits_one():
    """The marker is not in the log — "NOT VISIBLE" and code 1: the deploy does not walk live yet."""
    proc = _cli('--marker', 'HELLO_MARKER', '--logs', 'printf "nothing\\n"')
    assert proc.returncode == 1, proc.stderr
    assert 'NOT VISIBLE' in proc.stdout


# ————— fakes —————

def _git_diffs(monkeypatch, first='', head='', cached=''):
    """Stand-in git: hands out three diffs in turn — against the base, the tree, and the index."""
    texts = iter([first, head, cached])
    monkeypatch.setattr(proof_mod, 'subprocess', types.SimpleNamespace(
        run=lambda args, **kw: types.SimpleNamespace(stdout=next(texts), stderr='',
                                                     returncode=0)))


def _cli(*args):
    """The module CLI as a live process, but without git and ssh: only its own markers and `printf`."""
    return subprocess.run([sys.executable, '-m', 'clacoto.deploy_.deploy_proof', *args],
                          cwd=REPO, env={**os.environ, 'PYTHONPATH': str(REPO)},
                          capture_output=True, text=True, timeout=60)
