"""`php_worktree_test`: docker is mounted as a stand-in, the git copy is real."""
import json
import os
import subprocess

import clacoto_tools.php_.php_worktree as php


def test_service_pick_prefers_code_mount(tmp_path, monkeypatch):
    """A build-only service gives the image name from the project, and its network rides along on the run."""
    repo = _repo(tmp_path)
    tree = _worktree(repo, tmp_path)
    calls, _ = _fake_docker(monkeypatch, _config(repo), [('OK (3 tests, 5 assertions)\n', 0)])
    result = php.php_worktree_test(str(repo), str(tree), 'phpunit')
    run = next(a for a in calls if a[:2] == ['docker', 'run'] and ':/sweep' not in ' '.join(a))
    assert 'shop-php-fpm' in run                       # a build-only image: the project name + the service
    assert run[run.index('--network') + 1] == 'shop_net'
    assert result['ok'] and result['passed'] == 3


def test_mounts_filter_and_env_not_in_argv(tmp_path, monkeypatch):
    """The code comes from the copy, gitignored files ride as a stage, and secrets stay out of argv."""
    repo = _repo(tmp_path)
    tree = _worktree(repo, tmp_path)
    calls, envs = _fake_docker(monkeypatch, _config(repo), [('OK (1 tests, 1 assertions)\n', 0)])
    php.php_worktree_test(str(repo), str(tree), 'phpunit', filt='AcmePay')
    run = next(a for a in calls if a[:2] == ['docker', 'run'] and ':/sweep' not in ' '.join(a))
    assert f'{tree}:/usr/src/app' in run                             # the code comes from the copy
    assert f'{repo}/vendor:/usr/src/app/vendor:ro' in run            # the gitignored directory comes ro from the main one
    assert any(one.endswith(':/php-stage:ro') for one in run)        # the gitignored files come as staging
    assert any(one.startswith('cp -f /php-stage/.env') for one in run)
    assert f'{repo}/.env' not in ' '.join(run)                      # not as a bind file inside the copy
    assert '--env-file' in run and 'DATABASE_PASSWORD=secret' in envs[0]
    assert not any('secret' in part for part in run)                 # secrets do not go in the command line
    assert run[run.index('--filter') + 1] == 'AcmePay'
    assert 'bin/phpunit' in run                                      # the bin from the main checkout if the copy lacks it


def test_phpunit_digest_failures_and_sweep(tmp_path, monkeypatch):
    """A failing phpunit run is digested with its failure lines, and the artifact sweep runs as the caller."""
    repo = _repo(tmp_path)
    tree = _worktree(repo, tmp_path)
    out = ('Tests: 7, Assertions: 20, Errors: 0, Failures: 1\n'
           "1) App\\Test\\AcmePayTest::test_wallet\nsome trace\n")
    calls, _ = _fake_docker(monkeypatch, _config(repo), [(out, 1)])
    result = php.php_worktree_test(str(repo), str(tree), 'phpunit', filt='AcmePay')
    assert (result['code'], result['ok'], result['failed'], result['passed']) == (1, False, 1, 6)
    assert result['failures'] == ["App\\Test\\AcmePayTest::test_wallet"]
    assert 'Tests: 7' in result['digest'] and 'AcmePay' in result['digest']
    sweep = next(a for a in calls if a[:2] == ['docker', 'run'] and ':/sweep' in ' '.join(a))
    assert '-v' in sweep and f'{tree}:/sweep' in sweep
    shell = sweep[sweep.index('sh') + 2]
    assert '/sweep/var' in shell and '.phpcs-cache' in shell and f'-user {os.getuid()}' in shell
    assert ['docker', 'rm', '-f'] == [x for x in calls if x[:3] == ['docker', 'rm', '-f']][0][:3]


def test_phpcs_delta_against_base(tmp_path, monkeypatch):
    """Only changed files are linted, a rename is tracked by its old path, and the count is a delta against the base."""
    repo = _repo(tmp_path)
    tree = _worktree(repo, tmp_path)
    _write(tree / 'a.php', "<?php\n// changed\n")
    _write(tree / 'b.php', "<?php\n// new\n")
    _git(tree, 'mv', 'c.php', 'd.php')
    _commit(tree)
    header = '"FILE","LINE","COLUMN","TYPE","MESSAGE","SOURCE"\n'
    now = header + '"/usr/src/app/a.php","10","1","ERROR","nope","S.E"\n' \
                   '"/usr/src/app/b.php","3","1","WARNING","tab","S.W"\n'
    base = header + '"/php-base/a.php","10","1","ERROR","nope","S.E"\n'
    calls, _ = _fake_docker(monkeypatch, _config(repo), [(now, 1), (base, 1)])
    result = php.php_worktree_test(str(repo), str(tree), 'phpcs')
    run = next(a for a in calls if a[:2] == ['docker', 'run'] and ':/sweep' not in ' '.join(a) and '/php-base' not in ' '.join(a))
    assert {'a.php', 'b.php', 'd.php'} <= set(run[-3:])              # we run over the changed ones
    assert '--standard=ruleset.xml' in run
    back = [a for a in calls if a[:2] == ['docker', 'run'] and '/php-base/c.php' in ' '.join(a)]
    assert back and '/php-base/a.php' in back[0]                     # a renamed file by its old path in the base
    assert result['failed'] == 1                                     # errors, not warnings
    assert '2 findings' in result['digest'] and 'delta against the base +1 (was 1)' in result['digest']


def test_phpcs_parses_real_csv_rows_and_delta():
    """The shapes the journal really holds: bare numbers, lowercase Type, a quoted Message with a comma."""
    header = 'File,Line,Column,Type,Message,Source,Severity,Fixable\n'
    now = ('WARNING: The  standard uses 1 deprecated sniff\n' + header +
           '"processors/Nuvei/Api/Response/ApiResponseManager.php",24,13,error,'
           '"Expected 0 spaces after opening bracket; newline found",'
           'PSR2.ControlStructures.ControlStructureSpacing.SpacingAfterOpenBrace,5,1\n'
           '"processors/Nuvei/Api/Response/ApiResponseManager.php",42,17,error,'
           '"Expected 1 space after cast statement; 0 found",Generic.Formatting.SpaceAfterCast.NoSpace,5,1\n'
           '"processors/Nuvei/PaymentNotificationProcessor.php",42,17,warning,'
           '"Expected 1 space after operator; 2 found, nope",Generic.Formatting.SpaceAfterOperator,5,0\n'
           'Xdebug: [Step Debug] Could not connect to debugging client.\n')
    base = header + '"php-base/processors/Nuvei/Api/Response/ApiResponseManager.php",22,13,error,' \
                    '"Expected 0 spaces after opening bracket; newline found",' \
                    'PSR2.ControlStructures.ControlStructureSpacing.SpacingAfterOpenBrace,5,1\n'
    result = php._php_digest('phpcs', now + '=== base run ===\n' + base, 1)
    assert result['failed'] == 2                                     # errors; warnings are counted apart
    assert 'phpcs: 3 findings (2 errors, 1 warnings)' in result['digest']
    assert 'delta against the base +2 (was 1)' in result['digest']
    assert result['failures'][2] == ('processors/Nuvei/PaymentNotificationProcessor.php: '
                                     'Expected 1 space after operator; 2 found, nope')


def test_phpcs_unparsable_report_says_unparsed_not_zero():
    """A fatal crash instead of CSV is reported as unparsed, not as a clean zero."""
    out = 'PHP Fatal error:  Uncaught Exception: memory exhausted in ' \
          'vendor/squizlabs/php_codesniffer/CodeSniffer/Runner.php\n'
    result = php._php_digest('phpcs', out, 255)
    assert 'unparsed' in result['digest'] and not result['ok'] and result['failed'] == 0


def test_phpcs_clean_run_reads_zero_not_unparsed():
    """A header-only CSV is a clean run with zero findings, not an unparsed one."""
    result = php._php_digest('phpcs', 'File,Line,Column,Type,Message,Source,Severity,Fixable\n', 0)
    assert result['ok'] and 'phpcs: 0 findings (0 errors, 0 warnings)' in result['digest']


def test_phpcs_skips_when_nothing_changed(tmp_path, monkeypatch):
    """A copy without changes skips the lint run entirely."""
    repo = _repo(tmp_path)
    tree = _worktree(repo, tmp_path)
    calls, _ = _fake_docker(monkeypatch, _config(repo))
    result = php.php_worktree_test(str(repo), str(tree), 'phpcs')
    assert result['ok'] and result['code'] == 0 and 'nothing to run' in result['digest']
    assert [a for a in calls if a[:2] == ['docker', 'run'] and ':/sweep' not in ' '.join(a)] == []   # there was no run


def test_behat_name_path_and_digest(tmp_path, monkeypatch):
    """Behat gets its own --name and path, and the failed scenario is digested."""
    repo = _repo(tmp_path)
    tree = _worktree(repo, tmp_path)
    out = ('--- Failed scenarios:\n\n    behat/features/acmepay/w.feature:12\n\n'
           '2 scenarios (1 passed, 1 failed)\n')
    calls, _ = _fake_docker(monkeypatch, _config(repo), [(out, 1)])
    result = php.php_worktree_test(str(repo), str(tree), 'behat',
                                           filt='Wallet', path='behat/features/acmepay')
    run = next(a for a in calls if a[:2] == ['docker', 'run'] and ':/sweep' not in ' '.join(a))
    assert run[-1] == 'behat/features/acmepay'
    assert run[run.index('--name', run.index('--name') + 1) + 1] == 'Wallet'   # the second one is behat's
    assert result['failed'] == 1 and result['failures'] == ['behat/features/acmepay/w.feature:12']
    assert 'behat: 2 scenarios (1 passed, 1 failed)' in result['digest']


def test_empty_config_file_is_restaged(tmp_path, monkeypatch):
    """An empty behat.yml left by a past run is not "the file exists" and is staged again."""
    repo = _repo(tmp_path)
    tree = _worktree(repo, tmp_path)
    _write(tree / 'behat.yml', '')                                 # the "mount point" of a past run
    calls, _ = _fake_docker(monkeypatch, _config(repo), [('2 scenarios (2 passed)\n', 0)])
    php.php_worktree_test(str(repo), str(tree), 'behat')
    run = next(a for a in calls if a[:2] == ['docker', 'run'] and ':/sweep' not in ' '.join(a))
    assert any('cp -f /php-stage/behat.yml' in one for one in run)   # an empty file is not "the file exists"


def test_without_php_service_is_error(tmp_path, monkeypatch):
    """A compose without any php service raises a ValueError naming the services found."""
    repo = _repo(tmp_path)
    tree = _worktree(repo, tmp_path)
    config = _config(repo)
    config['services'] = {'nginx': {'image': 'nginx'}}
    _fake_docker(monkeypatch, config)
    try:
        php.php_worktree_test(str(repo), str(tree), 'phpunit')
        assert False, 'it does not pass silently'
    except ValueError as err:
        assert 'nginx' in str(err)


def test_positional_copy_runs_against_main_checkout(tmp_path, monkeypatch):
    """`test <copy> --suite …` without `--worktree`: the compose project, the image and vendor come from the main checkout."""
    repo = _repo(tmp_path)
    tree = _worktree(repo, tmp_path)
    calls, envs = _fake_docker(monkeypatch, _config(repo), [('OK (4 tests, 20 assertions)\n', 0)])
    result = php.php_worktree_test(str(tree), '', 'phpunit', 'PaymentRedirectUriFactory')
    config = next(a for a in calls if a[:2] == ['docker', 'compose'])
    assert config[-2:] == ['--cwd', str(repo)]          # not the copy folder: that is where `<copy>-php-fpm` comes from
    run = next(a for a in calls if a[:2] == ['docker', 'run'] and ':/sweep' not in ' '.join(a))
    assert 'shop-php-fpm' in run                       # the image of the main image
    assert f'{tree}:/usr/src/app' in run               # the code comes from the copy
    assert f'{repo}/vendor:/usr/src/app/vendor:ro' in run
    assert 'APP_ENV=test' in envs[0]                   # the test database, as in the manually verified command
    assert result['passed'] == 4 and 'OK' in result['digest'] and result['ok']


def test_phpunit_and_behat_summaries_parse(tmp_path, monkeypatch):
    """The PHPUnit OK line and the behat scenario line are both digested with counts."""
    repo = _repo(tmp_path)
    tree = _worktree(repo, tmp_path)
    _fake_docker(monkeypatch, _config(repo), [('OK (4 tests, 20 assertions)\n', 0)])
    result = php.php_worktree_test(str(repo), str(tree), 'phpunit')
    assert result['ok'] and result['passed'] == 4 and result['failed'] == 0
    assert 'OK, 4' in result['digest']
    _fake_docker(monkeypatch, _config(repo), [('7 scenarios (7 passed)\n', 0)])
    result = php.php_worktree_test(str(repo), str(tree), 'behat', path='features/x.feature')
    assert result['ok'] and result['passed'] == 7 and '7 passed' in result['digest']


def test_phpunit_filter_without_tests_is_not_unparsed(tmp_path, monkeypatch):
    """A filter matching no test says so, and is not reported as a parse failure."""
    repo = _repo(tmp_path)
    tree = _worktree(repo, tmp_path)
    _fake_docker(monkeypatch, _config(repo), [('No tests executed!\n', 17)])
    result = php.php_worktree_test(str(repo), str(tree), 'phpunit', 'PaymentRedirectUriFactory')
    assert 'no test matched the filter' in result['digest'] and 'not parsed' not in result['digest']
    assert not result['ok'] and result['code'] == 17


def test_php_up_raises_stack_of_main(tmp_path, monkeypatch):
    """A positional copy raises the main checkout's compose stack."""
    repo = _repo(tmp_path)
    tree = _worktree(repo, tmp_path)
    calls, _ = _fake_docker(monkeypatch, _config(repo))
    note = php.php_worktree_up(str(tree))      # a positional copy: the stack is the main checkout's
    up = next(a for a in calls if a[:2] == ['docker', 'compose'] and 'up' in a)
    assert '-d' in up and up[-2:] == ['--cwd', str(repo)]
    assert 'is raised' in note


def test_php_up_without_php_service_is_error(tmp_path, monkeypatch):
    """php_worktree_up over a compose without a php service raises a ValueError naming it."""
    repo = _repo(tmp_path)
    tree = _worktree(repo, tmp_path)
    config = _config(repo)
    config['services'] = {'nginx': {'image': 'nginx'}}
    _fake_docker(monkeypatch, config)
    try:
        php.php_worktree_up(str(tree))
        assert False, 'it does not pass silently'
    except ValueError as err:
        assert 'nginx' in str(err)


def _git(cwd, *args):
    return subprocess.run(['git', '-C', str(cwd), *args], check=True, capture_output=True, text=True).stdout


def _commit(cwd, *paths):
    _git(cwd, '-c', 'user.name=t', '-c', 'user.email=t@t', 'add', '-A', *paths)
    _git(cwd, '-c', 'user.name=t', '-c', 'user.email=t@t', 'commit', '-q', '-m', 'edit')


def _write(way, text):
    way.parent.mkdir(parents=True, exist_ok=True)
    way.write_text(text, encoding='utf-8')


def _repo(tmp_path):
    """The main checkout: master with a.php/c.php and gitignored `vendor/`, `.env`, `bin/phpunit`."""
    repo = tmp_path / 'app'
    _write(repo / '.gitignore', "/vendor\n/.env\n/behat.yml\n/bin/.phpunit\n")
    _write(repo / 'a.php', "<?php\n// base\n")
    _write(repo / 'c.php', "<?php\n// base\n")
    _write(repo / 'bin' / 'phpunit', "#!/bin/sh\necho phpunit\n")
    (repo / 'bin' / 'phpunit').chmod(0o755)
    _write(repo / 'ruleset.xml', '<ruleset/>\n')
    for one in ('behat', 'phpcs', 'psalm'):
        _write(repo / 'vendor' / 'bin' / one, "#!/bin/sh\necho %s\n" % one)
    _write(repo / 'vendor' / 'autoload.php', "<?php\n")
    _write(repo / '.env', "SECRET=never-in-argv\n")
    _write(repo / 'behat.yml', "default:\n    suites: ~\n")
    _git(repo, 'init', '-q', '-b', 'master')
    _git(repo, 'remote', 'add', 'origin', str(tmp_path / 'origin.git'))   # the link empties, the bases are local
    _commit(repo)
    return repo


def _worktree(repo, tmp_path, name='wt', branch='feature'):
    tree = tmp_path / name
    _git(repo, 'branch', branch)
    _git(repo, 'worktree', 'add', '-q', '--detach', str(tree), branch)
    return tree


def _config(repo):
    return {
        'name': 'Shop',
        'services': {
            'phpmyadmin': {'image': 'phpmyadmin:latest'},
            'mysql': {'image': 'mysql:8', 'networks': {'shop_net': None}},
            'php-fpm': {'build': {'context': '.'},
                        'volumes': [{'type': 'bind', 'source': str(repo), 'target': '/usr/src/app'}],
                        'networks': {'shop_net': None},
                        'environment': {'DATABASE_HOST': 'mysql', 'DATABASE_PASSWORD': 'secret'}},
        },
        'networks': {'shop_net': {'name': 'shop_net', 'external': True}},
    }


def _fake_docker(monkeypatch, config, outputs=()):
    """All of `docker` is a stand-in (the calls in `calls`, the env file texts in `envs`); `git` is real.

    The recorded compose calls carry a `--cwd <directory>` tail — what the compose project is,
    not only what it returned: the image name and the networks grow from there.
    """
    calls, envs, real = [], [], subprocess.run

    def run(argv, *args, **kwargs):
        argv = [str(one) for one in argv]
        if argv[0] != 'docker':
            return real(argv, *args, **kwargs)
        if argv[1:2] == ['compose'] and kwargs.get('cwd'):
            argv += ['--cwd', kwargs['cwd']]
        calls.append(argv)
        if '--env-file' in argv:
            envs.append(open(argv[argv.index('--env-file') + 1], encoding='utf-8').read())
        if argv[1:2] == ['compose']:
            return subprocess.CompletedProcess(argv, 0, json.dumps(config), '')
        if ':/sweep' in ' '.join(argv):                    # the artifact sweep
            return subprocess.CompletedProcess(argv, 0, '', '')
        text, rc = outputs.pop(0) if outputs else ('', 0)
        return subprocess.CompletedProcess(argv, rc, text, '')

    monkeypatch.setattr(php.subprocess, 'run', run)
    return calls, envs