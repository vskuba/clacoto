"""
Code facts: functions, their calls, data keys, exceptions, branches — in any language.

Search: parse code into facts, tree sitter code facts, functions and calls per language, code structure facts
Documentation: code_tree

Parsing is tree-sitter (`tree_sitter_language_pack`, grammars for hundreds of languages); the language only sets
the `CODE_TREE_LANGS` line: which tree node types mean "function", "call", "exception"…
Everything else that reads these facts — model, checks, rendering — is language-independent
and sees only these facts.

A fact is a dict with `file` and `line`: the schema draws an arrow only if there is a code line behind it.

    python -m clacoto_tools.code_.code_tree processors/Payco   # facts JSON
"""
import json
import re
import sys
from pathlib import Path

# "Class-like" words in parsing: a trait or interface declaration keeps its name on the schema.
CODE_TREE_CLASS_WORDS = ('class', 'interface', 'trait', 'enum', 'struct', 'protocol')
# tree-sitter node types per language. Keys:
#   func — function/method declarations; cls — classes; namespace — file namespace; heritage — what
#   the class inherits (what stands behind `extends` or in the class parentheses); call — calls; new — object
#   creation; throw — throw; ret — return; branch — branches; alt — "else" branches (`else`, `elif`);
#   try — try block; catch — its handler; sub — key access `x['k']`; assign — assignment;
#   stmt — expression statement (the call result in it is dropped); const — class/module
#   constant declaration; fallback — "or else" (`??`, `or`, `||`) that reads a key without failing;
#   guard — calls that check key presence.
CODE_TREE_LANGS = {
    'php': {
        'ext': ('.php',),
        'func': ('method_declaration', 'function_definition'),
        'cls': ('class_declaration', 'interface_declaration', 'trait_declaration'),
        'namespace': ('namespace_definition',),
        'heritage': ('base_clause',),
        'call': ('member_call_expression', 'scoped_call_expression', 'function_call_expression',
                 'nullsafe_member_call_expression'),
        'new': ('object_creation_expression',),
        'throw': ('throw_expression',),
        'ret': ('return_statement',),
        'branch': ('if_statement', 'switch_statement', 'match_expression'),
        'alt': ('else_clause', 'else_if_clause'),
        'try': ('try_statement',),
        'catch': ('catch_clause',),
        'sub': ('subscript_expression',),
        'assign': ('assignment_expression', 'augmented_assignment_expression'),
        'stmt': ('expression_statement',),
        'const': ('const_element',),
        'fallback': ('??',),
        'guard': ('isset', 'empty', 'array_key_exists', 'key_exists'),
    },
    'python': {
        'ext': ('.py',),
        'func': ('function_definition',),
        'cls': ('class_definition',),
        'namespace': (),
        'heritage': ('argument_list',),
        'call': ('call',),
        'new': (),
        'throw': ('raise_statement',),
        'ret': ('return_statement',),
        'branch': ('if_statement', 'match_statement', 'case_clause'),
        'alt': ('else_clause', 'elif_clause'),
        'try': ('try_statement',),
        'catch': ('except_clause',),
        'sub': ('subscript',),
        'assign': ('assignment', 'augmented_assignment'),
        'stmt': ('expression_statement',),
        'const': ('assignment',),
        'fallback': ('or',),
        'guard': ('get', 'setdefault', 'pop'),
    },
    'javascript': {
        'ext': ('.js', '.mjs', '.cjs', '.jsx'),
        'func': ('function_declaration', 'method_definition', 'function_expression', 'arrow_function'),
        'cls': ('class_declaration',),
        'namespace': (),
        'heritage': ('class_heritage',),
        'call': ('call_expression',),
        'new': ('new_expression',),
        'throw': ('throw_statement',),
        'ret': ('return_statement',),
        'branch': ('if_statement', 'switch_statement'),
        'alt': ('else_clause',),
        'try': ('try_statement',),
        'catch': ('catch_clause',),
        'sub': ('subscript_expression',),
        'assign': ('assignment_expression', 'augmented_assignment_expression'),
        'stmt': ('expression_statement',),
        'const': ('variable_declarator', 'field_definition'),
        'fallback': ('??', '||'),
        'guard': ('hasOwnProperty', 'has', 'get'),
    },
}
CODE_TREE_LANGS['typescript'] = dict(CODE_TREE_LANGS['javascript'], ext=('.ts', '.tsx'))

# Directories we do not parse: dependencies, build, tests (the schema is about working code).
CODE_TREE_SKIP = ('vendor', 'node_modules', '.git', '.venv', 'venv', '__pycache__', 'dist', 'build',
                       'var', 'tests', 'test', 'behat')
# Condition/argument text length in a fact: longer is unreadable on the schema.
CODE_TREE_TEXT = 90
# Branch condition text length: stored almost whole — verified keys are searched by it.
CODE_TREE_COND = 400
# Anonymous function declarations: the assignment carries the name, not the function itself (`const f = () => …`).
CODE_TREE_ANON = ('arrow_function', 'function_expression')
# String interpolations (`{$x}`, `{x}`, `${x}`): in key text they become the `{…}` placeholder — otherwise
# `'payco_' . $suffix` and `'payco_relation'` would look like the same key.
CODE_TREE_INTERP = ('interpolation', 'template_substitution', 'variable_name', 'expansion',
                         'shell_expansion', 'escape_braces')
# The receiver looks like an HTTP client and the string like an external system address: `client.get('https://…')`
# — a request outside (`external`), not a data key read (`key`).
CODE_TREE_HTTP = re.compile(r'(requests|httpx|axios|http|client|session)', re.I)
CODE_TREE_URL = re.compile(r'^(https?://|/[\w.-]+/)', re.I)


def code_tree_facts(paths: list) -> dict:
    """
    Parse files and directories into code facts.

    Search: parse files into code facts, collect functions classes and calls, code tree facts,
    scan the source code of a project for classes and calls

    Args:
        paths: files or directories; language by extension, unknown extensions are skipped.

    Returns:
        {'funcs': [function], 'consts': {'Class::NAME' | 'Class.NAME' | 'NAME': value},
         'classes': {'Class': [parent, …]}, 'files': N, 'paths': [file], 'langs': [..]}
        Function: {'id', 'name', 'cls', 'ns', 'outer', 'file', 'line', 'public', 'returns', 'params',
        'events'}. A function declared inside another (`outer` not empty) belongs to its body.
        Event: {'kind': call|new|key|throw|ret|catch, 'line', 'conds': [condition, …], …}.
    """
    funcs, consts, classes, langs, seen = [], {}, {}, set(), []
    for path, lang in _code_tree_files(paths):
        tree, source = code_tree_parse(path, lang)
        walker = _Walker(source, str(path), lang)
        walker.visit(tree.root_node)
        funcs += walker.funcs
        consts.update(walker.consts)
        for cls, parents in walker.bases.items():
            merged = classes.setdefault(cls, [])
            merged += [name for name in parents if name not in merged]
        langs.add(lang)
        seen.append(str(path))
    return {'funcs': funcs, 'consts': consts, 'classes': classes, 'files': len(seen), 'paths': seen,
            'langs': sorted(langs)}


def code_tree_lang(path) -> str:
    """File language by extension; empty — the language is not supported.

    Search: language by file extension, detect the file language, which language a file is
    """
    suffix = Path(path).suffix.lower()
    return next((lang for lang, spec in CODE_TREE_LANGS.items() if suffix in spec['ext']), '')


def code_tree_parse(path, lang: str):
    """One file's tree-sitter tree and its source bytes — the single parse entry.

    Search: parse one file with tree-sitter, shared tree-sitter parse entry, tree and source bytes of a file,
    parse source code of several languages into a syntax tree

    Callers walk the tree for their facts; the dependency map walks the same tree
    for its edges — one grammar, one parser, no second PHP parse.

    Args:
        path: the file to parse.
        lang: a language of `CODE_TREE_LANGS` (the pack's grammar name).

    Returns:
        tuple: `(tree, source)` — the tree-sitter tree and the bytes it was parsed from;
        node texts are slices of these bytes.
    """
    source = Path(path).read_bytes()
    return _code_tree_parser(lang).parse(source), source


class _Walker:
    """Walk of one tree: collects functions and the events inside them."""

    def __init__(self, source: bytes, file: str, lang: str):
        self.src, self.file, self.spec = source, file, CODE_TREE_LANGS[lang]
        self.lang = lang
        self.funcs, self.consts, self.bases = [], {}, {}
        self.cls, self.ns, self.cls_kw = '', '', ''

    def visit(self, node, func=None, conds=(), tries=0):
        spec, kind = self.spec, node.type
        if kind in spec['namespace']:
            outer, self.ns = self.ns, self._text(node.child_by_field_name('name'))
            for child in node.children:
                self.visit(child, func, conds, tries)
            # The `namespace X { … }` form applies within its braces; the `namespace X;` form — to the end
            # of the file, later declarations go as neighbours, so we do not pop it.
            if any(child.type == 'declaration_list' for child in node.children):
                self.ns = outer
            return
        if kind in spec['cls']:
            outer, self.cls = self.cls, self._name(node)
            # The kind word comes from the node type: `trait_declaration` → trait, `interface_declaration` → interface.
            outer_kw, self.cls_kw = self.cls_kw, kind.split('_')[0] if kind.split('_')[0] in CODE_TREE_CLASS_WORDS else 'class'
            if self.cls:
                # Ancestor names: `$this->x()` may be inherited, not declared here.
                self.bases[self.cls] = self._bases(node)
            for child in node.children:
                self.visit(child, func, conds, tries)
            self.cls, self.cls_kw = outer, outer_kw
            return
        if kind in spec['func'] and self._name(node):
            func = self._func(node, func)
            self.funcs.append(func)
            body = node.child_by_field_name('body')
            # The body is not only a block: for `() => fetch(…)` the expression itself is the body, and it
            # must be parsed too, otherwise an arrow in a foreign body keeps not a single call.
            for child in ([body] if body is not None else node.children):
                self.visit(child, func, (), 0)
            return
        if kind in spec['const'] and func is None:
            self._const(node)
        late = len(func['events']) if func is not None else 0
        if func is not None:
            conds, tries = self._event(node, func, conds, tries)
        # A call, return and throw happen AFTER their arguments: move the node event to
        # the end — otherwise the ribbon would show `payment.do` before the key reads that feed it.
        own = func['events'][late:] if func is not None and kind in (spec['call'] + spec['ret'] + spec['throw']) else []
        if own:
            del func['events'][late:]
        for child in node.children:
            self.visit(child, func, conds, tries)
        if own:
            func['events'] += own

    def _event(self, node, func, conds, tries):
        """Node event inside a function; returns conditions and try depth for the children."""
        spec, kind, line = self.spec, node.type, node.start_point[0] + 1
        base = {'line': line, 'conds': list(conds), 'caught': tries > 0}
        under = node.parent.type if node.parent is not None else ''
        if kind in spec['branch'] or kind in spec['alt']:
            if under in spec['try']:
                # The `else` of a try block: its handlers already ran, an exception does not reach here.
                return conds, 0
            if kind in spec['alt'] or under in spec['alt']:
                return self._alt(node, conds), tries
            return conds + (self._branch(node),), tries
        if kind in spec['try']:
            return conds, tries + 1
        if kind in spec['catch']:
            func['events'].append(dict(base, kind='catch', type=self._catch_type(node)))
            return conds, max(tries - 1, 0)
        if kind in spec['call']:
            name, recv = self._callee(node)
            args = self._args(node)
            # `x.get('k')` (Python dict, JS Map) — a guarded key read, not just a call.
            # For an HTTP client (`requests.get('https://…')`) the same `.get()` is a request outside,
            # not a key read: the schema is not misled by the address.
            if (name in ('get', 'setdefault', 'pop') and recv and args and args[0][:1] in '\'"'
                    and not CODE_TREE_HTTP.search(recv)
                    and not CODE_TREE_URL.match(args[0].strip('\'"'))):
                func['events'].append(dict(base, kind='key', key=args[0].strip('\'"'), base_var=recv,
                                           op='read', safe=True))
            if name:
                func['events'].append(dict(base, kind='call', name=name, recv=recv,
                                           used=not self._dropped(node), args=args))
        elif kind in spec['new']:
            func['events'].append(dict(base, kind='new', name=self._new_type(node)))
        elif kind in spec['throw']:
            func['events'].append(dict(base, kind='throw', name=self._new_type(node) or self._text(node)))
        elif kind in spec['ret']:
            func['events'].append(dict(base, kind='ret', text=self._text(node), items=self._table(node)))
        elif kind in spec['sub']:
            key = self._key(node)
            if key:
                func['events'].append(dict(base, kind='key', key=key, base_var=self._sub_base(node),
                                           op='write' if self._is_writer(node) else 'read',
                                           safe=self._safe(node)))
        return conds, tries

    def _branch(self, node) -> str:
        """Branch signature: its condition, the `subject` of a `match` or the `case` branch pattern."""
        for field, head in (('condition', ''), ('value', ''), ('subject', 'match ')):
            cond = node.child_by_field_name(field)
            if cond is not None:
                # The condition in full: by it a check recognizes a key verified at the end of a long
                # expression; the rendering trims the signature.
                return head + self._text(cond, CODE_TREE_COND)
        pattern = next((child for child in node.children if 'pattern' in child.type), None)
        return 'case ' + self._text(pattern, CODE_TREE_COND) if pattern is not None else node.type

    def _alt(self, node, conds: tuple) -> tuple:
        """An "else" branch: it has its own signature, not the inherited condition of the parent `if`."""
        cond = node.child_by_field_name('condition') or node.child_by_field_name('value')
        if cond is None:
            label = 'else'
        else:
            # `else { if … }` and `else if …` are one branch: the condition of its own branch, not the parent `if`.
            label = ('else if ' if node.type in ('if_statement', 'switch_statement') else 'elif ') + \
                self._text(cond, CODE_TREE_COND)
        return conds[:-1] + ((f'{label} of {conds[-1]}' if conds else label),)

    # --- functions and constants ---

    def _func(self, node, outer=None) -> dict:
        """Function fact; one declared inside another is its inner one (`run::helper`), not a neighbour."""
        name = self._name(node)
        params = node.child_by_field_name('parameters')
        ret = node.child_by_field_name('return_type')
        text = self._text(node, 400)
        public = not name.startswith('_') and not re.search(r'\b(private|protected)\b', text.split('(')[0])
        cls = self.cls if outer is None else outer['cls']
        if outer is None:
            ident = f'{cls}::{name}' if cls else f'{Path(self.file).stem}:{name}'
        else:
            # Name of the one that declared it: by it a call inside is found, not at a namesake neighbour.
            head = outer['id'] if outer['cls'] or outer['outer'] else outer['name']
            ident = f'{head}::{name}'
        kw = (self.cls_kw if outer is None else outer.get('kw', '')) if cls else ''
        return {'id': ident, 'name': name, 'cls': cls, 'kw': kw or ('class' if cls else ''), 'ns': self.ns,
                'outer': outer['id'] if outer else '', 'file': self.file, 'line': node.start_point[0] + 1,
                'end': node.end_point[0] + 1,
                'public': public, 'returns': self._text(ret).lstrip(':').strip() if ret else '',
                'params': self._text(params) if params else '', 'events': []}

    def _bases(self, node) -> list:
        """Ancestor class names: what stands behind `extends` or in the class declaration parentheses."""
        names = []
        for heritage in node.children:
            if heritage.type not in self.spec['heritage']:
                continue
            for child in heritage.children:
                if self._text(child).startswith(('implements', 'with')):
                    break                                     # an interface is not an ancestor
                if child.type in _BASES:
                    names.append(self._text(child).split('\\')[-1].split('.')[-1])
        return [name for name in names if name and name != self.cls]

    def _const(self, node):
        if self.lang == 'php':
            name, value = node.named_children[0] if node.named_children else None, node.named_children[-1]
            if name is not None and value is not None and value.type in ('string', 'encapsed_string'):
                self.consts[f'{self.cls}::{self._text(name)}'] = self._string(value)
            return
        if node.type == 'field_definition' and not any(child.type == 'static' for child in node.children):
            return                                            # from class fields we take only `static`
        left, right = node.child_by_field_name('left') or node.child_by_field_name('name') or \
            node.child_by_field_name('property'), node.child_by_field_name('right') or \
            node.child_by_field_name('value')
        if left is None or right is None or right.type not in ('string', 'template_string', 'encapsed_string'):
            return
        name = self._text(left)
        if name.isupper() or name.replace('_', '').isupper():
            # The key carries the class name: two `BAR` in different classes are different values.
            self.consts[f'{self.cls}.{name}' if self.cls else name] = self._string(right)

    # --- parsing parts ---

    def _name(self, node) -> str:
        name = node.child_by_field_name('name')
        if name is None and node.type in CODE_TREE_ANON and node.parent is not None:
            name = node.parent.child_by_field_name('name')       # const f = () => …, const f = function () {}
        return self._text(name) if name is not None else ''

    def _callee(self, node):
        """(callee name, receiver): `$this->api->send()` → ('send', '$this->api')."""
        name = node.child_by_field_name('name')
        if name is not None:                                     # php member/scoped call
            recv = node.child_by_field_name('object') or node.child_by_field_name('scope')
            return self._text(name), self._text(recv) if recv is not None else ''
        target = node.child_by_field_name('function')
        if target is None:
            return '', ''
        if target.type in ('attribute', 'member_expression'):    # python a.b(), js a.b()
            attr = target.child_by_field_name('attribute') or target.child_by_field_name('property')
            obj = target.child_by_field_name('object')
            return self._text(attr), self._text(obj) if obj is not None else ''
        return self._text(target).split('\\')[-1], ''

    def _args(self, node) -> list:
        args = node.child_by_field_name('arguments')
        return [self._text(arg, 60) for arg in (args.named_children if args else [])][:6]

    def _dropped(self, node) -> bool:
        """Call result dropped: the call is the whole expression statement."""
        parent = node.parent
        return parent is not None and parent.type in self.spec['stmt'] and len(parent.named_children) == 1

    def _new_type(self, node) -> str:
        for child in node.named_children:
            if child.type in ('object_creation_expression', 'new_expression', 'call'):
                return self._new_type(child)
            if child.type in ('name', 'qualified_name', 'identifier', 'attribute', 'member_expression'):
                return self._text(child).split('\\')[-1].split('.')[-1]
        return ''

    def _catch_type(self, node) -> str:
        for child in node.named_children:
            if child.type in ('type_list', 'named_type', 'qualified_name', 'name', 'identifier', 'as_pattern'):
                return self._text(child).split('\\')[-1]
        return ''

    def _key(self, node) -> str:
        """Key of `x['k']` / `x[self::K]` access — a string or a constant (the model will resolve it)."""
        index = node.child_by_field_name('index') or node.child_by_field_name('subscript')
        if index is None:
            named = [child for child in node.named_children]
            index = named[1] if len(named) > 1 else None
        if index is None:
            return ''
        if index.type in ('string', 'encapsed_string'):
            return self._string(index)
        if index.type in ('class_constant_access_expression', 'identifier', 'attribute', 'member_expression'):
            text = self._text(index)
            # A variable index (`x[i]`, `rows[index]`) is not a data key; a key is a constant.
            if index.type != 'class_constant_access_expression' and not text.split('.')[-1].isupper():
                return ''
            return '@' + self._qual(text)
        return ''

    def _qual(self, text: str) -> str:
        """`self::K`, `self.K`, `this.K` — with the own class name: this way the model finds the value."""
        for head, sep in (('self::', '::'), ('static::', '::'), ('self.', '.'), ('this.', '.')):
            if text.startswith(head):
                return f'{self.cls}{sep}{text[len(head):]}' if self.cls else text
        return text

    def _table(self, node) -> int:
        """Return of a table literal (`return [ … ]`, `{…}`): how many records it has; 0 — not a table.

        The logic of a dictionary file (error mapping, metadata) is its table: the file schema
        shows it by size, not as "no actions".
        """
        value = node.named_children[0] if node.named_children else None
        if value is None or value.type not in _TABLES:
            return 0
        return sum(1 for child in value.named_children if child.type not in ('comment',))

    def _sub_base(self, node) -> str:
        first = node.named_children[0] if node.named_children else None
        return self._text(first) if first is not None else ''

    def _is_target(self, node) -> bool:
        parent = node.parent
        if parent is None or parent.type not in self.spec['assign']:
            return False
        left = parent.child_by_field_name('left') or parent.named_children[0]
        return left is not None and left.start_byte == node.start_byte and left.end_byte == node.end_byte

    def _is_writer(self, node) -> bool:
        """A key is written: `$x['a']['b'] = …` writes the whole chain, not reads its intermediate names."""
        top = node
        while top.parent is not None and top.parent.type in self.spec['sub']:
            top = top.parent
        return self._is_target(top)

    def _safe(self, node) -> bool:
        """A key read does not fail when it is absent: `?? x`, `or`, `isset(…)`, `.get`."""
        # The chain `$r['a']['b']['c'] ?? null` is guarded as a whole: climb to its top.
        while node.parent is not None and node.parent.type in self.spec['sub']:
            node = node.parent
        parent = node.parent
        for _ in range(3):
            if parent is None:
                return False
            if any(child.type in self.spec['fallback'] for child in parent.children):
                return True
            head = self._text(parent, 40)
            if any(re.match(rf'!?\s*{guard}\s*\(', head) for guard in self.spec['guard']):
                return True
            parent = parent.parent
        return False

    def _string(self, node) -> str:
        """String text; an interpolation (`{$x}`, `{x}`, `${x}`) is a placeholder, not an empty spot.

        Without the placeholder `'payco_' . $suffix` and `'payco_session_token'` would give one key `payco_`,
        and the model would link the unlinked.
        """
        parts = []
        for child in node.named_children:
            if child.type in ('string_start', 'string_end'):
                continue                                       # quotes do not go into the value
            if child.type in CODE_TREE_INTERP:
                parts.append('{…}')
            elif 'content' in child.type or child.type in ('string_fragment', 'escape_sequence'):
                parts.append(self._text(child))
        return ''.join(parts) if parts else self._text(node).strip('\'"`')

    def _text(self, node, limit: int = CODE_TREE_TEXT) -> str:
        if node is None:
            return ''
        text = ' '.join(self.src[node.start_byte:node.end_byte].decode('utf-8', 'replace').split())
        return text if len(text) <= limit else text[:limit - 1] + '…'


_TABLES = ('array_creation_expression', 'dictionary', 'list', 'object', 'array', 'set', 'tuple')
# Nodes that carry an ancestor name: `extends Base`, `class C(Base)`, `Mod.Base`.
_BASES = ('name', 'qualified_name', 'identifier', 'attribute', 'member_expression', 'type_identifier')


def _code_tree_files(paths: list):
    from clacoto_tools.file_.file_walk import file_walk_defaults     # rglob does not see dot directories — add them

    for raw in paths:
        path = Path(raw)
        if path.is_file():
            items = [path]
        else:
            items = sorted(set(path.rglob('*')) |
                           {one for keep in file_walk_defaults().dot_keep if (path / keep).is_dir()
                            for one in (path / keep).rglob('*')})
        for item in items:
            # Skips are by path inside the root: `/var/www/…` must not throw everything away because of `var`.
            inner = item.relative_to(path).parts if path.is_dir() else ()
            if not item.is_file() or any(part in CODE_TREE_SKIP for part in inner):
                continue
            if item.name.endswith(('_test.py', 'Test.php', '.test.js', '.spec.js', '.test.ts', '.spec.ts')):
                continue
            lang = code_tree_lang(item)
            if lang:
                yield item, lang


def _code_tree_parser(lang: str):
    """The pack's parser for one language: the 1.x `get_parser`, or the 2.x `get_language` + Parser.

    Search: tree-sitter parser for a language, pack get_parser fallback, grammar parser both pack lines

    The pack's 2.x line dropped `get_parser` from its API; `get_language` answers the same grammars
    as a `tree_sitter.Language`, so one fallback keeps the single parse entry working under either
    pack line — the node types the walker reads are the grammars', not the pack's.
    """
    try:
        from tree_sitter_language_pack import get_parser   # heavy: only when parsing
    except ImportError:
        from tree_sitter import Parser
        from tree_sitter_language_pack import get_language
        return Parser(get_language(lang))
    return get_parser(lang)


if __name__ == '__main__':
    print(json.dumps(code_tree_facts(sys.argv[1:] or ['.']), ensure_ascii=False, indent=1))
