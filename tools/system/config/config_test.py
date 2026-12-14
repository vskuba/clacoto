"""Tests of the environment layers: the project root is main, the clacoto root — backup."""
import shutil
import subprocess
import sys
from pathlib import Path

from config import config as cfg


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
        assert cfg.ENV_BASE_DIR == cfg._base_dir(cfg.ENV_MODULES_DIR)


def test_base_dir_is_the_project_root_in_every_layout(tmp_path):
    """`.env` is looked for in the project root, not in `.clacoto/`; a separate clone — its own root."""
    new, old, clone = tmp_path / 'p/.clacoto/core', tmp_path / 'q/clacoto', tmp_path / 'clones/clacoto'
    for path in (new, old, clone / '.git'):
        path.mkdir(parents=True)
    (new / '.git').write_text('gitdir: ../../.git/modules/core')
    assert cfg._base_dir(new) == tmp_path / 'p'
    assert cfg._base_dir(old) == tmp_path / 'q'
    assert cfg._base_dir(clone) == clone


def test_project_env_is_read_from_a_dot_clacoto_layer(tmp_path):
    """The live import: the layer is copied into `.clacoto/core` — the key is taken from the project root's `.env`."""
    target = tmp_path / '.clacoto/core/tools/system/config'
    shutil.copytree(Path(cfg.__file__).parent, target)
    (tmp_path / '.env').write_text('CFG_PROBE=root')
    (tmp_path / '.clacoto/.env').write_text('CFG_PROBE=wrong')
    got = subprocess.run([sys.executable, '-c', 'import config.config as c; print(c.config_get("CFG_PROBE"))'],
                         cwd='/', capture_output=True, text=True,
                         env={'PYTHONPATH': str(target.parent), 'PATH': '/usr/bin:/bin'})
    assert got.stdout.strip() == 'root', got.stderr


def _write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)