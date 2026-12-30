"""Tests for mcp_publish: server.json, MCPB manifest and pack, snippets, readiness.

The registry schema is vendored next to the module, so validation runs offline;
the one `mcpb validate` test uses npx and skips when npx is absent.
"""
import io
import json
import re
import shutil
import subprocess
import urllib.error
import urllib.request
import sys
import zipfile
from pathlib import Path
from typing import Any

_here = str(Path(__file__).resolve().parent)
sys.path[:] = [item for item in sys.path if item not in ('', '.', _here)]
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import clacoto_tools.path  # noqa: F401

import pytest

import clacoto_tools.mcp_.mcp_publish as publish
from clacoto_tools.mcp_.mcp_publish import (
    MCP_PUBLISH_SCHEMA_URL, _main, mcp_publish_manifest_new,
    mcp_publish_manifest_validate, mcp_publish_pack, mcp_publish_readiness,
    mcp_publish_schema_load, mcp_publish_server_json,
    mcp_publish_server_json_validate, mcp_publish_snippet_claude_ai,
    mcp_publish_snippet_claude_code, mcp_publish_snippet_claude_desktop,
    mcp_publish_snippet_cursor, mcp_publish_snippets,
)

REMOTE = 'https://mcp.example.test/mcp'


# ————— server.json —————

def test_server_json_remote_only():
    """A remote server gets a remotes entry and no packages."""
    data = mcp_publish_server_json('io.github.example/notes', '1.0.0',
                                   'Notes over MCP', remote_url=REMOTE)

    assert data['remotes'] == [{'type': 'streamable-http', 'url': REMOTE}]
    assert 'packages' not in data
    assert data['$schema'] == MCP_PUBLISH_SCHEMA_URL
    assert mcp_publish_server_json_validate(data) == []


def test_server_json_local_package_stdio():
    """A local package gets a packages entry, transport defaulting to stdio."""
    data = mcp_publish_server_json(
        'com.example/notes', '1.2.0', 'Local notes', package={
            'registryType': 'pypi', 'identifier': 'notes-mcp',
            'environmentVariables': [{'name': 'NOTES_KEY', 'isSecret': True}]},
        title='Notes')

    assert data['packages'][0]['transport'] == {'type': 'stdio'}
    assert data['packages'][0]['environmentVariables'][0]['name'] == 'NOTES_KEY'
    assert data['title'] == 'Notes'
    assert mcp_publish_server_json_validate(data) == []


def test_server_json_remote_and_package_together():
    """remotes and packages coexist when a server offers both."""
    data = mcp_publish_server_json(
        'io.github.example/notes', '1.0.0', 'Notes', remote_url=REMOTE,
        package={'registryType': 'npm', 'identifier': '@example/notes-mcp'})

    assert data['remotes'] and data['packages']
    assert mcp_publish_server_json_validate(data) == []


@pytest.mark.parametrize('kwargs,match', [
    ({'name': ''}, 'not reverse-DNS'),
    ({'name': 'no-slash'}, 'not reverse-DNS'),
    ({'name': 'a/b/c'}, 'not reverse-DNS'),
    ({'description': ''}, 'description is empty'),
    ({'description': 'x' * 101}, 'at most 100'),
    ({'version': '^1.0.0'}, 'not a concrete version'),
    ({'remote_url': 'ftp://x/mcp'}, 'is not an http'),
])
def test_server_json_rejects_bad_shape(kwargs, match):
    """Name, description, version and remote URL are checked before any schema."""
    args = {'name': 'io.github.example/notes', 'version': '1.0.0',
            'description': 'Notes over MCP', 'remote_url': REMOTE}
    args.update(kwargs)
    with pytest.raises(ValueError, match=match):
        mcp_publish_server_json(**args)


def test_server_json_validate_reports_missing_version_and_bad_name():
    """The vendored schema catches what the builder would refuse too."""
    problems = mcp_publish_server_json_validate({'name': 'no slash', 'description': 'x'})

    assert any('version' in p for p in problems)
    assert any('/name' in p for p in problems)


def test_vendored_schema_is_the_dated_release():
    """The vendored file is the dated 2025-12-11 release, and the $schema stamps it."""
    schema = mcp_publish_schema_load()

    assert schema['$id'] == 'https://static.modelcontextprotocol.io/schemas/2025-12-11/server.schema.json'
    assert MCP_PUBLISH_SCHEMA_URL == schema['$id']
    assert schema['$schema'] == 'http://json-schema.org/draft-07/schema#'
    assert 'ServerDetail' in schema['definitions']


# ————— manifest —————

def _manifest(**kwargs):
    return mcp_publish_manifest_new(
        'notes-mcp', '1.0.0', 'Notes over MCP', 'Example Author',
        entry_point='src/server.py', **kwargs)


def test_manifest_uv_shape_and_secrets():
    """uv type, uv run command, secrets as sensitive user_config, never a value."""
    manifest = _manifest(secrets=[{'key': 'api_key', 'title': 'API Key',
                                   'description': 'The notes API key', 'env': 'NOTES_KEY',
                                   'required': True}])

    assert manifest['manifest_version'] == '0.4'
    assert manifest['server'] == {
        'type': 'uv', 'entry_point': 'src/server.py',
        'mcp_config': {'command': 'uv',
                       'args': ['run', '--directory', '${__dirname}', 'src/server.py'],
                       'env': {'NOTES_KEY': '${user_config.api_key}'}}}
    assert manifest['user_config']['api_key'] == {
        'type': 'string', 'title': 'API Key', 'description': 'The notes API key',
        'sensitive': True, 'required': True}
    assert mcp_publish_manifest_validate(manifest) == []


def test_manifest_without_secrets_has_no_user_config():
    """No secrets — no user_config, no env block."""
    manifest = _manifest()

    assert 'user_config' not in manifest
    assert 'env' not in manifest['server']['mcp_config']


def test_manifest_validate_flags_missing_sensitive_and_undeclared():
    """A plain string secret and an undeclared ${user_config.…} are both problems."""
    manifest = _manifest()
    manifest['user_config'] = {'api_key': {'type': 'string', 'title': 'API Key',
                                           'description': 'key'}}
    manifest['server']['mcp_config']['env'] = {'NOTES_KEY': '${user_config.other}',
                                               'API_KEY': '${user_config.api_key}'}

    problems = mcp_publish_manifest_validate(manifest)

    assert any('sensitive' in p for p in problems)
    assert any('undeclared user_config.other' in p for p in problems)


def test_manifest_rejects_absolute_entry_point():
    """The entry point must stay inside the bundle and be a .py file."""
    with pytest.raises(ValueError, match='inside the bundle'):
        mcp_publish_manifest_new('notes-mcp', '1.0.0', 'Notes', 'A',
                                 entry_point='/srv/server.py')
    with pytest.raises(ValueError, match='not a .py file'):
        mcp_publish_manifest_new('notes-mcp', '1.0.0', 'Notes', 'A', entry_point='server.js')


# ————— pack —————

def _bundle_tree(tmp_path: Path, name: str = 'bundle', **files) -> Path:
    root = Path(tmp_path) / name
    root.mkdir()
    (root / 'pyproject.toml').write_text('[project]\nname = "notes"\nversion = "1.0.0"\n')
    (root / 'src').mkdir()
    (root / 'src' / 'server.py').write_text('# demo server\n')
    (root / 'manifest.json').write_text(
        json.dumps(mcp_publish_manifest_new('notes-mcp', '1.0.0', 'Notes', 'Example Author')) + '\n')
    for name, text in files.items():
        target = root / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text)
    return root


def test_pack_is_deterministic_and_complete(tmp_path):
    """Two packs of the same folder are byte-identical and carry the bundle."""
    root = _bundle_tree(tmp_path)

    first = mcp_publish_pack(root, tmp_path / 'first.mcpb')
    second = mcp_publish_pack(root, tmp_path / 'second.mcpb')

    assert first.read_bytes() == second.read_bytes()
    with zipfile.ZipFile(first) as bundle:
        assert sorted(bundle.namelist()) == ['manifest.json', 'pyproject.toml', 'src/server.py']


def test_pack_refuses_env_keys_git_and_venv(tmp_path):
    """Secrets, keys, .git and virtualenvs never ride into the zip."""
    for index, extra in enumerate(('.env', 'server.key', 'id_rsa')):
        root = _bundle_tree(tmp_path, name=f'bundle-{index}', **{extra: 'x'})
        with pytest.raises(ValueError, match=re.escape(extra)):
            mcp_publish_pack(root, tmp_path / f'out-{index}.mcpb')
    for index, extra in enumerate(('.git/config', '.venv/pyvenv.cfg',
                                   '__pycache__/server.pyc')):
        root = _bundle_tree(tmp_path, name=f'skip-{index}', **{extra: 'x'})
        packed = mcp_publish_pack(root, tmp_path / f'skip-{index}.mcpb')
        with zipfile.ZipFile(packed) as bundle:
            assert extra not in bundle.namelist()


def test_pack_refuses_symlink_leading_outside(tmp_path):
    """A symlink that escapes the folder is refused; one staying inside is followed."""
    outside = tmp_path / 'outside.txt'
    outside.write_text('outside')
    root = _bundle_tree(tmp_path)
    (root / 'link.txt').symlink_to(outside)
    with pytest.raises(ValueError, match='outside the folder'):
        mcp_publish_pack(root, tmp_path / 'out.mcpb')

    inside = _bundle_tree(tmp_path, name='second', **{'src/real.txt': 'inside'})
    (inside / 'alias.txt').symlink_to(inside / 'src' / 'real.txt')
    packed = mcp_publish_pack(inside, tmp_path / 'inside.mcpb')
    with zipfile.ZipFile(packed) as bundle:
        assert bundle.read('alias.txt').decode() == 'inside'


def test_pack_manifest_argument_replaces_the_file(tmp_path):
    """A manifest passed in wins over a manifest.json already in the folder."""
    root = _bundle_tree(tmp_path)
    replacement = mcp_publish_manifest_new('other-mcp', '2.0.0', 'Other', 'Author')

    packed = mcp_publish_pack(root, tmp_path / 'out.mcpb', manifest=replacement)

    with zipfile.ZipFile(packed) as bundle:
        assert json.loads(bundle.read('manifest.json'))['name'] == 'other-mcp'


def test_pack_respects_mcpbignore(tmp_path):
    """A .mcpbignore glob keeps a file out without a refusal."""
    root = _bundle_tree(tmp_path, **{'.mcpbignore': '*.log\n', 'debug.log': 'noise'})

    packed = mcp_publish_pack(root, tmp_path / 'out.mcpb')

    with zipfile.ZipFile(packed) as bundle:
        assert 'debug.log' not in bundle.namelist()


def test_pack_refuses_secret_names(tmp_path):
    """An exact-name blocklist cannot win: *.env, prod.env, credentials, service-account, .npmrc."""
    for index, extra in enumerate(('.env.production', 'prod.env', 'config/credentials.json',
                                   'config/service-account.json', 'secrets.toml',
                                   '.npmrc', '.netrc', '.aws/credentials')):
        root = _bundle_tree(tmp_path, name=f'names-{index}', **{extra: 'x'})
        with pytest.raises(ValueError, match=re.escape(Path(extra).name)):
            mcp_publish_pack(root, tmp_path / f'names-{index}.mcpb')


def test_pack_content_scan_reports_file_and_line_without_the_secret(tmp_path):
    """A private-key block or token shape inside an ordinary file is refused by line."""
    root = _bundle_tree(tmp_path, **{'config/notes.json':
                                     '{"note": "see below"}\n-----BEGIN PRIVATE KEY-----\nabc'})
    with pytest.raises(ValueError, match=r'config/notes\.json:2'):
        mcp_publish_pack(root, tmp_path / 'out.mcpb')
    root2 = _bundle_tree(tmp_path, name='scan2', **{'src/keys.txt': 'token: ghp_abcdefghijklmnopqrstuv\n'})
    with pytest.raises(ValueError) as caught:
        mcp_publish_pack(root2, tmp_path / 'out2.mcpb')
    assert 'ghp_abcdefghijklmnopqrstuv' not in str(caught.value)


def test_pack_dotfiles_need_an_explicit_include(tmp_path):
    """Dotfiles and dot-directories are never packed implicitly; include opts one in."""
    root = _bundle_tree(tmp_path, **{'.hidden': 'data', '.config/inner.txt': 'data'})
    with pytest.raises(ValueError, match='dotfile'):
        mcp_publish_pack(root, tmp_path / 'out.mcpb')
    packed = mcp_publish_pack(root, tmp_path / 'out2.mcpb',
                              include=['.hidden', '.config/inner.txt'])
    with zipfile.ZipFile(packed) as bundle:
        assert '.hidden' in bundle.namelist()
        assert '.config/inner.txt' in bundle.namelist()


def test_pack_env_example_needs_clean_content(tmp_path):
    """A .env.example packs only when its content passes the shape scan."""
    root = _bundle_tree(tmp_path, **{'.env.example': 'API_KEY=<your-key>\n'})
    packed = mcp_publish_pack(root, tmp_path / 'ok.mcpb')
    with zipfile.ZipFile(packed) as bundle:
        assert '.env.example' in bundle.namelist()
    bad = _bundle_tree(tmp_path, name='badenv', **{'.env.example': 'API_KEY=ghp_abcdefghijklmnopqrstuv\n'})
    with pytest.raises(ValueError, match=r'\.env\.example:1'):
        mcp_publish_pack(bad, tmp_path / 'bad.mcpb')


def test_pack_does_not_refuse_ordinary_token_source(tmp_path):
    """src/token_utils.py is source, not a secret file."""
    root = _bundle_tree(tmp_path, **{'src/token_utils.py': 'def make_token(): pass\n'})
    packed = mcp_publish_pack(root, tmp_path / 'out.mcpb')
    with zipfile.ZipFile(packed) as bundle:
        assert 'src/token_utils.py' in bundle.namelist()


def test_pack_ignore_is_applied_before_refusing(tmp_path):
    """An ignored .env.production is simply left out; without the line it is refused."""
    root = _bundle_tree(tmp_path, **{'.mcpbignore': '.env.production\n', '.env.production': 'x'})
    packed = mcp_publish_pack(root, tmp_path / 'out.mcpb')
    with zipfile.ZipFile(packed) as bundle:
        assert '.env.production' not in bundle.namelist()
    plain = _bundle_tree(tmp_path, name='plain', **{'.env.production': 'x'})
    with pytest.raises(ValueError, match=r'\.env\.production'):
        mcp_publish_pack(plain, tmp_path / 'plain.mcpb')


def test_pack_earlier_mcpb_outputs_are_never_packed(tmp_path):
    """A previous notes.mcpb inside the folder is not packed into the next one."""
    root = _bundle_tree(tmp_path, **{'old.mcpb': 'zip-bytes'})
    packed = mcp_publish_pack(root, tmp_path / 'new.mcpb')
    with zipfile.ZipFile(packed) as bundle:
        assert 'old.mcpb' not in bundle.namelist()


def test_pack_symlink_target_name_and_content_are_checked(tmp_path):
    """A symlink whose target is a credentials file or holds a key is refused by the target."""
    root = _bundle_tree(tmp_path, **{'config/credentials.json': '{"x": 1}'})
    (root / 'link.txt').symlink_to(root / 'config' / 'credentials.json')
    with pytest.raises(ValueError, match='credentials'):
        mcp_publish_pack(root, tmp_path / 'out.mcpb')
    root2 = _bundle_tree(tmp_path, name='link2', **{'src/plain.txt': '-----BEGIN RSA PRIVATE KEY-----\n'})
    (root2 / 'alias.txt').symlink_to(root2 / 'src' / 'plain.txt')
    with pytest.raises(ValueError, match=r'src/plain\.txt:1'):
        mcp_publish_pack(root2, tmp_path / 'out2.mcpb')


def test_pack_content_scan_catches_common_leaks(tmp_path):
    """Connection-URL passwords, Stripe keys, and named assignments all block packing."""
    cases = {
        'code': 'DB_PASSWORD = "hunter2hunter2"\n',
        # In two parts: GitHub refuses a push with anything shaped like a live key.
        'stripe': 'KEY="sk_' + 'live_abcdefghijklmnopqrstuvwx"\n',
        'url': 'DSN = "postgres://admin:hunter2@db.example.test/x"\n',
        'yaml': 'api_key: 9f8e7d6c5b4a39281706f5e4d3c2b1a0\n',
        'toml': 'token = "abcdefghij1234567890"\n',
        'ini': 'secret = hunter2hunter2\n',
    }
    for index, (kind, text) in enumerate(cases.items()):
        root = _bundle_tree(tmp_path, name=f'leak-{index}', **{f'src/{kind}.txt': text})
        with pytest.raises(ValueError, match=r'\.txt:1'):
            mcp_publish_pack(root, tmp_path / f'leak-{index}.mcpb')


def test_pack_content_scan_ignores_placeholders_and_references(tmp_path):
    """Environ lookups, getpass(), ${user_config.…}, placeholders and calls never trip it."""
    clean = (
        'token = os.environ["API_TOKEN"]\n'
        'password = getpass()\n'
        'key = "${user_config.api_key}"\n'
        'api_key = "<API_KEY>"\n'
        'secret = "your-key-here"\n'
        'token = "changeme"\n'
        'api_key = ""\n'
        'def get_token(api_key: str) -> str: ...\n'
        'call(api_key="sk-ant-...")\n'
    )
    root = _bundle_tree(tmp_path, **{'src/clean.py': clean})
    packed = mcp_publish_pack(root, tmp_path / 'out.mcpb')
    with zipfile.ZipFile(packed) as bundle:
        assert 'src/clean.py' in bundle.namelist()


def test_pack_content_scan_lets_names_that_only_describe_a_secret_through(tmp_path):
    """`TOKEN_URL`, `token_type`, `API_KEY_ENV` hold no secret — false alarms teach people to allow blindly."""
    clean = ('TOKEN_URL = "https://auth.example.test/oauth/token"\n'
             'token_type = "authorization_code"\n'
             'API_KEY_ENV = "NOTES_API_KEY"\n'
             '{"token_endpoint": "https://a.example.test/token", "max_tokens": 4096}\n'
             '# password: required field, see the docs\n')
    root = _bundle_tree(tmp_path, **{'src/clean.py': clean})
    with zipfile.ZipFile(mcp_publish_pack(root, tmp_path / 'out.mcpb')) as bundle:
        assert 'src/clean.py' in bundle.namelist()


@pytest.mark.parametrize('line', [
    'connect(token_type="authorization_code", api_key="hunter2hunter2")',  # the second name on the line
    'login(password=getpass(), secret="hunter2hunter2")',
    '# password = "hunter2hunter2"',  # commented out, still shipped
    'TOKEN_URL = "https://admin:hunter2hunter2@db.example.test/x"',
])
def test_pack_content_scan_sees_past_a_harmless_first_match(tmp_path, line):
    """One harmless name on a line, a comment sign or a `_URL` suffix must not hide a real value."""
    root = _bundle_tree(tmp_path, **{'src/leak.py': line + '\n'})
    with pytest.raises(ValueError, match='src/leak.py:1'):
        mcp_publish_pack(root, tmp_path / 'out.mcpb')


def test_pack_refuses_database_files_unless_included(tmp_path):
    """*.sqlite, *.db, *.sql and *.dump are refused; include opts one in."""
    for index, extra in enumerate(('data.sqlite', 'data.db', 'dump.sql', 'backup.dump')):
        root = _bundle_tree(tmp_path, name=f'db-{index}', **{extra: 'x'})
        with pytest.raises(ValueError, match=re.escape(extra)):
            mcp_publish_pack(root, tmp_path / f'db-{index}.mcpb')
    root = _bundle_tree(tmp_path, name='db-ok', **{'dump.sql': 'CREATE TABLE x (id INT);'})
    packed = mcp_publish_pack(root, tmp_path / 'db-ok.mcpb', include=['dump.sql'])
    with zipfile.ZipFile(packed) as bundle:
        assert 'dump.sql' in bundle.namelist()


def test_pack_allow_skips_only_the_content_scan(tmp_path):
    """allow= opts one file out of the shape scan; name and dotfile rules still apply."""
    root = _bundle_tree(tmp_path, **{'fixtures/fake.jwt':
                                     'eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxIn0.signature-signature\n'})
    with pytest.raises(ValueError, match='fixtures/fake\\.jwt:1'):
        mcp_publish_pack(root, tmp_path / 'out.mcpb')
    packed = mcp_publish_pack(root, tmp_path / 'out2.mcpb', allow=['fixtures/fake.jwt'])
    with zipfile.ZipFile(packed) as bundle:
        assert 'fixtures/fake.jwt' in bundle.namelist()
    dotted = _bundle_tree(tmp_path, name='dotted', **{'.env': 'API_KEY=abcdefghij1234567890\n'})
    with pytest.raises(ValueError, match='dotfile'):
        mcp_publish_pack(dotted, tmp_path / 'dotted.mcpb', allow=['.env'])


def test_cli_pack_allow_prints_allowed_files(tmp_path, capsys):
    """CLI --allow packs the file and prints it as allowed, so a human sees the exception."""
    root = _bundle_tree(tmp_path, **{'fixtures/fake.jwt':
                                     'eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxIn0.signature-signature\n'})

    assert _main(['pack', str(root), str(tmp_path / 'cli.mcpb'),
                  '--allow', 'fixtures/fake.jwt']) == 0

    out = capsys.readouterr().out
    assert 'allowed' in out and 'fixtures/fake.jwt' in out


def test_pack_needs_pyproject(tmp_path):
    """A uv bundle without pyproject.toml is refused up front."""
    root = tmp_path / 'bare'
    root.mkdir()
    (root / 'manifest.json').write_text('{}')
    with pytest.raises(ValueError, match='pyproject.toml'):
        mcp_publish_pack(root, tmp_path / 'out.mcpb')


def test_publish_probe_does_not_follow_redirect(monkeypatch):
    """_http_probe reports a 302 and its Location instead of following it."""
    def fake(req, timeout=None):
        return urllib.error.HTTPError(req.full_url, 302, 'Found',
                                      {'Location': 'http://localhost:9000/mcp'},
                                      io.BytesIO(b''))
    monkeypatch.setattr(publish, '_open', fake)

    status, headers, _body = publish._http_probe('http://127.0.0.1:8791/mcp', timeout=5)

    assert status == 302 and headers['location'] == 'http://localhost:9000/mcp'


def test_cli_pack_prints_the_packed_file_list(tmp_path, capsys):
    """pack prints the output path and the list of files that went into it."""
    root = _bundle_tree(tmp_path)

    assert _main(['pack', str(root), str(tmp_path / 'cli.mcpb')]) == 0

    out = capsys.readouterr().out
    assert 'manifest.json' in out and 'pyproject.toml' in out and 'src/server.py' in out


# ————— snippets —————

def test_claude_code_http_with_header_placeholder():
    """HTTP: transport, name, URL, header after the URL, key is a placeholder."""
    got = mcp_publish_snippet_claude_code(
        'notes', transport='http', url=REMOTE,
        headers=['Authorization: Bearer <API_KEY>'])

    assert got == ('claude mcp add --transport http notes https://mcp.example.test/mcp '
                   '--header \'Authorization: Bearer <API_KEY>\'')


def test_claude_code_stdio_after_double_dash():
    """stdio: --env before --, the launcher after --, each part quoted."""
    got = mcp_publish_snippet_claude_code(
        'notes', transport='stdio', command='uv',
        args=['run', '--directory', '/srv/my notes', 'server.py'],
        env={'NOTES_KEY': '<NOTES_KEY>'})

    assert got == ("claude mcp add --transport stdio notes --env 'NOTES_KEY=<NOTES_KEY>' "
                   "-- uv run --directory '/srv/my notes' server.py")


def test_desktop_and_cursor_json_shapes():
    """Desktop stdio is command/args/env; Cursor remote is url/headers/auth."""
    desktop = json.loads(mcp_publish_snippet_claude_desktop(
        'notes', command='uv', args=['run', 'server.py'], env={'K': '<K>'}))
    assert desktop['mcpServers']['notes'] == {
        'command': 'uv', 'args': ['run', 'server.py'], 'env': {'K': '<K>'}}
    cursor = json.loads(mcp_publish_snippet_cursor(
        'notes', url=REMOTE, headers={'Authorization': 'Bearer ${env:API_KEY}'},
        auth={'CLIENT_ID': 'id', 'scopes': ['read']}))
    assert cursor['mcpServers']['notes']['url'] == REMOTE
    assert cursor['mcpServers']['notes']['auth']['CLIENT_ID'] == 'id'


def test_claude_ai_steps_name_the_url_and_auth():
    """claude.ai is text steps: name, URL, OAuth sign-in."""
    got = mcp_publish_snippet_claude_ai('notes', REMOTE)

    assert 'notes' in got and REMOTE in got and 'OAuth' in got
    assert 'custom connector' in got


def test_snippets_combined_api_key_uses_placeholders_only():
    """Combined: API key becomes <API_KEY> everywhere, never a real value."""
    snippets = mcp_publish_snippets('notes', transport='http', url=REMOTE, auth='api-key')

    assert '<API_KEY>' in snippets['claude_code']
    assert json.loads(snippets['cursor'])['mcpServers']['notes']['headers']['Authorization'] \
        == 'Bearer <API_KEY>'
    assert 'API_KEY' in snippets['claude_ai']


# ————— readiness —————

def _ready_tools():
    return [{'name': 'note_get', 'title': 'Get a note', 'description': 'Read one note.',
             'annotations': {'readOnlyHint': True}}]


def test_readiness_server_object_reuses_lint():
    """A kit-registered server passes; a raw SDK registration without hints is flagged."""
    from clacoto_tools.mcp_.mcp_server import mcp_server_new
    from clacoto_tools.mcp_.mcp_tool import mcp_tool_add

    def note_get(note_id: str) -> dict[str, Any]:
        """Read one note by its id."""
        return {'id': note_id}

    server = mcp_server_new('ready', '0.1')
    mcp_tool_add(server, note_get, title='Get a note', read_only=True)
    assert mcp_publish_readiness(server=server) == []

    raw = mcp_server_new('raw', '0.1')
    raw.add_tool(note_get, name='note_get', description='Read one note.')
    problems = mcp_publish_readiness(server=raw)
    assert any('no title' in p for p in problems)
    assert any('annotations' in p for p in problems)


def test_readiness_wire_tools_check_title_hint_and_length():
    """Live listing: title, hint, description and the 64-character name rule."""
    long_name = 'x' * 65
    tools = [
        {'name': 'good', 'title': 'Good', 'description': 'ok',
         'annotations': {'destructiveHint': True}},
        {'name': long_name, 'description': 'no title, no hint'},
        {'name': 'bare', 'title': 'Bare'},
    ]

    problems = mcp_publish_readiness('https://mcp.example.test/mcp', tools=tools, oauth=False)

    assert any('65 characters' in p for p in problems)
    assert sum('no title' in p for p in problems) == 1
    assert sum('readOnlyHint' in p for p in problems) == 2  # the long one and 'bare'
    assert sum('empty description' in p for p in problems) == 1


def test_readiness_http_remote_is_a_problem_loopback_is_not():
    """HTTPS is demanded for remote URLs; a loopback dev server is exempt."""
    assert any('not https' in p for p in mcp_publish_readiness(
        'http://mcp.example.test/mcp', tools=_ready_tools(), oauth=False))
    assert mcp_publish_readiness('http://127.0.0.1:8791/mcp', tools=_ready_tools()) == []


def test_readiness_oauth_metadata_chain(monkeypatch):
    """401 pointer → protected-resource metadata → issuer metadata, all reachable."""
    monkeypatch.setattr(
        publish, '_http_probe',
        lambda url, timeout: (401, {'www-authenticate':
                                    'Bearer resource_metadata="https://mcp.example.test/.well-known/oauth-protected-resource"'}, ''))
    seen = []

    def fetch(url, timeout=None):
        seen.append(url)
        if url.endswith('/oauth-protected-resource'):
            return {'resource': REMOTE, 'authorization_servers': ['https://auth.example.test']}
        if url.endswith('/oauth-authorization-server'):
            return {'issuer': 'https://auth.example.test'}
        raise RuntimeError(f'unexpected {url}')

    assert mcp_publish_readiness(REMOTE, tools=_ready_tools(), fetch=fetch) == []
    assert seen[0].endswith('/oauth-protected-resource')
    assert seen[1].endswith('/oauth-authorization-server')


def test_readiness_oauth_issuer_without_metadata_is_a_problem(monkeypatch):
    """An issuer whose /.well-known metadata does not answer is reported."""
    monkeypatch.setattr(
        publish, '_http_probe',
        lambda url, timeout: (401, {'www-authenticate':
                                    'Bearer resource_metadata="https://mcp.example.test/meta"'}, ''))

    def fetch(url, timeout=None):
        if url == 'https://mcp.example.test/meta':
            return {'authorization_servers': ['https://auth.example.test']}
        raise RuntimeError('404')

    problems = mcp_publish_readiness(REMOTE, tools=_ready_tools(), fetch=fetch)

    assert any('authorization-server metadata' in p for p in problems)


# ————— CLI —————

def test_cli_server_json_and_validate(tmp_path, capsys):
    """server-json prints the entry; validate exits 1 on a bad file, 0 on a good one."""
    assert _main(['server-json', '--name', 'io.github.example/notes', '--version', '1.0.0',
                  '--description', 'Notes over MCP', '--remote-url', REMOTE]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data['remotes'][0]['url'] == REMOTE

    good = tmp_path / 'good.json'
    good.write_text(json.dumps(data))
    assert _main(['validate', str(good)]) == 0
    assert 'valid against the registry schema' in capsys.readouterr().out

    bad = tmp_path / 'bad.json'
    bad.write_text(json.dumps({'name': 'x', 'description': 'y'}))
    assert _main(['validate', str(bad)]) == 1


def test_cli_manifest_and_pack_and_snippets(tmp_path, capsys):
    """manifest prints the uv manifest; pack writes a zip; snippets print all four."""
    assert _main(['manifest', '--name', 'notes-mcp', '--version', '1.0.0',
                  '--description', 'Notes', '--author', 'Example Author',
                  '--secret', 'API_KEY=API Key:The notes API key:NOTES_KEY']) == 0
    manifest = json.loads(capsys.readouterr().out)
    assert manifest['user_config']['API_KEY']['sensitive'] is True

    root = _bundle_tree(tmp_path)
    assert _main(['pack', str(root), str(tmp_path / 'cli.mcpb')]) == 0
    assert (tmp_path / 'cli.mcpb').is_file()

    assert _main(['snippets', '--name', 'notes', '--transport', 'http',
                  '--url', REMOTE, '--auth', 'api-key']) == 0
    out = capsys.readouterr().out
    assert 'claude mcp add' in out and 'custom connector' in out and '<API_KEY>' in out


def test_mcpb_validate_via_npx(tmp_path):
    """The official CLI validates our manifest — npx @anthropic-ai/mcpb 2.1.2."""
    if not shutil.which('npx'):
        pytest.skip('npx is not installed')
    folder = tmp_path / 'ext'
    folder.mkdir()
    (folder / 'manifest.json').write_text(
        json.dumps(mcp_publish_manifest_new(
            'notes-mcp', '1.0.0', 'Notes over MCP', 'Example Author',
            entry_point='src/server.py',
            secrets=[{'key': 'api_key', 'title': 'API Key',
                      'description': 'The notes API key'}])) + '\n')
    done = subprocess.run(
        ['npx', '-y', '@anthropic-ai/mcpb@2.1.2', 'validate', str(folder / 'manifest.json')],
        capture_output=True, text=True, timeout=180, cwd=str(tmp_path))

    assert done.returncode == 0, done.stdout + done.stderr
    assert 'valid' in (done.stdout + done.stderr).lower()
