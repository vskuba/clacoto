"""The ecosystem mechanical guards: the base never depends on or names an extension.

Search: ecosystem guard tests, base manifest no dependencies, no extension names.

Two guards make the base ← extensions rule enforceable (`docs/rule/ecosystem.md`): the base
plugin manifest carries no `dependencies` (every extension depends on the base, so a base
dependency would be a cycle), and no packaging declaration or domain declaration names an
extension distribution (`clacoto-<domain>`). The code-side guard is `code_deps_domains`
(the base → domain boundary); these are the manifest/packaging side.
"""
import json
import re
from pathlib import Path

from clacoto.clacoto.code_ import code_eco
from clacoto.clacoto.code_.code_domain import CODE_DOMAINS

ECO_REPO = Path(__file__).resolve().parents[1]
# An extension distribution is named `clacoto-<domain>`; the base itself is plain `clacoto`.
# `clacoto-tools` is the base's universal-tools dependency, not an extension.
ECO_EXTENSION_NAME = re.compile(r'clacoto-(?!(?:tools|hook)(?:[^a-z0-9_]|$))[a-z0-9_]+')


def test_base_plugin_manifest_has_no_dependencies():
    """A base dependency would be a cycle: every extension depends on the base, not vice versa."""
    manifest = json.loads((ECO_REPO / '.claude-plugin' / 'plugin.json').read_text(encoding='utf-8'))
    assert 'dependencies' not in manifest


def test_base_version_declarations_agree():
    """One semver per repo: pyproject, plugin.json and the checkout constant declare one version."""
    from clacoto.deploy_.deploy_version import deploy_version_read
    declared = deploy_version_read(ECO_REPO)
    assert declared['pyproject'] and declared['plugin'] and declared['constant']
    assert declared['pyproject'] == declared['plugin'] == declared['constant']


def test_packaging_names_no_extension_distribution():
    """Neither the requirements files nor pyproject declare a `clacoto-<domain>` dependency."""
    texts = [one.read_text(encoding='utf-8')
             for one in ECO_REPO.glob('requirements*.txt')]
    texts.append((ECO_REPO / 'pyproject.toml').read_text(encoding='utf-8'))
    for text in texts:
        for line in text.splitlines():
            code = line.split('#', 1)[0]
            assert not ECO_EXTENSION_NAME.search(code), f'extension dependency: {line}'


def test_domain_declaration_names_no_extension_plugin():
    """The incubation declaration names domains and in-base packages/skills, never a plugin."""
    for decl in CODE_DOMAINS.values():
        for key in ('packages', 'skills', 'hooks'):
            for name in decl[key]:
                assert not name.startswith('clacoto-'), f'extension named in declaration: {name}'


def test_discovery_module_hardcodes_no_extension_name():
    """The discovery sides name no extension: they only read entry-point groups."""
    for rel in (Path('src') / 'clacoto' / 'clacoto' / 'clacoto_extensions.py',):
        source = (ECO_REPO / rel).read_text(encoding='utf-8')
        assert not ECO_EXTENSION_NAME.search(source), f'extension name in {rel}'


def test_base_source_names_no_new_extension():
    """The reverse-leak ratchet (rule 6): every extension name in the base today is a
    documented `look` site, none a `stop`. A new name on a touched line would stop here."""
    found = code_eco.code_eco_reverse(ECO_REPO)
    stops = [one for one in found if one['level'] == 'stop']
    assert not stops, f'new reverse leak: {stops}'
