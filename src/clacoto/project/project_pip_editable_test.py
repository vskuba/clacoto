"""An editable (PEP 660) install of this very checkout counts as a pip install.

Without it `project_root()` under `pip install -e` fell back to the checkout's parent
and `cct list` showed no project tools.
"""
import json

import clacoto.project.project as project


class _Dist:
    def __init__(self, url):
        self._raw = json.dumps({'url': url, 'dir_info': {'editable': True}}) if url else None

    def read_text(self, name):
        return self._raw if name == 'direct_url.json' else None


def _patch(monkeypatch, url):
    import importlib.metadata as metadata
    monkeypatch.setattr(project, 'project_path_in_install', lambda path: False)
    monkeypatch.setattr(metadata, 'distribution', lambda name: _Dist(url))


def test_editable_install_of_this_checkout_is_pip(monkeypatch):
    _patch(monkeypatch, project.CLACOTO_MODULES_DIR.as_uri())
    assert project._project_in_pip() is True


def test_editable_install_of_another_checkout_is_not(monkeypatch, tmp_path):
    _patch(monkeypatch, tmp_path.as_uri())
    assert project._project_in_pip() is False


def test_no_direct_url_is_not_pip(monkeypatch):
    _patch(monkeypatch, None)
    assert project._project_in_pip() is False
