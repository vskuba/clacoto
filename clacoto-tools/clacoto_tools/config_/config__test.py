"""Tests of the environment layers: the project root is main, the clacoto root — backup."""
import os
import shutil
import subprocess
import sys
from pathlib import Path

from clacoto_tools.config_ import config_ as cfg


def test_project_root_wins_and_modules_root_fills_gaps(tmp_path, monkeypatch):
    """The project's key (in any of its files) is not overridden by the backup layer; what the project lacks — from clacoto."""
    project, modules = tmp_path / 'proj', tmp_path / 'proj' / 'clacoto'
    _write(project / '.env', 'A=project-env\n')
    _write(project / '.env.local', 'B=project-local\n')
    _write(modules / '.env.local', 'A=modules-local\nB=modules-local\nC=modules-local\n')
    _write(modules / '.env', 'D=modules-env\n')
    monkeypatch.setattr(cfg, 'ENV_BASE_DIR', project)
    monkeypatch.setattr(cfg, 'ENV_MODULES_DIR', modules)
    base, local = cfg._config_layers()
    assert base == {'A': 'project-env', 'D': 'modules-env'}
    assert local == {'B': 'project-local', 'C': 'modules-local'}


def test_standalone_clone_reads_only_its_own_root(tmp_path, monkeypatch):
    """A separate clacoto clone is its own project: one layer, no folder above it."""
    modules = tmp_path / 'clones' / 'clacoto'
    _write(tmp_path / 'clones' / '.env', 'X=foreign\n')
    _write(modules / '.env.local', 'Y=own\n')
    monkeypatch.setattr(cfg, 'ENV_BASE_DIR', modules)
    monkeypatch.setattr(cfg, 'ENV_MODULES_DIR', modules)
    base, local = cfg._config_layers()
    assert base == {} and local == {'Y': 'own'}


def test_base_dir_is_modules_root_for_a_clone_with_git_dir():
    """The current run: a clone's `.git` — a directory, and Clacoto itself counts as the root."""
    if (cfg.ENV_MODULES_DIR / '.git').is_dir():
        assert cfg.ENV_BASE_DIR == cfg.ENV_MODULES_DIR
    else:
        assert cfg.ENV_BASE_DIR == cfg.config_base_dir(cfg.ENV_MODULES_DIR)


def test_base_dir_is_the_project_root_in_every_layout(tmp_path, monkeypatch):
    """`.env` is looked for in the project root, not in `.clacoto/`; a separate clone run from inside — its own root."""
    new, old, clone = tmp_path / 'p/.clacoto/core', tmp_path / 'q/clacoto', tmp_path / 'clones/clacoto'
    for path in (new, old, clone / '.git'):
        path.mkdir(parents=True)
    (new / '.git').write_text('gitdir: ../../.git/modules/core')
    assert cfg.config_base_dir(new) == tmp_path / 'p'
    assert cfg.config_base_dir(old) == tmp_path / 'q'
    monkeypatch.chdir(clone)
    assert cfg.config_base_dir(clone) == clone


def test_base_dir_clone_borrowed_by_a_project_is_that_project(tmp_path, monkeypatch):
    """A clone installed editable into a consumer's venv (or on its PYTHONPATH), run from the
    consumer: `.env.local` is the consumer's, not the clone's (defect 2026-12-15: an editable
    layer answered «OPENSEARCH_URL is empty» — it read the clone's `.env.local`)."""
    clone, proj = tmp_path / 'clones/clacoto', tmp_path / 'proj'
    (clone / '.git').mkdir(parents=True)
    (proj / '.clacoto/tools').mkdir(parents=True)
    monkeypatch.chdir(proj / '.clacoto/tools')
    assert cfg.config_base_dir(clone) == proj
    bare = tmp_path / 'nowhere'                         # no project marks above the cwd — the clone
    bare.mkdir()
    monkeypatch.chdir(bare)
    assert cfg.config_base_dir(clone) == clone


def test_project_env_is_read_from_a_dot_clacoto_layer(tmp_path):
    """The live import: the layer is copied into `.clacoto/core` — the key is taken from the project root's `.env`."""
    target = tmp_path / '.clacoto/core/tools/system/config_'
    shutil.copytree(Path(cfg.__file__).parent, target)
    (tmp_path / '.env').write_text('CFG_PROBE=root')
    (tmp_path / '.clacoto/.env').write_text('CFG_PROBE_OTHER=machine')   # the machine file, other keys
    got = subprocess.run([sys.executable, '-c', 'import config_.config_ as c; print(c.config_get("CFG_PROBE"))'],
                         cwd='/', capture_output=True, text=True,
                         env={'HOME': os.environ['HOME'], 'PYTHONPATH': str(target.parent), 'PATH': '/usr/bin:/bin'})
    assert got.stdout.strip() == 'root', got.stderr


def test_machine_file_wins_over_app_layers_and_loses_to_env(tmp_path, monkeypatch):
    """Precedence at import: the real environment > `.clacoto/.env` > `.env.local` > `.env`."""
    target = tmp_path / '.clacoto/core/tools/system/config_'
    shutil.copytree(Path(cfg.__file__).parent, target)
    (tmp_path / '.env').write_text('CFG_PROBE=from-env-layer\n', encoding='utf-8')
    (tmp_path / '.env.local').write_text('CFG_PROBE=from-local\n', encoding='utf-8')
    (tmp_path / '.clacoto').mkdir(exist_ok=True)
    (tmp_path / '.clacoto/.env').write_text('CFG_PROBE=from-machine\n'
                                            'CFG_PROBE2=from-machine\n', encoding='utf-8')
    script = 'import config_.config_ as c\n' \
             'print(c.config_get("CFG_PROBE")); print(c.config_get("CFG_PROBE2"))'
    base = {'HOME': os.environ['HOME'], 'PYTHONPATH': str(target.parent), 'PATH': '/usr/bin:/bin',
            'CLACOTO_PROJECT_ROOT': str(tmp_path)}      # the tmp project is the machine file's home
    got = subprocess.run([sys.executable, '-c', script], cwd='/', capture_output=True, text=True, env=base)
    assert got.stdout.split() == ['from-machine', 'from-machine'], got.stderr
    got = subprocess.run([sys.executable, '-c', script], cwd='/', capture_output=True, text=True,
                         env={**base, 'CFG_PROBE2': 'real-value'})
    assert got.stdout.split()[1] == 'real-value', got.stderr      # the startup env beats the file


# ————— pip install: the layer is in site-packages, the project is by cwd —————

def test_base_dir_pip_delegates_to_project_root(tmp_path, monkeypatch):
    """An installed layer resolves through `config_root_project_root()` — the consumer, not site-packages."""
    import site
    import clacoto_tools.config_.config_root as cr
    venv = tmp_path / 'venv'
    sp = venv / 'lib' / 'python3.12' / 'site-packages'
    layer = sp / 'clacoto'
    (layer / 'tools' / 'dev' / 'project_').mkdir(parents=True)
    proj = tmp_path / 'proj'
    (proj / '.clacoto').mkdir(parents=True)
    monkeypatch.setattr(sys, 'prefix', str(venv))
    monkeypatch.setattr(site, 'getsitepackages', lambda: [str(sp)])
    monkeypatch.setattr(cr, 'CLACOTO_MODULES_DIR', layer)
    monkeypatch.setattr(cr, '__file__', str(layer / 'tools' / 'dev' / 'project_' / 'project_.py'))
    monkeypatch.delenv('CLACOTO_PROJECT_ROOT', raising=False)
    monkeypatch.chdir(proj)
    assert cfg.config_base_dir(layer) == proj


def test_base_dir_pip_honors_clacoto_project_root(tmp_path, monkeypatch):
    """`CLACOTO_PROJECT_ROOT` wins for the installed layer's `.env` lookup too."""
    import site
    import clacoto_tools.config_.config_root as cr
    venv = tmp_path / 'venv'
    sp = venv / 'lib' / 'python3.12' / 'site-packages'
    layer = sp / 'clacoto'
    layer.mkdir(parents=True)
    forced = tmp_path / 'forced'
    forced.mkdir()
    monkeypatch.setattr(sys, 'prefix', str(venv))
    monkeypatch.setattr(site, 'getsitepackages', lambda: [str(sp)])
    monkeypatch.setattr(cr, 'CLACOTO_MODULES_DIR', layer)
    monkeypatch.setattr(cr, '__file__', str(layer / 'tools' / 'dev' / 'project_' / 'project_.py'))
    monkeypatch.setenv('CLACOTO_PROJECT_ROOT', str(forced))
    assert cfg.config_base_dir(layer) == forced


def test_config_pip_layout_reads_project_env(tmp_path):
    """End to end: config copied into a fake `site-packages/clacoto` reads the project's `.env`.

    The subprocess points its prefix and site dirs at the fake venv, stands in a deep
    project cwd, and imports the copied layer — `ENV_BASE_DIR` must be the project, and
    the key must come from the project's `.env`, not from `.clacoto/` or the distribution.
    """
    layer_src = Path(cfg.__file__).resolve().parents[2]
    venv = tmp_path / 'venv'
    sp = venv / 'lib' / 'python3.12' / 'site-packages'
    layer = sp / 'clacoto_tools'
    ignore = shutil.ignore_patterns('__pycache__')
    # the wheel layout: the package folder sits under `site-packages/clacoto_tools`, no path
    # bootstrap; config_ is self-contained — its resolver (config_root) ships in the same package
    shutil.copytree(layer_src / 'clacoto_tools' / 'config_', layer / 'config_', ignore=ignore)
    shutil.copy2(layer_src / 'clacoto_tools' / '__init__.py', layer / '__init__.py')
    proj = tmp_path / 'proj'
    (proj / '.clacoto').mkdir(parents=True)
    (proj / '.env').write_text('CFG_PIP_PROBE=project\n')
    (proj / '.clacoto' / '.env').write_text('CFG_PIP_PROBE_OTHER=machine\n')  # the machine file
    deep = proj / 'sub'
    deep.mkdir()
    code = (
        'import sys, site, os\n'
        f'sys.prefix = {str(venv)!r}\n'
        f'site.getsitepackages = lambda: [{str(sp)!r}]\n'
        f'os.chdir({str(deep)!r})\n'
        'import clacoto_tools.config_.config_ as c\n'
        'print(c.ENV_BASE_DIR)\n'
        'print(c.config_get("CFG_PIP_PROBE"))\n'
    )
    env = {'PYTHONPATH': str(sp), 'PATH': '/usr/bin:/bin', 'HOME': str(tmp_path / 'home')}
    done = subprocess.run([sys.executable, '-c', code], cwd='/', capture_output=True,
                          text=True, env=env, timeout=120)
    assert done.returncode == 0, done.stderr
    lines = done.stdout.strip().splitlines()
    assert lines[0] == str(proj), done.stdout
    assert lines[1] == 'project', done.stdout


def test_modules_dir_is_the_layer_root_in_both_layouts():
    """ENV_MODULES_DIR: the checkout root in a checkout, the package directory in a wheel —
    the `config_root_layer_up` tail rule, never the floors above `site-packages`."""
    from clacoto_tools.config_.config_root import config_root_layer_up
    assert cfg.ENV_MODULES_DIR == Path(cfg.__file__).resolve().parents[
        config_root_layer_up(cfg.__file__)]
    assert (cfg.ENV_MODULES_DIR / 'clacoto_tools' / 'config_').is_dir() \
        or (cfg.ENV_MODULES_DIR / 'config_').is_dir()


def _write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
