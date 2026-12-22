"""Tests for pattern_setting: one breaking and one passing package for each rule."""
from clacoto.pattern_.pattern_lint_test import _write_sample
from clacoto.pattern_.pattern_setting import (pattern_setting_copy,
                                              pattern_setting_default,
                                              pattern_setting_fields,
                                              pattern_setting_key,
                                              pattern_setting_match,
                                              pattern_setting_owner,
                                              pattern_setting_place,
                                              pattern_setting_unused)


def test_setting_place_wrong(tmp_path):
    """A ConfigSetting call outside settings_/settings.py stops."""
    _sample(tmp_path)
    other = _write_sample(tmp_path, 'src/sample/tool_/other.py',
                          "from clacoto_tools.config_.config_setting import ConfigSetting\n"
                          "OTHER = ConfigSetting(key='sample.other', label='Other', kind='int',\n"
                          "                      default=1, help='Other.', owner='tool_/reader.py')\n")
    found = pattern_setting_place(other)
    assert len(found) == 1
    assert 'sample.other' in found[0]['found']
    assert 'settings_/settings.py' in found[0]['expected']


def test_setting_place_right(tmp_path):
    """The declaration in the package-root settings file passes."""
    settings = _sample(tmp_path)
    assert pattern_setting_place(settings) == []


def test_setting_key_wrong(tmp_path):
    """The same key declared twice in one package stops."""
    settings = _write_sample(
        tmp_path, 'src/sample/settings_/settings.py',
        "from clacoto_tools.config_.config_setting import ConfigSetting\n"
        "SETTINGS = (\n"
        "    ConfigSetting(key='sample.value', label='Value', kind='int', default=1,\n"
        "                  help='A value.', owner='tool_/reader.py'),\n"
        "    ConfigSetting(key='sample.value', label='Again', kind='int', default=2,\n"
        "                  help='Again.', owner='tool_/reader.py'),\n"
        ")\n")
    _sample_tree(tmp_path)
    found = pattern_setting_key(settings)
    assert any('sample.value' in row['found'] for row in found)
    assert any('already declared' in row['found'] for row in found)


def test_setting_key_right(tmp_path):
    """A unique lowercase dotted key passes."""
    settings = _sample(tmp_path)
    assert pattern_setting_key(settings) == []


def test_setting_key_base_wrong(tmp_path, monkeypatch):
    """A key already declared by the package base stops at the plugin record."""
    plugin = tmp_path / 'plugin'
    plugin.mkdir()
    settings = _sample(plugin)
    _write_sample(plugin, '.claude-plugin/plugin.json',
                  '{"name": "sample", "dependencies": ["clacoto@clacoto"]}\n')
    base = tmp_path / 'base'
    _write_sample(base, 'src/clacoto/__init__.py', '')
    _write_sample(base, 'src/clacoto/settings_/__init__.py', '')
    _write_sample(base, 'src/clacoto/settings_/settings.py',
                  "from clacoto_tools.config_.config_setting import ConfigSetting\n"
                  "SETTINGS = (ConfigSetting(key='sample.value', label='Base value', kind='int',\n"
                  "                          default=1, help='A base knob.', owner='tool_/reader.py'),)\n")
    monkeypatch.setenv('CLACOTO_ROOT', str(base))
    found = pattern_setting_key(settings)
    assert len(found) == 1
    assert 'sample.value' in found[0]['found']
    assert 'base' in found[0]['found'] and 'already declared' in found[0]['found']


def test_setting_fields_wrong(tmp_path):
    """A record without help and owner stops."""
    settings = _write_sample(
        tmp_path, 'src/sample/settings_/settings.py',
        "from clacoto_tools.config_.config_setting import ConfigSetting\n"
        "SETTINGS = (ConfigSetting(key='sample.value', label='Value', kind='int', default=1),)\n")
    _sample_tree(tmp_path)
    found = pattern_setting_fields(settings)
    assert len(found) == 1
    assert 'help' in found[0]['found'] and 'owner' in found[0]['found']


def test_setting_fields_right(tmp_path):
    """A record with label, help and owner passes."""
    settings = _sample(tmp_path)
    assert pattern_setting_fields(settings) == []


def test_setting_default_wrong(tmp_path):
    """A default outside its bounds stops."""
    settings = _write_sample(
        tmp_path, 'src/sample/settings_/settings.py',
        "from clacoto_tools.config_.config_setting import ConfigSetting\n"
        "SETTINGS = (ConfigSetting(key='sample.value', label='Value', kind='int', default=20,\n"
        "                          bounds=(0, 10), help='A value.', owner='tool_/reader.py'),)\n")
    _sample_tree(tmp_path)
    found = pattern_setting_default(settings)
    assert len(found) == 1
    assert 'outside' in found[0]['found']


def test_setting_default_right(tmp_path):
    """A default that fits its kind and bounds passes."""
    settings = _sample(tmp_path)
    assert pattern_setting_default(settings) == []


def test_setting_owner_wrong(tmp_path):
    """An owner file without the whole key literal stops."""
    settings = _sample(tmp_path)
    _write_sample(tmp_path, 'src/sample/tool_/reader.py',
                  "from clacoto_tools.config_.config_setting import config_setting_get\n"
                  "KEY = 'sample.' + 'value'\n"
                  "def read_value():\n"
                  "    return config_setting_get(KEY)\n")
    found = pattern_setting_owner(settings)
    assert len(found) == 1
    assert 'sample.value' in found[0]['expected']


def test_setting_owner_wrong_outside_package(tmp_path):
    """An owner file outside the settings file's package stops, even when it carries the key."""
    _sample_tree(tmp_path)
    _write_sample(tmp_path, 'src/other/reader.py', "KEY = 'sample.value'\n")
    settings = _write_sample(
        tmp_path, 'src/sample/settings_/settings.py',
        "from clacoto_tools.config_.config_setting import ConfigSetting\n"
        "SETTINGS = (\n"
        "    ConfigSetting(key='sample.value', label='Sample value', kind='int', default=1,\n"
        "                  bounds=(0, 10), help='A sample knob.', owner='src/other/reader.py'),\n"
        ")\n")
    found = pattern_setting_owner(settings)
    assert len(found) == 1
    assert 'same package' in found[0]['expected']
    assert 'src/other/reader.py' in found[0]['found']


def test_setting_owner_wrong_parent_path(tmp_path):
    """An owner path that climbs out of the package stops even when the file carries the key."""
    _sample_tree(tmp_path)
    _write_sample(tmp_path, 'src/other/reader.py', "KEY = 'sample.value'\n")
    settings = _write_sample(
        tmp_path, 'src/sample/settings_/settings.py',
        "from clacoto_tools.config_.config_setting import ConfigSetting\n"
        "SETTINGS = (\n"
        "    ConfigSetting(key='sample.value', label='Sample value', kind='int', default=1,\n"
        "                  bounds=(0, 10), help='A sample knob.', owner='../other/reader.py'),\n"
        ")\n")
    found = pattern_setting_owner(settings)
    assert len(found) == 1
    assert 'same package' in found[0]['expected']
    assert '../other/reader.py' in found[0]['found']


def test_setting_owner_right(tmp_path):
    """The owner file carrying the whole key literal in the same package passes."""
    settings = _sample(tmp_path)
    assert pattern_setting_owner(settings) == []


def test_setting_copy_wrong(tmp_path):
    """A default passed or or-ed at the read stops."""
    settings = _sample(tmp_path)
    _write_sample(tmp_path, 'src/sample/tool_/reader.py',
                  "from clacoto_tools.config_.config_setting import config_setting_get\n"
                  "def read_value():\n"
                  "    return config_setting_get('sample.value', default=1) or 1\n")
    found = pattern_setting_copy(settings)
    assert len(found) == 2
    assert all('sample.value' in row['expected'] for row in found)


def test_setting_copy_right(tmp_path):
    """A read with no fallback passes."""
    settings = _sample(tmp_path)
    assert pattern_setting_copy(settings) == []


def test_setting_unused_wrong(tmp_path):
    """A setting nobody reads is reported."""
    settings = _sample(tmp_path)
    _write_sample(tmp_path, 'src/sample/tool_/reader.py',
                  "def read_value():\n"
                  "    return 1\n")
    found = pattern_setting_unused(settings)
    assert len(found) == 1
    assert 'sample.value' in found[0]['found']


def test_setting_unused_right(tmp_path):
    """A reader outside the settings file passes."""
    settings = _sample(tmp_path)
    assert pattern_setting_unused(settings) == []


def test_setting_unused_reads_through_a_wrapper(tmp_path):
    """A key passed through helper functions of the reader file is taken for unread."""
    settings = _sample(tmp_path)
    helper = ("from clacoto_tools.config_.config_setting import config_setting_get\n"
              "KEY = 'sample.value'\n"
              "def number(key, low):\n"
              "    return max(low, value(key))\n"
              "def value(key):\n"
              "    return config_setting_get(key)\n")
    _write_sample(tmp_path, 'src/sample/tool_/reader.py', helper)
    assert len(pattern_setting_unused(settings)) == 1
    _write_sample(tmp_path, 'src/sample/tool_/reader.py',
                  helper + "def read_value():\n    return number(KEY, 0)\n")
    assert pattern_setting_unused(settings) == []


def test_setting_copy_through_a_wrapper(tmp_path):
    """A second default given to a helper function of the reader file is missed."""
    settings = _sample(tmp_path)
    _write_sample(tmp_path, 'src/sample/tool_/reader.py',
                  "from clacoto_tools.config_.config_setting import config_setting_get\n"
                  "def value(key):\n"
                  "    return config_setting_get(key)\n"
                  "def read_value():\n"
                  "    return value('sample.value') or 5\n")
    assert len(pattern_setting_copy(settings)) == 1


def test_pattern_setting_match(tmp_path):
    """Only settings files and files calling ConfigSetting match the setting kind."""
    settings = _sample(tmp_path)
    assert pattern_setting_match(settings) is True
    other = _write_sample(tmp_path, 'src/sample/tool_/other.py', "VALUE = 1\n")
    assert pattern_setting_match(other) is False


def _sample(root):
    _sample_tree(root)
    return _write_sample(
        root, 'src/sample/settings_/settings.py',
        "from clacoto_tools.config_.config_setting import ConfigSetting\n"
        "SETTINGS = (\n"
        "    ConfigSetting(key='sample.value', label='Sample value', kind='int', default=1,\n"
        "                  bounds=(0, 10), help='A sample knob.', owner='tool_/reader.py'),\n"
        ")\n")


def _sample_tree(root):
    _write_sample(root, 'pyproject.toml',
                  '[project]\nname = "sample"\nversion = "0.1.0"\n')
    _write_sample(root, 'src/sample/__init__.py', '')
    _write_sample(root, 'src/sample/settings_/__init__.py', '')
    _write_sample(root, 'src/sample/tool_/__init__.py', '')
    _write_sample(root, 'src/sample/tool_/reader.py',
                  "from clacoto_tools.config_.config_setting import config_setting_get\n"
                  "def read_value():\n"
                  "    return config_setting_get('sample.value')\n")
