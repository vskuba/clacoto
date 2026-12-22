"""Checks for the public plugin test seams: the fakes answer, the acceptances hold.

Search: plugin test seams checks, fake systemctl recorder test, no base blocker test,
card shape assertion test, allowlist loader test.
"""
import builtins

import pytest

import clacoto_tools.tests_.tests_plugin_seams as seams


def test_fake_systemctl_records_and_answers_state_verbs():
    """Every call lands in `calls`; the state verbs answer their word, the rest stays silent."""
    run, calls = seams.tests_plugin_seams_fake_systemctl()
    answer = run(['systemctl', '--user', 'is-enabled', 'unit.service'])
    assert answer.returncode == 0 and answer.stdout == 'enabled\n'
    answer = run(['systemctl', '--user', 'is-active', 'unit.service'])
    assert answer.stdout == 'active\n'
    answer = run(['systemctl', '--user', 'restart', 'unit.service'], check=False)
    assert answer.stdout == '' and answer.returncode == 0
    assert calls == [['systemctl', '--user', 'is-enabled', 'unit.service'],
                     ['systemctl', '--user', 'is-active', 'unit.service'],
                     ['systemctl', '--user', 'restart', 'unit.service']]


def test_hook_context_reads_the_answer_shape():
    """SessionStart answers speak through additionalContext; any other answer reads silent."""
    assert seams.tests_plugin_seams_hook_context({}) == ''
    answer = {'hookSpecificOutput': {'additionalContext': 'one line'}}
    assert seams.tests_plugin_seams_hook_context(answer) == 'one line'
    assert seams.tests_plugin_seams_hook_context({'hookSpecificOutput': None}) == ''


def test_no_base_blocks_only_the_clacoto_subtree(monkeypatch):
    """`clacoto.*` raises; the rest of the world still imports."""
    seams.tests_plugin_seams_no_base(monkeypatch)
    with pytest.raises(ImportError):
        import importlib
        importlib.import_module('clacoto.' + 'anything')
    import json  # noqa: F401 — outside the blocked subtree

    assert builtins.__import__ is not None


def test_never_raises_without_base_accepts_silence_and_flags_noise(monkeypatch):
    """The acceptance passes a silent entry and flags one that answers with something."""
    seams.tests_plugin_seams_never_raises_without_base(lambda payload: {}, monkeypatch)
    monkeypatch.undo()
    with pytest.raises(AssertionError):
        seams.tests_plugin_seams_never_raises_without_base(lambda payload: {'x': 1}, monkeypatch)


def test_api_mismatch_acceptance_wants_the_name_and_the_api_word():
    """The line must name the extension and say API; the bump runs first."""
    bumped = []

    def bump():
        bumped.append(1)

    def check(payload):
        return {'hookSpecificOutput': {'additionalContext': 'demo needs API level 9 — the base provides 4'}}

    seams.tests_plugin_seams_api_mismatch_speaks_one_line('demo', check, bump=bump)
    assert bumped == [1]
    with pytest.raises(AssertionError):
        seams.tests_plugin_seams_api_mismatch_speaks_one_line('other', check)


def test_api_mismatch_acceptance_flags_a_silent_entry():
    """An entry that swallows the mismatch stays silent — the acceptance stops it."""
    with pytest.raises(AssertionError):
        seams.tests_plugin_seams_api_mismatch_speaks_one_line('demo', lambda payload: {})


def test_card_says_what_the_wiring_says_holds_both_words():
    """A card agreeing with the wiring passes; a wrong event or kind is a finding."""
    seams.tests_plugin_seams_card_says_what_the_wiring_says({'event': 'UserPromptSubmit', 'kind': 'show'},
                                                      'UserPromptSubmit', 'show')
    with pytest.raises(AssertionError):
        seams.tests_plugin_seams_card_says_what_the_wiring_says({'event': 'SessionStart', 'kind': 'show'},
                                                          'UserPromptSubmit', 'show')
    with pytest.raises(AssertionError):
        seams.tests_plugin_seams_card_says_what_the_wiring_says({'event': 'UserPromptSubmit'},
                                                          'UserPromptSubmit', 'show')
    with pytest.raises(AssertionError):
        seams.tests_plugin_seams_card_says_what_the_wiring_says('not a card', 'UserPromptSubmit', 'show')


def test_allow_patterns_skips_comments_and_blanks(tmp_path):
    """Every pattern is a glob; a `#` opens a comment, blank lines carry nothing."""
    allow = tmp_path / 'allow.txt'
    allow.write_text('tools/ru_.py  # Russian by design\n\n  # a comment line\nhooks/data/**\n',
                     encoding='utf-8')
    assert seams.tests_plugin_seams_allow_patterns(allow) == ['tools/ru_.py', 'hooks/data/**']


def test_floors_point_at_the_repository_of_the_checkout(tmp_path):
    """The registration's floors are the repository's own hooks/scripts/skills; a drift is a finding."""
    reg = {'hooks_floor': str(tmp_path / 'hooks'), 'scripts_floor': str(tmp_path / 'scripts'),
           'skills': str(tmp_path / 'skills')}
    seams.tests_plugin_seams_floors_point_at_the_repository(reg, tmp_path)
    reg['skills'] = str(tmp_path / 'elsewhere')
    with pytest.raises(AssertionError):
        seams.tests_plugin_seams_floors_point_at_the_repository(reg, tmp_path)
