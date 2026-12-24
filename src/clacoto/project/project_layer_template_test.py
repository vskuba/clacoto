"""Checks for the layer-bootstrap template: the render is clean, the generated kit runs, drift speaks.

Search: layer template render test, bootstrap kit drift test, generated layer resolver runs,
stamp cache option test, bad bootstrap parameters refused.
"""
import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import pytest

import clacoto.project.project_layer_template as template

_PARAMS = dict(name='clacoto-demo', prefix='CLACOTO_DEMO', floor='src/clacoto_demo')


def test_render_is_deterministic_and_token_free():
    """Two renders answer the same text; no template token leaks into an artifact."""
    first = template.project_layer_template_render(**_PARAMS)
    second = template.project_layer_template_render(**_PARAMS)
    assert first == second
    assert set(first) == {'src/clacoto_demo/demo_layer.py', 'hooks/hook.sh', 'scripts/clacoto_root.sh',
                          'conftest.py'}
    for text in first.values():
        assert '@@' not in text
        assert text.endswith('\n')


def test_rendered_python_is_valid():
    """Both generated .py files compile — the kit must at least parse where it lands."""
    seen = 0
    for path, text in template.project_layer_template_render(**_PARAMS).items():
        if path.endswith('.py'):
            compile(text, path, 'exec')
            seen += 1
    assert seen == 2, 'the kit must carry exactly the module and the conftest'



def test_policies_switch_the_pointer_reader_the_shell_call_and_the_cache():
    """`env` lets the module read CLACOTO_ROOT and calls it by file; the cache block appears by option."""
    caller = template.project_layer_template_render(env_policy='caller', **_PARAMS)
    assert 'os.environ.get(LAYER_ROOT_ENV' not in caller['src/clacoto_demo/demo_layer.py']
    assert 'python3 -m clacoto_demo.demo_layer' in caller['scripts/clacoto_root.sh']
    by_env = template.project_layer_template_render(env_policy='env', **_PARAMS)
    assert 'os.environ.get(LAYER_ROOT_ENV' in by_env['src/clacoto_demo/demo_layer.py']
    assert 'python3 "$probe/src/clacoto_demo/demo_layer.py"' in by_env['scripts/clacoto_root.sh']
    assert '.cache/clacoto-demo-root.' not in caller['scripts/clacoto_root.sh']
    cached = template.project_layer_template_render(stamp_cache=True, **_PARAMS)
    assert '.cache/clacoto-demo-root.' in cached['scripts/clacoto_root.sh']
    assert 'mv -f "$tmp" "$stamp"' in cached['scripts/clacoto_root.sh']


def test_scripts_floor_names_the_module_without_the_floor_base():
    """A kit parameterized onto the scripts floor: `demo_layer` is importable, `scripts.demo_layer` is not."""
    files = template.project_layer_template_render(name='clacoto-demo', prefix='CLACOTO_DEMO',
                                                   floor='scripts')
    assert set(files) == {'scripts/demo_layer.py', 'hooks/hook.sh', 'scripts/clacoto_root.sh', 'conftest.py'}
    assert 'python3 -m demo_layer' in files['scripts/clacoto_root.sh']
    compile(files['scripts/demo_layer.py'], 'demo_layer.py', 'exec')


@pytest.mark.parametrize('kwargs, part', [
    (dict(name='Bad_Name', prefix='CLACOTO_DEMO'), 'name'),
    (dict(name='clacoto-demo', prefix='demo'), 'prefix'),
    (dict(name='clacoto-demo', prefix='CLACOTO_DEMO', floor='../outside'), 'floor'),
    (dict(name='clacoto-demo', prefix='CLACOTO_DEMO', floor='/absolute'), 'floor'),
    (dict(name='clacoto-demo', prefix='CLACOTO_DEMO',
          dispatcher='/outside/hook.py'), 'dispatcher'),
    (dict(name='clacoto-demo', prefix='CLACOTO_DEMO',
          dispatcher='../outside/hook.py'), 'dispatcher'),
    (dict(name='clacoto-demo', prefix='CLACOTO_DEMO', env_policy='both'), 'env_policy'),
])
def test_parameters_a_kit_cannot_be_built_from_are_refused(kwargs, part):
    """Each refused parameter names itself in the error — a wrong kit is worse than none."""
    with pytest.raises(ValueError) as caught:
        template.project_layer_template_render(**kwargs)
    assert part in str(caught.value)


def test_generated_resolver_answers_the_explicit_pointer(tmp_path):
    """The generated module, run by file like the shell does, prints the pointer it was passed."""
    files = template.project_layer_template_render(**_PARAMS)
    plugin = _make_plugin(tmp_path / 'plugins' / 'renamed-copy', 'clacoto-demo')
    base = _make_base(tmp_path / 'layer')
    path = plugin / 'src/clacoto_demo/demo_layer.py'
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(files['src/clacoto_demo/demo_layer.py'], encoding='utf-8')
    answer = subprocess.run([sys.executable, '-I', str(path), str(plugin), str(base)],
                            capture_output=True, text=True,
                            env={'HOME': str(tmp_path / 'no-home'), 'CLAUDE_CONFIG_DIR': str(tmp_path / 'no-cfg')})
    assert answer.returncode == 0, answer.stderr
    assert Path(answer.stdout.strip()) == base


def test_generated_resolver_finds_the_dev_neighbour_of_a_renamed_checkout(tmp_path):
    """No pointer, a renamed plugin checkout: the `clacoto` neighbour along the ancestors answers."""
    files = template.project_layer_template_render(name='clacoto-demo', prefix='CLACOTO_DEMO',
                                                   floor='scripts')
    plugin = _make_plugin(tmp_path / 'work' / 'dsh-copies-demo-x1', 'clacoto-demo')
    base = _make_base(tmp_path / 'work' / 'clacoto')
    path = plugin / 'scripts/demo_layer.py'
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(files['scripts/demo_layer.py'], encoding='utf-8')
    answer = subprocess.run([sys.executable, '-I', str(path), str(plugin)],
                            capture_output=True, text=True,
                            env={'HOME': str(tmp_path / 'no-home'), 'CLAUDE_CONFIG_DIR': str(tmp_path / 'no-cfg')})
    assert answer.returncode == 0, answer.stderr
    assert Path(answer.stdout.strip()) == base


def test_generated_resolver_stays_silent_without_any_layer(tmp_path):
    """Nothing installed, no neighbour, no pointer — the launcher contract: silent, exit 1."""
    files = template.project_layer_template_render(name='clacoto-demo', prefix='CLACOTO_DEMO',
                                                   floor='scripts')
    plugin = _make_plugin(tmp_path / 'lonely', 'clacoto-demo')
    path = plugin / 'scripts/demo_layer.py'
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(files['scripts/demo_layer.py'], encoding='utf-8')
    answer = subprocess.run([sys.executable, '-I', '-S', str(path), str(plugin)],
                            capture_output=True, text=True,
                            env={'HOME': str(tmp_path / 'no-home'), 'CLAUDE_CONFIG_DIR': str(tmp_path / 'no-cfg')})
    assert answer.returncode == 1 and answer.stdout == ''


def test_write_then_drift_is_clean_and_an_edit_is_a_finding(tmp_path, capsys):
    """The CLI lays the kit down, the drift entry agrees; one edited byte is a named finding."""
    assert template.project_layer_template_main(['--root', str(tmp_path), '--name', 'clacoto-demo',
                                                 '--prefix', 'CLACOTO_DEMO', '--floor', 'scripts',
                                                 '--write']) == 0
    assert template.project_layer_template_drift(tmp_path, 'clacoto-demo', 'CLACOTO_DEMO',
                                                 floor='scripts') == []
    (tmp_path / 'hooks' / 'hook.sh').write_text('# hand edited\n', encoding='utf-8')
    findings = template.project_layer_template_drift(tmp_path, 'clacoto-demo', 'CLACOTO_DEMO',
                                                     floor='scripts')
    assert len(findings) == 1 and findings[0].startswith('hooks/hook.sh:')
    assert template.project_layer_template_main(['--root', str(tmp_path), '--name', 'clacoto-demo',
                                                 '--prefix', 'CLACOTO_DEMO', '--floor', 'scripts']) == 1
    assert 'hooks/hook.sh' in capsys.readouterr().out


def test_conftest_skeleton_keeps_the_guards():
    """The generated conftest keeps only the isolation and the fail-closed guard; the launcher owns paths."""
    text = template.project_layer_template_render(**_PARAMS)['conftest.py']
    assert "pytest_plugins = ['clacoto_tools.tests_.tests_isolation']" in text
    assert 'refusing to run on' in text and 'the real HOME' in text
    assert 'clacoto-demo tests need the clacoto isolation plugin' in text
    assert 'sys.path' not in text and '_base' not in text


def test_generated_resolver_names_the_core_root_not_the_tools_package(tmp_path):
    """A tools wheel beside the core: the fallback answers the core layer root, never clacoto_tools.

    The importable step used to take the parent of `clacoto_tools.path`, which after the move into
    the package is the library directory, not the layer; the core `clacoto` package names the root.
    """
    files = template.project_layer_template_render(**_PARAMS)
    module = tmp_path / 'demo_layer.py'
    module.write_text(files['src/clacoto_demo/demo_layer.py'], encoding='utf-8')
    spec = importlib.util.spec_from_file_location('clacoto_demo_layer_importable', module)
    loaded = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(loaded)
    found = loaded._layer_importable()
    assert found is not None
    assert loaded.demo_layer_is_root(found)
    tools = importlib.util.find_spec('clacoto_tools')
    tools_dir = Path(tools.origin).resolve().parent if tools and tools.origin else None
    assert found != tools_dir


def test_the_page_becomes_the_documentation_line_of_the_module_only():
    """`page` adds one line right after `Search:`; without it the kit is unchanged, a bad name is refused."""
    plain = template.project_layer_template_render(**_PARAMS)
    paged = template.project_layer_template_render(**_PARAMS, page='demo_layer')
    module = 'src/clacoto_demo/demo_layer.py'
    assert 'demo layer resolver.\nDocumentation: demo_layer\n' in paged[module]
    assert paged[module].replace('Documentation: demo_layer\n', '') == plain[module]
    assert {path for path in plain if plain[path] != paged[path]} == {module}
    with pytest.raises(ValueError, match='page'):
        template.project_layer_template_render(**_PARAMS, page='Demo page.md')


def _make_plugin(root: Path, name: str) -> Path:
    """A directory carrying this plugin's own signs — the manifest and the hooks list."""
    (root / '.claude-plugin').mkdir(parents=True, exist_ok=True)
    (root / '.claude-plugin' / 'plugin.json').write_text(json.dumps({'name': name}), encoding='utf-8')
    (root / 'hooks').mkdir(exist_ok=True)
    (root / 'hooks' / 'hooks.json').write_text('{}', encoding='utf-8')
    return root


def _make_base(root: Path, name: str = 'clacoto') -> Path:
    """A directory that answers as a clacoto root: the marker launcher and a naming manifest."""
    (root / 'scripts' / 'claude_plugin').mkdir(parents=True, exist_ok=True)
    (root / 'scripts' / 'claude_plugin' / 'claude_plugin_hook.py').write_text('# launcher\n',
                                                                              encoding='utf-8')
    (root / '.claude-plugin').mkdir(exist_ok=True)
    (root / '.claude-plugin' / 'plugin.json').write_text(json.dumps({'name': name}), encoding='utf-8')
    return root
