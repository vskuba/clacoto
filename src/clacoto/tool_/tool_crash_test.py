"""The crash error text: masking of secrets, the place, and the 300-character cut."""
from pathlib import Path

from clacoto.tool_.tool_crash import (TOOL_CRASH_TEXT_MAX, tool_crash_args,
                                      tool_crash_cause, tool_crash_error,
                                      tool_crash_mask)


def test_mask_key_like_values():
    """Values after key-like words go, the key names stay — `=` and `:` forms alike."""
    masked = tool_crash_mask('token=abc123 secret: hunter2 password=zzz passwd=qq '
                             'api_key=KEY123 client_secret=shh accessToken=tok123')
    for gone in ('abc123', 'hunter2', 'zzz', 'qq', 'KEY123', 'shh', 'tok123'):
        assert gone not in masked
    for kept in ('token=', 'secret:', 'password=', 'api_key=', 'client_secret='):
        assert kept in masked


def test_mask_bearer_and_authorization():
    """`Bearer` values go, with or without the Authorization key in front."""
    masked = tool_crash_mask('Authorization: Bearer abc123def456 failed')
    assert 'abc123def456' not in masked
    masked = tool_crash_mask('Bearer abc123def456 failed')
    assert masked == 'Bearer *** failed'


def test_mask_url_credentials_and_query_string():
    """URL credentials and the whole query string go; the host and path stay."""
    masked = tool_crash_mask('GET https://user:pw123@example.com/path?token=abc&next=secret failed')
    assert 'pw123' not in masked and 'user' not in masked
    assert '?***' in masked and 'example.com/path' in masked
    # A URL without credentials keeps its host and path; its query still goes whole.
    masked = tool_crash_mask('GET https://example.com/x?mode=debug failed')
    assert 'https://example.com/x?***' in masked


def test_mask_email_and_home_path():
    """E-mail addresses mask and the home folder becomes `~`."""
    masked = tool_crash_mask(f'contact bob@example.com, file {Path.home()}/data/x.py failed')
    assert 'bob@example.com' not in masked
    assert str(Path.home()) not in masked and '~/data/x.py' in masked


def test_mask_whole_headers_and_card_numbers():
    """A header value goes whole, a card number goes in any grouping, a short number stays."""
    assert tool_crash_mask('Authorization: Basic cm9vdDpodW50') == 'Authorization: ***'
    assert tool_crash_mask('Cookie: a=abc123; b=xyz') == 'Cookie: ***'
    assert tool_crash_mask('card 4111111111111111 refused') == 'card *** refused'
    assert tool_crash_mask('card 4111 1111 1111 1111 refused') == 'card *** refused'
    assert tool_crash_mask('order 123456789012 refused') == 'order 123456789012 refused'


def test_mask_that_fails_keeps_no_text(monkeypatch):
    """A message that could not be masked is dropped, never written as it is."""
    def _broken():
        raise RuntimeError('no home')
    monkeypatch.setattr(Path, 'home', _broken)
    assert tool_crash_mask('password=hunter2') == ''


def test_mask_long_token_runs_only_with_letters_and_digits():
    """A 24+ run masks only when it has both letters and digits; a pure letter run stays."""
    assert tool_crash_mask('long abcdef1234567890ABCDEF123456 end') == 'long *** end'
    assert 'abcdefghijklmnopqrstuvwxyz' in tool_crash_mask('long abcdefghijklmnopqrstuvwxyz end')
    assert '123456789012345678901234' in tool_crash_mask('long 123456789012345678901234 end')


def test_mask_collapses_whitespace_and_runs_before_the_cut():
    """Newlines and repeated spaces collapse; a secret past the 300 cut is masked first."""
    masked = tool_crash_mask('bad   thing\n\tnext line')
    assert masked == 'bad thing next line'
    error = tool_crash_error(ValueError('x' * 280 + ' token=abc123 ' + 'y' * 50))
    assert error['text'] == 'x' * 280 + ' token=*** ' + 'y' * 9
    assert len(error['text']) == TOOL_CRASH_TEXT_MAX


def test_error_shape_and_truncation():
    """The error dict is type, masked text cut at 300, and a where (empty without a file)."""
    error = tool_crash_error(ValueError('boom'))
    assert error == {'type': 'ValueError', 'text': 'boom', 'where': ''}


def test_error_where_picks_the_last_own_frame(tmp_path, monkeypatch):
    """A helper in a stdlib-adjacent frame is skipped; the tool's own file wins."""
    pkg = tmp_path / 'zz_'
    pkg.mkdir()
    (pkg / 'zz_helper.py').write_text(
        'def explode():\n    raise RuntimeError("helper boom token=abc123")\n')
    (pkg / 'zz_mod.py').write_text(
        'from zz_.zz_helper import explode\n\nexplode()\n')
    monkeypatch.syspath_prepend(str(tmp_path))
    import importlib
    importlib.invalidate_caches()
    try:
        import zz_.zz_mod  # noqa: F401
    except RuntimeError as exc:
        error = tool_crash_error(exc)
    assert error['type'] == 'RuntimeError'
    assert error['text'] == 'helper boom token=***'
    assert error['where'] == 'zz_/zz_helper.py:2', error
    assert str(tmp_path) not in error['where']


def test_error_where_starts_at_the_package_nearest_to_the_file(tmp_path):
    """A folder far above whose name ends with `_` by chance is not the package of the file."""
    import importlib.util
    for folder, expected in (('run_/base/zz_', 'zz_/zz_far.py:2'),
                             ('run_/base/yy_/zz_', 'yy_/zz_/zz_far.py:2')):
        file = tmp_path / folder / 'zz_far.py'
        file.parent.mkdir(parents=True)
        file.write_text('def boom():\n    raise ValueError("far boom")\n')
        spec = importlib.util.spec_from_file_location('zz_far', file)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        try:
            module.boom()
        except ValueError as exc:
            assert tool_crash_error(exc)['where'] == expected


def test_error_where_for_a_layer_frame(tmp_path):
    """A frame inside the layer's own package is own code, relativized to the package."""
    pkg = tmp_path / 'src' / 'clacoto' / 'demo_'
    pkg.mkdir(parents=True)
    file = pkg / 'demo_tool.py'
    file.write_text('def boom():\n    raise ValueError("layer boom")\n')
    import importlib.util
    spec = importlib.util.spec_from_file_location('demo_tool_layer', file)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    try:
        module.boom()
    except ValueError as exc:
        error = tool_crash_error(exc)
    assert error['where'] == 'clacoto/demo_/demo_tool.py:2', error


def test_error_never_throws_on_a_junk_exception():
    """An exception whose message is not a string still yields an error, never a crash."""
    error = tool_crash_error(ValueError(object()))
    assert error['type'] == 'ValueError' and error['text']


def test_a_password_glued_to_its_flag_or_named_pass_is_hidden():
    """`-psecret`, `-pw secret` and `SMTP_PASS=secret` reach the journal without the secret."""
    for argv in (['mysql', '-phunter2', '-u', 'root'], ['plink', '-pw', 'hunter2'], ['SMTP_PASS=hunter2'],
                 ['DB_PWD=hunter2'], ['--passphrase', 'hunter2']):
        text = tool_crash_args(argv)
        assert 'hunter2' not in text and '***' in text, text
    assert tool_crash_args(['--', 'python', '-m', 'pytest', '-q']) == '-- python -m pytest -q'


def test_args_are_one_masked_line_cut_after_masking():
    """Failed-run arguments keep no secret: flags, tokens, URLs, SQL and home all go."""
    sql = 'SELECT password FROM users WHERE name = "bob"'
    home = str(Path.home() / 'project' / 'secret.txt')
    text = tool_crash_args(['--password', 'hunter2', '-p', 'pw123', '--token', 'abc123',
                            home, 'https://user:pw@example.com/x?q=1', sql])
    for gone in ('hunter2', 'pw123', 'abc123', 'user:pw', 'SELECT', 'password FROM', home):
        assert gone not in text, (gone, text)
    assert '--password ***' in text and '-p ***' in text
    assert '~/project/secret.txt' in text
    assert '\n' not in text
    assert tool_crash_args(['x' * 400]) == 'x' * TOOL_CRASH_TEXT_MAX


def test_crash_cause_classifies_stopped_and_crashed_runs():
    """Outside stops are not crashes; SIGKILL, other signals, 70 and declared codes are."""
    for rc, signal in ((-15, 'SIGTERM'), (143, 'SIGTERM'), (-2, 'SIGINT'), (130, 'SIGINT'),
                       (-1, 'SIGHUP'), (129, 'SIGHUP')):
        got = tool_crash_cause(rc)
        assert got == {'text': f'Stopped from outside ({signal})', 'crash': False,
                       'stopped': True, 'where': ''}, (rc, got)
    assert tool_crash_cause(124) == {'text': 'Stopped by a time limit', 'crash': False,
                                     'stopped': True, 'where': ''}
    assert tool_crash_cause(-9)['text'] == 'Killed (SIGKILL), maybe out of memory'
    assert tool_crash_cause(-9)['crash'] is True
    assert tool_crash_cause(-11)['text'] == 'Crashed (SIGSEGV)'
    assert tool_crash_cause(139)['text'] == 'Crashed (SIGSEGV)'
    assert tool_crash_cause(-6)['text'] == 'Crashed (SIGABRT)'
    error = {'type': 'ValueError', 'text': 'boom', 'where': 'a_.a.py:2'}
    assert tool_crash_cause(70, error) == {'text': 'ValueError: boom', 'crash': True,
                                           'stopped': False, 'where': 'a_.a.py:2'}
    assert tool_crash_cause(70)['text'] == 'Crashed, the text was not kept'
    assert tool_crash_cause(3, crash_codes={3})['text'] == 'Failed with exit code 3'
    assert tool_crash_cause(3, crash_codes={3})['crash'] is True
    assert tool_crash_cause(1)['text'] == '' and tool_crash_cause(1)['crash'] is False
    assert tool_crash_cause(0)['crash'] is False and tool_crash_cause(None)['crash'] is False
