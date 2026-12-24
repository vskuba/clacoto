"""
Overengineering marks in PHP — the same ones as `code_overengineering`, parsed by nikic/php-parser.

Search: overengineering marks in php parsed by nikic php parser, php scaffolding audit, same marks as python on php code
Documentation: code_overengineering

    PYTHONPATH=.clacoto/core python -m code_.code_overengineering src processors   # .php are taken by themselves

The facts (classes, methods, parameters, wrapper bodies, calls of own methods) are got by
`code_overengineering_php_dump.php` in one run of the host `php` over all files; the rules are
judged by Python — one dictionary with the python half, so the marks do not drift apart across
two languages.

| kind | in PHP |
|------|-------|
| `passthrough` | a method whose body is one call with its own parameters in order |
| `fixed_param` | a **private** method has a parameter with a default, and the `$this->`/`self::`/`static::` calls do not change it or always pass one literal |
| `single_impl` | an interface / abstract class with ≤1 implementation under the root |

⚠⚠ Not a finding (the noise of the first run over acme-payment-gateway, 226 → see `docs/tool/code_overengineering.md`):
the SPL protocol methods (`current`, `offsetGet`, … — the delegation an interface requires),
the factory methods `createX(): new X(...)` — the substitution point in the heir, and the frame
entries (PHP attributes, `@Rest\\Route`/`@Route` in the docblock) — they are called not by name.

⚠⚠ `class_as_function` is **off** for PHP: in Symfony any service is a constructor with
dependencies and one method (a handler, a command, a resolver). The mark would give hundreds
of findings, all about the device of the framework, not about over-complication.

⚠⚠ The parser is taken from the **project vendor** (`nikic/php-parser` installs psalm/phpunit), not
from the composer autoloader: the project autoload checks the platform and falls over on the host
PHP of another version. No parser or `php` — PHP is silently skipped (`code_overengineering`
says so in the report).

⚠ An interface with one implementation in Symfony is often kept for substitution in tests
(`createMock(XInterface::class)`) — it is a candidate, not a verdict; you keep it — put the reason in
the docblock of the interface.
"""
import json
import os
import re
import shutil
import subprocess
from pathlib import Path

CODE_OVERENGINEERING_PHP_DUMP = Path(__file__).with_name('code_overengineering_php_dump.php')
CODE_OVERENGINEERING_PHP_PARSER = Path('nikic') / 'php-parser' / 'lib' / 'PhpParser' / 'ParserFactory.php'
CODE_OVERENGINEERING_PHP_TIMEOUT = 300
# SPL/JSON protocol methods — the delegation an interface requires (like dunder in python).
CODE_OVERENGINEERING_PHP_PROTOCOL = ('current', 'key', 'next', 'rewind', 'valid', 'count', 'offsetGet',
                                     'offsetSet', 'offsetExists', 'offsetUnset', 'getIterator',
                                     'jsonSerialize', 'getChildren', 'hasChildren', 'accept')


def code_overengineering_php(files, root, texts=None) -> tuple:
    """Marks over the `.php` files: (findings, the reason of the skip or '').

    Search: find overengineering in php files, php code parsed for wrappers and dead options, php audit with the skip reason

    Args:
        files: the `.php` paths.
        root: the root where the implementations of interfaces and abstract classes are sought.
        texts: a cache of the root texts `{path: text}` — shared with the caller.

    Returns:
        tuple: (list[dict] findings {'kind','file','line','name','hint'}, str — why PHP
            was not parsed: no `php`, no parser in vendor; '' — it was parsed).
    """
    if not files:
        return [], ''

    php = shutil.which('php')
    vendor = _vendor(files, root)

    if not php or not vendor:
        return [], 'PHP skipped: ' + ('no `php` in PATH' if not php else 'no nikic/php-parser in vendor')

    run = subprocess.run([php, '-d', 'memory_limit=2G', str(CODE_OVERENGINEERING_PHP_DUMP), str(vendor)],
                         input='\n'.join(str(f) for f in files), capture_output=True, text=True,
                         timeout=CODE_OVERENGINEERING_PHP_TIMEOUT, check=False)

    try:
        dump = json.loads(run.stdout or '{}')
    except json.JSONDecodeError:
        return [], f'PHP skipped: the parsing fell over ({(run.stderr or run.stdout)[:200]})'

    texts = {} if texts is None else texts
    out = []

    for path, classes in dump.items():
        for cls in classes or []:
            out.extend(dict(one, file=path) for one in _passthrough(cls))
            out.extend(dict(one, file=path) for one in _fixed_param(cls))
            out.extend(dict(one, file=path) for one in _single_impl(cls, Path(root), texts))

    return out, ''


def _php_files(root) -> list:
    """`.php` under the root without vendor and service ones — where to seek the implementations.

    ⚠ Own walk, not `code_overengineering_files`: that module imports this one, and the
    reverse import would close the circle. Only the folders under the root count: a project
    in `/var/www` is not a service folder.
    """
    skip = ('vendor', 'node_modules', '.git', 'var', 'cache')

    return [p for p in Path(root).rglob('*.php')
            if not any(part in skip for part in p.relative_to(root).parts)]


def _vendor(files, root) -> Path | None:
    """vendor with nikic/php-parser: `CODE_OVERENGINEERING_PHP_VENDOR`, else upward from the root and from the first file."""
    hint = os.environ.get('CODE_OVERENGINEERING_PHP_VENDOR')

    if hint and (Path(hint) / CODE_OVERENGINEERING_PHP_PARSER).is_file():
        return Path(hint)

    starts = [Path(root).resolve(), Path(files[0]).resolve().parent]

    for start in starts:
        for one in (start, *start.parents):
            if (one / 'vendor' / CODE_OVERENGINEERING_PHP_PARSER).is_file():
                return one / 'vendor'

    return None


def _passthrough(cls) -> list:
    """Wrapper methods: the body is one call with its own parameters in order."""
    private = {m['name'] for m in cls['methods'] if m['private']}
    out = []

    for m in cls['methods']:
        fwd = m.get('forward')

        if (not fwd or m['name'].startswith('__') or m['abstract'] or m.get('routed')
                or m['name'] in CODE_OVERENGINEERING_PHP_PROTOCOL):
            continue

        params = [p['name'] for p in m['params'] if not p['variadic']]
        target = fwd['target']

        if target.startswith('$this->') and target[len('$this->'):] in private:
            continue           # a public door to one private implementation — code_structure.md §4

        if target.startswith('new '):
            continue           # factory method: the substitution point in the heir (the processors pattern), not a second name

        if params and fwd['args'] == params:
            out.append({'kind': 'passthrough', 'line': m['line'], 'name': f"{cls['name']}::{m['name']}",
                        'hint': f'only forwards the parameters into `{target}` — a second name for one action'})

    return out


def _fixed_param(cls) -> list:
    """Parameters of private methods that the class calls do not change or pass with one literal."""
    calls = {}

    for m in cls['methods']:
        for call in m['calls']:
            calls.setdefault(call['name'], []).append(call)

    out = []

    for m in cls['methods']:
        mine = calls.get(m['name'])

        if not m['private'] or not mine or any(c['opaque'] for c in mine):
            continue

        for index, p in enumerate(m['params']):
            if p['default'] is None or p['default'].lower() == 'null' or p['variadic']:
                continue       # `null` is a substitution point, like `None` in python

            values = []

            for c in mine:
                given = (c['named'] or {}).get(p['name']) or (c['pos'][index] if index < len(c['pos']) else None)
                if given:
                    values.append(given['value'])

            name = f"{cls['name']}::{m['name']}(${p['name']})"

            if not values:
                out.append({'kind': 'fixed_param', 'line': m['line'], 'name': name,
                            'hint': f"none of the {len(mine)} calls changes the default "
                                    f"`{p['default']}` — an option without a user"})
            elif len(values) == len(mine) > 1 and len(set(values)) == 1 and values[0] is not None:
                out.append({'kind': 'fixed_param', 'line': m['line'], 'name': name,
                            'hint': f'all {len(mine)} calls pass `{values[0]}` — '
                                    'the parameter does not distinguish anything'})

    return out


def _single_impl(cls, root, texts) -> list:
    """Interfaces and abstract classes with ≤1 implementation under the root (text search)."""
    if cls['kind'] not in ('interface', 'abstract'):
        return []

    heirs = _heirs(cls['name'], root, texts)

    # The only heir is itself abstract with its own implementations (interface →
    # abstract class → providers) — the layer is not empty, counted transitively.
    if len(heirs) == 1 and len(_heirs(heirs[0][1], root, texts)) > 1:
        return []

    if len(heirs) > 1:
        return []

    who = f'the only one — `{heirs[0][1]}` ({heirs[0][0]})' if heirs else 'none'
    what = 'interface' if cls['kind'] == 'interface' else 'abstract class'

    return [{'kind': 'single_impl', 'line': cls['line'], 'name': cls['name'],
             'hint': f'{what}, implementations: {who}'}]


def _heirs(name, root, texts) -> list:
    """Pairs (file, class) under the root where `name` stands in extends/implements.

    ⚠⚠ Pairs are counted, not names: each provider has its own `ApiManager`, and by names the
    95 implementations of `AbstractApiManager` collapsed into one.
    """
    if not texts:
        for spot in _php_files(root):
            try:
                texts[spot] = spot.read_text(encoding='utf-8', errors='replace')
            except OSError:
                continue

    pattern = re.compile(r'\b(?:class|interface|enum)\s+(\w+)[^{;]*?\b(?:extends|implements)\b[^{;]*?\b'
                         + re.escape(name) + r'\b[^{;]*\{', re.S)
    out = set()

    for spot, text in texts.items():
        if name in text:
            out.update((str(spot), m.group(1)) for m in pattern.finditer(text) if m.group(1) != name)

    return sorted(out)
