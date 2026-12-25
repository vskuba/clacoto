"""Tests of the Stop / UserPromptSubmit record hook: it always answers {}, calls the draft refresh
with the event's cwd/session and the prompt flag, and is failure-soft and a no-op outside a project."""
from clacoto.hook_.claude_hook import claude_hook_outcome_draft as hook


def test_hook_card_shape():
    """The card mirrors the dispatcher row: Stop, show kind (a record lane), a small budget."""
    assert hook.HOOK['event'] == 'Stop'
    assert hook.HOOK['kind'] == 'show'
    assert hook.HOOK['budget_ms'] == 100


def test_entry_calls_refresh_and_returns_empty(monkeypatch):
    """The entry hands the cwd/session to the refresh and always answers {} (never blocks)."""
    calls = []
    monkeypatch.setattr('clacoto.tool_.outcome.outcome_draft.outcome_draft_refresh',
                        lambda **kw: calls.append(kw) or 0)
    event = {'cwd': '/p', 'session_id': 's1', 'hook_event_name': 'Stop'}
    assert hook.claude_hook_outcome_draft(event) == {}
    assert calls == [{'root': '/p', 'session': 's1', 'prompt': False}]


def test_user_prompt_submit_sets_prompt(monkeypatch):
    """A UserPromptSubmit closes the open windows of the session (prompt=True)."""
    calls = []
    monkeypatch.setattr('clacoto.tool_.outcome.outcome_draft.outcome_draft_refresh',
                        lambda **kw: calls.append(kw) or 0)
    hook.claude_hook_outcome_draft({'cwd': '/p', 'session_id': 's1',
                                    'hook_event_name': 'UserPromptSubmit'})
    assert calls[0]['prompt'] is True


def test_failure_soft(monkeypatch):
    """A refresh that raises never breaks the turn — the entry still answers {}."""
    def boom(**kw):
        raise RuntimeError('store on fire')
    monkeypatch.setattr('clacoto.tool_.outcome.outcome_draft.outcome_draft_refresh', boom)
    assert hook.claude_hook_outcome_draft({'cwd': '/p', 'session_id': 's1'}) == {}


def test_noop_outside_project(tmp_path):
    """No .clacoto/ project — the real entry writes nothing and answers {}."""
    bare = tmp_path / 'bare'
    bare.mkdir()
    assert hook.claude_hook_outcome_draft({'cwd': str(bare), 'session_id': 's1'}) == {}
    assert not (bare / '.clacoto').exists()


def test_empty_event_is_safe():
    """A None/empty event is answered safely."""
    assert hook.claude_hook_outcome_draft(None) == {}
    assert hook.claude_hook_outcome_draft({}) == {}
