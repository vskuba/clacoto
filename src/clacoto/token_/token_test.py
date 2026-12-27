"""Checks for the token terminal: add prints once, list hides secrets, drop revokes."""
from clacoto.token_.token import _main
from clacoto.token_.token_filter import token_filter_check
from clacoto.token_.token_store import token_store_path, token_store_read


def test_token_cli_add_prints_only_the_token_and_list_hides_secrets(tmp_path, monkeypatch, capsys):
    """add prints the plaintext once; list prints names, rights and dates without token or hash."""
    monkeypatch.setenv('HOME', str(tmp_path / 'home'))
    assert _main(['add', 'cli', '--can', 'events,jobs']) == 0
    token = capsys.readouterr().out.strip()
    assert token and '\n' not in token
    target = token_store_path()
    assert target.exists() and token not in target.read_text(encoding='utf-8')
    record = token_store_read(target)['cli']
    assert record['rights'] == ['events', 'jobs']
    assert token_filter_check(token, 'jobs', now=10.0)['owner'] == 'cli'
    assert _main(['list']) == 0
    listed = capsys.readouterr().out
    assert 'cli events,jobs' in listed
    assert token not in listed and record['sha256'] not in listed
    assert _main(['drop', 'cli']) == 0
    assert capsys.readouterr().out == ''
    assert token_filter_check(token, 'events', now=11.0)['status'] == 401
    assert _main(['drop', 'cli']) == 1
    assert 'no token' in capsys.readouterr().err


def test_token_cli_add_refuses_an_unknown_right(tmp_path, monkeypatch, capsys):
    """An unknown --can right is refused and names the known rights."""
    monkeypatch.setenv('HOME', str(tmp_path / 'home'))
    assert _main(['add', 'bad', '--can', 'nope']) == 1
    assert 'unknown right' in capsys.readouterr().err
    assert not token_store_path().exists()


def test_an_owner_may_only_while_the_token_with_the_right_exists(tmp_path):
    """The owner's registered work runs only with a live token of that right; a broken store is no."""
    from clacoto.token_.token_filter import token_filter_owner_may
    from clacoto.token_.token_issue import token_issue_add, token_issue_drop
    store = tmp_path / 'tokens.json'
    token_issue_add('worker', 'jobs', path=str(store))
    token_issue_add('teller', 'events', path=str(store))
    assert token_filter_owner_may('worker', 'jobs', path=str(store))
    assert not token_filter_owner_may('teller', 'jobs', path=str(store))
    assert not token_filter_owner_may('nobody', 'jobs', path=str(store))
    token_issue_drop('worker', path=str(store))
    assert not token_filter_owner_may('worker', 'jobs', path=str(store))
    store.write_text('broken', encoding='utf-8')
    assert not token_filter_owner_may('worker', 'jobs', path=str(store),
                                      journal_path=str(tmp_path / 'journal.jsonl'))
