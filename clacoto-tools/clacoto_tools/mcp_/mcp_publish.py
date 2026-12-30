"""Publish a finished MCP server: registry entry, MCPB bundle, connection snippets.

Search: publish mcp server, server json for mcp registry, mcpb bundle for claude desktop, claude mcp add snippet, connector directory readiness check
Documentation: mcp_publish

A server built with the kit still needs a handover: the official MCP Registry
wants a `server.json`, Claude Desktop wants a `.mcpb` bundle, every client
wants a copy-paste connection line, and the Claude connector directory wants
tools with titles and hints. This module writes all four and checks them —
it never publishes: `registry login`, the upload and the portal stay with the
human.

- `mcp_publish_server_json` builds a `server.json` (a remote `remotes` entry,
  a local `packages` entry, or both) and validates it against the current
  official JSON Schema, vendored next to the module as
  `mcp_publish_server_schema.json` (source: `MCP_PUBLISH_SCHEMA_URL`), so the
  tests run offline;
- `mcp_publish_manifest_new` / `mcp_publish_pack` build an MCPB manifest for a
  Python `uv` server and pack a deterministic `.mcpb` zip — `.env`, keys,
  `.git`, virtualenvs and symlinks leading outside the folder are refused,
  and secrets are declared through `user_config` with `sensitive: true`,
  never written into the bundle;
- `mcp_publish_snippet_*` print connection snippets for Claude Code, Claude
  Desktop, Cursor and claude.ai, for stdio and HTTP, with OAuth or an API
  key — always a placeholder for the key, never a real one;
- `mcp_publish_readiness` checks a live server against the Claude connector
  directory criteria (title and hint per tool, names at most 64 characters,
  descriptions present, HTTPS and OAuth metadata reachable), reusing
  `mcp_tool_lint` when the server object is at hand.
"""

from __future__ import annotations

import fnmatch
import json
import re
import shlex
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path

# The dated released registry schema (2025-12-11, the newest dated one the
# official docs name); the vendored copy next to this module is the same file,
# so validation never needs the network and the `$schema` value the live
# registry accepts is the dated one, not the moving draft on main.
MCP_PUBLISH_SCHEMA_URL = 'https://static.modelcontextprotocol.io/schemas/2025-12-11/server.schema.json'
MCP_PUBLISH_SCHEMA_FETCHED = '2026-12-29'
MCP_PUBLISH_NAME_PATTERN = re.compile(r'^[a-zA-Z0-9.-]+/[a-zA-Z0-9._-]+$')
MCP_PUBLISH_MAX_DESCRIPTION = 100
MCP_PUBLISH_MAX_TOOL_NAME = 64
# Folders a bundle never carries: the VCS history, the interpreter
# environment and caches. Dot-directories are handled by the dotfile rule.
MCP_PUBLISH_SKIP_DIRS = frozenset(('.git', '.venv', 'venv', '__pycache__', '.pytest_cache'))
# File-name patterns that look like a secret (case-insensitive, any depth):
# an exact blocklist cannot win, so these are shapes. `src/token_utils.py`
# is source, not a hit — only `*token*.json` matches token files.
MCP_PUBLISH_SECRET_NAME_PATTERNS = (
    '*.env', '.env*', '*credential*', '*secret*', 'service-account*.json',
    '*token*.json', '.netrc', '.npmrc', '.pypirc',
    '*.pem', '*.key', '*.p12', '*.keystore', '*.jks',
    'id_rsa*', 'id_ed25519*', 'id_dsa*', 'id_ecdsa*',
)
# `.env` templates: packed, but only when their content passes the shape scan.
MCP_PUBLISH_ENV_EXAMPLES = frozenset(('.env.example', '.env.sample', '.env.dist'))
# Content shapes that read like a real secret, not a placeholder.
MCP_PUBLISH_SECRET_CONTENT_PATTERNS = (
    ('private key block', re.compile(r'-----BEGIN [A-Z ]*PRIVATE KEY-----')),
    ('GitHub token', re.compile(r'\b(?:gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,})')),
    ('OpenAI/Anthropic key', re.compile(r'\bsk-(?:proj-|ant-)?[A-Za-z0-9_-]{20,}')),
    ('AWS access key', re.compile(r'\bAKIA[0-9A-Z]{16}\b')),
    ('Google API key', re.compile(r'\bAIza[0-9A-Za-z_-]{35}\b')),
    ('Slack token', re.compile(r'\bxox[baprs]-[0-9A-Za-z-]{10,}')),
    ('JWT', re.compile(r'\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}')),
    ('Bearer token', re.compile(r'\bBearer [A-Za-z0-9._-]{20,}')),
    ('connection URL with a password', re.compile(r'://[^:\s/@]+:[^@\s/]{4,}@')),
    ('Stripe key', re.compile(r'\b(?:sk|rk|pk)_(?:live|test)_[A-Za-z0-9]{16,}')),
    ('npm token', re.compile(r'\bnpm_[A-Za-z0-9]{20,}')),
)
# A named assignment holding a literal of 8+ chars: `DB_PASSWORD = "…"`,
# YAML `api_key: …`, TOML/JSON/INI too. References (`os.environ[…]`,
# `getpass()`, `${user_config.…}`) and placeholders do not count.
_MCP_PUBLISH_ASSIGNMENT = re.compile(
    r"""(?i)([A-Za-z0-9_.\-]*?(?:password|passwd|secret|api[_-]?key|token|private[_-]?key)[A-Za-z0-9_.\-]*)["']?\s*[:=]\s*"""
    r"""(?:"([^"]*)"|'([^']*)'|(\S+))""")
_MCP_PUBLISH_PLACEHOLDERS = frozenset(
    ('changeme', 'placeholder', 'example', 'your-key-here', 'your_key_here',
     'todo', 'redacted', 'none', 'null', 'true', 'false', 'xxx', 'password'))
# A name with such an ending says where or how, not what: its value is not the secret itself.
_MCP_PUBLISH_DESCRIBING_NAME = re.compile(
    r'(?i)[_.-]?(?:url|uri|endpoint|type|env|env_var|name|header|field|param|path|prefix|file|scheme|format|algorithm)$')
# Database dumps and stores: data files, not source — refused unless included.
MCP_PUBLISH_DB_SUFFIXES = ('.sqlite', '.sqlite3', '.db', '.sql', '.dump')


def mcp_publish_server_json(name: str, version: str, description: str, *,
                            title: str | None = None, remote_url: str | None = None,
                            package: dict | None = None, repository: dict | None = None,
                            website_url: str | None = None,
                            schema_url: str = MCP_PUBLISH_SCHEMA_URL) -> dict:
    """Build a `server.json` dict for the MCP Registry.

    Search: build server json, mcp registry entry, remote server json, local package server json

    Args:
        name: reverse-DNS name with exactly one slash, e.g.
            `io.github.<user>/notes` or `com.example/notes`.
        version: the server version, a concrete string (no `^`, `~`, `>=` ranges).
        description: at most 100 characters — the schema caps it.
        title: human-readable display name (optional).
        remote_url: an `https://…/mcp` URL → a `remotes` entry of type
            `streamable-http`.
        package: a local package entry as a dict with `registryType` and
            `identifier` (and optionally `version`, `transport`, `runtimeHint`,
            `environmentVariables`); `transport` defaults to `{'type': 'stdio'}`.
        repository: `{'url': …, 'source': 'github'}` (optional).
        website_url: project homepage (optional).
        schema_url: the `$schema` URI to stamp; the vendored draft by default.

    Returns:
        The `server.json` as a dict, ready to dump with `json.dumps`.
        Validation against the schema is `mcp_publish_server_json_validate`.

    Raises:
        ValueError: bad name, empty or over-long description, a version range,
            a non-HTTP remote URL, or a package without `registryType`/`identifier`.
    """
    if not MCP_PUBLISH_NAME_PATTERN.match(name or ''):
        raise ValueError(f"server.json name {name!r} is not reverse-DNS with one slash "
                         '(e.g. io.github.<user>/notes or com.example/notes)')
    if not (description or '').strip():
        raise ValueError('server.json description is empty')
    if len(description) > MCP_PUBLISH_MAX_DESCRIPTION:
        raise ValueError(f'server.json description is {len(description)} characters — '
                         f'the schema allows at most {MCP_PUBLISH_MAX_DESCRIPTION}')
    if not (version or '').strip() or any(ch in version for ch in '^~<>') or version == 'latest':
        raise ValueError(f'server.json version {version!r} is not a concrete version')
    data: dict = {'$schema': schema_url, 'name': name,
                  'description': description, 'version': version}
    if title:
        data['title'] = title
    if remote_url:
        if not remote_url.startswith(('http://', 'https://')):
            raise ValueError(f'remote_url {remote_url!r} is not an http(s) URL')
        data['remotes'] = [{'type': 'streamable-http', 'url': remote_url}]
    if package is not None:
        data['packages'] = [_package_entry(package)]
    if repository:
        if not repository.get('url') or not repository.get('source'):
            raise ValueError("repository needs both 'url' and 'source'")
        data['repository'] = {'url': repository['url'], 'source': repository['source']}
    if website_url:
        data['websiteUrl'] = website_url
    return data


def mcp_publish_server_json_validate(data: dict, schema_path: str | Path | None = None) -> list[str]:
    """Problems of a `server.json` dict against the official schema — empty when valid.

    Search: validate server json, check mcp registry entry, server json schema problems

    Args:
        data: the `server.json` as a dict.
        schema_path: a schema file to load; None uses the vendored copy next to
            this module, so the check runs offline.

    Returns:
        One line per problem (`/packages/0/transport: …`); an empty list means
        the entry passes. A missing `jsonschema` falls back to the manual
        name/description/version checks.
    """
    try:
        import jsonschema
    except ImportError:
        return _manual_server_json_problems(data)
    schema = mcp_publish_schema_load(schema_path)
    validator = jsonschema.Draft7Validator(schema, format_checker=jsonschema.FormatChecker())
    problems = [f"{_json_pointer(e.absolute_path)}: {e.message}"
                for e in sorted(validator.iter_errors(data),
                                key=lambda e: list(e.absolute_path))]
    return problems or _manual_server_json_problems(data)


def mcp_publish_schema_load(schema_path: str | Path | None = None) -> dict:
    """The registry `server.json` JSON Schema, from the vendored copy by default.

    Search: load the mcp registry schema, vendored server schema offline

    Returns:
        The schema as a dict; its `$id` is `MCP_PUBLISH_SCHEMA_URL`.
    """
    path = Path(schema_path) if schema_path else Path(__file__).with_name('mcp_publish_server_schema.json')
    return json.loads(Path(path).read_text(encoding='utf-8'))


def mcp_publish_manifest_new(name: str, version: str, description: str, author: str,
                             entry_point: str = 'src/server.py',
                             *, display_name: str | None = None,
                             secrets: list[dict] | None = None,
                             homepage: str | None = None,
                             python_requirement: str = '>=3.10') -> dict:
    """Build an MCPB `manifest.json` for a Python `uv` server (manifest 0.4).

    Search: mcpb manifest python uv, claude desktop manifest, uv server manifest

    Args:
        name: machine-readable extension name (kebab-case, no spaces).
        version: semantic version of the bundle.
        description: what the extension does.
        author: author name for the `author` object.
        entry_point: relative path of the server script inside the bundle,
            e.g. `src/server.py`; must be a `.py` file inside the bundle.
        display_name: human-readable name shown by the host (optional).
        secrets: each `{'key': 'api_key', 'title': 'API Key',
            'description': …, 'env': 'API_KEY', 'required': True}` becomes a
            `user_config` entry with `sensitive: true` and an `mcp_config.env`
            mapping `env → ${user_config.key}` — the value is asked at install
            time and never written into the bundle. `env` defaults to the
            upper-cased key.
        homepage: project URL (optional).
        python_requirement: `compatibility.runtimes.python` range.

    Raises:
        ValueError: bad name/version, an absolute or `..` entry point, or a
            secret without a key.
    """
    if not re.match(r'^[a-z0-9][a-z0-9-]*$', name or ''):
        raise ValueError(f'mcpb name {name!r} is not kebab-case')
    if not (version or '').strip():
        raise ValueError('mcpb version is empty')
    if not (description or '').strip():
        raise ValueError('mcpb description is empty')
    if not (author or '').strip():
        raise ValueError('mcpb author name is empty')
    _require_bundle_path(entry_point, 'entry_point')
    if not entry_point.endswith('.py'):
        raise ValueError(f'entry_point {entry_point!r} is not a .py file')
    manifest: dict = {
        'manifest_version': '0.4',
        'name': name,
        'version': version,
        'description': description,
        'author': {'name': author},
        'server': {
            'type': 'uv',
            'entry_point': entry_point,
            'mcp_config': {
                'command': 'uv',
                'args': ['run', '--directory', '${__dirname}', entry_point],
            },
        },
        'compatibility': {
            'platforms': ['darwin', 'linux', 'win32'],
            'runtimes': {'python': python_requirement},
        },
    }
    if display_name:
        manifest['display_name'] = display_name
    if homepage:
        manifest['homepage'] = homepage
    user_config: dict = {}
    env: dict = {}
    for secret in secrets or []:
        key = secret.get('key')
        if not key:
            raise ValueError(f"secret {secret!r} has no 'key'")
        env_name = secret.get('env') or key.upper()
        user_config[key] = {
            'type': 'string',
            'title': secret.get('title') or key.replace('_', ' ').title(),
            'description': secret.get('description') or f'The {key} for this server.',
            'sensitive': True,
            'required': bool(secret.get('required', False)),
        }
        env[env_name] = f'${{user_config.{key}}}'
    if user_config:
        manifest['user_config'] = user_config
        manifest['server']['mcp_config']['env'] = env
    return manifest


def mcp_publish_manifest_validate(manifest: dict) -> list[str]:
    """Problems of a manifest dict — empty when it packs as a `uv` bundle.

    Search: validate mcpb manifest, check claude desktop manifest

    Checks the 0.4 shape by hand (the `mcpb validate` CLI is the second pass):
    `manifest_version`, name, version, description, `author.name`, `server`
    of type `uv` with a relative `.py` entry point and the `uv run` command,
    every `user_config` entry with type/title/description, and every
    `${user_config.key}` used in `mcp_config` declared in `user_config`.
    """
    problems: list[str] = []
    if manifest.get('manifest_version') != '0.4':
        problems.append(f"manifest_version {manifest.get('manifest_version')!r} is not '0.4'")
    if not (manifest.get('name') or '').strip():
        problems.append('no name')
    if not (manifest.get('version') or '').strip():
        problems.append('no version')
    if not (manifest.get('description') or '').strip():
        problems.append('no description')
    if not (manifest.get('author') or {}).get('name'):
        problems.append('author.name is missing')
    server = manifest.get('server') or {}
    if server.get('type') != 'uv':
        problems.append(f"server.type {server.get('type')!r} is not 'uv'")
    entry = server.get('entry_point') or ''
    if not entry or entry.endswith('/') or entry.startswith('/') or '..' in Path(entry).parts:
        problems.append(f'entry_point {entry!r} is not a path inside the bundle')
    elif not entry.endswith('.py'):
        problems.append(f'entry_point {entry!r} is not a .py file')
    config = server.get('mcp_config') or {}
    if config.get('command') != 'uv':
        problems.append("mcp_config.command is not 'uv'")
    elif entry and entry not in config.get('args', []):
        problems.append(f'entry_point {entry!r} is not in mcp_config.args')
    user_config = manifest.get('user_config') or {}
    for key, entry_config in user_config.items():
        for field in ('type', 'title', 'description'):
            if not entry_config.get(field):
                problems.append(f'user_config.{key} has no {field}')
        if entry_config.get('type') == 'string' and not entry_config.get('sensitive'):
            problems.append(f'user_config.{key} is a string without sensitive: true')
    for env_name, value in (config.get('env') or {}).items():
        match = re.fullmatch(r'\$\{user_config\.([a-zA-Z0-9_]+)\}', str(value))
        if match and match.group(1) not in user_config:
            problems.append(f'mcp_config.env.{env_name} uses undeclared user_config.{match.group(1)}')
    return problems


def mcp_publish_pack(source_dir: str | Path, output: str | Path,
                     *, manifest: dict | None = None,
                     include: list[str] | None = None,
                     allow: list[str] | None = None) -> Path:
    """Pack a server folder into a deterministic `.mcpb` zip.

    Search: pack mcpb bundle, make claude desktop bundle, deterministic mcpb zip

    Args:
        source_dir: the folder with `pyproject.toml` and the server script.
        output: the `.mcpb` file to write (parent directories are created).
        manifest: a manifest dict to write as `manifest.json` in the bundle;
            when None, `source_dir/manifest.json` must already exist.
        include: explicit relative paths (or globs) to pack even when the
            dotfile or name-pattern rule would refuse them — a dotfile never
            packs implicitly. An included file still passes the content scan.
        allow: explicit relative paths (or globs) whose content scan is
            skipped — a false positive such as a test fixture with a fake
            JWT. Name and dotfile rules still apply; the CLI prints every
            allowed file so a human sees the exception.

    Returns:
        The output path. Packing the same folder twice gives byte-identical
        files: entries are sorted, timestamps are pinned to 1980-01-01 and
        permissions are fixed. The CLI prints the list of packed files.

    Raises:
        ValueError: no `pyproject.toml`, no manifest, a secret-looking name
            (`.env.production`, `credentials.json`, `*.key`, …), a dotfile or
            dot-directory not in `include`, a private-key/token shape in a
            file's content (file and line, never the value), or a symlink
            leading outside the folder. `.mcpbignore` is applied before any
            refusal, so an ignored secret is simply left out.
    """
    root = Path(source_dir).resolve()
    if not root.is_dir():
        raise ValueError(f'{source_dir} is not a directory')
    if not (root / 'pyproject.toml').is_file():
        raise ValueError(f'{root} has no pyproject.toml — a uv bundle needs one')
    if manifest is not None:
        problems = mcp_publish_manifest_validate(manifest)
        if problems:
            raise ValueError('manifest: ' + '; '.join(problems))
        manifest_text = json.dumps(manifest, indent=2, ensure_ascii=False) + '\n'
    elif (root / 'manifest.json').is_file():
        manifest_text = (root / 'manifest.json').read_text(encoding='utf-8')
    else:
        raise ValueError(f'{root} has no manifest.json and no manifest was passed')
    entries = _collect_pack_entries(root, include=include, allow=allow)
    if manifest is not None:
        entries = [(arc, path) for arc, path in entries if arc != 'manifest.json']
    if not any(arc == 'manifest.json' for arc, _path in entries):
        entries.append(('manifest.json', None))
    out = Path(output)
    if out.parent and not out.parent.exists():
        out.parent.mkdir(parents=True)
    with open(out, 'wb') as handle:
        with zipfile.ZipFile(handle, 'w', zipfile.ZIP_DEFLATED, compresslevel=9) as bundle:
            for arcname, path in sorted(entries, key=lambda item: item[0]):
                data = manifest_text.encode('utf-8') if path is None \
                    else Path(path).read_bytes()
                info = zipfile.ZipInfo(arcname, date_time=(1980, 1, 1, 0, 0, 0))
                info.compress_type = zipfile.ZIP_DEFLATED
                info.create_system = 3
                info.external_attr = 0o644 << 16
                bundle.writestr(info, data)
    return out


def mcp_publish_snippet_claude_code(name: str, *, transport: str = 'http',
                                    url: str | None = None, command: str | None = None,
                                    args: list[str] | None = None,
                                    env: dict | None = None,
                                    headers: list[str] | None = None,
                                    scope: str | None = None) -> str:
    """One `claude mcp add …` line for Claude Code — never run, only printed.

    Search: claude mcp add http, claude mcp add stdio, claude code add mcp server command

    Args:
        name: the server name Claude Code registers it under.
        transport: `http` (a URL, OAuth or a `--header`) or `stdio` (a local
            launcher, after `--`).
        url: the MCP endpoint for `http`; required there.
        command / args: the launcher for `stdio`; `command` is required there.
        env: `KEY=value` pairs passed with `--env` before `--` (stdio).
        headers: full header strings passed with `--header` (http), e.g.
            `Authorization: Bearer <API_KEY>` — a placeholder, never a key.
        scope: `user` or `project` (default scope is local; omitted).

    Raises:
        ValueError: transport without its url or command.
    """
    parts = ['claude', 'mcp', 'add']
    if scope:
        parts += ['--scope', scope]
    if transport == 'http':
        if not url:
            raise ValueError('http transport needs a url')
        parts += ['--transport', 'http', name, shlex.quote(url)]
        for header in headers or []:
            parts += ['--header', shlex.quote(header)]
        return ' '.join(parts)
    if transport == 'stdio':
        if not command:
            raise ValueError('stdio transport needs a command')
        parts += ['--transport', 'stdio', name]
        for key, value in (env or {}).items():
            parts += ['--env', shlex.quote(f'{key}={value}')]
        parts += ['--', shlex.quote(command), *(shlex.quote(arg) for arg in args or [])]
        return ' '.join(parts)
    raise ValueError(f"transport {transport!r} is not 'http' or 'stdio'")


def mcp_publish_snippet_claude_desktop(name: str, *, url: str | None = None,
                                       command: str | None = None,
                                       args: list[str] | None = None,
                                       env: dict | None = None) -> str:
    """The `mcpServers` JSON entry for Claude Desktop's `claude_desktop_config.json`.

    Search: claude desktop mcpServers json, claude desktop config stdio, claude desktop remote mcp

    A remote server is a bare `url` entry (OAuth runs in the app); a stdio
    server is a `command`/`args`/`env` launcher. Env values are placeholders
    (`<API_KEY>`), never real keys. The caller edits the config file — this
    module never touches it.
    """
    if url:
        entry: dict = {'url': url}
    elif command:
        entry = {'command': command, 'args': list(args or [])}
        if env:
            entry['env'] = dict(env)
    else:
        raise ValueError('a Desktop snippet needs a url or a command')
    return json.dumps({'mcpServers': {name: entry}}, indent=2, ensure_ascii=False)


def mcp_publish_snippet_cursor(name: str, *, url: str | None = None,
                               command: str | None = None,
                               args: list[str] | None = None,
                               env: dict | None = None,
                               headers: dict | None = None,
                               auth: dict | None = None) -> str:
    """The `mcpServers` JSON entry for Cursor's `.cursor/mcp.json`.

    Search: cursor mcp json, cursor remote mcp oauth, cursor mcpServers stdio

    A remote server is a `url` entry — OAuth runs in Cursor when the server
    answers 401; `headers` sends a static key (placeholders like
    `Bearer ${env:API_KEY}`), and `auth` carries a pre-registered OAuth
    `CLIENT_ID`/`CLIENT_SECRET`/`scopes` when the provider wants one. A stdio
    server is a `command`/`args`/`env` launcher. The caller edits the file.
    """
    if url:
        entry = {'url': url}
        if headers:
            entry['headers'] = dict(headers)
        if auth:
            entry['auth'] = dict(auth)
    elif command:
        entry = {'command': command, 'args': list(args or [])}
        if env:
            entry['env'] = dict(env)
    else:
        raise ValueError('a Cursor snippet needs a url or a command')
    return json.dumps({'mcpServers': {name: entry}}, indent=2, ensure_ascii=False)


def mcp_publish_snippet_claude_ai(name: str, url: str, *,
                                  auth: str = 'oauth') -> str:
    """Text steps for claude.ai: add the server as a custom connector.

    Search: claude ai custom connector steps, add mcp connector in claude ai, claude web connector url

    `auth` is `oauth` (sign in when prompted), `api-key` (a key in a header,
    when the server takes one) or `none` (public data). claude.ai keeps its
    own connector list, so this is steps for a human, not a file to edit.
    """
    if auth not in ('oauth', 'api-key', 'none'):
        raise ValueError(f"auth {auth!r} is not 'oauth', 'api-key' or 'none'")
    auth_step = {
        'oauth': 'Sign in with OAuth when prompted (the server answers 401 first).',
        'api-key': 'Add the API key as an `Authorization: Bearer <API_KEY>` header when asked.',
        'none': 'No sign-in — the server serves public data.',
    }[auth]
    return (f'1. In claude.ai, open Settings → Connectors → Add custom connector '
            f'(or run `claude mcp add --web {name} {url}` from Claude Code).\n'
            f'2. Name it {name} and paste this URL: {url}\n'
            f'3. {auth_step}\n'
            '4. Save, then start a new chat and check the tools appear.')


def mcp_publish_snippets(name: str, *, transport: str = 'http',
                         url: str | None = None, command: str | None = None,
                         args: list[str] | None = None, env: dict | None = None,
                         headers: list[str] | None = None,
                         auth: str = 'oauth') -> dict[str, str]:
    """All four connection snippets for one server, keyed by client.

    Search: connection snippets for all clients, publish snippets claude cursor

    With `auth='api-key'` and no `headers`/`env` given, the placeholders
    `Authorization: Bearer <API_KEY>` (HTTP) and `<API_KEY>` (stdio env) are
    used; `auth='oauth'` keeps HTTP headerless and lets the client sign in.
    Returns `{'claude_code': …, 'claude_desktop': …, 'cursor': …, 'claude_ai': …}`.
    """
    if transport == 'http':
        http_headers = headers if headers is not None else (
            ['Authorization: Bearer <API_KEY>'] if auth == 'api-key' else [])
        header_dict = None
        if http_headers:
            header_dict = dict(
                part.split(': ', 1) if ': ' in part else (part, '')
                for part in http_headers)
        return {
            'claude_code': mcp_publish_snippet_claude_code(
                name, transport='http', url=url, headers=http_headers),
            'claude_desktop': mcp_publish_snippet_claude_desktop(name, url=url),
            'cursor': mcp_publish_snippet_cursor(name, url=url, headers=header_dict),
            'claude_ai': mcp_publish_snippet_claude_ai(name, url or '', auth=auth),
        }
    stdio_env = env if env is not None else (
        {'API_KEY': '<API_KEY>'} if auth == 'api-key' else {})
    return {
        'claude_code': mcp_publish_snippet_claude_code(
            name, transport='stdio', command=command, args=args, env=stdio_env),
        'claude_desktop': mcp_publish_snippet_claude_desktop(
            name, command=command, args=args, env=stdio_env),
        'cursor': mcp_publish_snippet_cursor(
            name, command=command, args=args, env=stdio_env),
        'claude_ai': (f'claude.ai takes remote connectors only — a stdio server '
                      f'({command}) goes into Claude Desktop or Cursor instead.'),
    }


def mcp_publish_readiness(url: str | None = None, *, server=None,
                          headers: dict | None = None,
                          tools: list[dict] | None = None,
                          fetch=None, oauth: bool | None = None,
                          timeout: float = 10.0) -> list[str]:
    """Problems of a server for the Claude connector directory — empty when ready.

    Search: connector directory readiness, check mcp server for claude directory, mcp directory requirements

    With `server` (an `MCPServer` object) the tool checks reuse
    `mcp_tool_lint` and add the 64-character name rule; with `url` the tools
    come from a live `tools/list` and the remote checks run too: a non-loopback
    URL must be HTTPS, and an OAuth server's 401 `resource_metadata` pointer
    and authorization-server metadata must be reachable. `tools` and `fetch`
    override the live listing and the metadata GETs in tests. `oauth=None`
    checks OAuth for non-loopback URLs without headers, and skips it for
    loopback/API-key servers.
    """
    problems: list[str] = []
    if server is not None:
        from clacoto_tools.mcp_.mcp_tool import mcp_tool_lint
        problems.extend(mcp_tool_lint(server))
        problems.extend(_name_length_problems(
            [t.name for t in server._tool_manager.list_tools()]))
        return problems
    if not url:
        raise ValueError('readiness needs a url or a server object')
    parsed = urllib.parse.urlparse(url)
    is_loopback = (parsed.hostname or '') in ('127.0.0.1', 'localhost', '::1')
    if not is_loopback and parsed.scheme != 'https':
        problems.append(f'url {url} is not https — the directory asks for an https:// URL')
    listed = tools
    if listed is None:
        from clacoto_tools.mcp_.mcp_client import mcp_client_tools
        listed = mcp_client_tools(url, headers).get('tools') or []
    if not listed:
        problems.append('no tools listed — the server is unreachable or tools/list failed')
    problems.extend(_wire_tool_problems(listed))
    if oauth is None:
        oauth = not is_loopback and not headers
    if oauth:
        problems.extend(_oauth_metadata_problems(url, parsed, fetch=fetch, timeout=timeout))
    return problems


# ─── private ───────────────────────────────────────────────────────────────

def _package_entry(package: dict) -> dict:
    """One `packages` entry from the caller's dict, transport defaulting to stdio."""
    if not package.get('registryType') or not package.get('identifier'):
        raise ValueError("package needs 'registryType' and 'identifier'")
    entry = {'registryType': package['registryType'],
             'identifier': package['identifier']}
    if package.get('version'):
        entry['version'] = package['version']
    entry['transport'] = package.get('transport') or {'type': 'stdio'}
    if package.get('runtimeHint'):
        entry['runtimeHint'] = package['runtimeHint']
    if package.get('environmentVariables'):
        entry['environmentVariables'] = package['environmentVariables']
    if package.get('registryBaseUrl'):
        entry['registryBaseUrl'] = package['registryBaseUrl']
    return entry


def _manual_server_json_problems(data: dict) -> list[str]:
    """The name/description/version checks the schema states, without jsonschema."""
    problems: list[str] = []
    if not MCP_PUBLISH_NAME_PATTERN.match(data.get('name') or ''):
        problems.append(f"/name: {data.get('name')!r} is not reverse-DNS with one slash")
    description = data.get('description') or ''
    if not description:
        problems.append('/description: is empty')
    elif len(description) > MCP_PUBLISH_MAX_DESCRIPTION:
        problems.append(f'/description: {len(description)} characters, over '
                        f'{MCP_PUBLISH_MAX_DESCRIPTION}')
    if not data.get('version'):
        problems.append('/version: is empty')
    return problems


def _json_pointer(path) -> str:
    """A JSON-pointer-ish location for a jsonschema error path."""
    return '/' + '/'.join(str(part) for part in path) if path else ''


def _require_bundle_path(path: str, label: str) -> None:
    """A bundle-relative path: no absolute form, no `..` escape."""
    if not path or Path(path).is_absolute() or '..' in Path(path).parts:
        raise ValueError(f'{label} {path!r} is not a path inside the bundle')


def _collect_pack_entries(root: Path, *, include: list[str] | None = None,
                          allow: list[str] | None = None) -> list[tuple[str, Path]]:
    """Every file to pack, or a refusal.

    Order matters: `.mcpbignore` first (an ignored secret is left out, not
    refused), then the always-skip sets, then dotfiles, then name patterns,
    then the content scan. `include` opts a dotfile or name-pattern file in;
    the content scan still applies to it.
    """
    import fnmatch
    ignore_lines: list[str] = []
    if (root / '.mcpbignore').is_file():
        ignore_lines = [ln.strip() for ln in
                        (root / '.mcpbignore').read_text(encoding='utf-8').splitlines()
                        if ln.strip() and not ln.startswith('#')]
    includes = include or []
    allows = allow or []

    def matched(rel: str, name: str, patterns: list[str]) -> bool:
        return any(fnmatch.fnmatch(rel, p) or fnmatch.fnmatch(name, p)
                   or (p.endswith('/') and rel.startswith(p)) for p in patterns)

    entries: list[tuple[str, Path]] = []
    for path in sorted(root.rglob('*')):
        rel = str(path.relative_to(root))
        name = path.name
        if matched(rel, name, ignore_lines):
            continue
        if any(part in MCP_PUBLISH_SKIP_DIRS for part in Path(rel).parts):
            continue
        if name.endswith('.mcpb'):
            continue  # an earlier bundle output, never packed into the next one
        if rel == '.mcpbignore':
            continue
        if not matched(rel, name, includes) and name.lower().endswith(MCP_PUBLISH_DB_SUFFIXES):
            raise ValueError(f'{rel} is a database file — add "{rel}" to .mcpbignore to '
                             'leave it out, or include it to pack it')
        if path.is_symlink():
            resolved = path.resolve()
            if not resolved.is_relative_to(root):
                raise ValueError(f'symlink {rel} leads outside the folder')
            if not resolved.is_file():
                raise ValueError(f'symlink {rel} does not point at a file')
            if name in MCP_PUBLISH_ENV_EXAMPLES:
                pass
            elif not matched(rel, name, includes) \
                    and any(part.startswith('.') for part in Path(rel).parts):
                raise _dotfile_problem(rel)
            if not matched(rel, name, includes) and _secret_name_reason(resolved.name):
                raise ValueError(f'{rel} → {resolved.relative_to(root)} looks like a secret '
                                 f'file — add "{rel}" to .mcpbignore to leave it out')
            if not matched(rel, name, allows):
                _scan_secret_content(resolved, str(resolved.relative_to(root)))
            entries.append((rel, resolved))
            continue
        if not path.is_file():
            continue
        if name in MCP_PUBLISH_ENV_EXAMPLES:
            if not matched(rel, name, allows):
                _scan_secret_content(path, rel)
            entries.append((rel, path))
            continue
        if not matched(rel, name, includes):
            if any(part.startswith('.') for part in Path(rel).parts):
                raise _dotfile_problem(rel)
            reason = _secret_name_reason(name)
            if reason:
                raise ValueError(f'{rel} looks like a secret file ({reason}) — '
                                 f'add "{rel}" to .mcpbignore to leave it out, '
                                 'or include it to pack it')
        if name.endswith('.pyc'):
            continue
        if not matched(rel, name, allows):
            _scan_secret_content(path, rel)
        entries.append((rel, path))
    return entries


def _dotfile_problem(rel: str) -> ValueError:
    return ValueError(f'{rel} is a dotfile or lives in a dot-directory — '
                      f'add "{rel}" to .mcpbignore to leave it out, or include it to pack it')


def _secret_name_reason(name: str) -> str | None:
    """A short reason a file name reads as a secret, or None."""
    import fnmatch
    for pattern in MCP_PUBLISH_SECRET_NAME_PATTERNS:
        if fnmatch.fnmatch(name.lower(), pattern):
            return pattern
    return None


def _scan_secret_content(path: Path, display: str) -> None:
    """Refuse a text file holding a private key or a well-known token shape.

    The message carries file and line, never the value itself. Binary files
    (a NUL in the first 4 KiB) are skipped — a shape scan of bytes is noise.
    """
    try:
        data = path.read_bytes()
    except OSError:
        return
    if b'\x00' in data[:4096]:
        return
    for lineno, line in enumerate(data.decode('utf-8', 'ignore').splitlines(), 1):
        for label, pattern in MCP_PUBLISH_SECRET_CONTENT_PATTERNS:
            if pattern.search(line):
                raise ValueError(f'{display}:{lineno}: looks like a {label} — '
                                 'the value itself is not printed')
        if _assignment_literal(line):
            raise ValueError(f'{display}:{lineno}: looks like a named secret value — '
                             'the value itself is not printed')


def _assignment_literal(line: str) -> bool:
    """A secret-named key assigned a literal of 8+ chars, in code/YAML/TOML/JSON/INI.

    Every assignment of the line is looked at: a harmless first one must not hide the next.
    Names that only describe a secret (`TOKEN_URL`, `token_type`, `API_KEY_ENV`), references
    (`os.environ[...]`, `getpass()`, `${user_config.…}`, `<API_KEY>`), placeholders
    (`changeme`, `your-key-here`), type hints and calls do not count — a bare value with a
    bracket, paren or dot is a lookup, not a literal. In a comment only a quoted value counts:
    a commented-out password is still shipped, while prose is not a value.
    """
    comment = line.lstrip().startswith(('#', '//'))
    return any(_is_secret_literal(match, comment) for match in _MCP_PUBLISH_ASSIGNMENT.finditer(line))


def _is_secret_literal(match: re.Match, comment: bool) -> bool:
    """One `name = value` match judged by its name first, then by its value."""
    quoted = match.group(2) is not None or match.group(3) is not None
    literal = next(group for group in match.groups()[1:] if group is not None)
    if _MCP_PUBLISH_DESCRIBING_NAME.search(match.group(1)) or (comment and not quoted):
        return False
    if len(literal) < 8 or literal.lower() in _MCP_PUBLISH_PLACEHOLDERS:
        return False
    if literal.startswith(('<', '${', '{')) or '...' in literal or re.fullmatch(r'(.)\1+', literal):
        return False
    if any(mark in literal for mark in '[]()'):
        return False
    return quoted or '.' not in literal  # an unquoted `something.attr` is a lookup, not a literal


def _name_length_problems(names: list[str]) -> list[str]:
    return [f"'{name}': name is {len(name)} characters — the directory allows "
            f'at most {MCP_PUBLISH_MAX_TOOL_NAME}'
            for name in names if len(name) > MCP_PUBLISH_MAX_TOOL_NAME]


def _wire_tool_problems(tools: list[dict]) -> list[str]:
    """The lint rules on wire tool objects, plus the name-length rule."""
    problems: list[str] = []
    for tool in tools:
        name = tool.get('name') or '?'
        if len(str(name)) > MCP_PUBLISH_MAX_TOOL_NAME:
            problems.append(f"'{name}': name is {len(name)} characters — the directory "
                            f'allows at most {MCP_PUBLISH_MAX_TOOL_NAME}')
        title = tool.get('title')
        if not isinstance(title, str) or not title.strip():
            problems.append(f"'{name}': no title — a directory shows the listing without a human name")
        if not (tool.get('description') or '').strip():
            problems.append(f"'{name}': empty description")
        annotations = tool.get('annotations') or {}
        if not isinstance(annotations, dict):
            annotations = {}
        if annotations.get('readOnlyHint') is None and annotations.get('destructiveHint') is None \
                and annotations.get('read_only_hint') is None \
                and annotations.get('destructive_hint') is None:
            problems.append(f"'{name}': neither readOnlyHint nor destructiveHint — the directory rejects it")
    return problems


def _oauth_metadata_problems(url: str, parsed, *, fetch, timeout: float) -> list[str]:
    """HTTPS + OAuth discovery reachability: 401 pointer, protected resource, issuer metadata."""
    problems: list[str] = []
    get = fetch or _http_get_json
    # First try the live 401: a real server answers it with resource_metadata.
    metadata_url = None
    try:
        status, headers, _body = _http_probe(url, timeout=timeout)
        if status == 401:
            match = re.search(r'resource_metadata="([^"]+)"', headers.get('www-authenticate', ''))
            if match:
                metadata_url = match.group(1)
            else:
                problems.append('401 without a resource_metadata pointer in WWW-Authenticate')
    except Exception as exc:
        problems.append(f'unauthenticated request to {url} failed: {exc}')
    if not metadata_url:
        base = f'{parsed.scheme}://{parsed.netloc}'
        path = parsed.path.rstrip('/')
        for candidate in (f'{base}/.well-known/oauth-protected-resource{path}',
                          f'{base}/.well-known/oauth-protected-resource'):
            try:
                if get(candidate, timeout=timeout) is not None:
                    metadata_url = candidate
                    break
            except Exception:
                continue
        if not metadata_url:
            problems.append('no OAuth protected-resource metadata reachable '
                            'at /.well-known/oauth-protected-resource')
            return problems
    try:
        metadata = get(metadata_url, timeout=timeout)
    except Exception as exc:
        problems.append(f'protected-resource metadata {metadata_url} failed: {exc}')
        return problems
    if not isinstance(metadata, dict) or not metadata.get('authorization_servers'):
        problems.append(f'protected-resource metadata {metadata_url} has no authorization_servers')
        return problems
    issuer = metadata['authorization_servers'][0]
    for well_known in ('oauth-authorization-server', 'openid-configuration'):
        try:
            if get(f'{issuer.rstrip("/")}/.well-known/{well_known}', timeout=timeout) is not None:
                break
        except Exception:
            continue
    else:
        problems.append(f'no authorization-server metadata reachable for {issuer}')
    return problems


def _open(req, timeout=None):
    """Open a request on a private no-redirect opener — the one seam for tests."""
    from clacoto_tools.http_.http_no_redirect import http_no_redirect_opener
    return http_no_redirect_opener().open(req, timeout=timeout)


def _http_get_json(url: str, timeout: float):
    """GET a JSON document; a non-200 status (incl. a redirect) is None."""
    request = urllib.request.Request(url, headers={'accept': 'application/json'}, method='GET')
    try:
        with _open(request, timeout=timeout) as resp:
            return json.loads(resp.read().decode('utf-8', 'replace'))
    except urllib.error.HTTPError:
        return None


def _http_probe(url: str, timeout: float) -> tuple[int, dict, str]:
    """One unauthenticated initialize POST; returns (status, headers, body)."""
    payload = {'jsonrpc': '2.0', 'id': 0, 'method': 'initialize', 'params': {
        'protocolVersion': '2025-06-18', 'clientInfo': {'name': 'clacoto-publish', 'version': '1'},
        'capabilities': {}}}
    request = urllib.request.Request(
        url, data=json.dumps(payload).encode(),
        headers={'content-type': 'application/json',
                 'accept': 'application/json, text/event-stream'}, method='POST')
    try:
        with _open(request, timeout=timeout) as resp:
            return resp.status, {k.lower(): v for k, v in resp.headers.items()}, \
                resp.read().decode('utf-8', 'replace')
    except urllib.error.HTTPError as resp:
        return resp.code, {k.lower(): v for k, v in resp.headers.items()}, \
            resp.read().decode('utf-8', 'replace')


def _main(argv: list[str]) -> int:
    """CLI: server-json, validate, manifest, pack, snippets, readiness — no upload."""
    import argparse

    parser = argparse.ArgumentParser(prog='mcp_publish',
                                     description='Publish a finished MCP server (no upload here).')
    sub = parser.add_subparsers(dest='command', required=True)

    p_json = sub.add_parser('server-json', help='print a server.json for the MCP Registry')
    p_json.add_argument('--name', required=True)
    p_json.add_argument('--version', required=True)
    p_json.add_argument('--description', required=True)
    p_json.add_argument('--title')
    p_json.add_argument('--remote-url')
    p_json.add_argument('--package-registry-type')
    p_json.add_argument('--package-identifier')
    p_json.add_argument('--package-version')
    p_json.add_argument('--repository-url')
    p_json.add_argument('--repository-source', default='github')
    p_json.add_argument('--website-url')
    p_json.add_argument('--out')

    p_validate = sub.add_parser('validate', help='validate a server.json file against the schema')
    p_validate.add_argument('file')
    p_validate.add_argument('--schema')

    p_manifest = sub.add_parser('manifest', help='print an MCPB manifest for a uv Python server')
    p_manifest.add_argument('--name', required=True)
    p_manifest.add_argument('--version', required=True)
    p_manifest.add_argument('--description', required=True)
    p_manifest.add_argument('--author', required=True)
    p_manifest.add_argument('--entry-point', default='src/server.py')
    p_manifest.add_argument('--secret', action='append', default=[],
                            help='KEY=TITLE:DESCRIPTION:ENV (repeatable)')
    p_manifest.add_argument('--out')

    p_pack = sub.add_parser('pack', help='pack a server folder into a .mcpb zip')
    p_pack.add_argument('directory')
    p_pack.add_argument('output', nargs='?')
    p_pack.add_argument('--manifest')
    p_pack.add_argument('--allow', action='append', default=[],
                        help='skip the content scan for this path (repeatable)')

    p_snip = sub.add_parser('snippets', help='print the four connection snippets')
    p_snip.add_argument('--name', required=True)
    p_snip.add_argument('--transport', choices=('http', 'stdio'), default='http')
    p_snip.add_argument('--url')
    p_snip.add_argument('--command', dest='launcher')
    p_snip.add_argument('--args', nargs='*', default=[])
    p_snip.add_argument('--auth', choices=('oauth', 'api-key', 'none'), default='oauth')

    p_ready = sub.add_parser('readiness', help='check a live server for the connector directory')
    p_ready.add_argument('url')
    p_ready.add_argument('--header', action='append', default=[],
                         help='KEY: value (repeatable)')
    p_ready.add_argument('--no-oauth', action='store_true')

    args = parser.parse_args(argv)
    if args.command == 'server-json':
        package = None
        if args.package_registry_type or args.package_identifier:
            package = {'registryType': args.package_registry_type,
                       'identifier': args.package_identifier}
            if args.package_version:
                package['version'] = args.package_version
        data = mcp_publish_server_json(
            args.name, args.version, args.description, title=args.title,
            remote_url=args.remote_url, package=package,
            repository=({'url': args.repository_url, 'source': args.repository_source}
                        if args.repository_url else None),
            website_url=args.website_url)
        _write_or_print(data, args.out)
        return 0
    if args.command == 'validate':
        data = json.loads(Path(args.file).read_text(encoding='utf-8'))
        problems = mcp_publish_server_json_validate(data, schema_path=args.schema)
        if problems:
            print('\n'.join(problems))
            return 1
        print(f'{args.file}: valid against the registry schema')
        return 0
    if args.command == 'manifest':
        secrets = []
        for item in args.secret:
            key, _sep, rest = item.partition('=')
            title, _sep2, rest = rest.partition(':')
            description, _sep3, env = rest.rpartition(':')
            secrets.append({'key': key, 'title': title,
                            'description': description or title, 'env': env or key.upper()})
        manifest = mcp_publish_manifest_new(
            args.name, args.version, args.description, args.author,
            entry_point=args.entry_point, secrets=secrets)
        _write_or_print(manifest, args.out)
        return 0
    if args.command == 'pack':
        manifest = None
        if args.manifest:
            manifest = json.loads(Path(args.manifest).read_text(encoding='utf-8'))
        output = args.output or f'{Path(args.directory).name}.mcpb'
        packed = mcp_publish_pack(args.directory, output, manifest=manifest,
                                  allow=args.allow)
        print(packed)
        with zipfile.ZipFile(packed) as bundle:
            names = bundle.namelist()
            for name in names:
                print(f'  {name}')
            for pattern in args.allow or []:
                for name in names:
                    if fnmatch.fnmatch(name, pattern) or fnmatch.fnmatch(
                            Path(name).name, pattern):
                        print(f'  allowed (content scan skipped): {name}')
        return 0
    if args.command == 'snippets':
        snippets = mcp_publish_snippets(
            args.name, transport=args.transport, url=args.url,
            command=args.launcher, args=args.args, auth=args.auth)
        for label, text in snippets.items():
            print(f'--- {label} ---\n{text}')
        return 0
    if args.command == 'readiness':
        headers = {}
        for item in args.header:
            key, _sep, value = item.partition(': ')
            headers[key] = value
        problems = mcp_publish_readiness(
            args.url, headers=headers or None,
            oauth=False if args.no_oauth else None)
        if problems:
            print('\n'.join(problems))
            return 1
        print(f'{args.url}: ready for the connector directory')
        return 0
    return 2


def _write_or_print(data: dict, out: str | None) -> None:
    text = json.dumps(data, indent=2, ensure_ascii=False) + '\n'
    if out:
        Path(out).write_text(text, encoding='utf-8')
    else:
        print(text, end='')


if __name__ == '__main__':
    import sys

    raise SystemExit(_main(sys.argv[1:]))
