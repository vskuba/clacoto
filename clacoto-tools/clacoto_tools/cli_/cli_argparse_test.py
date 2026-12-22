"""Tests of `ToolArgumentParser`: auto-acceptance of `_`/`-` name variants, the `did you mean`
hint on a typo, and that user values are never rewritten."""
import pytest

from clacoto_tools.cli_.cli_argparse import ToolArgumentParser, cli_argparse_closest


def test_closest_treats_underscore_and_dash_as_equal():
    """`_` and `-` compare equal: the dashed candidate is found for the underscored typo."""
    assert cli_argparse_closest('payment_gateway', ['payment-gateway', 'x402']) == ['payment-gateway']


def test_closest_empty_for_garbage_and_skips_exact():
    """Garbage gets no candidates; the exact name itself is skipped, a near one is offered."""
    assert cli_argparse_closest('x', ['issue-text', 'search']) == []
    assert cli_argparse_closest('search', ['search', 'searxh']) == ['searxh']


def test_underscore_variant_of_subcommand_is_accepted(capsys):
    """`issue_text` is run as `issue-text` — without a refusal, with a note in stderr."""
    ns = _jira_like().parse_args(['issue_text', 'ABC-1'])

    assert ns.cmd == 'issue-text'
    assert ns.key == 'ABC-1'
    assert 'issue_text → issue-text' in capsys.readouterr().err


def test_variant_after_option_before_command_is_accepted():
    """An option standing before the subcommand does not hide the `_`/`-` variant fix."""
    ns = _jira_like().parse_args(['--root', '.', 'issue_text', 'ABC-1'])

    assert ns.cmd == 'issue-text'


def test_option_value_is_never_rewritten():
    """An option value matching a command variant after `_`≡`-` stays a value."""
    p = ToolArgumentParser(prog='x')
    p.add_argument('--dir', default='')
    sub = p.add_subparsers(dest='cmd')
    sub.add_parser('dev-box').add_argument('key')

    ns = p.parse_args(['--dir', 'dev_box', 'dev-box', 'K-1'])

    assert ns.dir == 'dev_box'
    assert ns.cmd == 'dev-box'


def test_positional_choices_variant_is_accepted(capsys):
    """A positional `choices` is fixed the same way (circleci_api style: `job_log` → `job-log`)."""
    p = ToolArgumentParser(prog='circleci_api.py')
    p.add_argument('cmd', choices=['pipelines', 'job-log'])

    ns = p.parse_args(['job_log'])

    assert ns.cmd == 'job-log'
    assert 'job_log → job-log' in capsys.readouterr().err


def test_positional_value_before_subcommand_is_not_rewritten(capsys):
    """A leading positional value matching a command variant stays the value; the command after it is."""
    p = ToolArgumentParser(prog='x')
    p.add_argument('project')
    sub = p.add_subparsers(dest='cmd')
    sub.add_parser('dev-box')

    ns = p.parse_args(['dev_box', 'dev-box'])

    assert ns.project == 'dev_box' and ns.cmd == 'dev-box'
    assert capsys.readouterr().err == ''
    ns = p.parse_args(['proj', 'dev_box'])
    assert ns.project == 'proj' and ns.cmd == 'dev-box'


def test_invalid_choice_gets_did_you_mean(capsys):
    """A typo in a subcommand — the usual refusal (code 2) plus `did you mean: <closest>`."""
    with pytest.raises(SystemExit) as gone:
        _jira_like().parse_args(['issue_textx', 'ABC'])

    assert gone.value.code == 2
    err = capsys.readouterr().err
    assert 'invalid choice' in err
    assert 'did you mean: issue-text' in err


def test_garbage_without_close_match_gets_no_hint(capsys):
    """`x` looks like nothing — inventing a hint would be wrong, only the usual refusal."""
    with pytest.raises(SystemExit):
        _jira_like().parse_args(['x'])

    assert 'did you mean' not in capsys.readouterr().err


def test_ambiguous_variant_not_accepted_but_offered(capsys):
    """Two candidates after `_`≡`-` — not auto-acceptance, but a hint with both."""
    p = ToolArgumentParser(prog='x')
    p.add_argument('cmd', choices=['a-b_c', 'a_b-c'])

    with pytest.raises(SystemExit):
        p.parse_args(['a_b_c'])  # != either literally, after normalization — both

    err = capsys.readouterr().err
    assert 'a-b_c' in err and 'a_b-c' in err


def test_unrecognized_flag_of_subparser_gets_hint(capsys):
    """A stray flag inside a subcommand is seen from above — the hint covers all options."""
    with pytest.raises(SystemExit):
        _jira_like().parse_args(['issue', 'ABC', '--jsonn'])

    assert 'did you mean: --json?' in capsys.readouterr().err


def test_plain_parser_behaviour_unchanged():
    """Successful parse of exact names — without argv rewrites and stray output."""
    ns = _jira_like().parse_args(['issue', 'ABC-1', '--json'])

    assert (ns.cmd, ns.key, ns.json) == ('issue', 'ABC-1', True)


def _jira_like() -> ToolArgumentParser:
    """A copy of the jira_api CLI: an option before the subcommand, subcommands with a dash."""
    p = ToolArgumentParser(prog='jira_api.py')
    p.add_argument('--root', default='.')
    sub = p.add_subparsers(dest='cmd', required=True)
    pi = sub.add_parser('issue')
    pi.add_argument('key')
    pi.add_argument('--json', action='store_true')
    pt = sub.add_parser('issue-text')
    pt.add_argument('key')
    return p
