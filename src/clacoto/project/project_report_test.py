"""`project_report_test`: the spec JSON, the check before publication, the md/pdf render, publishers.

There is no network: the shots are procedural PNGs from PIL, the pdf printing is substituted, the
platform is an imaginary publisher in the tmp root (`src/clacoto_/clacoto_report.py`).
"""
import json
import sys

import pytest
from PIL import Image

import clacoto_tools.pdf_.pdf_ as pdf_module
import clacoto_tools.pdf_.pdf_report as pdf_report_module
from clacoto.project.project_report import (ReportFolderPublisher, ReportSpec, ReportStep,
                                     _main, project_report_check, project_report_load,
                                     project_report_publisher, project_report_render,
                                     project_report_rules, project_report_save)


@pytest.fixture
def shots(tmp_path):
    """Two imaginary 40x30 shots in the tmp root."""
    folder = tmp_path / 'pics'
    folder.mkdir()
    for name in ('login.png', 'receipt.png'):
        Image.new('RGB', (40, 30), 'white').save(folder / name)
    return folder


# --------------------------------------------------------------- the json circle

def test_save_load_roundtrip_and_extra_keys(tmp_path, shots):
    spec = _spec(tmp_path, shots)
    spec.extra['brand'] = 'fictional'
    path = tmp_path / 'spec' / 'spec.json'
    assert project_report_save(spec, path) == path
    back = project_report_load(path)
    assert (back.title, back.task, back.kind) == ('Checkout works', 'SHOP-42', 'feature')
    assert [s.title for s in back.steps] == ['Login', 'Paid']
    assert back.extra['brand'] == 'fictional'
    assert back.base == str(path.resolve().parent)     # the relative shots will not be lost


def test_save_never_overwrites(tmp_path, shots):
    path = tmp_path / 'spec.json'
    project_report_save(_spec(tmp_path, shots), path)
    with pytest.raises(FileExistsError):
        project_report_save(_spec(tmp_path, shots), path)


def test_load_broken_spec_is_value_error(tmp_path):
    (tmp_path / 'bad.json').write_text('[]', encoding='utf-8')
    with pytest.raises(ValueError):
        project_report_load(tmp_path / 'bad.json')


# ------------------------------------------------------------------ the check

def test_check_clean(tmp_path, shots):
    assert project_report_check(_spec(tmp_path, shots)) == []


def test_check_missing_shot_empty_step_and_names(tmp_path, shots):
    spec = _spec(tmp_path, shots)
    spec.steps[0].shots.append('gone.png')
    spec.steps.append(ReportStep(title='', text='', shots=[]))
    spec.author = ''
    problems = project_report_check(spec)
    assert any('gone.png' in p for p in problems)
    assert any('step 3' in p and 'neither text nor shots' in p for p in problems)
    assert any('author' in p for p in problems)


def test_check_kind_required_steps(tmp_path, shots):
    spec = _spec(tmp_path, shots)
    spec.kind = 'bugfix'
    rules = {'bugfix': ['Repro', 'Fix']}
    problems = project_report_check(spec, rules)
    assert sum('mandatory' in p for p in problems) == 2
    spec.steps.append(ReportStep(title='repro', text='reproduced'))   # case does not matter
    assert not any('Repro' in p and 'mandatory' in p
                   for p in project_report_check(spec, rules))
    assert project_report_check(spec, {'feature': ['x']}) == []       # a foreign kind asks for nothing


def test_check_duplicate_shot_names_and_arrow_target(tmp_path, shots):
    spec = _spec(tmp_path, shots)
    spec.steps[1].shots.append(str(shots / 'login.png'))              # the same shot name
    spec.steps[0].arrows = [{'shot': 'elsewhere.png', 'box': [1, 2, 3, 4], 'label': 'x'}]
    problems = project_report_check(spec)
    assert any('login.png' in p and 'taken' in p for p in problems)
    assert any('arrow' in p for p in problems)


def test_check_arrow_without_box(tmp_path, shots):
    spec = _spec(tmp_path, shots)
    spec.steps[0].arrows = [{'shot': str(shots / 'login.png'), 'label': 'x'}]
    assert any('box' in p for p in project_report_check(spec))


def test_render_arrow_without_box_raises(tmp_path, shots):
    spec = _spec(tmp_path, shots)
    spec.steps[0].arrows = [{'shot': str(shots / 'login.png'), 'label': 'x'}]
    with pytest.raises(ValueError):
        project_report_render(spec, str(tmp_path / 'out'), formats=('md',))


# -------------------------------------------------------------------- the render

def test_render_md_copies_shots_and_draws_arrows(tmp_path, shots):
    spec = _spec(tmp_path, shots)
    spec.steps[0].arrows = [{'shot': str(shots / 'login.png'), 'box': [5, 5, 20, 10],
                             'label': 'pay'}]
    spec.steps[1].highlights = ['idempotent']
    out = tmp_path / 'out'
    got = project_report_render(spec, out, formats=('md',))
    md = (out / 'report.md').read_text(encoding='utf-8')
    assert 'SHOP-42' in md and '![receipt.png](shots/receipt.png)' in md
    assert 'idempotent' in md
    annotated = out / 'shots' / 'login.png'
    assert annotated.is_file()
    assert annotated.read_bytes() != (shots / 'login.png').read_bytes()   # the arrow is on a copy
    assert got['pdf'] == '' and len(got['shots']) == 2


def test_render_missing_shot_refuses(tmp_path, shots):
    spec = _spec(tmp_path, shots)
    spec.steps[0].shots = ['gone.png']
    with pytest.raises(ValueError):
        project_report_render(spec, tmp_path / 'out', formats=('md',))


def test_render_pdf_goes_through_pdf_report(tmp_path, shots, monkeypatch):
    calls = []
    monkeypatch.setattr(pdf_module, 'pdf_chrome', lambda: '/usr/bin/chrome')

    def fake_build(src, out_pdf, **kw):
        calls.append((src, out_pdf))
        return {'pdf': out_pdf, 'ok': True}

    monkeypatch.setattr(pdf_report_module, 'pdf_report_build', fake_build)
    got = project_report_render(_spec(tmp_path, shots), tmp_path / 'out')
    assert calls == [(str(tmp_path / 'out'), str(tmp_path / 'out' / 'report.pdf'))]
    assert got['pdf'].endswith('report.pdf')


def test_render_pdf_without_chrome_skips(tmp_path, shots, monkeypatch, capsys):
    monkeypatch.setattr(pdf_module, 'pdf_chrome', lambda: None)
    got = project_report_render(_spec(tmp_path, shots), tmp_path / 'out')
    assert got['pdf'] == '' and 'chrome' in capsys.readouterr().err


# ----------------------------------------------------------------- publishers

def test_folder_publisher_copies_and_never_collides(tmp_path, shots):
    rendered = project_report_render(_spec(tmp_path, shots), tmp_path / 'out', formats=('md',))
    dest = tmp_path / 'site'
    url = ReportFolderPublisher(dest).publish(_spec(tmp_path, shots), rendered)
    assert url.startswith('file://') and 'SHOP-42' in url
    again = ReportFolderPublisher(dest).publish(_spec(tmp_path, shots), rendered)
    assert again != url                                   # a taken name gets a suffix, not an overwrite
    assert (tmp_path / 'site').glob('SHOP-42-*')


def test_publisher_and_rules_from_project_file(tmp_path):
    _declare(tmp_path, "        return 'https://issues.shop.example/' + spec.task",
             "def clacoto_report_rules():\n    return {'bugfix': ['Repro']}\n")
    assert project_report_publisher(tmp_path).publish(ReportSpec(task='X-1'), {}) == \
        'https://issues.shop.example/X-1'
    assert project_report_rules(tmp_path) == {'bugfix': ['Repro']}
    assert project_report_publisher(tmp_path / 'nowhere') is None
    assert project_report_rules(tmp_path / 'nowhere') == {}


# --------------------------------------------------------------------- CLI

def test_cli_check_and_render(tmp_path, shots, capsys):
    spec_path = tmp_path / 'spec.json'
    project_report_save(_spec(tmp_path, shots), spec_path)
    assert _main(['check', str(spec_path)]) == 0
    assert 'no problems' in capsys.readouterr().out
    bad = _spec(tmp_path, shots)
    bad.steps[0].shots.append('gone.png')
    project_report_save(bad, tmp_path / 'bad.json')
    assert _main(['check', str(tmp_path / 'bad.json')]) == 1
    out = tmp_path / 'cli-out'
    assert _main(['render', str(spec_path), '--out', str(out), '--formats', 'md']) == 0
    assert (out / 'report.md').is_file()


def test_cli_publish_needs_yes_and_declared_publisher(tmp_path, shots, monkeypatch, capsys):
    monkeypatch.setattr('clacoto.project.project_report.project_run_save',
                        lambda payload, **kw: tmp_path / 'run.json')
    spec_path = tmp_path / 'spec.json'
    project_report_save(_spec(tmp_path, shots), spec_path)
    assert _main(['publish', str(spec_path), '--root', str(tmp_path),
                  '--formats', 'md']) == 2
    assert '--yes' in capsys.readouterr().err            # outward only with the flag
    _declare(tmp_path, "        return 'https://issues.shop.example/' + spec.task")
    assert _main(['publish', str(spec_path), '--root', str(tmp_path),
                  '--yes', '--formats', 'md']) == 0
    assert 'https://issues.shop.example/SHOP-42' in capsys.readouterr().out
    # the spec problems do not even reach the render
    bad = _spec(tmp_path, shots)
    bad.steps[0].shots.append('gone.png')
    project_report_save(bad, tmp_path / 'bad.json')
    assert _main(['publish', str(tmp_path / 'bad.json'), '--root', str(tmp_path),
                  '--yes']) == 1


def test_cli_publish_folder_publisher_runs_artifact_saved(tmp_path, shots, monkeypatch, capsys):
    saved = {}
    monkeypatch.setattr('clacoto.project.project_report.project_run_save',
                        lambda payload, **kw: saved.update(payload))
    spec_path = tmp_path / 'spec.json'
    project_report_save(_spec(tmp_path, shots), spec_path)
    assert _main(['publish', str(spec_path), '--folder', str(tmp_path / 'site'), '--yes',
                  '--formats', 'md']) == 0
    assert saved['task'] == 'SHOP-42' and saved['url'].startswith('file://')


def _spec(tmp_path, shots):
    return ReportSpec(title='Checkout works', task='SHOP-42', author='dev', kind='feature',
                      steps=[ReportStep(title='Login', text='logged in',
                                        shots=[str(shots / 'login.png')]),
                             ReportStep(title='Paid', text='receipt ok',
                                        shots=[str(shots / 'receipt.png')])],
                      base=str(tmp_path))


def _declare(root, publish_body, rules_body=''):
    folder = root / 'src/clacoto_'
    folder.mkdir(parents=True, exist_ok=True)
    (folder / '__init__.py').write_text('', encoding='utf-8')
    (folder / 'clacoto_report.py').write_text(
        'from project_.project_report import ReportPublisher\n'
        'class _Shop(ReportPublisher):\n'
        '    def publish(self, spec, rendered):\n' + publish_body + '\n'
        'def clacoto_report_publisher():\n    return _Shop()\n' + rules_body,
        encoding='utf-8')


if __name__ == '__main__':
    sys.exit(pytest.main([__file__, '-q']))
