"""Smell facts: one tree-sitter walk per file, the facts the five smells measure.

Search: smell facts tree-sitter walk, class method parameter count facts, member access own foreign facts, dict literal key family facts
Documentation: code_smell

    from clacoto_tools.code_.smell.code_smell_facts import code_smell_facts_map

    facts = code_smell_facts_map(['src', 'lib.py'])   # one fact shape for Python, PHP and JS/TS

The walk rides the code map's own parse (`code_tree_parse` — the same tree-sitter
grammars, no second parser) and reads each file once through the node tables of
`CODE_SMELL_FACTS_LANGS`, one table per language. A folder is walked with the base `file_walk`
(service branches and `vendor` cut, test files skipped the way the code map skips them);
a file is taken as itself; overlapping inputs are parsed once.

The fact shape:

| Key | What it holds |
|---|---|
| `files` / `paths` | how many files were walked and their paths |
| `langs` | the sorted language markers of what was parsed (`['javascript', 'python']`, ...) |
| `classes` | `{'name', 'file', 'line', 'methods', 'refs'}` — one per class, interface, trait or enum; `methods` are `{'name', 'line', 'param_count', 'param_names', 'own_uses', 'foreign_uses', 'foreign_members'}`, `refs` the distinct other class names referenced from the body (heritage, `new`, static calls, type hints), own name excluded |
| `funcs` | the same method shape for top-level functions (a function nested inside a method is one too) |
| `key_families` | `{'keys', 'file', 'line'}` — one per dict/array/object literal with at least one key; keys are order-free, string, identifier and integer keys alike |
| `errors` | `{'file', 'error'}` — files that did not parse, or parsed with syntax errors (facts may be incomplete); the walk goes on |

Member uses are receiver-based: on a `self`/`this` receiver the use is *own*, on any other
receiver *foreign* — a chained `$this->repo->save()` counts `repo` as own and `save` as
foreign. Static calls are class references, not member uses. A file whose language is not
supported is skipped; a file that does not parse lands in `errors` and the walk continues.
"""
from pathlib import Path

from clacoto_tools.file_.file_walk import file_walk, file_walk_defaults
from clacoto_tools.code_.code_tree import code_tree_lang, code_tree_parse

CODE_SMELL_FACTS_SUFFIXES = ('.py', '.php', '.js', '.mjs', '.cjs', '.jsx', '.ts', '.tsx')
CODE_SMELL_FACTS_SKIP = file_walk_defaults().skip + ('vendor',)
CODE_SMELL_FACTS_TEST_NAMES = ('_test.py', 'Test.php', '.test.js', '.test.jsx', '.test.ts',
                          '.test.tsx', '.spec.js', '.spec.jsx', '.spec.ts', '.spec.tsx')

# Built-in type names that never count as a class reference (fan-out).
CODE_SMELL_FACTS_PHP_BUILTINS = {'array', 'iterable', 'object', 'mixed', 'callable', 'self',
                            'static', 'parent', 'never', 'void', 'false', 'true', 'null',
                            'int', 'float', 'string', 'bool'}
CODE_SMELL_FACTS_PY_BUILTINS = {'int', 'str', 'float', 'bool', 'list', 'dict', 'set', 'tuple',
                           'object', 'bytes', 'complex', 'type'}
CODE_SMELL_FACTS_JS_BUILTINS = {'string', 'number', 'boolean', 'void', 'any', 'unknown', 'never',
                           'null', 'undefined', 'object', 'symbol', 'bigint', 'Array',
                           'Promise', 'Date', 'Error', 'Record', 'Partial', 'Pick', 'Omit',
                           'Readonly', 'Map', 'Set', 'RegExp', 'Function', 'Iterator',
                           'Iterable', 'AsyncIterable', 'AsyncIterator', 'Generator',
                           'ReadonlyArray', 'TemplateResult'}

CODE_SMELL_FACTS_JS_SPEC = {
    'func': ('function_declaration', 'method_definition', 'function_expression',
             'arrow_function', 'generator_function_declaration'),
    'param': ('formal_parameters',),
    'cls': ('class_declaration', 'interface_declaration'),
    'cls_name': ('identifier', 'type_identifier'),
    'member': ('member_expression',),
    'dict': ('object',),
    'dict_pair': ('pair', 'shorthand_property_identifier'),
}

CODE_SMELL_FACTS_LANGS = {
    'php': {
        'func': ('method_declaration', 'function_definition'),
        'param': ('formal_parameters',),
        'cls': ('class_declaration', 'interface_declaration', 'trait_declaration',
                'enum_declaration'),
        'cls_name': ('name',),
        'member': ('member_call_expression', 'member_access_expression',
                   'nullsafe_member_call_expression'),
        'dict': ('array_creation_expression',),
        'dict_pair': ('array_element_initializer',),
    },
    'python': {
        'func': ('function_definition',),
        'param': ('parameters',),
        'cls': ('class_definition',),
        'cls_name': ('identifier',),
        'member': ('attribute',),
        'dict': ('dictionary',),
        'dict_pair': ('pair',),
    },
    'javascript': CODE_SMELL_FACTS_JS_SPEC,
    'typescript': CODE_SMELL_FACTS_JS_SPEC,
}


def code_smell_facts_map(paths) -> dict:
    """The smell facts of a folder, a file or a list of them: classes, methods, key families.

    Search: walk a folder into smell facts, count method parameters and member uses per class

    Args:
        paths: a folder, a file, or a list of them. Folders are walked for the supported
            suffixes through the base `file_walk` (service branches and `vendor` cut, test
            files skipped the way the code map skips them); a file is taken as itself.
            Overlapping inputs are parsed once. Files of an unsupported language are skipped.

    Returns:
        dict: the fact shape of the module docstring — `files`, `paths`, `langs`, `classes`,
        `funcs`, `key_families`, `errors`. A file that does not parse lands in `errors` and
        the walk goes on; a file that parses with syntax errors is recorded there too and its
        partial facts are kept.
    """
    if isinstance(paths, (str, Path)):
        paths = [paths]

    scanned, seen = [], set()
    for item in paths:
        for found in file_walk(item, suffixes=CODE_SMELL_FACTS_SUFFIXES, skip=CODE_SMELL_FACTS_SKIP):
            name = Path(found).name
            if name.endswith(CODE_SMELL_FACTS_TEST_NAMES):
                continue
            key = str(Path(found).resolve())
            if key in seen:
                continue
            lang = code_tree_lang(found)
            if not lang:
                continue
            seen.add(key)
            scanned.append((found, lang))

    classes, funcs, key_families, errors = [], [], [], []
    langs = set()
    for path, lang in scanned:
        langs.add(lang)
        try:
            tree, _source = code_tree_parse(path, lang)
        except (OSError, ValueError) as error:
            errors.append({'file': str(path), 'error': str(error).splitlines()[0] or 'cannot parse'})
            continue
        walker = _CodeSmellFactsWalker(str(path), lang)
        walker.visit(tree.root_node)
        if tree.root_node.has_error:
            errors.append({'file': str(path), 'error': 'syntax errors present; facts may be incomplete'})
        classes += walker.classes
        funcs += walker.funcs
        key_families += walker.key_families

    return {
        'files': len(scanned),
        'paths': [path for path, _ in scanned],
        'langs': sorted(langs),
        'classes': classes,
        'funcs': funcs,
        'key_families': key_families,
        'errors': errors,
    }


class _CodeSmellFactsWalker:
    """Walk of one tree: classes with their methods and refs, top-level functions, key families.

    Search: walk one tree into classes methods and key families, class refs from new static and type hints

    A context stack keeps what encloses the node being visited: a class context turns
    functions inside it into methods and gathers its class references; a function context
    (the nearest one, anywhere in the stack) gathers member uses. A function nested inside a
    method is a top-level function of its own — only a function directly inside a class body
    (a class body may hold containers between) becomes a method.
    """

    def __init__(self, file: str, lang: str):
        self.file = file
        self.lang = lang
        self.spec = CODE_SMELL_FACTS_LANGS[lang]
        self.classes: list = []
        self.funcs: list = []
        self.key_families: list = []
        self.stack: list = []   # [{'kind': 'class'|'func', 'fact': dict}]

    # -- the walk ----------------------------------------------------------------

    def visit(self, node) -> None:
        kind = node.type
        spec = self.spec
        if kind in spec['cls']:
            fact = {'name': self._cls_name(node), 'file': self.file,
                    'line': node.start_point[0] + 1, 'methods': [], 'refs': []}
            self.classes.append(fact)
            self.stack.append({'kind': 'class', 'fact': fact})
            self._class_heritage(node, fact)
            for child in node.named_children:
                self.visit(child)
            self.stack.pop()
        elif kind in spec['func']:
            enclosing = self.stack[-1] if self.stack else None
            method = enclosing is not None and enclosing['kind'] == 'class'
            fact = {'name': self._func_name(node), 'file': self.file,
                    'line': node.start_point[0] + 1,
                    'param_count': self._param_count(node),
                    'param_names': self._param_names(node),
                    'own_uses': 0, 'foreign_uses': 0, 'foreign_members': []}
            if method:
                enclosing['fact']['methods'].append(fact)
            else:
                self.funcs.append(fact)
            self.stack.append({'kind': 'func', 'fact': fact})
            for child in node.named_children:
                self.visit(child)
            self.stack.pop()
        else:
            self._member_use(node)
            self._class_ref(node)
            self._key_family(node)
            for child in node.named_children:
                self.visit(child)

    # -- context helpers ---------------------------------------------------------

    def _context(self, kind: str):
        return next((entry for entry in reversed(self.stack) if entry['kind'] == kind), None)

    # -- names -------------------------------------------------------------------

    def _cls_name(self, node) -> str:
        found = next((child for child in node.named_children if child.type in self.spec['cls_name']), None)
        return found.text.decode() if found is not None else '(anonymous)'

    def _func_name(self, node) -> str:
        # an arrow or function expression carries no name of its own — its identifier child
        # is a parameter, so take the name from the binding first: `const half = x => …`
        if node.type in ('arrow_function', 'function_expression', 'lambda'):
            named = self._func_binding_name(node)
            if named is not None:
                return named
        for name_type in ('name', 'identifier', 'property_identifier'):
            found = next((child for child in node.named_children if child.type == name_type), None)
            if found is not None:
                return found.text.decode()
        named = self._func_binding_name(node)
        return named if named is not None else '(anonymous)'

    def _func_binding_name(self, node):
        """The identifier a function node is bound to, when it sits in a variable or pair."""
        parent = node.parent
        if parent is None or parent.type not in ('variable_declarator', 'assignment_expression', 'pair'):
            return None
        found = next((child for child in parent.named_children
                      if child.type in ('identifier', 'variable_name', 'property_identifier')
                      and child is not node), None)
        return found.text.decode() if found is not None else None

    # -- parameters ----------------------------------------------------------------

    def _param_node(self, func) -> object:
        return next((child for child in func.named_children if child.type in self.spec['param']), None)

    def _param_count(self, func) -> int:
        params = self._param_node(func)
        if params is None:
            # a JS arrow without parentheses takes exactly one parameter
            if func.type == 'arrow_function':
                return 1 if any(child.type == 'identifier' for child in func.named_children) else 0
            return 0
        return sum(1 for child in params.named_children if child.type != 'keyword_separator')

    def _param_names(self, func) -> list:
        params = self._param_node(func)
        if params is None:
            if func.type == 'arrow_function':
                found = next((child for child in func.named_children if child.type == 'identifier'), None)
                return [found.text.decode()] if found is not None else []
            return []
        names = []
        for child in params.named_children:
            if child.type == 'keyword_separator':
                continue
            names.append(self._param_name_of(child))
        return names

    @staticmethod
    def _param_name_of(node) -> str:
        """The declared name of one parameter — the shallowest identifier-ish node of its subtree."""
        queue = [node]
        while queue:
            current = queue.pop(0)
            if current.type in ('identifier', 'variable_name', 'name', 'property_identifier',
                                'typed_parameter_name'):
                text = current.text.decode()
                return text[1:] if text.startswith('$') else text
            queue = current.named_children + queue
        return node.text.decode()

    # -- member uses (feature envy) ---------------------------------------------------

    def _member_use(self, node) -> None:
        if node.type not in self.spec['member']:
            return
        func = self._context('func')
        if func is None:
            return   # a field initializer, not a method body
        member = self._member_of(node)
        if member is None:                          # a computed name, `$obj->$name`
            return
        name, own = member
        if name is None:
            return
        if own:
            func['fact']['own_uses'] += 1
        else:
            func['fact']['foreign_uses'] += 1
            if name not in func['fact']['foreign_members']:
                func['fact']['foreign_members'].append(name)

    def _member_of(self, node):
        """`(member name, own?)` of one member node — `None` when the shape does not match."""
        kind = node.type
        children = node.named_children
        if kind == 'attribute':   # python: obj.attr
            if len(children) >= 2:
                return children[-1].text.decode(), children[0].text.decode() in ('self', 'cls')
        elif kind == 'member_expression':   # js/ts: obj.attr
            if len(children) >= 2:
                return children[-1].text.decode(), children[0].type == 'this'
        elif kind in ('member_call_expression', 'member_access_expression',
                      'nullsafe_member_call_expression'):   # php: $obj->attr / $obj->m()
            found = next((child for child in children if child.type == 'name'), None)
            if found is None:
                return None
            own = bool(children) and children[0].type == 'variable_name' \
                and children[0].text.decode() == '$this'
            return found.text.decode(), own
        return None

    # -- class references (god class fan-out) -------------------------------------------

    def _class_ref(self, node) -> None:
        cls = self._context('class')
        if cls is None:
            return
        own_name = cls['fact']['name']
        for ref in self._refs_of(node):
            if ref != own_name and ref not in cls['fact']['refs']:
                cls['fact']['refs'].append(ref)

    def _refs_of(self, node) -> list:
        """The class names a node references — per language, built-ins and self excluded."""
        kind = node.type
        if self.lang == 'php':
            if kind in ('object_creation_expression', 'scoped_call_expression'):
                found = next((child for child in node.named_children if child.type == 'name'), None)
                return [found.text.decode()] if found is not None else []
            if kind in ('base_clause', 'class_interface_clause'):
                return [child.text.decode() for child in node.named_children
                        if child.type in ('name', 'qualified_name')]
            if kind == 'named_type':
                text = node.text.decode()
                return [] if text in CODE_SMELL_FACTS_PHP_BUILTINS else [text]
        elif self.lang == 'python':
            if kind == 'call':
                found = next((child for child in node.named_children if child.type == 'identifier'), None)
                if found is not None:
                    text = found.text.decode()
                    return [text] if text[:1].isupper() and text not in CODE_SMELL_FACTS_PY_BUILTINS else []
            if kind == 'type':
                refs, queue = [], list(node.named_children)   # annotations may nest: List[Money]
                while queue:
                    current = queue.pop(0)
                    if current.type == 'identifier':
                        text = current.text.decode()
                        if text[:1].isupper() and text not in CODE_SMELL_FACTS_PY_BUILTINS and text not in refs:
                            refs.append(text)
                    queue = current.named_children + queue
                return refs
        elif self.lang in ('javascript', 'typescript'):
            if kind == 'new_expression':
                found = next((child for child in node.named_children
                              if child.type in ('identifier', 'type_identifier')), None)
                return [found.text.decode()] if found is not None else []
            if kind == 'class_heritage':
                return self._heritage_names(node)
            if kind == 'type_annotation':
                refs, queue = [], list(node.named_children)   # clauses and arrays nest the type names
                while queue:
                    current = queue.pop(0)
                    if current.type == 'type_identifier':
                        text = current.text.decode()
                        if text not in CODE_SMELL_FACTS_JS_BUILTINS and text not in refs:
                            refs.append(text)
                    queue = current.named_children + queue
                return refs
        return []

    def _class_heritage(self, node, fact) -> None:
        """The heritage of a class declaration — JS/TS `extends`/`implements`, python bases."""
        if self.lang == 'python':
            heritage = next((child for child in node.named_children if child.type == 'argument_list'), None)
            if heritage is not None:
                for child in heritage.named_children:
                    self._heritage_ref(child, fact)
        elif self.lang in ('javascript', 'typescript'):
            for child in node.named_children:
                if child.type != 'class_heritage':
                    continue
                for text in self._heritage_names(child):
                    if text != fact['name'] and text not in fact['refs']:
                        fact['refs'].append(text)

    def _heritage_names(self, node) -> list:
        """The base names of a JS/TS `class_heritage` node — extends and implements."""
        kind = node.type
        if kind in ('identifier', 'type_identifier', 'property_identifier', 'name'):
            text = node.text.decode()
            return [] if text in CODE_SMELL_FACTS_JS_BUILTINS else [text]
        if kind in ('extends_clause', 'implements_clause', 'class_heritage'):
            names = []
            for child in node.named_children:
                for text in self._heritage_names(child):
                    if text not in names:
                        names.append(text)
            return names
        if kind in ('member_expression', 'attribute', 'nested_type_identifier', 'qualified_name'):
            found = next((child for child in reversed(node.named_children)
                          if child.type in ('identifier', 'type_identifier',
                                            'property_identifier', 'name')), None)
            return self._heritage_names(found) if found is not None else []
        if kind == 'generic_type':
            for child in node.named_children:
                if child.type not in ('type_arguments', 'type_parameter_list'):
                    names = self._heritage_names(child)
                    if names:
                        return names
        return []

    def _heritage_ref(self, node, fact) -> None:
        own_name = fact['name']
        if node.type == 'identifier':
            text = node.text.decode()
            if text != own_name and text not in fact['refs']:
                fact['refs'].append(text)
        elif node.type == 'attribute':   # python `class A(Base.Sub)` — the last part is the ref
            found = next((child for child in node.named_children if child.type == 'identifier'), None)
            if found is not None:
                text = found.text.decode()
                if text != own_name and text not in fact['refs']:
                    fact['refs'].append(text)

    # -- key families (duplicated key families) ---------------------------------------------

    def _key_family(self, node) -> None:
        if node.type not in self.spec['dict']:
            return
        keys = []
        for child in node.named_children:
            if child.type not in self.spec['dict_pair']:
                continue
            key = self._pair_key(child)
            if key is not None:
                text = self._key_text(key)
                if text and text not in keys:
                    keys.append(text)
        if keys:
            self.key_families.append({'keys': sorted(keys), 'file': self.file,
                                      'line': node.start_point[0] + 1})

    def _pair_key(self, pair):
        """The key node of one dict pair — `None` for a value-only element (a PHP list item)."""
        if pair.type == 'shorthand_property_identifier':
            return pair
        children = pair.named_children
        return children[0] if len(children) >= 2 else None

    @staticmethod
    def _key_text(node) -> str:
        kind = node.type
        if kind == 'string':
            inner = next((child for child in node.named_children if child.type == 'string_content'), None)
            if inner is not None:
                return inner.text.decode()
            return node.text.decode().strip('\'"')
        if kind in ('identifier', 'property_identifier', 'name', 'shorthand_property_identifier',
                    'integer', 'float'):
            return node.text.decode()
        return node.text.decode()   # template strings and friends: the raw text is the key