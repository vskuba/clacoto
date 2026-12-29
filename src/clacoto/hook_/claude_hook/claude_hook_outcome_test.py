"""Tests of the Stop confirmation hook (`claude_hook_outcome`): an unconfirmed draft blocks the
turn once with the exact `--note` commands and the confirm/skip instruction, so the AGENT sees the ask
(a Stop `systemMessage` would reach the human only). Silent on stop_hook_active, in a DSH subagent/card
session, outside a .clacoto/ project, under TOOL_USAGE_OFF and under its valve; failure-soft.

The draft is put into the store by hand (a retro statement — since 21.12.2026 any retro entry is a
signal draft that never trusts by itself, whatever its lint): the hook is responsible for the block
shape and the silence conditions, not for the capture (that is `outcome_draft_refresh`'s test).
"""
import pytest

from clacoto.hook_.claude_hook import claude_hook_outcome as hook
from clacoto.tool_.outcome.outcome import outcome_from_retro
from clacoto.tool_.outcome.outcome_draft import outcome_draft_note

QUERY = 'capture a screen'
# The statement stays a plain retro signal draft (it names no catalog tool, so it is not confirmed
# away); the hook asks about this unconfirmed population.
INSTEAD = 'wrote a script by hand'


@pytest.fixture
def project(tmp_path):
    """A temp project with one unconfirmed own-code draft owned by the hook's session 's1'.
    A retro statement carries its session (item 3): the hook speaks only to the draft's owner,
    so the fixture states the draft under the same session the Stop event carries."""
    (tmp_path / '.clacoto').mkdir()
    outcome_from_retro(tmp_path, {'searched_not_found': [
        {'query': QUERY, 'what_i_did_instead': INSTEAD}]}, session='s1')
    return tmp_path


def test_hook_card_shape():
    """A blocking Stop check is a hook with a valve (pattern_hook: a show never stops)."""
    assert hook.HOOK['event'] == 'Stop' and hook.HOOK['kind'] == 'gate'
    assert hook.HOOK['valve'] == 'CLAUDE_HOOK_OUTCOME_PASS'
    assert hook.HOOK['budget_ms'] == 100


def test_block_shape_then_once_only(project):
    """The first Stop blocks with the draft line, the --note command and the skip instruction; the
    next is silent — the draft was marked shown before the reason was returned."""
    answer = hook.claude_hook_outcome(_event(project))
    assert answer['decision'] == 'block'
    assert 'SEARCH MEMORY' in answer['reason'] and QUERY in answer['reason']
    assert 'cct find --note' in answer['additionalContext']
    assert '[WHICH TOOL?]' in answer['reason'] and len(answer['reason'].splitlines()) == 3
    assert 'Which tool solved' in answer['additionalContext'] and '`skip`' in answer['additionalContext']
    assert 'systemMessage' not in answer                     # the agent must see it, not the human only
    assert hook.claude_hook_outcome(_event(project)) == {}


def test_stop_hook_active_silent(project):
    """A Stop already in a hook loop stays silent — the hook can never re-trigger itself."""
    assert hook.claude_hook_outcome(_event(project, stop_hook_active=True)) == {}


@pytest.mark.parametrize('text, written', [('skip: no tool fits', 1), ('**Skip**', 1), ('I will not skip it', 0), ('', 0)])
def test_the_word_skip_is_written_down(project, monkeypatch, text, written):
    """An answer that opens with `skip` obeyed the ask: the statistics read it from the journal."""
    seen = []
    monkeypatch.setattr('clacoto.clacoto.clacoto_journal.clacoto_journal_append',
                        lambda kind, payload, **more: seen.append((kind, more['session'])))
    assert hook.claude_hook_outcome(_event(project, stop_hook_active=True, last_assistant_message=text)) == {}
    assert seen == [('memory.skipped', 's1')] * written


def test_toy_board_session_silent(project):
    """A DSH board card session (`continuous-`) is silent — the retro block already carries the outcome."""
    assert hook.claude_hook_outcome(_event(project, session_id='continuous-abc123')) == {}


def test_card_retro_draft_never_blocks_another_session(project):
    """Item 3: a retro draft stated under one session never blocks another session's Stop — the
    orchestrator is not held by a card's unconfirmed outcome; the owning session still sees it."""
    assert hook.claude_hook_outcome(_event(project, session_id='orchestrator-uuid')) == {}
    assert hook.claude_hook_outcome(_event(project))['decision'] == 'block'


def test_sessionless_retro_draft_never_blocks(tmp_path):
    """Item 3: a legacy session-less retro statement (owner unknown) never blocks any Stop — it
    must not reach the orchestrator as an 'unconfirmed outcome draft'."""
    (tmp_path / '.clacoto').mkdir()
    outcome_from_retro(tmp_path, {'searched_not_found': [
        {'query': QUERY, 'what_i_did_instead': INSTEAD}]})   # no session
    assert hook.claude_hook_outcome(_event(tmp_path)) == {}
    assert hook.claude_hook_outcome(_event(tmp_path, session_id='orchestrator-uuid')) == {}


def test_dsh_worktree_silent(project):
    """A cwd inside a `.claude/worktrees/dsh-*` card worktree is silent (the journal's own marking)."""
    event = _event(project, cwd='/proj/.claude/worktrees/dsh-card/main')
    assert hook.claude_hook_outcome(event) == {}


def test_dsh_shell_env_silent(project, monkeypatch):
    """A DSH agent shell (DSH_SHELL=1 without a Claude Code console) is silent."""
    monkeypatch.setenv('DSH_SHELL', '1')
    for name in ('CLACOTO_USAGE_PROBE', 'TOOL_USAGE_SYNTHETIC', 'CLAUDE_CODE_SESSION_ID'):
        monkeypatch.delenv(name, raising=False)
    assert hook.claude_hook_outcome(_event(project)) == {}


def test_valve_silent(project, monkeypatch):
    """The open valve removes the hook entirely."""
    monkeypatch.setenv('CLAUDE_HOOK_OUTCOME_PASS', '1')
    assert hook.claude_hook_outcome(_event(project)) == {}


def test_outside_project_silent(tmp_path):
    """No .clacoto/ project — nothing to confirm, the turn ends."""
    bare = tmp_path / 'bare'
    bare.mkdir()
    assert hook.claude_hook_outcome(_event(bare)) == {}


def test_usage_off_silent(project, monkeypatch):
    """TOOL_USAGE_OFF=1 turns the confirmation hook off."""
    monkeypatch.setenv('TOOL_USAGE_OFF', '1')
    assert hook.claude_hook_outcome(_event(project)) == {}


def test_skip_dismisses_then_silent(project):
    """`--note "<query>" skip` marks the draft seen without trusting it; the hook is silent afterwards."""
    ok, _text = outcome_draft_note(QUERY, 'skip', root=project)
    assert ok
    assert hook.claude_hook_outcome(_event(project)) == {}


def test_failure_soft(monkeypatch, project):
    """A block builder that raises never holds the turn."""
    def boom(**kw):
        raise RuntimeError('store on fire')
    monkeypatch.setattr('clacoto.tool_.outcome.outcome_draft.outcome_draft_block_with_lines', boom)
    assert hook.claude_hook_outcome(_event(project)) == {}


def test_empty_event_is_safe():
    """A None/empty event is answered safely."""
    assert hook.claude_hook_outcome(None) == {}
    assert hook.claude_hook_outcome({}) == {}


def _event(project, **over):
    event = {'cwd': str(project), 'session_id': 's1', 'hook_event_name': 'Stop'}
    event.update(over)
    return event
