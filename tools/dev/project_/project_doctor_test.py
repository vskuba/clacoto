"""`project_doctor_test`: running the checks, the `--only` filter, the factories and loading the declaration.

The checks use no network: the host factory is tested for construction only (name/group), the live
probes are fake lambdas and the file factory on tmp paths. The project is a stand-in — a temporary
root, a `.env` with keys of an imaginary shop.
"""
import sys

import pytest

from project_.project_doctor import (DoctorCheck, _main, project_doctor_command,
                                     project_doctor_file, project_doctor_generic,
                                     project_doctor_host, project_doctor_key,
                                     project_doctor_load, project_doctor_rc,
                                     project_doctor_run, project_doctor_text)
from project_.project_env import EnvRegistry

ENV = EnvRegistry(envs=('dev', 'stage', 'prod'), key_prefix='SHOP',
                  hosts={'api': '{env}api.shop.example', 'db': '{env}db.shop.example'},
                  databases={'orders': 'orders'})


def check(name, ok=True, detail='', hint='', group=''):
    return DoctorCheck(name=name, run=lambda: (ok, detail), hint=hint, group=group)


# --------------------------------------------------------------- the run

def test_run_reports_ok_fail_and_exception():
    boom = DoctorCheck(name='boom', run=lambda: (_ for _ in ()).throw(RuntimeError('no connection')))
    rows = project_doctor_run([check('alive'), check('dead', ok=False, detail='refused'), boom])
    assert [(r['name'], r['ok']) for r in rows] == [('alive', True), ('dead', False), ('boom', False)]
    assert 'RuntimeError' in rows[2]['detail'] and 'no connection' in rows[2]['detail']


def test_run_only_filters_name_and_group_caselessly():
    rows = project_doctor_run([check('db orders', group='stage'), check('api', group='dev')],
                              only='STAGE')
    assert [r['name'] for r in rows] == ['db orders']


def test_text_marks_hints_and_summary():
    rows = project_doctor_run([check('key', detail='the value is there', group='dev'),
                               check('db', ok=False, detail='no answer', hint='tunnel?', group='dev')])
    text = project_doctor_text(rows)
    assert '✅ key — the value is there' in text
    assert '❌ db — no answer' in text and '↳ tunnel?' in text
    assert text.endswith('summary: 1 ok, 1 fail')
    # the hint of a live check does not flash by
    assert text.count('↳') == 1


def test_rc_flags_any_fail():
    assert project_doctor_rc(project_doctor_run([check('a')])) == 0
    assert project_doctor_rc(project_doctor_run([check('a'), check('b', ok=False)])) == 1
    assert project_doctor_rc([]) == 0


# --------------------------------------------------------------- the factories

def test_file_factory_sees_presence(tmp_path):
    good = tmp_path / 'conf.yaml'
    good.write_text('x: 1\n', encoding='utf-8')
    assert project_doctor_file('conf', str(good)).run()[0] is True
    missing = project_doctor_file(path=str(tmp_path / 'nope.yaml'))
    ok, detail = missing.run()
    assert ok is False and 'nope.yaml' in detail


def test_command_factory_uses_path():
    assert project_doctor_command(sys.executable, sys.executable).run()[0] is True
    ok, detail = project_doctor_command('definitely-not-a-tool-zx').run()
    assert ok is False and 'PATH' in detail


def test_key_factory_reads_env_file(tmp_path):
    (tmp_path / '.env').write_text('SHOP_STAGE_MYSQL_USER=user\n', encoding='utf-8')
    ok, _ = project_doctor_key(ENV, 'stage', 'mysql_user', root=str(tmp_path)).run()
    assert ok is True
    ok, detail = project_doctor_key(ENV, 'stage', 'mysql_password', root=str(tmp_path)).run()
    assert ok is False and 'SHOP_STAGE_MYSQL_PASSWORD' in detail
    assert 'user' not in detail                     # the value is not printed outward


def test_host_factory_builds_without_probing():
    got = project_doctor_host(ENV, 'stage', 'api')
    assert (got.name, got.group) == ('host api', 'stage')       # run is not called: no network


def test_generic_derives_from_registry():
    checks = project_doctor_generic(ENV, env='stage')
    names = [c.name for c in checks]
    assert names == ['host api', 'host db',
                     'SHOP_STAGE_MYSQL_USER', 'SHOP_STAGE_MYSQL_PASSWORD']
    assert all(c.group == 'stage' for c in checks)


def test_generic_without_registry_is_empty(tmp_path):
    assert project_doctor_generic(root=str(tmp_path)) == []


# --------------------------------------------------------- the declaration and CLI

@pytest.fixture
def project(tmp_path):
    """A project with a declaration: one check alive, one dead."""
    pkg = tmp_path / 'src' / 'clacoto_'
    pkg.mkdir(parents=True)
    (pkg / 'clacoto_doctor.py').write_text(
        'from project_.project_doctor import DoctorCheck\n\n'
        'def clacoto_doctor_checks():\n'
        "    return [DoctorCheck(name='alive', run=lambda: (True, 'yes')), \\\n"
        "            DoctorCheck(name='dead', run=lambda: (False, 'no'), hint='fix it')]\n",
        encoding='utf-8')
    return tmp_path


def test_load_reads_declared_checks(project):
    rows = project_doctor_load(root=str(project))
    assert [c.name for c in rows] == ['alive', 'dead']


def test_load_passes_env_when_declared(tmp_path):
    pkg = tmp_path / 'src' / 'clacoto_'
    pkg.mkdir(parents=True)
    (pkg / 'clacoto_doctor.py').write_text(
        'from project_.project_doctor import DoctorCheck\n\n'
        'def clacoto_doctor_checks(env=""):\n'
        "    return [DoctorCheck(name=f'api {env}', run=lambda: (True, ''))]\n",
        encoding='utf-8')
    rows = project_doctor_load(root=str(tmp_path), env='stage')
    assert [c.name for c in rows] == ['api stage']


def test_load_without_file_is_none(tmp_path):
    assert project_doctor_load(root=str(tmp_path)) is None


def test_cli_fails_once_and_prints_hint(project):
    assert _main(['--root', str(project)]) == 1


def test_cli_only_narrows_and_passes(project):
    assert _main(['--root', str(project), '--only', 'alive']) == 0


def test_cli_without_anything_is_usage_error(tmp_path):
    assert _main(['--root', str(tmp_path)]) == 2
