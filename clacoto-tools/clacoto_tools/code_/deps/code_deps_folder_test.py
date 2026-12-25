"""Checks for `code_deps_folder`: a mixed-language folder is one map — both parsers' facts merged, the renderers unchanged."""
import json

import pytest

pytest.importorskip('tree_sitter_language_pack')

from clacoto_tools.code_.deps.code_deps_folder import code_deps_folder_map  # noqa: E402
from clacoto_tools.code_.deps.code_deps_map import code_deps_map_json, code_deps_map_text  # noqa: E402


def test_mixed_folder_maps_both_languages(tmp_path):
    """Python and PHP files of one folder land in one fact shape with both language markers."""
    (tmp_path / 'tool.py').write_text('import helper\n', encoding='utf-8')
    (tmp_path / 'helper.py').write_text('x = 1\n', encoding='utf-8')
    (tmp_path / 'Repo.php').write_text('<?php\nnamespace App;\nclass Repo {}\n', encoding='utf-8')
    (tmp_path / 'Consumer.php').write_text('<?php\nnamespace App;\nuse App\\Repo;\nnew Repo();\n', encoding='utf-8')

    facts = code_deps_folder_map(tmp_path)

    assert facts['langs'] == ['php', 'python']
    assert facts['files'] == 4
    assert sorted(facts['modules']) == ['Consumer', 'Repo', 'helper', 'tool']
    assert {'from': 'tool', 'to': 'helper', 'kind': 'import', 'line': 1} in facts['edges']
    assert any(edge['from'] == 'Consumer' and edge['to'] == 'Repo' for edge in facts['edges'])


def test_mixed_folder_renders_unchanged(tmp_path):
    """The shared renderers draw the merged facts: text and JSON, cycles and orphans visible."""
    (tmp_path / 'a.py').write_text('import b\n', encoding='utf-8')
    (tmp_path / 'b.py').write_text('import a\n', encoding='utf-8')
    (tmp_path / 'lonely.php').write_text('<?php\n', encoding='utf-8')

    facts = code_deps_folder_map(tmp_path)
    text = code_deps_map_text(facts, label='mixed')
    picture = code_deps_map_json(facts, label='mixed')

    assert '3 files, 3 modules, 2 edges' in text
    assert 'Cycles (1):' in text and 'a, b' in text
    assert 'Orphans (1):' in text and 'lonely' in text
    assert picture['summary']['cycles'] == [['a', 'b']]
    assert json.dumps(picture)


def test_single_language_folder_keeps_its_own_marker(tmp_path):
    """A folder with only one language carries only that language's marker."""
    (tmp_path / 'solo.php').write_text('<?php\n', encoding='utf-8')

    facts = code_deps_folder_map(tmp_path)

    assert facts['langs'] == ['php']
    assert facts['files'] == 1


def test_name_clash_between_languages_takes_a_tail(tmp_path):
    """a.py and a.php in one folder: the second module takes a numeric tail, its edges follow."""
    (tmp_path / 'a.py').write_text('x = 1\n', encoding='utf-8')
    (tmp_path / 'a.php').write_text('<?php\nuse Vendor\\Thing;\n', encoding='utf-8')

    facts = code_deps_folder_map(tmp_path)

    assert sorted(facts['modules']) == ['a', 'a_2']
    assert facts['modules']['a']['file'].endswith('a.py')
    assert facts['modules']['a_2']['file'].endswith('a.php')
    assert facts['external'] == {'Vendor\\Thing': 1}


def test_mixed_folder_includes_js_and_ts(tmp_path):
    """Python, PHP and JS/TS files of one folder land in one map with every language marker."""
    (tmp_path / 'tool.py').write_text('import helper\n', encoding='utf-8')
    (tmp_path / 'helper.py').write_text('x = 1\n', encoding='utf-8')
    (tmp_path / 'Repo.php').write_text('<?php\nnamespace App;\nclass Repo {}\n', encoding='utf-8')
    (tmp_path / 'ui.ts').write_text("import { thing } from './lib';\n", encoding='utf-8')
    (tmp_path / 'lib.ts').write_text('export const thing = 1;\n', encoding='utf-8')

    facts = code_deps_folder_map(tmp_path)

    assert facts['langs'] == ['php', 'python', 'typescript']
    assert facts['files'] == 5
    assert {'from': 'ui', 'to': 'lib', 'kind': 'import', 'line': 1} in facts['edges']
    assert {'from': 'tool', 'to': 'helper', 'kind': 'import', 'line': 1} in facts['edges']


def test_mixed_folder_runtime_only_drops_type_edges(tmp_path):
    """A type-only JS edge in a mixed folder vanishes from the runtime picture the shared renderer draws."""
    (tmp_path / 'a.ts').write_text("import type { T } from './b';\n", encoding='utf-8')
    (tmp_path / 'b.ts').write_text('export type T = string;\n', encoding='utf-8')

    facts = code_deps_folder_map(tmp_path)

    assert code_deps_map_json(facts)['summary']['edges'] == 1
    assert code_deps_map_json(facts, runtime_only=True)['summary']['edges'] == 0
    assert 'type-only excluded' in code_deps_map_text(facts, runtime_only=True)