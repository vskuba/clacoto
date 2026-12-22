"""Tests of jira_api: moving an issue to a status and «pushed to Prod»; HTTP is replaced
(`jira_api_request`), no network needed."""
import sys

import pytest

from clacoto_tools.jira_ import jira_api

ENV = {'url': 'https://site.test', 'email': 'me@test', 'token': 't', 'aliases': {'CORE': 'CORE2'}}

TRANSITIONS = {'transitions': [
    {'id': '11', 'name': 'Start Work', 'to': {'name': 'In Progress'}},
    {'id': '31', 'name': 'Done', 'to': {'name': 'Done'}},
]}


def test_issue_move_posts_transition_id_of_target_name(monkeypatch):
    """Target name → transition id: POST to the same transitions endpoint with `{'transition': {'id': …}}`."""
    request, calls = _recorder(TRANSITIONS)
    monkeypatch.setattr(jira_api, 'jira_api_request', request)

    assert jira_api.jira_api_issue_move('CORE-1635', 'Done', env=ENV) is True

    # the key went through the aliases: CORE -> CORE2
    assert calls[0] == ('GET', 'rest/api/3/issue/CORE2-1635/transitions', None)
    assert calls[1] == ('POST', 'rest/api/3/issue/CORE2-1635/transitions',
                        {'transition': {'id': '31'}})


def test_issue_move_matches_name_case_insensitively(monkeypatch):
    request, calls = _recorder(TRANSITIONS)
    monkeypatch.setattr(jira_api, 'jira_api_request', request)

    assert jira_api.jira_api_issue_move('T1-1', 'in progress', env=ENV) is True
    assert calls[-1][2] == {'transition': {'id': '11'}}


def test_issue_move_false_when_status_not_adjacent(monkeypatch):
    """The status is not among the available transitions — False, there was no POST."""
    request, calls = _recorder(TRANSITIONS)
    monkeypatch.setattr(jira_api, 'jira_api_request', request)

    assert jira_api.jira_api_issue_move('T1-1', 'In Backlog', env=ENV) is False
    assert [c for c in calls if c[0] == 'POST'] == []


def test_issue_transitions_returns_target_names(monkeypatch):
    request, _ = _recorder(TRANSITIONS)
    monkeypatch.setattr(jira_api, 'jira_api_request', request)

    assert jira_api.jira_api_issue_transitions('T1-1', env=ENV) == ['In Progress', 'Done']


def test_issue_transitions_empty_on_empty_answer(monkeypatch):
    request, _ = _recorder(None)
    monkeypatch.setattr(jira_api, 'jira_api_request', request)

    assert jira_api.jira_api_issue_transitions('T1-1', env=ENV) == []
    assert jira_api.jira_api_issue_move('T1-1', 'Done', env=ENV) is False


def test_issue_transitions_detailed_returns_transition_objects(monkeypatch):
    """`detailed=True` — full transition objects `{id, name, to, category, screen}`;
    by default — target-status strings, old calls are not broken."""
    request, _ = _recorder(TRANSITIONS)
    monkeypatch.setattr(jira_api, 'jira_api_request', request)

    assert jira_api.jira_api_issue_transitions('T1-1', env=ENV, detailed=True) == [
        {'id': '11', 'name': 'Start Work', 'to': 'In Progress', 'category': '', 'screen': {}},
        {'id': '31', 'name': 'Done', 'to': 'Done', 'category': '', 'screen': {}},
    ]
    assert jira_api.jira_api_issue_transitions('T1-1', env=ENV) == ['In Progress', 'Done']


# ── pushed to Prod ─────────────────────────────────────────────────────────────

ME = {'accountId': 'me-1', 'displayName': 'Token owner'}
QA_REC = {'items': [{'field': 'status', 'fromString': 'In Progress', 'toString': 'QA Verified',
                     'author': {'accountId': 'qa-1', 'displayName': 'QA Person'}}]}


def test_prod_pushed_mentions_author_of_qa_verified(monkeypatch):
    """The team rite: body = mention of the author of the last move to «QA Verified» + « I pushed to Prod»."""
    request, calls = _prod_api({0: {'values': [QA_REC], 'isLast': True}})
    monkeypatch.setattr(jira_api, 'jira_api_request', request)

    got = jira_api.jira_api_prod_pushed('APP-2159', env=ENV)

    assert got['qa'] == {'accountId': 'qa-1', 'displayName': 'QA Person'}
    assert got['comment'] == {'id': '777'}
    assert ('GET', 'rest/api/3/issue/APP-2159/changelog') in [c[:2] for c in calls]
    assert calls[-1][:2] == ('POST', 'rest/api/3/issue/APP-2159/comment')
    assert _posted(calls) == {'type': 'paragraph', 'content': [
        {'type': 'mention', 'attrs': {'id': 'qa-1', 'text': '@QA Person'}},
        {'type': 'text', 'text': ' I pushed to Prod'}]}


def test_prod_pushed_skips_changelog_entries_without_author(monkeypatch):
    """A record without `author` is skipped and the search goes on (an ad-hoc script used to fall with a KeyError on this);
    a change that is not of status — also passes by."""
    pages = {0: {'values': [
        QA_REC,
        {'items': [{'field': 'status', 'toString': 'QA Verified'}]},  # without author — skipped
        {'items': [{'field': 'fixVersions', 'toString': 'QA Verified',
                    'author': {'accountId': 'no', 'displayName': 'no'}}]},  # not a status change
    ], 'isLast': True}}
    request, calls = _prod_api(pages)
    monkeypatch.setattr(jira_api, 'jira_api_request', request)

    got = jira_api.jira_api_prod_pushed('APP-2159', env=ENV)

    assert got['qa'] == {'accountId': 'qa-1', 'displayName': 'QA Person'}


def test_prod_pushed_takes_last_author_across_pages(monkeypatch):
    """The history is paged by `startAt`: the author of the last move is taken, even on the next page."""
    first = [{'items': [{'field': 'status', 'toString': 'In Progress'}]} for _ in range(100)]
    late = {'items': [{'field': 'status', 'toString': 'QA Verified',
                       'author': {'accountId': 'qa-2', 'displayName': 'Late QA'}}]}
    request, calls = _prod_api({0: {'values': first, 'isLast': False},
                                100: {'values': [late], 'isLast': True}})
    monkeypatch.setattr(jira_api, 'jira_api_request', request)

    got = jira_api.jira_api_prod_pushed('APP-2159', env=ENV)

    assert got['qa'] == {'accountId': 'qa-2', 'displayName': 'Late QA'}
    assert sum(1 for m, p, _ in calls if p.endswith('/changelog')) == 2


def test_prod_pushed_falls_back_to_reporter(monkeypatch):
    """«QA Verified» is not in the history — the reporter is mentioned; the key went through the aliases."""
    request, calls = _prod_api({}, reporter={'accountId': 'rep-1', 'displayName': 'Reporter'})
    monkeypatch.setattr(jira_api, 'jira_api_request', request)

    got = jira_api.jira_api_prod_pushed('CORE-1635', env=ENV)

    assert got['qa'] == {'accountId': 'rep-1', 'displayName': 'Reporter'}
    assert calls[-1][:2] == ('POST', 'rest/api/3/issue/CORE2-1635/comment')
    assert ('GET', 'rest/api/3/myself', None) in calls


def test_issue_qa_none_when_reporter_is_token_owner(monkeypatch):
    """Reporter = token owner — no QA; without mention publication is forbidden by the explicit --mention request."""
    request, calls = _prod_api({}, reporter=ME)
    monkeypatch.setattr(jira_api, 'jira_api_request', request)

    assert jira_api.jira_api_issue_qa('APP-2193', env=ENV) is None

    with pytest.raises(RuntimeError) as err:
        jira_api.jira_api_prod_pushed('APP-2193', env=ENV)
    assert '--mention' in str(err.value)
    assert [c for c in calls if c[0] == 'POST'] == []


def test_prod_pushed_dry_posts_nothing(monkeypatch):
    """dry: QA found, text assembled — not a single POST."""
    request, calls = _prod_api({0: {'values': [QA_REC], 'isLast': True}})
    monkeypatch.setattr(jira_api, 'jira_api_request', request)

    got = jira_api.jira_api_prod_pushed('APP-2159', env=ENV, dry=True)

    assert got['comment'] is None
    assert got['text'] == '[~accountid:qa-1|QA Person] I pushed to Prod'
    assert [c for c in calls if c[0] == 'POST'] == []


def test_prod_pushed_mention_by_account_id_looks_up_name(monkeypatch):
    """mention as a string — the name is refined via `rest/api/3/user`, the history is not paged."""
    request, calls = _prod_api({}, user={'accountId': 'u-9', 'displayName': 'Vanya'})
    monkeypatch.setattr(jira_api, 'jira_api_request', request)

    got = jira_api.jira_api_prod_pushed('APP-2159', mention='u-9', env=ENV)

    assert got['qa'] == {'accountId': 'u-9', 'displayName': 'Vanya'}
    assert [c for c in calls if c[1].endswith('/changelog')] == []
    assert _posted(calls)['content'][0]['attrs']['id'] == 'u-9'


def test_cli_prod_pushed_dry_posts_nothing(monkeypatch, capsys):
    """CLI --dry over several release keys: prints whom it will mention and the text, does not publish."""
    request, calls = _prod_api({0: {'values': [QA_REC], 'isLast': True}})
    monkeypatch.setattr(jira_api, 'jira_api_request', request)
    monkeypatch.setattr(jira_api, 'jira_api_env', lambda root='.': ENV)
    monkeypatch.setattr(sys, 'argv', ['clacoto_tools.jira_.jira_api', 'prod-pushed', 'APP-2193', 'APP-2197', '--dry'])

    jira_api._jira_main()

    out = capsys.readouterr().out
    assert 'APP-2193' in out and 'APP-2197' in out and '@QA Person I pushed to Prod' in out
    assert [c for c in calls if c[0] == 'POST'] == []


def test_cli_prod_pushed_without_qa_exits_asking_mention(monkeypatch, capsys):
    """QA was not found anywhere — a non-zero exit with a --mention request, nothing published."""
    request, calls = _prod_api({}, reporter=ME)
    monkeypatch.setattr(jira_api, 'jira_api_request', request)
    monkeypatch.setattr(jira_api, 'jira_api_env', lambda root='.': ENV)
    monkeypatch.setattr(sys, 'argv', ['clacoto_tools.jira_.jira_api', 'prod-pushed', 'APP-2193'])

    code = 0
    try:
        jira_api._jira_main()
    except SystemExit as exit:
        code = exit.code
    err = capsys.readouterr().err

    assert code not in (None, 0)
    assert 'APP-2193' in str(code) and '--mention' in str(code)
    assert [c for c in calls if c[0] == 'POST'] == []


def test_cli_prod_pushed_mention_fallback_once_per_run(monkeypatch, capsys):
    """--mention covers keys without QA; the person by accountId is called once per run."""
    request, calls = _prod_api({}, reporter=ME, user={'accountId': 'u-9', 'displayName': 'Vanya'})
    monkeypatch.setattr(jira_api, 'jira_api_request', request)
    monkeypatch.setattr(jira_api, 'jira_api_env', lambda root='.': ENV)
    monkeypatch.setattr(sys, 'argv', ['clacoto_tools.jira_.jira_api', 'prod-pushed', 'APP-2193', 'APP-2197',
                                      '--mention', 'u-9'])

    jira_api._jira_main()

    assert sum(1 for m, p, _ in calls if p == 'rest/api/3/user') == 1
    posts = [c for c in calls if c[0] == 'POST']
    assert [p for _, p, _ in posts] == ['rest/api/3/issue/APP-2193/comment',
                                        'rest/api/3/issue/APP-2197/comment']


def test_issue_qa_skips_token_owner_in_changelog(monkeypatch):
    """The owner moved the issue to «QA Verified» himself (APP-2210, 2026-12-02): we do not mention ourselves,
    we take an earlier move by another person."""
    mine = {'items': [{'field': 'status', 'toString': 'QA Verified',
                       'author': {'accountId': ME['accountId'], 'displayName': 'me'}}]}
    request, _ = _prod_api({0: {'values': [QA_REC, mine], 'isLast': True}})
    monkeypatch.setattr(jira_api, 'jira_api_request', request)

    assert jira_api.jira_api_issue_qa('APP-2210', env=ENV) == {'accountId': 'qa-1',
                                                                 'displayName': 'QA Person'}


# ── issue branches: the «Development» panel ──────────────────────────────────────────────

APP_TYPE = 'oAuth-com.github.integration.production'  # this is how «GitHub» looks in the summary from inside
SUMMARY = {'summary': {  # the form of a live Jira Cloud answer (2026-12-02)
    'issueId': '10101',
    'pullrequest': {'byInstanceType': {APP_TYPE: {'name': 'GitHub', 'type': 'pullrequest'}}},
    'branch': {'byInstanceType': {APP_TYPE: {'name': 'GitHub', 'type': 'branch'}}}}}


def test_issue_branches_folds_service_branches_into_task_branch(monkeypatch):
    """CORE2-1632: a row per (repo, branch) pair; `feature/X-dev`/`-staging` — the same feature/X;
    another team's repo is visible; the key went through the aliases."""
    request, calls = _dev_api(prs=_CORE_1632_PRS)
    monkeypatch.setattr(jira_api, 'jira_api_request', request)

    rows = jira_api.jira_api_issue_branches('CORE-1632', env=ENV)

    assert calls[0] == ('GET', 'rest/api/3/issue/CORE2-1632', {'fields': 'summary'})
    assert [(r['repo'], r['branch'], r['targets']) for r in rows] == [
        ('AcmeCorp/acme-service-apm', 'feature/CORE-1632-acmepay-wallets',
         {'dev': 'DECLINED', 'staging': 'DECLINED', 'master': 'MERGED'}),
        ('AcmeCorp/ng-service-wallet', 'OTHER-22538', {'dev': 'MERGED', 'master': 'MERGED'}),
        ('AcmeCorp/payment-gateway', 'feature/CORE-1632-acmepay-wallets',
         {'dev': 'MERGED', 'staging': 'MERGED', 'master': 'MERGED'})]


def test_issue_branches_asks_detail_with_application_type_from_summary(monkeypatch):
    """applicationType is taken from the summary, not by name: «GitHub» here is
    `oAuth-com.github.integration.production`; detail is asked for both PRs and branches."""
    request, calls = _dev_api(prs=_CORE_1632_PRS)
    monkeypatch.setattr(jira_api, 'jira_api_request', request)

    jira_api.jira_api_issue_branches('CORE2-1632', env=ENV)

    details = [params for _, path, params in calls if path.endswith('/issue/detail')]
    assert {d['applicationType'] for d in details} == {APP_TYPE}
    assert sorted(d['dataType'] for d in details) == ['branch', 'pullrequest']
    assert all(d['issueId'] == '10101' for d in details)


def test_issue_branches_empty_when_summary_has_no_integrations(monkeypatch):
    request, calls = _dev_api(summary={'response': {'pullrequest': {'byInstanceType': {}}}})
    monkeypatch.setattr(jira_api, 'jira_api_request', request)

    assert jira_api.jira_api_issue_branches('AB-1', env=ENV) == []
    assert [1 for _, path, _ in calls if path.endswith('/issue/detail')] == []


def test_issue_branches_queries_branch_data_with_pullrequest_type_when_no_branch_section(
        monkeypatch):
    """There is no `branch` section in the summary — branches are still asked with the same type, otherwise
    the panel branches would not have reached us."""
    summary = {'response': {'pullrequest': {'byInstanceType': {APP_TYPE: {'name': 'GitHub'}}}}}
    request, calls = _dev_api(summary=summary, branches=[('AcmeCorp/acme-x', 'feature/y')])
    monkeypatch.setattr(jira_api, 'jira_api_request', request)

    rows = jira_api.jira_api_issue_branches('AB-1', env=ENV)

    branch_calls = [params for _, path, params in calls
                    if path.endswith('/issue/detail') and params.get('dataType') == 'branch']
    assert [b['applicationType'] for b in branch_calls] == [APP_TYPE]
    assert [(r['repo'], r['branch'], r['targets']) for r in rows] == \
           [('AcmeCorp/acme-x', 'feature/y', {})]


def test_issue_branches_raises_when_issue_id_missing(monkeypatch):
    def request(method, path, body=None, params=None, env=None, **kw):
        return None if path.startswith('rest/api/3/issue/') else SUMMARY
    monkeypatch.setattr(jira_api, 'jira_api_request', request)

    with pytest.raises(RuntimeError):
        jira_api.jira_api_issue_branches('AB-1', env=ENV)


def test_issue_branches_keeps_best_status_and_lists_live_prs(monkeypatch):
    """Per target — the best status (MERGED > OPEN > DECLINED); live PRs — all as is
    in `open_prs`, even when the target is already closed by another PR."""
    prs = [_pr('R/a', 'b', 'dev', 'DECLINED'),
           _pr('R/a', 'b', 'dev', 'OPEN', 'https://git/pr/1'),
           _pr('R/a', 'b', 'staging', 'MERGED'),
           _pr('R/a', 'b', 'master', 'MERGED'),
           _pr('R/a', 'b', 'master', 'OPEN', 'https://git/pr/2')]
    request, _ = _dev_api(prs=prs)
    monkeypatch.setattr(jira_api, 'jira_api_request', request)

    rows = jira_api.jira_api_issue_branches('AB-1', env=ENV)

    assert rows[0]['targets'] == {'dev': 'OPEN', 'staging': 'MERGED', 'master': 'MERGED'}
    assert [(p['url'], p['target']) for p in rows[0]['open_prs']] == \
           [('https://git/pr/1', 'dev'), ('https://git/pr/2', 'master')]


def test_issue_branches_adds_branch_rows_without_prs(monkeypatch):
    """`branch` data adds rows without PRs — with empty `targets`, the branch is visible."""
    request, _ = _dev_api(prs=_CORE_1632_PRS[:3],
                          branches=[('AcmeCorp/acme-service-apm', 'APP-2097')])
    monkeypatch.setattr(jira_api, 'jira_api_request', request)

    rows = jira_api.jira_api_issue_branches('CORE2-1632', env=ENV)

    assert [(r['repo'], r['branch'], r['targets']) for r in rows] == [
        ('AcmeCorp/acme-service-apm', 'APP-2097', {}),
        ('AcmeCorp/payment-gateway', 'feature/CORE-1632-acmepay-wallets',
         {'dev': 'MERGED', 'staging': 'MERGED', 'master': 'MERGED'})]


def test_issue_branches_cas2097_task_and_temp_staging_branches(monkeypatch):
    """APP-2097: two branches in every repo — the issue and an auto-tempStaging (→ staging);
    only the tempStaging counts as not released."""
    request, _ = _cas_2097_api()
    monkeypatch.setattr(jira_api, 'jira_api_request', request)

    rows = jira_api.jira_api_issue_branches('APP-2097', env=ENV)

    assert [(r['repo'], r['branch'], r['targets']) for r in rows] == [
        ('AcmeCorp/acme-checkout', 'APP-2097', {'dev': 'MERGED', 'master': 'MERGED'}),
        ('AcmeCorp/acme-checkout', 'tempStagingS-2097', {'staging': 'MERGED'}),
        ('AcmeCorp/acme-payment', 'APP-2097', {'dev': 'MERGED', 'master': 'MERGED'}),
        ('AcmeCorp/acme-payment', 'tempStagingS-2097', {'staging': 'MERGED'})]
    assert [(g['repo'], g['branch']) for g in jira_api.jira_api_release_gaps(rows)] == [
        ('AcmeCorp/acme-checkout', 'tempStagingS-2097'),
        ('AcmeCorp/acme-payment', 'tempStagingS-2097')]


def test_release_gaps_keeps_only_unreleased_rows():
    row = lambda branch, **targets: {'repo': 'R/a', 'branch': branch,
                                     'targets': targets, 'open_prs': []}
    rows = [row('released', dev='MERGED', staging='MERGED', master='MERGED'),
            row('in-dev-only', dev='MERGED'),
            row('in-staging-open-master', staging='MERGED', master='OPEN'),
            row('declined-everywhere', dev='DECLINED', master='MERGED'),
            row('branch-only'),
            {'repo': 'R/a', 'branch': 'prod-pending',
             'targets': {'staging': 'MERGED', 'prod': 'OPEN'}, 'open_prs': []}]

    assert [r['branch'] for r in jira_api.jira_api_release_gaps(rows)] == \
           ['in-dev-only', 'in-staging-open-master', 'prod-pending']
    assert [r['branch'] for r in jira_api.jira_api_release_gaps(rows, base='prod',
                                                                from_=('staging',))] == \
           ['released', 'in-staging-open-master', 'prod-pending']


def test_branches_table_marks_foreign_repos_keeping_them_visible(monkeypatch):
    request, _ = _dev_api(prs=_CORE_1632_PRS)
    monkeypatch.setattr(jira_api, 'jira_api_request', request)
    rows = jira_api.jira_api_issue_branches('CORE2-1632', env=ENV)

    lines = jira_api.jira_api_branches_table(rows, owner='AcmeCorp',
                                            prefix='acme-').splitlines()

    assert lines[0].split() == ['repo', 'branch', 'dev', 'staging', 'master']
    assert lines[1].split() == ['acme-service-apm', 'feature/CORE-1632-acmepay-wallets',
                                'DECLINED', 'DECLINED', 'MERGED']
    assert lines[2].split() == ['ng-service-wallet*', 'OTHER-22538', 'MERGED', '—', 'MERGED']
    assert lines[3].split() == ['payment-gateway*', 'feature/CORE-1632-acmepay-wallets',
                                'MERGED', 'MERGED', 'MERGED']
    assert lines[5].startswith('* —')


def test_branches_table_owner_match_marks_nothing(monkeypatch):
    request, _ = _dev_api(prs=_CORE_1632_PRS)
    monkeypatch.setattr(jira_api, 'jira_api_request', request)
    rows = jira_api.jira_api_issue_branches('CORE2-1632', env=ENV)

    table = jira_api.jira_api_branches_table(rows, owner='AcmeCorp')

    assert '*' not in table
    assert 'acme-service-apm ' in table


def test_branches_table_puts_extra_targets_after_the_bases():
    rows = [{'repo': 'AcmeCorp/acme-x', 'branch': 'feature/y',
             'targets': {'prod': 'OPEN', 'master': 'MERGED', 'dev': 'MERGED'}, 'open_prs': []}]

    lines = jira_api.jira_api_branches_table(rows).splitlines()

    assert lines[0].split() == ['repo', 'branch', 'dev', 'staging', 'master', 'prod']
    assert lines[1].split() == ['acme-x', 'feature/y', 'MERGED', '—', 'MERGED', 'OPEN']


def test_branches_table_without_rows_says_nothing_found():
    assert jira_api.jira_api_branches_table([]) == 'no linked branches or PRs'


def test_cli_branches_prints_table_by_repos(monkeypatch, capsys):
    request, _ = _cas_2097_api()
    monkeypatch.setattr(jira_api, 'jira_api_request', request)
    monkeypatch.setattr(jira_api, 'jira_api_env', lambda root='.': ENV)
    monkeypatch.setattr(sys, 'argv', ['clacoto_tools.jira_.jira_api', 'branches', 'APP-2097',
                                      '--owner', 'AcmeCorp', '--prefix', 'acme-'])

    jira_api._jira_main()

    out = capsys.readouterr().out
    assert 'acme-checkout' in out and 'tempStagingS-2097' in out and '*' not in out


def test_cli_branches_gaps_lists_only_unreleased(monkeypatch, capsys):
    request, _ = _cas_2097_api()
    monkeypatch.setattr(jira_api, 'jira_api_request', request)
    monkeypatch.setattr(jira_api, 'jira_api_env', lambda root='.': ENV)
    monkeypatch.setattr(sys, 'argv', ['clacoto_tools.jira_.jira_api', 'branches', 'APP-2097', '--gaps'])

    jira_api._jira_main()

    out = capsys.readouterr().out
    assert out.count('tempStagingS-2097') == 2
    assert 'APP-2097' not in out


def test_issue_describe_embeds_attachments_as_media(monkeypatch):
    """A description `!name!` — a mediaSingle node with the attachment uuid, not text."""
    calls = []
    monkeypatch.setattr(jira_api, 'jira_api_attachments_media', lambda key, env=None: {'shot.png': 'uuid-1'})
    monkeypatch.setattr(jira_api, 'jira_api_request', lambda method, path, body=None, env=None, **kw: calls.append((method, path, body)))
    jira_api.jira_api_issue_describe('APP-1', 'Error below.\n\n!shot.png!', env=ENV)
    method, path, body = calls[0]
    assert (method, path) == ('PUT', 'rest/api/3/issue/APP-1')
    assert '"uuid-1"' in str(body).replace("'", '"') and '!shot.png!' not in str(body)


def test_issue_describe_fails_on_missing_attachment(monkeypatch):
    monkeypatch.setattr(jira_api, 'jira_api_attachments_media', lambda key, env=None: {})
    monkeypatch.setattr(jira_api, 'jira_api_request', lambda *a, **kw: pytest.fail('must not write'))
    with pytest.raises(RuntimeError, match='shot.png'):
        jira_api.jira_api_issue_describe('APP-1', '!shot.png!', env=ENV)


def test_issue_create_with_attach_describes_with_images(monkeypatch):
    order = []
    def request(method, path, body=None, env=None, **kw):
        order.append((method, path))
        return {'accountId': 'me'} if path.endswith('myself') else {'key': 'APP-9', 'id': '9'}
    monkeypatch.setattr(jira_api, 'jira_api_request', request)
    monkeypatch.setattr(jira_api, 'jira_api_attach', lambda key, paths, env=None: order.append(('attach', key)))
    monkeypatch.setattr(jira_api, 'jira_api_issue_describe', lambda key, text, env=None: order.append(('describe', key)))
    created = jira_api.jira_api_issue_create('ABC', 'S', 'text\n\n!a.png!', env=ENV, attach=['/tmp/a.png'])
    assert created['key'] == 'APP-9'
    assert order[-2:] == [('attach', 'APP-9'), ('describe', 'APP-9')]


def test_adf_text_reads_media_back_as_markup():
    """An image with alt → `!name!`: a read description is written back without losing images."""
    doc = jira_api.jira_api_text_adf('Before.\n\n!shot.png!\n\nAfter.', {'shot.png': 'uuid-1'})
    text = jira_api.jira_api_adf_text(doc)
    assert '!shot.png!' in text and 'Before.' in text and 'After.' in text
    again = jira_api.jira_api_text_adf(text, {'shot.png': 'uuid-1'})
    assert [n['type'] for n in again['content']] == [n['type'] for n in doc['content']]


def test_attach_sends_one_request_per_file(monkeypatch, tmp_path):
    """Several files in one body used to hang — every file goes by its own request."""
    files = []
    for name in ('a.png', 'b.png', 'c.png'):
        (tmp_path / name).write_bytes(b'x')
        files.append(str(tmp_path / name))
    calls = []
    def request(method, path, body=None, env=None, raw=None, headers=None, **kw):
        calls.append(raw.count(b'filename='))
        return [{'id': str(len(calls))}]
    monkeypatch.setattr(jira_api, 'jira_api_request', request)
    got = jira_api.jira_api_attach('APP-1', files, env=ENV)
    assert calls == [1, 1, 1] and [a['id'] for a in got] == ['1', '2', '3']


# ── issue text via the CLI ───────────────────────────────────────────────────────

ISSUE_TEXT = {'key': 'CORE2-1635', 'fields': {
    'summary': 'Payment fails', 'issuetype': {'name': 'Story'},
    'status': {'name': 'In Progress'}, 'assignee': {'displayName': 'Vanya'},
    'reporter': {'displayName': 'Olya'}, 'priority': {'name': 'High'},
    'created': '2026-11-28T09:00:00.000+0000', 'updated': '2026-11-30T10:00:00.000+0000',
    'description': {'content': [
        {'type': 'paragraph', 'content': [{'type': 'text', 'text': 'The gateway responds 502.'}]}]},
    'comment': {'comments': [
        {'author': {'displayName': 'QA Person'}, 'created': '2026-11-30T10:00:00.000+0000',
         'body': {'content': [
             {'type': 'paragraph', 'content': [{'type': 'text', 'text': 'Checked, it works.'}]}]}}]},
}}


def test_cli_issue_text_prints_task_as_text(monkeypatch, capsys):
    """CLI `issue-text KEY` — readable text: header, description, comments; the key — through the aliases."""
    monkeypatch.setattr(jira_api, 'jira_api_request', lambda *a, **kw: ISSUE_TEXT)
    monkeypatch.setattr(jira_api, 'jira_api_env', lambda root='.': ENV)
    monkeypatch.setattr(sys, 'argv', ['clacoto_tools.jira_.jira_api', 'issue-text', 'CORE-1635'])

    jira_api._jira_main()

    out = capsys.readouterr().out
    assert 'CORE2-1635' in out and '[Story]' in out and 'Payment fails' in out
    assert '## Description' in out and 'The gateway responds 502.' in out
    assert '## Comments (1)' in out and 'Checked, it works.' in out


def test_cli_underscore_variant_runs_as_dehyphenated(monkeypatch, capsys):
    """`issue_text` instead of `issue-text` — not a refusal: the `_` variant is accepted by itself."""
    monkeypatch.setattr(jira_api, 'jira_api_request', lambda *a, **kw: ISSUE_TEXT)
    monkeypatch.setattr(jira_api, 'jira_api_env', lambda root='.': ENV)
    monkeypatch.setattr(sys, 'argv', ['clacoto_tools.jira_.jira_api', 'issue_text', 'CORE-1635'])

    jira_api._jira_main()

    err = capsys.readouterr().err
    assert 'issue_text → issue-text' in err


def test_cli_wrong_subcommand_says_did_you_mean(monkeypatch, capsys):
    """A typo in a subcommand: refusal code 2 and the hint `did you mean: issue-text`."""
    monkeypatch.setattr(sys, 'argv', ['clacoto_tools.jira_.jira_api', 'issue_textx', 'CORE-1635'])

    with pytest.raises(SystemExit) as gone:
        jira_api._jira_main()

    assert gone.value.code == 2
    err = capsys.readouterr().err
    assert 'invalid choice' in err and 'did you mean: issue-text' in err
# ── move through intermediate statuses (APP-1761) ────────────────────────────────

STATUSES = ('Backlog', 'Ready for Dev', 'In Progress', 'Code Review',
            'Developer Verification', 'Ready for QA')
QA_SCREEN = {'customfield_10207': {'required': True, 'name': 'Deployment plan'},
             'customfield_10385': {'required': True, 'name': 'Migrations'},
             'timespent': {'required': True, 'name': 'Time Spent'}}
# schemas — as the live `rest/api/3/field` gives them (verified 2026-12-05 on APP-2175)
TEXTAREA = 'com.atlassian.jira.plugin.system.customfieldtypes:textarea'
FIELDS_META = [
    {'id': 'customfield_10207', 'name': 'Deployment plan',
     'schema': {'type': 'string', 'custom': TEXTAREA, 'customId': 10207}},
    {'id': 'customfield_10385', 'name': 'Migrations',
     'schema': {'type': 'string', 'custom': TEXTAREA, 'customId': 10385}},
    {'id': 'resolution', 'name': 'Resolution', 'schema': {'type': 'resolution', 'system': 'resolution'}},
    {'id': 'summary', 'name': 'Summary', 'schema': {'type': 'string', 'system': 'summary'}},
]


def test_resolve_fields_shapes_value_by_live_schema(monkeypatch):
    monkeypatch.setattr(jira_api, 'jira_api_request', lambda *a, **kw: FIELDS_META)
    meta = jira_api._jira_field_meta({})

    out = jira_api._jira_resolve_fields(
        {'Deployment plan': 'No', 'Migrations': 'No', 'Resolution': 'Done', 'Summary': 'x'}, meta)

    assert out['customfield_10207']['type'] == 'doc'
    assert out['customfield_10385']['type'] == 'doc'
    assert out['resolution'] == {'name': 'Done'}
    assert out['summary'] == 'x'
RESOLUTIONS = [{'id': '1', 'description': 'Done'}, {'id': '2', 'description': "Won't Fix"},
               {'id': '3', 'description': 'Cannot Reproduce'}]
PROJECT_STATUSES = {'ABC': {'10001': {'name': 'Workflow ABC (Task)',
                                      'statuses': [{'name': s} for s in STATUSES]}},
                    'CAS': {'10002': {'name': 'Workflow CAS (Bug)',
                                      'statuses': [{'name': s} for s in STATUSES]}}}


def test_issue_move_walks_forward_when_workflow_hidden(monkeypatch, capsys):
    """The workflow is unreadable — a greedy forward move: In Progress → Code Review →
    Developer Verification → Ready for QA; every step is printed, ADF fields wrapped,
    worklog once — on the step with a time field (the final)."""
    request, calls, state = _chain_api('In Progress', _CHAIN)
    monkeypatch.setattr(jira_api, 'jira_api_request', request)

    ok = jira_api.jira_api_issue_move('APP-1761', 'Ready for QA', env=ENV,
                                      fields={'Deployment plan': 'No', 'Migrations': 'No'},
                                      update={'worklog': [{'add': {'timeSpent': '4h'}}]})

    assert ok is True and state['cur'] == 'Ready for QA'
    posts = [c[2] for c in calls if c[0] == 'POST']
    assert [p['transition']['id'] for p in posts] == ['51', '61', '71']
    # the intermediate step screens are unknown — all given fields go to them (ADF-wrapped)
    assert posts[0]['fields']['customfield_10207'] == jira_api.jira_api_text_adf('No')
    assert all('update' not in p for p in posts[:-1])  # worklog — once, on the final
    assert posts[-1]['fields']['customfield_10385'] == jira_api.jira_api_text_adf('No')
    assert posts[-1]['update'] == {'worklog': [{'add': {'timeSpent': '4h'}}]}
    out = capsys.readouterr().out  # every step printed
    assert 'APP-1761: In Progress → Code Review · «Submit for Review»' in out
    assert 'APP-1761: Developer Verification → Ready for QA · «Send to QA»' in out


def test_issue_move_missing_required_fields_names_them(monkeypatch):
    """The final transition fields are missing — a RuntimeError with a list of «Name» (id) and where it stopped;
    intermediate steps made, there was no POST of the failed transition."""
    request, calls, state = _chain_api('In Progress', _CHAIN)
    monkeypatch.setattr(jira_api, 'jira_api_request', request)

    with pytest.raises(RuntimeError) as err:
        jira_api.jira_api_issue_move('APP-1761', 'Ready for QA', env=ENV)

    msg = str(err.value)
    assert '«Deployment plan» (customfield_10207)' in msg and '«Migrations» (customfield_10385)' in msg
    assert '«Time Spent» (timespent)' in msg and 'stopped at «Developer Verification»' in msg
    assert [c[2]['transition']['id'] for c in calls if c[0] == 'POST'] == ['51', '61']
    assert state['cur'] == 'Developer Verification'


def test_issue_move_checks_required_before_first_post(monkeypatch):
    """A direct transition requires fields — checked before any POST, the issue untouched."""
    request, calls, state = _chain_api('Developer Verification', _CHAIN)
    monkeypatch.setattr(jira_api, 'jira_api_request', request)

    with pytest.raises(RuntimeError) as err:
        jira_api.jira_api_issue_move('APP-1761', 'Ready for QA', env=ENV)

    assert '«Migrations» (customfield_10385)' in str(err.value)
    assert [c for c in calls if c[0] == 'POST'] == [] and state['cur'] == 'Developer Verification'


def test_issue_move_time_spent_counts_as_time_field(monkeypatch):
    """Time Spent is covered by a worklog record in update — screen fields are not required."""
    request, calls, state = _chain_api('Developer Verification', _CHAIN)
    monkeypatch.setattr(jira_api, 'jira_api_request', request)

    ok = jira_api.jira_api_issue_move('APP-1761', 'Ready for QA', env=ENV,
                                      fields={'customfield_10207': 'No', 'customfield_10385': 'No'},
                                      update={'worklog': [{'add': {'timeSpent': '4h'}}]})

    assert ok is True
    # fields given by id — names are not parsed, but the ADF wrapper still by field metadata
    assert [c[2]['transition']['id'] for c in calls if c[0] == 'POST'] == ['71']
    assert [c for c in calls if c[0] == 'POST'][-1][2]['fields']['customfield_10207'] \
        == jira_api.jira_api_text_adf('No')


def test_issue_move_true_when_already_in_target(monkeypatch):
    request, calls, _ = _chain_api('Ready for QA', _CHAIN)
    monkeypatch.setattr(jira_api, 'jira_api_request', request)

    assert jira_api.jira_api_issue_move('APP-1761', 'ready for qa', env=ENV) is True
    assert [c for c in calls if c[0] == 'POST'] == []


def test_issue_move_bfs_avoids_backward_shortcut(monkeypatch):
    """The shortest path lies through Backlog — BFS does not take it and goes forward;
    the workflow is read once, the issue is not moved by it."""
    workflow = _workflow([('In Progress', 'Backlog'), ('Backlog', 'Ready for QA'),
                          ('In Progress', 'Code Review'), ('Code Review', 'Developer Verification'),
                          ('Developer Verification', 'Ready for QA')])
    request, calls, state = _chain_api('In Progress', _CHAIN, workflow=workflow)
    monkeypatch.setattr(jira_api, 'jira_api_request', request)

    ok = jira_api.jira_api_issue_move('APP-1761', 'Ready for QA', env=ENV,
                                      fields={'Deployment plan': 'No', 'Migrations': 'No'},
                                      update={'worklog': [{'add': {'timeSpent': '4h'}}]})

    assert ok is True and state['cur'] == 'Ready for QA'
    assert [c for c in calls if c[1] == 'rest/api/3/workflow/search'].__len__() == 1
    assert [c[2]['transition']['id'] for c in calls if c[0] == 'POST'] == ['51', '61', '71']


def test_issue_move_false_when_only_backward_path(monkeypatch):
    """To the target only through Backlog — False, the issue untouched."""
    workflow = _workflow([('In Progress', 'Backlog'), ('Backlog', 'Ready for QA')])
    request, calls, state = _chain_api('In Progress', _CHAIN, workflow=workflow)
    monkeypatch.setattr(jira_api, 'jira_api_request', request)

    assert jira_api.jira_api_issue_move('APP-1761', 'Ready for QA', env=ENV) is False
    assert [c for c in calls if c[0] == 'POST'] == [] and state['cur'] == 'In Progress'


def test_issue_move_greedy_dead_end_says_where_it_stopped(monkeypatch):
    """No forward move from Code Review — a RuntimeError with the stop point and a list of paths."""
    chain = {'In Progress': [_t('51', 'Submit for Review', 'Code Review')],
             'Code Review': [_t('2', 'To Backlog', 'Backlog', 'new'),
                             _t('11', 'Ready for Dev', 'Ready for Dev', 'new')]}
    request, calls, state = _chain_api('In Progress', chain)
    monkeypatch.setattr(jira_api, 'jira_api_request', request)

    with pytest.raises(RuntimeError) as err:
        jira_api.jira_api_issue_move('APP-1761', 'Ready for QA', env=ENV)

    assert 'stopped at «Code Review»' in str(err.value)
    assert 'In Progress → Code Review' in str(err.value) and 'Backlog, Ready for Dev' in str(err.value)
    assert state['cur'] == 'Code Review'


def test_issue_move_false_when_status_not_in_workflow(monkeypatch):
    """The status is not in the workflow of this type — False, the issue untouched."""
    request, calls, state = _chain_api('In Progress', _CHAIN)
    monkeypatch.setattr(jira_api, 'jira_api_request', request)

    assert jira_api.jira_api_issue_move('APP-1761', "Won't Fix", env=ENV) is False
    assert [c for c in calls if c[0] == 'POST'] == [] and state['cur'] == 'In Progress'


# the Bug workflow from In Progress to Ready for QA — three steps, and on each its own screen its own
# required field: Request Code Review requires Resolution, Send to QA — Deployment plan,
# Migrations and Time Spent (the real CAS-2215 path)
CAS_CODE_SCREEN = {'resolution': {'required': True, 'name': 'Resolution'}}


def test_cas_move_walks_three_steps_with_per_step_fields(monkeypatch, capsys):
    """CAS-2215 (Bug, In Progress → Ready for QA): three steps — Request Code Review (on the screen
    Resolution, no value given — default «Done»), Approve Code (screen unknown — all fields),
    Send to QA (Deployment plan, Migrations, Time Spent); worklog — once, on the step with a time field."""
    workflow = _workflow([('In Progress', 'Code Review'), ('Code Review', 'Developer Verification'),
                          ('Developer Verification', 'Ready for QA'), ('In Progress', 'Backlog'),
                          ('Backlog', 'Ready for QA')])
    request, calls, state = _chain_api('In Progress', _CAS_CHAIN, workflow=workflow,
                                       project='CAS', itype='10002')
    monkeypatch.setattr(jira_api, 'jira_api_request', request)

    ok = jira_api.jira_api_issue_move('CAS-2215', 'Ready for QA', env=ENV,
                                      fields={'Deployment plan': 'No', 'Migrations': 'No'},
                                      update={'worklog': [{'add': {'timeSpent': '1h'}}]})

    assert ok is True and state['cur'] == 'Ready for QA'
    posts = [c[2] for c in calls if c[0] == 'POST']
    assert [p['transition']['id'] for p in posts] == ['31', '42', '51']
    # step 1: the screen requires only Resolution — the default goes to it, screen fields not visible
    assert posts[0]['fields'] == {'resolution': {'name': 'Done'}}
    assert 'update' not in posts[0]  # worklog — not here
    # step 2: the screen is unknown — all given fields go
    assert posts[1]['fields']['customfield_10207'] == jira_api.jira_api_text_adf('No')
    assert posts[1]['fields']['customfield_10385'] == jira_api.jira_api_text_adf('No')
    # step 3: the QA screen — a subset + worklog here and only here
    assert posts[2]['fields']['customfield_10207'] == jira_api.jira_api_text_adf('No')
    assert posts[2]['fields']['customfield_10385'] == jira_api.jira_api_text_adf('No')
    assert posts[2]['update'] == {'worklog': [{'add': {'timeSpent': '1h'}}]}
    out = capsys.readouterr().out  # every step printed, the Resolution default noted
    assert 'CAS-2215: In Progress → Code Review · «Request Code Review»' in out
    assert 'Resolution not given — «Done» taken' in out
    assert 'CAS-2215: Developer Verification → Ready for QA · «Send to QA»' in out


def test_cas_move_stops_before_any_post_when_later_step_missing_fields(monkeypatch):
    """Migrations and Time Spent not given — all steps checked before the first POST: a missing list
    by steps, the issue untouched (not a single transition half-made)."""
    workflow = _workflow([('In Progress', 'Code Review'), ('Code Review', 'Developer Verification'),
                          ('Developer Verification', 'Ready for QA')])
    request, calls, state = _chain_api('In Progress', _CAS_CHAIN, workflow=workflow,
                                       project='CAS', itype='10002')
    monkeypatch.setattr(jira_api, 'jira_api_request', request)

    with pytest.raises(RuntimeError) as err:
        jira_api.jira_api_issue_move('CAS-2215', 'Ready for QA', env=ENV,
                                     fields={'Deployment plan': 'No'})

    msg = str(err.value)
    assert 'step 3: Developer Verification → Ready for QA («Send to QA»)' in msg
    assert '«Migrations» (customfield_10385)' in msg and '«Time Spent» (timespent)' in msg
    assert [c for c in calls if c[0] == 'POST'] == [] and state['cur'] == 'In Progress'


def test_cli_move_sends_fields_and_time_spent(monkeypatch, capsys):
    """CLI move: field names → ids, ADF wrapper, worklog from --time-spent."""
    request, calls, state = _chain_api('In Progress', _CHAIN)
    monkeypatch.setattr(jira_api, 'jira_api_request', request)
    monkeypatch.setattr(jira_api, 'jira_api_env', lambda root='.': ENV)
    monkeypatch.setattr(sys, 'argv', ['clacoto_tools.jira_.jira_api', 'move', 'APP-1761', 'Ready for QA',
                                      '--field', 'Deployment plan=No', '--field', 'Migrations=No',
                                      '--time-spent', '4h'])

    jira_api._jira_main()

    out = capsys.readouterr().out
    assert 'APP-1761' in out and 'Ready for QA' in out and state['cur'] == 'Ready for QA'
    last = [c[2] for c in calls if c[0] == 'POST'][-1]
    assert last['fields']['customfield_10385'] == jira_api.jira_api_text_adf('No')
    assert last['update'] == {'worklog': [{'add': {'timeSpent': '4h'}}]}


def test_cli_move_reports_when_status_not_in_workflow(monkeypatch, capsys):
    request, calls, _ = _chain_api('In Progress', _CHAIN)
    monkeypatch.setattr(jira_api, 'jira_api_request', request)
    monkeypatch.setattr(jira_api, 'jira_api_env', lambda root='.': ENV)
    monkeypatch.setattr(sys, 'argv', ['clacoto_tools.jira_.jira_api', 'move', 'APP-1761', "Won't Fix"])

    with pytest.raises(SystemExit) as err:
        jira_api._jira_main()

    assert "Won't Fix" in str(err.value) and 'Code Review' in str(err.value)
    assert [c for c in calls if c[0] == 'POST'] == []


def test_cli_transitions_prints_status_and_targets(monkeypatch, capsys):
    """CLI `transitions KEY`: a header with the current status, then every transition `name → target`;
    the command only reads — the issue does not move."""
    request, calls, _ = _chain_api('In Progress', _CHAIN)
    monkeypatch.setattr(jira_api, 'jira_api_request', request)
    monkeypatch.setattr(jira_api, 'jira_api_env', lambda root='.': ENV)
    monkeypatch.setattr(sys, 'argv', ['clacoto_tools.jira_.jira_api', 'transitions', 'APP-1761'])

    jira_api._jira_main()

    out = capsys.readouterr().out
    assert 'APP-1761 · now in «In Progress»' in out
    for line in ('To Backlog → Backlog', 'Ready for Dev → Ready for Dev',
                 'Pause → Dev Paused', 'Submit for Review → Code Review'):
        assert line in out
    assert [c for c in calls if c[0] == 'POST'] == []


def test_cli_move_error_lists_reachable_when_path_blocked(monkeypatch, capsys):
    """The path to the target only through Backlog — move refuses with a list of currently available statuses."""
    workflow = _workflow([('In Progress', 'Backlog'), ('Backlog', 'Ready for QA')])
    request, calls, _ = _chain_api('In Progress', _CHAIN, workflow=workflow)
    monkeypatch.setattr(jira_api, 'jira_api_request', request)
    monkeypatch.setattr(jira_api, 'jira_api_env', lambda root='.': ENV)
    monkeypatch.setattr(sys, 'argv', ['clacoto_tools.jira_.jira_api', 'move', 'APP-1761', 'Ready for QA'])

    with pytest.raises(SystemExit) as err:
        jira_api._jira_main()

    msg = str(err.value)
    assert 'Ready for QA' in msg  # the target is named
    for reachable in ('Backlog', 'Ready for Dev', 'Dev Paused', 'Code Review'):
        assert reachable in msg
    assert [c for c in calls if c[0] == 'POST'] == []


# ── append paragraphs to a comment (a PDF link to the end of a comment with images) ──────

COMMENT_BODY = {'type': 'doc', 'version': 1, 'content': [
    {'type': 'paragraph', 'content': [{'type': 'text', 'text': 'Old body.'}]},
    {'type': 'mediaSingle', 'attrs': {'layout': 'center'}, 'content': [
        {'type': 'media', 'attrs': {'type': 'file', 'id': 'uuid-old',
                                    'collection': '', 'alt': 'shot.png'}}]}]}
PDF_URL = 'https://site.test/secure/filedata/1012/1/report.pdf?oauth_consumer_key=k'


def test_comment_append_puts_old_body_plus_pdf_link(monkeypatch):
    """The comment body stays node for node, after it — a paragraph with a link to the PDF content URL."""
    request, attach, calls = _comment_api(
        attached=[{'id': '1012', 'filename': 'report.pdf', 'content': PDF_URL}])
    monkeypatch.setattr(jira_api, 'jira_api_request', request)
    monkeypatch.setattr(jira_api, 'jira_api_attach', attach)

    got = jira_api.jira_api_comment_append('CORE-1635', '256359', 'Report: [^report.pdf]',
                                           paths=['/tmp/report.pdf'], env=ENV)

    assert got == {'id': '256359'}
    assert ('ATTACH', 'CORE2-1635', ('/tmp/report.pdf',)) in calls  # the key — through the aliases
    assert calls[1][:2] == ('GET', 'rest/api/3/issue/CORE2-1635/comment/256359')
    doc = _put_doc(calls)
    assert doc['content'][:2] == COMMENT_BODY['content']  # the old body untouched
    assert doc['content'][2:] == [{'type': 'paragraph', 'content': [
        {'type': 'text', 'text': 'Report: '},
        {'type': 'text', 'text': 'report.pdf',
         'marks': [{'type': 'link', 'attrs': {'href': PDF_URL}}]}]}]


def test_comment_append_without_paths_edits_body_in_place(monkeypatch):
    """Without files — only GET/PUT, an empty line in the text gives a second paragraph."""
    request, attach, calls = _comment_api()
    monkeypatch.setattr(jira_api, 'jira_api_request', request)
    monkeypatch.setattr(jira_api, 'jira_api_attach', attach)

    jira_api.jira_api_comment_append('APP-1', '7', 'One.\n\nTwo.', env=ENV)

    assert [c for c in calls if c[0] == 'ATTACH'] == []
    doc = _put_doc(calls)
    assert [n['type'] for n in doc['content']] == ['paragraph', 'mediaSingle',
                                                   'paragraph', 'paragraph']
    assert doc['content'][3]['content'][0]['text'] == 'Two.'


def test_comment_append_image_placeholder_uses_fresh_media(monkeypatch):
    """A `!name!` of the added text — an image from the file uploaded in this call."""
    request, attach, calls = _comment_api(
        attached=[{'id': '2001', 'filename': 'fix.png', 'content': 'https://site.test/c/2001'}])
    monkeypatch.setattr(jira_api, 'jira_api_request', request)
    monkeypatch.setattr(jira_api, 'jira_api_attach', attach)
    monkeypatch.setattr(jira_api, 'jira_api_media_id',
                        lambda att_id, env=None: f'uuid-{att_id}')

    jira_api.jira_api_comment_append('APP-1', '7', 'After the fix:\n\n!fix.png!',
                                     paths=['fix.png'], env=ENV)

    doc = _put_doc(calls)
    assert '!fix.png!' not in str(doc)
    assert doc['content'][-1]['content'][0]['attrs']['id'] == 'uuid-2001'


def test_comment_append_missing_placeholder_raises_before_publish(monkeypatch):
    """[^file] in the text, the file not attached — a RuntimeError, the issue not touched once."""
    request, attach, calls = _comment_api()
    monkeypatch.setattr(jira_api, 'jira_api_request', request)
    monkeypatch.setattr(jira_api, 'jira_api_attach',
                        lambda *a, **kw: pytest.fail(' attach does not go before the name check'))

    with pytest.raises(RuntimeError, match='gone.pdf'):
        jira_api.jira_api_comment_append('APP-1', '7', '[^gone.pdf]', paths=['other.pdf'], env=ENV)
    assert calls == []


def test_text_adf_file_placeholder_without_links_stays_text():
    """`[^file]` without links — literal text, not a broken link; with links — a link to the URL."""
    plain = jira_api.jira_api_text_adf('See [^report.pdf]')
    nodes = plain['content'][0]['content']
    assert ''.join(n['text'] for n in nodes) == 'See [^report.pdf]'
    assert all('marks' not in n for n in nodes)  # not a single link to nowhere

    doc = jira_api.jira_api_text_adf('See [^report.pdf]', links={'report.pdf': PDF_URL})
    assert doc['content'][0]['content'][1] == {'type': 'text', 'text': 'report.pdf',
                                               'marks': [{'type': 'link', 'attrs': {'href': PDF_URL}}]}


def test_text_adf_file_placeholder_keeps_mention_link_and_code():
    """The new alternative did not break the old: mention, [text](url), `code` and a bare URL — as they were."""
    line = '[~accountid:u-1|Vanya] [docs](https://site.test/d) `cmd` https://site.test/x'
    nodes = jira_api.jira_api_text_adf(line)['content'][0]['content']
    assert nodes[0] == {'type': 'mention', 'attrs': {'id': 'u-1', 'text': '@Vanya'}}
    assert nodes[2]['marks'][0]['attrs']['href'] == 'https://site.test/d'
    assert nodes[4]['marks'][0]['type'] == 'code'
    assert nodes[6]['marks'][0]['attrs']['href'] == 'https://site.test/x'


def test_cli_comment_append_uses_attach_and_puts(monkeypatch, capsys):
    """CLI `comment KEY TEXT --append ID --attach file`: the key — through the aliases, PUT to the id, id in the output."""
    request, attach, calls = _comment_api(
        attached=[{'id': '1012', 'filename': 'report.pdf', 'content': PDF_URL}])
    monkeypatch.setattr(jira_api, 'jira_api_request', request)
    monkeypatch.setattr(jira_api, 'jira_api_attach', attach)
    monkeypatch.setattr(jira_api, 'jira_api_env', lambda root='.': ENV)
    monkeypatch.setattr(sys, 'argv', ['clacoto_tools.jira_.jira_api', 'comment', 'CORE-1635',
                                      'Summary: [^report.pdf]', '--append', '256359',
                                      '--attach', '/tmp/report.pdf'])

    jira_api._jira_main()

    out = capsys.readouterr().out
    assert 'comment 256359' in out and 'CORE2-1635' in out
    assert _put_doc(calls)['content'][-1]['content'][1]['marks'][0]['attrs']['href'] == PDF_URL


def test_cli_comment_edit_and_append_are_exclusive(monkeypatch, capsys):
    """--edit and --append together — an argparse refusal (code 2), not a single request."""
    request, attach, calls = _comment_api()
    monkeypatch.setattr(jira_api, 'jira_api_request', request)
    monkeypatch.setattr(jira_api, 'jira_api_env', lambda root='.': ENV)
    monkeypatch.setattr(sys, 'argv', ['clacoto_tools.jira_.jira_api', 'comment', 'APP-1', 'text',
                                      '--edit', '1', '--append', '2'])

    with pytest.raises(SystemExit) as gone:
        jira_api._jira_main()

    assert gone.value.code == 2 and calls == []


def test_text_adf_markdown_table_becomes_adf_table():
    """`| a | b |` + `|---|---|` → table: a tableHeader header, cells with inline, the text around intact."""
    doc = jira_api.jira_api_text_adf('Summary:\n\n| Service | Tag |\n|---|:-:|\n| deposit | `v3.1.4` |\n| cts |\n\nEnd')
    kinds = [b['type'] for b in doc['content']]
    assert kinds == ['paragraph', 'table', 'paragraph']
    rows = doc['content'][1]['content']
    assert [c['type'] for c in rows[0]['content']] == ['tableHeader', 'tableHeader']
    assert rows[1]['content'][1]['content'][0]['content'][0]['marks'] == [{'type': 'code'}]
    assert len(rows[2]['content']) == 2                      # the short row padded with an empty cell


def test_text_adf_pipe_line_without_rule_stays_text():
    """A line with `|` without a header separator — a plain paragraph, not a table."""
    doc = jira_api.jira_api_text_adf('| not | a table |')
    assert doc['content'][0]['type'] == 'paragraph'


def _recorder(got):
    """A stand-in for `jira_api_request`: logs calls, on GET transitions gives `got`."""
    calls = []
    def request(method, path, body=None, env=None, **kw):
        calls.append((method, path, body))
        return got if method == 'GET' else None
    return request, calls


def _prod_api(pages, reporter=None, me=ME, user=None):
    """A stand-in for `jira_api_request`: history — `pages` {startAt: page}, issue — `reporter`,
    `myself` — `me`, `user` — `user`; any POST (comment) — id 777."""
    calls = []

    def request(method, path, body=None, params=None, env=None, **kw):
        calls.append((method, path, body))
        if path.endswith('/changelog'):
            return pages.get((params or {}).get('startAt', 0), {'values': [], 'isLast': True})
        if path == 'rest/api/3/myself':
            return me
        if path == 'rest/api/3/user':
            return user
        if method == 'POST':
            return {'id': '777'}
        return {'fields': {'reporter': reporter}}

    return request, calls


def _posted(calls):
    """The ADF body of the last POST (comment) — as the first paragraph."""
    return calls[-1][2]['body']['content'][0]


def _pr(repo, source, target, status, url=''):
    return {'repositoryName': repo, 'url': url, 'source': {'branch': source},
            'destination': {'branch': target}, 'status': status}


def _dev_api(prs=(), branches=(), summary=SUMMARY):
    """A stand-in for `jira_api_request`: issue id, summary — `summary`, detail by dataType:
    PRs — as given, branches — `(repo, name)` pairs (with their own `repository.name`, as in the API)."""
    calls = []

    def request(method, path, body=None, params=None, env=None, **kw):
        params = dict(params or {})
        calls.append((method, path, params))
        if path.startswith('rest/api/3/issue/'):
            return {'id': '10101'}
        if path.endswith('/issue/summary'):
            return summary
        if params.get('dataType') == 'pullrequest':
            return {'detail': [{'pullRequests': list(prs)}] if prs else []}
        return {'detail': [{'branches': [{'name': n, 'repository': {'name': repo}}
                                        for repo, n in branches]}]}

    return request, calls


def _cas_2097_api():
    """APP-2097: in every acme repo the branches `APP-2097` and `tempStagingS-2097` (this one — into staging)."""
    repos = ['AcmeCorp/acme-checkout', 'AcmeCorp/acme-payment']
    prs = [p for repo in repos for p in (
        _pr(repo, 'APP-2097', 'dev', 'MERGED'), _pr(repo, 'APP-2097', 'master', 'MERGED'),
        _pr(repo, 'tempStagingS-2097', 'staging', 'MERGED'))]
    branches = [b for repo in repos for b in ((repo, 'APP-2097'), (repo, 'tempStagingS-2097'))]
    return _dev_api(prs=prs, branches=branches)


def _t(tid, name, to, category='indeterminate', screen=None):
    t = {'id': tid, 'name': name, 'to': {'name': to, 'statusCategory': {'key': category}}}
    if screen:
        t['fields'] = screen
    return t


def _chain_api(start: str, chain: dict, workflow=None, project='ABC', itype='10001'):
    """A stand-in for `jira_api_request` for move: transitions depend on the current status (or on
    the `status` parameter — the walk is planned on it before the first POSTs), POST moves the issue
    model; workflow=None — `workflow/search` 403 (no scope)."""
    tid_to_to = {t['id']: t['to']['name'] for ts in chain.values() for t in ts}
    state, calls = {'cur': start}, []

    def request(method, path, body=None, params=None, env=None, **kw):
        calls.append((method, path, body))
        if path.endswith('/transitions'):
            if method == 'POST':
                state['cur'] = tid_to_to[body['transition']['id']]
                return None
            st = (params or {}).get('status') or state['cur']
            return {'transitions': [dict(t) for t in chain.get(st, [])]}
        if path.startswith('rest/api/3/issue/'):
            return {'fields': {'status': {'name': state['cur'],
                                          'statusCategory': {'key': 'indeterminate'}},
                               'project': {'key': project}, 'issuetype': {'id': itype}}}
        if path == 'rest/api/3/field':
            return FIELDS_META
        if path == 'rest/api/3/resolution':
            return RESOLUTIONS
        if path == 'rest/api/3/statuses':
            return PROJECT_STATUSES
        if path == 'rest/api/3/workflow/search':
            if workflow is None:
                raise RuntimeError('403 GET rest/api/3/workflow/search: no scope')
            return workflow
        raise AssertionError(f'unexpected request {method} {path}')

    return request, calls, state


def _workflow(from_to: list) -> dict:
    return {'workflows': [{
        'name': 'Workflow ABC (Task)', 'projectStatuses': [{'projectKey': 'ABC'}],
        'statuses': [{'id': str(i + 1), 'name': n} for i, n in enumerate(STATUSES)],
        'transitions': [{'type': 'transition', 'name': 't', 'from': [f], 'to': [t]}
                        for f, t in from_to]}]}


def _comment_api(comment=COMMENT_BODY, attached=(), updated=None):
    """A stand-in for `jira_api_request`: GET comment — `comment`, PUT — `updated`; attachments —
    `attached` gives the replaced `jira_api_attach` (without multipart and files)."""
    calls = []

    def request(method, path, body=None, env=None, **kw):
        calls.append((method, path, body))
        if method == 'GET':
            return {'id': '256359', 'body': comment}
        return updated if updated is not None else {'id': '256359'}

    def attach(key, paths, env=None):
        calls.append(('ATTACH', key, tuple(paths)))
        return list(attached)

    return request, attach, calls


def _put_doc(calls):
    """The ADF document of the last PUT."""
    return [c for c in calls if c[0] == 'PUT'][-1][2]['body']


# CORE2-1632, verified live 2026-12-02.
_CORE_1632_PRS = [
    _pr('AcmeCorp/payment-gateway', 'feature/CORE-1632-acmepay-wallets', 'dev', 'MERGED'),
    _pr('AcmeCorp/payment-gateway', 'feature/CORE-1632-acmepay-wallets', 'staging', 'MERGED'),
    _pr('AcmeCorp/payment-gateway', 'feature/CORE-1632-acmepay-wallets', 'master', 'MERGED'),
    # acme-service-apm: into dev/staging via service branches (direct PRs — DECLINED),
    # into master — straight from the issue branch
    _pr('AcmeCorp/acme-service-apm', 'feature/CORE-1632-acmepay-wallets', 'master', 'MERGED'),
    _pr('AcmeCorp/acme-service-apm', 'feature/CORE-1632-acmepay-wallets-dev', 'dev', 'DECLINED'),
    _pr('AcmeCorp/acme-service-apm', 'feature/CORE-1632-acmepay-wallets-staging', 'staging',
        'DECLINED'),
    _pr('AcmeCorp/ng-service-wallet', 'OTHER-22538', 'dev', 'MERGED'),
    _pr('AcmeCorp/ng-service-wallet', 'OTHER-22538', 'master', 'MERGED'),  # another team's repo
]


# the Task workflow has no direct In Progress → Ready for QA — only through Code
# Review and Developer Verification; back transitions exist but do not lead to the target
_CHAIN = {
    'In Progress': [_t('2', 'To Backlog', 'Backlog', 'new'),
                    _t('11', 'Ready for Dev', 'Ready for Dev', 'new'),
                    _t('31', 'Pause', 'Dev Paused'),
                    _t('51', 'Submit for Review', 'Code Review')],
    'Code Review': [_t('2', 'To Backlog', 'Backlog', 'new'),
                    _t('11', 'Ready for Dev', 'Ready for Dev', 'new'),
                    _t('62', 'Request Changes', 'In Progress'),
                    _t('61', 'Approve Code', 'Developer Verification')],
    'Developer Verification': [_t('71', 'Send to QA', 'Ready for QA', screen=QA_SCREEN),
                               _t('72', 'Reject', 'Code Review')],
    'Ready for QA': [_t('81', 'QA Fail', 'In Progress')],
}


_CAS_CHAIN = {
    'In Progress': [_t('21', 'To Backlog', 'Backlog', 'new'),
                    _t('22', 'Ready for Dev', 'Ready for Dev', 'new'),
                    _t('31', 'Request Code Review', 'Code Review', screen=CAS_CODE_SCREEN)],
    'Code Review': [_t('21', 'To Backlog', 'Backlog', 'new'),
                    _t('41', 'Request Changes', 'In Progress'),
                    _t('42', 'Approve Code', 'Developer Verification')],
    'Developer Verification': [_t('51', 'Send to QA', 'Ready for QA', screen=QA_SCREEN),
                               _t('52', 'Reject', 'Code Review')],
    'Ready for QA': [_t('61', 'QA Fail', 'In Progress'), _t('62', 'Verify', 'QA Verified', 'done')],
}
