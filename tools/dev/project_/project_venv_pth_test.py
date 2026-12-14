"""`project_venv_pth_test`: the dev-mode `.pth` writer — states, refusals, idempotence, a live venv.

The writer's unit tests use a fake venv layout (the standard `lib/python*/site-packages`
directories, no interpreter): the answer must be the same on any machine. The last test
creates a real venv without pip (stdlib only, no network) and proves the written `.pth`
activates this checkout from an unrelated cwd — the dev mode end to end.
"""
import os
import subprocess
import sys

from project_ import project_venv


def test_pth_install_writes_the_checkout_path(tmp_path):
    """The .pth carries the absolute checkout path and the boot import — the wheel's format."""
    venv, site = _pth_venv(tmp_path)
    layer = _pth_layer(tmp_path)
    got = project_venv.project_venv_pth_install(layer, venv, say=lambda text: None)
    assert got['state'] == 'written' and not got['error']
    assert got['pth'] == str(site / 'clacoto.pth')
    assert (site / 'clacoto.pth').read_text(encoding='utf-8') == f'{layer}\nimport clacoto_boot\n'


def test_pth_install_is_idempotent(tmp_path):
    """An identical file is left as it is: the second run says ok, not written."""
    venv, site = _pth_venv(tmp_path)
    layer = _pth_layer(tmp_path)
    project_venv.project_venv_pth_install(layer, venv, say=lambda text: None)
    got = project_venv.project_venv_pth_install(layer, venv, say=lambda text: None)
    assert got['state'] == 'ok' and not got['error']


def test_pth_install_default_layer_is_this_checkout(tmp_path):
    """No --layer: the checkout the module itself runs from is the one linked."""
    venv, site = _pth_venv(tmp_path)
    got = project_venv.project_venv_pth_install(venv=venv, say=lambda text: None)
    assert got['state'] == 'written'
    text = (site / 'clacoto.pth').read_text(encoding='utf-8')
    assert text == f'{project_venv.PROJECT_VENV_MODULES_DIR}\nimport clacoto_boot\n'


def test_pth_install_refuses_a_foreign_directory(tmp_path):
    """A directory without clacoto_path.py is not a layer checkout: red, and nothing written."""
    venv, site = _pth_venv(tmp_path)
    got = project_venv.project_venv_pth_install(tmp_path, venv, say=lambda text: None)
    assert got['state'] == 'failed' and 'clacoto_path.py' in got['error']
    assert not (site / 'clacoto.pth').exists()


def test_pth_install_refuses_a_missing_venv(tmp_path):
    """No site-packages in the venv: red with the create command, not a silent write elsewhere."""
    layer = _pth_layer(tmp_path)
    got = project_venv.project_venv_pth_install(layer, tmp_path / 'absent', say=lambda text: None)
    assert got['state'] == 'failed' and 'site-packages' in got['error']


def test_pth_remove_takes_the_file_back(tmp_path):
    """Remove: the file goes; a second remove says absent, not an error."""
    venv, site = _pth_venv(tmp_path)
    layer = _pth_layer(tmp_path)
    project_venv.project_venv_pth_install(layer, venv, say=lambda text: None)
    got = project_venv.project_venv_pth_remove(venv, say=lambda text: None)
    assert got['state'] == 'removed' and not (site / 'clacoto.pth').exists()
    got = project_venv.project_venv_pth_remove(venv, say=lambda text: None)
    assert got['state'] == 'absent' and not got['error']


def test_pth_remove_without_a_venv_is_failed(tmp_path):
    """A venv with no site-packages cannot be unlinked: the state says failed, with the reason."""
    got = project_venv.project_venv_pth_remove(tmp_path / 'absent', say=lambda text: None)
    assert got['state'] == 'failed' and 'site-packages' in got['error']


def test_pth_install_activates_a_real_venv(tmp_path):
    """End to end: a real venv (no pip), the .pth at this checkout, imports from an unrelated cwd."""
    venv = tmp_path / 'realvenv'
    done = subprocess.run([sys.executable, '-m', 'venv', '--without-pip', str(venv)],
                          capture_output=True, text=True, timeout=180)
    assert done.returncode == 0, done.stderr
    got = project_venv.project_venv_pth_install(venv=venv, say=lambda text: None)
    assert got['state'] == 'written', got['error']
    cwd = tmp_path / 'elsewhere'
    cwd.mkdir()
    env = dict(os.environ)
    for name in ('PYTHONPATH', 'CLACOTO_PROJECT_ROOT', 'CLACOTO_PYTHON', 'VIRTUAL_ENV'):
        env.pop(name, None)
    env['HOME'] = str(tmp_path / 'home')        # no plugin floors from the real home
    done = subprocess.run([str(venv / 'bin' / 'python'), '-c',
                           'import clacoto_path, project_.project_; '
                           'print(clacoto_path.CLACOTO_PATH_CORE)'],
                          cwd=str(cwd), capture_output=True, text=True, timeout=120, env=env)
    assert done.returncode == 0, done.stderr
    assert done.stdout.strip() == str(project_venv.PROJECT_VENV_MODULES_DIR)
    got = project_venv.project_venv_pth_remove(venv, say=lambda text: None)
    assert got['state'] == 'removed'


# ----------------------------------------------------------------------- below

def _pth_venv(tmp_path):
    """A venv directory with the standard site-packages layout; no interpreter is needed."""
    venv = tmp_path / 'venv'
    site = venv / 'lib' / 'python3.14' / 'site-packages'
    site.mkdir(parents=True)
    return venv, site


def _pth_layer(tmp_path):
    """A fake layer checkout: the marker file is all the writer checks."""
    layer = tmp_path / 'checkout'
    layer.mkdir()
    (layer / 'clacoto_path.py').write_text('# the layer marker\n', encoding='utf-8')
    return layer
