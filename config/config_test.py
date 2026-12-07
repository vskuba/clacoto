"""Тесты слоёв окружения: корень проекта главный, корень py_modules — запасной."""
from config import config as cfg


def test_project_root_wins_and_modules_root_fills_gaps(tmp_path, monkeypatch):
    """Ключ проекта (в любом его файле) не перебить запасным слоем; чего нет у проекта — из py_modules."""
    project, modules = tmp_path / 'proj', tmp_path / 'proj' / 'py_modules'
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
    """Отдельный клон py_modules — сам себе проект: один слой, без папки над ним."""
    modules = tmp_path / 'clones' / 'py_modules'
    _write(tmp_path / 'clones' / '.env', 'X=foreign\n')
    _write(modules / '.env.local', 'Y=own\n')
    monkeypatch.setattr(cfg, 'ENV_BASE_DIR', modules)
    monkeypatch.setattr(cfg, 'ENV_MODULES_DIR', modules)
    base, local = cfg._config_layers()
    assert base == {} and local == {'Y': 'own'}


def test_base_dir_is_modules_root_for_a_clone_with_git_dir():
    """Текущий запуск: у клона `.git` — каталог, и корнем считается сам py_modules."""
    if (cfg.ENV_MODULES_DIR / '.git').is_dir():
        assert cfg.ENV_BASE_DIR == cfg.ENV_MODULES_DIR
    else:
        assert cfg.ENV_BASE_DIR == cfg.ENV_MODULES_DIR.parent


def _write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
