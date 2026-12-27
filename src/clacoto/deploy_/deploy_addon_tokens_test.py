"""Checks for add-on token reconciliation in the release switch."""
import os
import stat

from clacoto.deploy_.deploy_addon_tokens import (deploy_addon_tokens_apply,
                                                 deploy_addon_tokens_sync)
from clacoto.job_.job_store import job_store_records, job_store_update
from clacoto.token_.token_issue import token_issue_list
from clacoto.token_.token_store import token_store_read


def test_deploy_addon_tokens_apply_issues_add_on_files_and_drops_removed(tmp_path):
    """The apply step writes each add-on's token file and removes a dropped add-on's file."""
    store = tmp_path / 'state' / 'tokens.json'
    state_home = tmp_path / 'state'
    got = deploy_addon_tokens_apply(['b', 'a', 'a'], state_home=str(state_home), path=str(store))
    assert got['ok'] is True and got['issued'] == ['a', 'b', 'clacoto']
    assert (state_home / 'a' / 'token').is_file() and (state_home / 'b' / 'token').is_file()
    assert 'a' in token_store_read(store) and 'b' in token_store_read(store)
    jobs = tmp_path / 'state' / 'jobs.json'

    def register(records):
        for owner in ('a', 'b', 'person'):
            records[owner] = {'j': {
                'name': 'j', 'owner': owner, 'title': 'J', 'command': ['/bin/true'],
                'schedule': '', 'timeout': 60, 'created': 1.0, 'updated': 1.0, 'next_due': None,
                'runs': [], 'failing': False, 'last_failure': '', 'last_start': None,
                'last_status': '', 'running': False}}
        return True, True

    job_store_update(register, str(jobs))
    gone = deploy_addon_tokens_apply(['a'], state_home=str(state_home), path=str(store),
                                     jobs_path=str(jobs))
    assert sorted(job_store_records(str(jobs))) == ['a', 'person']
    assert gone['dropped'] == ['b'] and not (state_home / 'b' / 'token').exists()
    assert [row['name'] for row in token_issue_list(path=str(store))] == ['a', 'clacoto']
    assert (state_home / 'clacoto' / 'token').is_file()


def test_deploy_addon_tokens_sync_discovers_addons_from_the_target_interpreter(tmp_path):
    """A target interpreter printing add-on ids gets their token files; failure is ok false."""
    store = tmp_path / 'state' / 'tokens.json'
    state_home = tmp_path / 'state'
    fake = tmp_path / 'fake-python'
    fake.write_text("#!/bin/sh\nprintf '%s\\n' '[\"addon-a\",\"addon-b\"]'\n", encoding='utf-8')
    os.chmod(fake, stat.S_IRWXU)
    got = deploy_addon_tokens_sync(str(fake), timeout=5.0, state_home=str(state_home),
                                   path=str(store))
    assert got['ok'] is True and got['issued'] == ['addon-a', 'addon-b', 'clacoto']
    assert (state_home / 'addon-a' / 'token').is_file()
    broken = tmp_path / 'broken-python'
    broken.write_text("#!/bin/sh\nexit 3\n", encoding='utf-8')
    os.chmod(broken, stat.S_IRWXU)
    failed = deploy_addon_tokens_sync(str(broken), timeout=5.0, state_home=str(state_home),
                                      path=str(store))
    assert failed['ok'] is False and 'add-on discovery failed' in failed['error']
    missing = deploy_addon_tokens_sync(str(tmp_path / 'nothing'), state_home=str(state_home),
                                       path=str(store))
    assert missing['ok'] is False and 'missing' in missing['error']
