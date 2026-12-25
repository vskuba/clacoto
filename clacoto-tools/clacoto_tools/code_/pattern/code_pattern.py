"""
Architectural pattern detector: `code_tree_facts` facts plus regex signs over the source.

Search: detect architectural design patterns from code tree facts, factory builder proxy singleton registry adapter regex signs, confidence threshold cues
Documentation: code_pattern

It looks not for logic but for **structure**: where the factory is, where the builder is, where one instance serves all, where an interface with
two implementations and a context holding it. Signs come in two layers — names (classes and methods
from the facts) and structure (inheritance, method sets, calls, `new`, fluent returns, constructor
typing) — plus regex markers over the text (`return $this`, `getInstance`, `__clone`,
`#[AsEventListener]`, tagged services…). The pattern catalog is `code_pattern_catalog`.

A cue carries a confidence level: `strong` (the structure leaves almost no doubt), `medium`
(a typical sign, but it also occurs in other structures), `weak` (a hint, useless on its own).
The instance decision is by threshold:

- ≥1 strong cue → an instance with `high` confidence;
- ≥2 medium cues → an instance with `medium` confidence;
- exactly 1 medium → a `warn` hint (the pattern is possible, the structure is not confirmed);
- weak only → a `minor` hint (a hint that did not become an instance).

One class may fit several patterns (a service orchestrator and a factory at once) —
each pattern gives its own instance; cues and instances of one pattern are not duplicated: when a
framework marker fires, the instance gets the dialect id instead of the GoF parent (catalog, `dialect_of`).

Functional code without classes is recognized separately (`_rule_functional`): a module with `main()`
and CLI parsing — front_controller, a set of public service functions — service_layer, a dict
constant catalog `NAME = {…}` with tag keys — registry; the anchor here is a function or a constant
line, not a class.

⚠ One class with the same name in two files — the first match is taken: parsing does not store
a file per class, and the instance anchor is the declaration line. The class region lasts until the next
declaration in the file, so signs do not leak between neighbouring classes.
"""
import re
from collections import OrderedDict
from pathlib import Path

from clacoto_tools.code_.pattern.code_pattern_catalog import CODE_PATTERN_CATALOG

# Confidence thresholds: how many strong and medium cues turn a hint into an instance.
CODE_PATTERN_STRONG = 1
CODE_PATTERN_MEDIUM = 2

# The rule functions by pattern family, in run order — filled by the defs below.
CODE_PATTERN_RULES = []

# Entity declarations: class, interface, trait, enum — in PHP, Python and JavaScript.
# `[ \t]*` instead of `\s*`: `\s` would eat an empty line break and the declaration number would shift up.
_CODE_PATTERN_DECL = re.compile(r'^[ \t]*(?:abstract\s+|final\s+|readonly\s+|sealed\s+)?'
                                r'(class|interface|trait|enum)\s+(\w+)', re.M)
# Fluent returns: a builder/collector chain returns itself.
_CODE_PATTERN_FLUENT = re.compile(r'return\s+(?:\$this|self)\s*[;,)]')
# Instantiation of a concrete class: `new X` (PHP) and `X(...)` (Python) in the region text.
_CODE_PATTERN_NEW_PHP = re.compile(r'\bnew\s+([A-Z]\w+)')
_CODE_PATTERN_NEW_PY = re.compile(r'\b([A-Z]\w+)\s*\(')
# Framework markers: DI container, Symfony tags, service config.
_CODE_PATTERN_CONTAINER = re.compile(r'autowire\s*:|factory\s*:|decorator\s*:|resource\s*:|'
                                     r'#\[Autoconfigure|container\s*->\s*get\(|Autowire\(')
_CODE_PATTERN_TAGGED = re.compile(r'#\[AutoconfigureTag|tagged_iterator|tagged_selector|->addTag\(|'
                                  r'register_tagged_iterator|EventSubscriberInterface|findTaggedServiceIds')
_CODE_PATTERN_LISTENER = re.compile(r'#\[AsEventListener|\[AsEventListener\]|listener:|on[A-Z]\w*Event\s*\(|'
                                    r'EventSubscriberInterface|getSubscribedEvents|getSubscribingMethods')
# Registry dialect: service locator and assembly of tagged services by tag/key.
_CODE_PATTERN_LOCATOR = re.compile(r'findTaggedServiceIds|ServiceLocator|service_locator|->addTag\(|'
                                   r'registerSubscribingHandler|registerListener|registerAliases|tagged_iterator|'
                                   r'tagged_selector')
# Container config keys: service factory and decorator (YAML and the Symfony XML dialect).
_CODE_PATTERN_CONFIG_YAML = re.compile(r'^[ \t]*(factory|decorator|decorates)\s*:\s*(.*)$', re.M)
_CODE_PATTERN_CONFIG_CLASS = re.compile(r'(?:[\w]+\\)+([A-Z]\w*)|([A-Z]\w*)::')
# YAML service section key: an FQCN or a capitalized class name — the owner of the line that follows.
_CODE_PATTERN_CONFIG_KEY = re.compile(r'^( *)(?:[\w]+\\)*([A-Z]\w*):(\s.*|)$')
# XML config <service> tag: id — the service, decorates/factory — references to other classes.
_CODE_PATTERN_CONFIG_SERVICE = re.compile(r'<service\b[^>]*>')
# Container definition assembly: step-by-step service definition setup and a chain to *Builder.
_CODE_PATTERN_DEFINITION = re.compile(r'->addMethodCall\(|->addArgument\(|->setFactory\(|->addTag\(|'
                                       r'findTaggedServiceIds')
_CODE_PATTERN_BUILDER_CHAIN = re.compile(r'new\s+\w*Builder\b')
# Skeleton inheritance: a parent:: call inside an override (PHP) — the template method signature.
_CODE_PATTERN_PARENT_CALL = re.compile(r'parent::(?!__construct\b)\w+\s*\(')  # the constructor is not a skeleton step
# Language magic: cloning, iterators, context manager, cache.
_CODE_PATTERN_CLONE = re.compile(r'__clone|__copy__|__deepcopy__|\bclone\s+\$|\bcopy\.copy\b|\bdeepcopy\(')
_CODE_PATTERN_ITER = re.compile(r'__iter__|__next__|IteratorAggregate|implements\s+Iterator\b|\bIterator\s*\{')
_CODE_PATTERN_CONTEXT_MGR = re.compile(r'__enter__|__exit__|ContextDecorator|contextmanager')
_CODE_PATTERN_LRU = re.compile(r'@lru_cache|@cache\b|functools\.cache|@cached_property')
_CODE_PATTERN_ABSTRACT = re.compile(r'@abstractmethod|abstract\s+(?:public\s+)?function')
_CODE_PATTERN_NEXT = re.compile(r'\$this->next|->next\(|\bself\.next\b|next_handler|call_next|'
                                r'setNext\(|set_next\(|with_next|\$next\s*\(')
_CODE_PATTERN_DISPATCH = re.compile(r'->dispatch\(|\bdispatch\(|->emit\(|\bpublish\(|->notify\(|'
                                    r'event_dispatcher|EventDispatcherInterface')
_CODE_PATTERN_SUBSCRIBE = re.compile(r'subscribe\(|->addEventListener|->addListener|register_listener|'
                                     r'\bon\(\s*[\'"]|->on\(')
# Dependency typing: constructor parameters and properties with a type name (PHP `Type $` / Python `: Type`).
_CODE_PATTERN_PARAMS = re.compile(r'(?:function|def)\s+\w+\s*\(([^)]*)\)')
_CODE_PATTERN_PARAM_TYPE = re.compile(r':\s*([A-Z]\w+)|\$\w+\s+([A-Z]\w+)')
_CODE_PATTERN_PROP_TYPE = re.compile(r'(?:private|protected|public)\s+(?:readonly\s+)?([A-Z]\w+)\s+\$|'
                                     r'self\.(\w+)\s*:\s*([A-Z]\w+)|^\s*(\w+)\s*:\s*([A-Z]\w+)\s*=', re.M)
# Inheritance from the source: `class X extends Y implements Z, W {` and Python `class X(Y):` —
# code_tree_facts does not give interface ancestors (an interface is not an ancestor), patterns need the whole lineage.
_CODE_PATTERN_HERITAGE = re.compile(r'(?:class|interface|trait|enum)\s+\w+\s*([^{;:]*)')
# Functional code without classes: a dict constant catalog `NAME = {…}` (a registry by name) and
# its tag keys — by them the registry is recognized; the module service layer — by the return types of its functions.
_CODE_PATTERN_DICT_CONST = re.compile(r'^([A-Z][A-Z0-9_]{2,})[ \t]*=[ \t]*\{', re.M)
_CODE_PATTERN_DICT_KEY = re.compile(r'^[ \t]*[\'"]([A-Za-z][A-Za-z0-9_]*)[\'"]\s*:', re.M)
# Parameter object: a field/property line (Python `self.x =`, PHP promoted or typed property,
# a typed dataclass/TS field) and a data-carrier class name (*Params/*Options/*Request and kin).
_CODE_PATTERN_FIELD_LINE = re.compile(r'\bself\.\w+\s*=[^=]'
                                      r'|(?:public|private|protected|readonly|var|static)\s+'
                                      r'(?:static\s+)?[\w\\|?]*\s*\$\w+'
                                      r'|^\s*(?:private\s+|public\s+|protected\s+|readonly\s+)?'
                                      r'\w+\s*:\s*[\w<>\[\]|\\?]+', re.M)
_CODE_PATTERN_PARAM_OBJECT_NAME = re.compile(
    r'(params?|options?|request|spec|query|config|criteria|filter|settings|details?|info|data)$', re.I)


def code_pattern_detect(facts: dict, texts: dict) -> dict:
    """
    Find architectural patterns in parsed code: instances (high/medium confidence) and hints
    (warn/minor) by the `CODE_PATTERN_CATALOG` catalog. Two sign layers — names from parse facts
    and regex markers over the source; the decision is by confidence threshold (see the module docstring).

    Search: which patterns are in the code; architectural patterns; find patterns; design patterns;
    gof; detect patterns; design patterns finder.

    Args:
        facts: `code_tree_facts` facts — funcs, classes, consts, files, paths, langs.
        texts: sources {path: text} of the same paths (for regex signs over the text).

    Returns:
        {'instances': [{id, name_en, name_ru, category, confidence, file, line, evidence,
                        classes, funcs}],
         'hints': [{id, name_ru, level, text, file, line, cues}]}
        An instance is a confirmed pattern (anchor — a class or a point in a file, evidence — cues
        with file:line and level). A hint is a trace without an instance: level warn (one medium)
        or minor (weak only).
    """
    ctx = CodePatternCtx(facts, texts)
    candidates = []
    for rule in CODE_PATTERN_RULES:
        candidates += rule(ctx)
    return _code_pattern_decide(ctx, candidates)


def code_pattern_texts(facts: dict) -> dict:
    """Sources of parsed files {path: text} — for the detector regex signs.

    Search: sources of parsed files, text of parsed files for detector signs

    An unreadable file (binary, encoding) is silently skipped: no text signs for it,
    class and method names from parse facts remain.
    """
    texts = {}
    for path in facts.get('paths') or []:
        try:
            texts[path] = Path(path).read_text(encoding='utf-8')
        except (OSError, UnicodeDecodeError):
            continue
    return texts


class CodePatternCtx:
    """Detection context: parse facts, sources and a class index with text regions.

    A class region runs from the declaration line to the next declaration in the same file: by it
    regex signs (fluent, typing, `new`) belong to their own class, not the whole file.
    """

    def __init__(self, facts: dict, texts: dict):
        self.facts = facts
        self.texts = texts
        self.by_id = {entry['id']: entry for entry in CODE_PATTERN_CATALOG}
        self.classes = self._index_classes()
        self.interfaces = {name for name, cls in self.classes.items() if self._is_interface(cls)}
        self.configs = self._load_configs()
        self._by_file = {}
        for name, cls in self.classes.items():
            self._by_file.setdefault(cls['file'], []).append(name)

    def classes_in(self, file: str) -> list:
        """Names of classes declared in the file."""
        return self._by_file.get(file, [])

    def implementors(self, base: str) -> list:
        """Classes inheriting or implementing `base`."""
        return [name for name, cls in self.classes.items() if base in cls['parents']]

    def contract(self, name: str) -> bool:
        """The name looks like a contract: declared in parsing, ends with `Interface` (a vendor interface
        outside the tree), or has ≥2 implementations. Strategies and decorators are searched by such a contract:
        vendor `UserProviderInterface`/`ProcessorInterface` are not declared in the facts, but their lineage
        is read from `implements` in the source."""
        return name in self.interfaces or name.endswith('Interface') or len(self.implementors(name)) >= 2

    def config_refs(self, name: str, kind: str = '') -> list:
        """Container config entries (factory:/decorator:/decorates:) referencing the class;
        `kind` limits the reference kind ('factory' or 'decorator')."""
        return [cfg for cfg in self.configs if cfg['class'].lower() == name.lower() and
                (not kind or cfg['kind'] == kind)]

    def has_container_config(self) -> bool:
        """Whether the tree has a parsed container config with at least one service reference."""
        return bool(self.configs)

    def holds(self, cls: dict, type_name: str) -> bool:
        """Whether the class holds a type as a dependency: constructor, property or parameter typing."""
        return bool(re.search(rf'\$\w+\s+{re.escape(type_name)}\b|:\s*{re.escape(type_name)}\b|'
                              rf'{re.escape(type_name)}\s*\$', cls['region']))

    def typed_deps(self, cls: dict) -> set:
        """Names of the class dependency types: typed method parameters and property fields."""
        deps = set()
        for match in _CODE_PATTERN_PARAMS.finditer(cls['region']):
            for pair in _CODE_PATTERN_PARAM_TYPE.findall(match.group(1)):
                deps.add(pair[0] or pair[1])
        for match in _CODE_PATTERN_PROP_TYPE.finditer(cls['region']):
            deps.add(next(group for group in match.groups() if group))
        return {dep for dep in deps if dep and dep != cls['name']}

    def fluent_returns(self, cls: dict) -> int:
        """How many times the class region returns `$this`/`self` (a fluent chain)."""
        return len(_CODE_PATTERN_FLUENT.findall(cls['region']))

    def new_exprs(self, cls: dict) -> set:
        """Which classes the region instantiates (`new X` / `X(...)`) — intersection with the class index."""
        found = set(_CODE_PATTERN_NEW_PHP.findall(cls['region'])) | set(_CODE_PATTERN_NEW_PY.findall(cls['region']))
        return {name for name in found if name in self.classes}

    def call_receivers(self, cls: dict) -> set:
        """Names of method call receivers of the class (from parse facts) — who else is involved."""
        receivers = set()
        for func in cls['methods']:
            for event in func['events']:
                if event['kind'] == 'call' and event.get('recv'):
                    last = re.split(r'[^A-Za-z0-9_]', str(event['recv']))[-1]
                    if last and last not in ('this', 'self'):
                        receivers.add(last)
        return receivers

    def methods_named(self, cls: dict, pattern: str) -> list:
        """Class method names matching the regex `pattern`."""
        regex = re.compile(pattern, re.I)
        return [name for name in cls['method_names'] if regex.search(name)]

    def _index_classes(self) -> 'OrderedDict':
        """Class index: name → declaration (file, line, ancestors, methods, text region).

        The name is found by the first declaration match across all sources; a class method is a fact function
        with that `cls` and empty `outer` (a top-level method, not nested).
        """
        index = OrderedDict()
        for name, parents in (self.facts.get('classes') or {}).items():
            found = self._find_decl(name)
            if not found:
                continue
            file, line, kind = found
            methods = [func for func in self.facts['funcs'] if func['cls'] == name and not func['outer']]
            index[name] = {'name': name, 'file': file, 'line': line, 'kind': kind,
                           'parents': sorted(set(parents) | set(self._heritage(file, line))),
                           'methods': methods, 'region': self._region(file, line),
                           'method_names': [func['name'] for func in methods]}
        return index

    def _find_decl(self, name: str):
        """Find a class declaration in the sources: (file, line, declaration keyword)."""
        pattern = re.compile(rf'^[ \t]*(?:abstract\s+|final\s+|readonly\s+|sealed\s+)?'
                             rf'(class|interface|trait|enum)\s+{re.escape(name)}\b', re.M)
        for path, text in self.texts.items():
            match = pattern.search(text)
            if match:
                return path, text[:match.start()].count('\n') + 1, match.group(1)
        return None

    def _heritage(self, file: str, line: int) -> list:
        """Ancestor names from the source: `extends Y`, `implements Z, W` and Python `class X(Y)`.

        code_tree_facts does not include interfaces in ancestors (an interface is not an ancestor), while patterns
        need the whole lineage: both the base class and the contracts the class implements.
        """
        lines = self.texts.get(file, '').splitlines()
        chunk = ' '.join(lines[max(line - 1, 0):max(line - 1, 0) + 3])
        match = _CODE_PATTERN_HERITAGE.search(chunk)
        if not match:
            return []
        skip = {'Implements', 'Extends', 'With', 'Abstract', 'Final', 'Readonly', 'Sealed'}
        return [name for name in re.findall(r'[A-Z]\w*', match.group(1)) if name not in skip]

    def _region(self, file: str, line: int) -> str:
        """Class text region: from the declaration line to the next declaration or the file end."""
        text = self.texts.get(file, '')
        lines = text.splitlines()
        start = max(line - 1, 0)
        end = len(lines)
        for offset in range(start + 1, len(lines)):
            if _CODE_PATTERN_DECL.match(lines[offset]):
                end = offset
                break
        return '\n'.join(lines[start:end])

    def _is_interface(self, cls: dict) -> bool:
        """Whether the class looks like a contract: interface/abstract, ABC/Protocol or @abstractmethod inside."""
        if cls['kind'] in ('interface', 'trait'):
            return True
        if cls['kind'] == 'class' and any(parent in ('ABC', 'Protocol', 'ABCMeta') for parent in cls['parents']):
            return True
        return bool(_CODE_PATTERN_ABSTRACT.search(cls['region']))

    def _load_configs(self) -> list:
        """Container config references from `config/` next to the analyzed code.

        For each source, climb up (≤6 levels) to a `config` directory; there YAML/XML files are read
        and the `factory:`/`decorator:`/`decorates:` keys are extracted (and XML attributes).
        YAML — via a lazy PyYAML import, without it — by a line regex: only key-value is needed,
        the file structure does not matter. Files over 512 KB are skipped.
        """
        roots, seen = [], set()
        for path in self.facts.get('paths') or []:
            folder = Path(path).parent
            for _ in range(6):
                if folder.name == 'config' or (folder / 'config').is_dir():
                    root = folder if folder.name == 'config' else folder / 'config'
                    if str(root) not in seen:
                        seen.add(str(root))
                        roots.append(root)
                    break
                if folder.parent == folder:
                    break
                folder = folder.parent
        configs = []
        for root in roots:
            try:
                candidates = sorted(p for p in root.rglob('*') if p.suffix.lower() in
                                    ('.yaml', '.yml', '.xml'))
            except OSError:
                continue
            for file in candidates[:50]:
                try:
                    text = file.read_text(encoding='utf-8', errors='replace')
                except OSError:
                    continue
                if len(text) > 512_000:
                    continue
                configs += self._parse_config(text, str(file))
        return configs

    @staticmethod
    def _parse_config(text: str, path: str) -> list:
        """Container config references → entries {'kind', 'class', 'file', 'line', 'wraps'}.

        `factory:` references a factory class (the key value), `decorator:`/`decorates:` — the service
        of the KEY decorates the class from the value: the decorator is the section key, not the value.
        In XML the `<service id=... decorates=...>` tag gives the id↔decorates pair.`"""
        found = []
        owner = ''
        for num, line in enumerate(text.splitlines(), 1):
            key = _CODE_PATTERN_CONFIG_KEY.match(line)
            if key:
                owner = key.group(2)
                continue
            value = _CODE_PATTERN_CONFIG_YAML.match(line)
            if not value:
                continue
            ref = next((part for cls in _CODE_PATTERN_CONFIG_CLASS.findall(value.group(2))
                        for part in cls if part), '')
            if value.group(1) == 'factory':
                if ref:
                    found.append({'kind': 'factory', 'class': ref, 'file': path, 'line': num, 'wraps': ''})
            elif owner or ref:
                found.append({'kind': 'decorator', 'class': owner or ref, 'file': path, 'line': num,
                              'wraps': ref})
        for match in _CODE_PATTERN_CONFIG_SERVICE.finditer(text):
            tag = match.group(0)
            line = text[:match.start()].count('\n') + 1
            ident = re.search(r'\bid="([^"]*)"', tag)
            factory = re.search(r'\bfactory="([^"]*)"', tag)
            decorates = re.search(r'\bdecorates="([^"]*)"', tag)
            if factory and (part := next((p for cls in _CODE_PATTERN_CONFIG_CLASS.findall(factory.group(1))
                                          for p in cls if p), '')):
                found.append({'kind': 'factory', 'class': part, 'file': path, 'line': line, 'wraps': ''})
            if decorates:
                wrapper = ident.group(1).rsplit('\\', 1)[-1] if ident else ''
                wraps = decorates.group(1).rsplit('\\', 1)[-1]
                if wrapper or wraps:
                    found.append({'kind': 'decorator', 'class': wrapper or wraps, 'file': path,
                                  'line': line, 'wraps': wraps})
        return found


# --- rules by pattern family; each returns a list of candidates ----------------------



def _code_pattern_decide(ctx: 'CodePatternCtx', candidates: list) -> dict:
    """Turn candidates into instances and hints by the confidence threshold (module docstring).

    Each candidate is its own pattern on its own anchor; one class under several patterns gives
    several instances. Instances are sorted by confidence, then by file and line.
    """
    instances, hints = [], []
    for cand in candidates:
        entry = ctx.by_id[cand['pattern']]
        counts = {'strong': 0, 'medium': 0, 'weak': 0}
        for cue in cand['cues']:
            counts[cue['level']] += 1
        anchor = cand['anchor']
        if counts['strong'] >= CODE_PATTERN_STRONG:
            confidence = 'high'
        elif counts['medium'] >= CODE_PATTERN_MEDIUM:
            confidence = 'medium'
        else:
            confidence = ''
        if confidence:
            instances.append({'id': entry['id'], 'name_en': entry['name_en'], 'name_ru': entry['name_ru'],
                              'category': entry['category'], 'confidence': confidence,
                              'file': anchor['file'], 'line': anchor['line'], 'evidence': cand['cues'],
                              'classes': cand['classes'], 'funcs': cand['funcs']})
        else:
            level = 'warn' if counts['medium'] == 1 else 'minor'
            hints.append({'id': entry['id'], 'name_ru': entry['name_ru'], 'level': level,
                          'text': _code_pattern_hint(entry, cand, level), 'file': anchor['file'],
                          'line': anchor['line'], 'cues': cand['cues']})
    instances.sort(key=lambda item: ({'high': 0, 'medium': 1}[item['confidence']], item['file'], item['line']))
    hints.sort(key=lambda item: ({'warn': 0, 'minor': 1}[item['level']], item['file'], item['line']))
    return {'instances': instances, 'hints': hints}


def _code_pattern_hint(entry: dict, cand: dict, level: str) -> str:
    """Hint text: warn — "one sign, confirm with structure"; minor — a weak trace."""
    cue = cand['cues'][0]['text'] if cand['cues'] else 'name-based sign'
    if level == 'warn':
        return (f'Pattern "{entry["name_ru"]}" is possible — one sign: {cue}. '
                f'Confirm with structure: a second implementation, a factory method or a second subscription level.')
    return f'Trace of "{entry["name_ru"]}": {cue} — a weak match, did not become an instance.'


def _cand(pattern: str, anchor: dict, cues: list, classes: list = (), funcs: list = ()) -> dict:
    """Instance candidate: pattern, anchor (name, file, line), cues, involved entities."""
    return {'pattern': pattern, 'anchor': anchor, 'cues': cues, 'classes': list(classes), 'funcs': list(funcs)}


def _anchor(cls: dict) -> dict:
    """Instance anchor — a class: name, file, declaration line."""
    return {'name': cls['name'], 'file': cls['file'], 'line': cls['line']}


def _file_anchor(file: str, line: int, name: str = '') -> dict:
    """Instance anchor — a point in a file (for module-level patterns without a single class)."""
    return {'name': name or Path(file).stem, 'file': file, 'line': line}


def _cue(text: str, file: str, line: int, level: str) -> dict:
    """Cue: text, where found (file:line) and confidence level strong/medium/weak."""
    return {'text': text, 'file': file, 'line': line, 'level': level}


def _suffix_cue(cls: dict, suffixes: tuple, word: str) -> dict:
    """Name sign (medium): the class name fits the pattern by suffix."""
    matched = next((suffix for suffix in suffixes if cls['name'].lower().endswith(suffix.lower())), '')
    return _cue(f'name: class {cls["name"]} — {word} (suffix "{matched}")',
                cls['file'], cls['line'], 'medium')


def _method_cue(cls: dict, names: list, word: str) -> dict:
    """Method name sign (medium): the class has a method with the expected name."""
    return _cue(f'method {names[0]}() — {word}', cls['file'], cls['line'], 'medium')


def _func_anchor(func: dict) -> dict:
    """Instance anchor on a module function: name, file and declaration line (functional code)."""
    return {'name': func['name'], 'file': func['file'], 'line': func['line']}


def _code_pattern_dict_keys(text: str, line: int) -> list:
    """Keys of a dict constant declared on line `line` (1-based): a single-line dict
    is parsed at once, a multiline one — up to the closing `}` (no further than 150 lines)."""
    lines = text.splitlines()
    if line - 1 >= len(lines):
        return []
    decl = lines[line - 1]
    if '{' in decl and '}' in decl:
        return [match.group(1) for match in _CODE_PATTERN_DICT_KEY.finditer(decl)]
    keys = []
    for offset in range(line - 1, min(line + 149, len(lines))):
        stripped = lines[offset].strip()
        if offset > line - 1 and stripped.startswith('}'):
            break
        keys.extend(match.group(1) for match in _CODE_PATTERN_DICT_KEY.finditer(lines[offset]))
    return keys


def _code_pattern_param_name(segment: str) -> str:
    """Leading identifier of one constructor parameter: the first word before its type or default."""
    for token in re.split(r'[\s(:<]', segment):
        if token:
            return token.lstrip('(:<')
    return ''


def _code_pattern_bundled_values(cls: dict) -> int:
    """How many related values a carrier bundles: constructor parameters (self excluded) or the
    field/property lines in its region — whichever is larger. A data carrier keeps its values in
    fields or promotes them in the constructor, so both spell the same count."""
    ctor = next((func for func in cls['methods']
                 if func['name'] in ('__init__', '__construct', 'constructor')), None)
    ctor_params = sum(1 for segment in ctor['params'].split(',')
                      if _code_pattern_param_name(segment) not in ('', 'self', 'this', 'cls')) if ctor else 0
    fields = len(_CODE_PATTERN_FIELD_LINE.findall(cls['region']))
    return max(ctor_params, fields)


def _rule_creational(ctx: 'CodePatternCtx') -> list:
    """Creational: factory_method, abstract_factory, builder, prototype, singleton (+ their dialects)."""
    found = []
    for cls in ctx.classes.values():
        file, line = cls['file'], cls['line']
        # factory_method: a *Factory class (not *Builder) with a create*/make*/build* method; the product behind
        # an interface or with a common base — strong, otherwise medium.
        creators = ctx.methods_named(cls, r'^(create|make|build|new)[A-Z_(]')
        if (cls['name'].lower().endswith('factory') and not cls['name'].lower().endswith('builder')) or creators:
            cues = []
            if cls['name'].lower().endswith('factory'):
                cues.append(_suffix_cue(cls, ('factory',), 'factory creates products'))
            if creators:
                cues.append(_method_cue(cls, creators, 'factory method selects and returns a product'))
            products = ctx.new_exprs(cls)
            if products:
                shared = len(products) >= 2 and bool(set.intersection(
                    *[set(ctx.classes[product]['parents']) for product in products if product in ctx.classes]))
                if any(product in ctx.interfaces for product in products) or shared:
                    cues.append(_cue(f'creates products of one hierarchy behind a contract: '
                                     f'{", ".join(sorted(products))}', file, line, 'strong'))
                else:
                    cues.append(_cue(f'instantiates concrete products: {", ".join(sorted(products))}',
                                     file, line, 'medium'))
            dialect = bool(_CODE_PATTERN_CONTAINER.search(cls['region']))
            config_factory = ctx.config_refs(cls['name'], 'factory')
            if config_factory:
                cues.append(_cue(f'service factory in container config: '
                                 f'{config_factory[0]["file"]}:{config_factory[0]["line"]} (factory:)',
                                 file, line, 'strong'))
            found.append(_cand('factory_via_di_container' if (dialect or config_factory) else 'factory_method',
                               _anchor(cls), cues, [cls['name']], cls['method_names']))
        # abstract_factory: ≥2 factories of one *Factory name contract or ≥2 factory methods
        # of different families behind typed products.
        implementors = ctx.implementors(cls['name'])
        if len(implementors) >= 2 and 'factory' in cls['name'].lower():
            found.append(_cand('abstract_factory', _anchor(cls),
                               [_cue(f'factory contract with {len(implementors)} implementations: '
                                     f'{", ".join(sorted(implementors))}', file, line, 'strong')],
                               [cls['name']] + sorted(implementors)))
        elif len(creators) >= 2 and ctx.typed_deps(cls):
            found.append(_cand('abstract_factory', _anchor(cls),
                               [_method_cue(cls, creators, '≥2 factory methods of different product families'),
                                _cue(f'products behind {len(ctx.typed_deps(cls))} interfaces: '
                                     f'{", ".join(sorted(ctx.typed_deps(cls)))}', file, line, 'medium')],
                               [cls['name']]))
        # builder: *Builder name + fluent setters + terminal build(); a chain to *Builder or
        # step-by-step definition assembly (addMethodCall) — assembly without a builder class name.
        fluent = ctx.fluent_returns(cls)
        terminal = ctx.methods_named(cls, r'^(build|make|get_result|getResult|result)$')
        chain = bool(_CODE_PATTERN_BUILDER_CHAIN.search(cls['region'])) and cls['region'].count('->') >= 4
        definition = len(_CODE_PATTERN_DEFINITION.findall(cls['region'])) >= 2
        cues = []
        if cls['name'].lower().endswith('builder'):
            cues.append(_suffix_cue(cls, ('builder',), 'step-by-step product assembly'))
        if fluent >= 2:
            cues.append(_cue(f'{fluent} fluent $this/self returns — a chain of assembly steps', file, line, 'medium'))
        if terminal:
            cues.append(_method_cue(cls, terminal, 'terminal build() materializes the product'))
        if chain:
            cues.append(_cue('call chain to *Builder: assembly goes in steps, the product at the chain end',
                             file, line, 'medium'))
        if definition:
            cues.append(_cue('step-by-step definition assembly: addMethodCall/addTag/addArgument — '
                             'the object is configured sequentially', file, line, 'medium'))
            if 'findTaggedServiceIds' in cls['region']:
                cues.append(_cue('assembly markup: services found by tag are embedded into the definition',
                                 file, line, 'medium'))
        if chain and re.search(r'->(build|get|create)\s*\(', cls['region']):
            cues.append(_cue('terminal chain call materializes the product', file, line, 'medium'))
        if cues:
            dialect = (fluent >= 3 and not terminal) or chain
            found.append(_cand('builder_via_fluent_setters' if dialect else 'builder',
                               _anchor(cls), cues, [cls['name']]))
        # prototype: cloning as the creation way — __clone/clone/copy.
        if _CODE_PATTERN_CLONE.search(cls['region']):
            strong = bool(re.search(r'__clone|__copy__|__deepcopy__', cls['region']))
            found.append(_cand('prototype_via_clone' if strong else 'prototype', _anchor(cls),
                               [_cue('cloning: __clone/clone/copy — the product is created by copy',
                                     file, line, 'strong' if strong else 'medium')], [cls['name']]))
        elif cls['name'].lower().endswith('prototype'):
            found.append(_cand('prototype', _anchor(cls),
                               [_suffix_cue(cls, ('prototype',), 'creation by cloning')], [cls['name']]))
        # singleton: getInstance or a static _instance attribute; the dialect — a static field.
        static = re.search(r'(?:private|protected|public)?\s*static\s+(?:\??[A-Z]\w*\s+)?\$?_?instance|'
                           r'_instance\s*=\s*(?:None|null)', cls['region'])
        getter = ctx.methods_named(cls, r'^(get_instance|getInstance|instance|shared|sharedInstance)$')
        if static or getter:
            cues = []
            if static:
                cues.append(_cue('static field _instance — one shared instance', file, line, 'strong'))
            if getter:
                cues.append(_method_cue(cls, getter, 'getInstance returns the same instance'))
            found.append(_cand('singleton_via_static_instance' if static and not getter else 'singleton',
                               _anchor(cls), cues, [cls['name']]))
    # Module-level singleton: a lone singleton variable and a getter function under @lru_cache.
    for path, text in ctx.texts.items():
        match = re.search(r'^(\w+)\s*=\s*([A-Z]\w+)\(\s*\)', text, re.M)
        if match and match.group(2) in ctx.classes and \
                not any(cls['file'] == path for cls in ctx.classes.values()):
            found.append(_cand('singleton', _file_anchor(path, match.start(), match.group(1)),
                               [_cue(f'module variable {match.group(1)} = {match.group(2)}() — '
                                     'the single module instance', path,
                                     text[:match.start()].count('\n') + 1, 'medium')], [match.group(2)]))
        if _CODE_PATTERN_LRU.search(text) and \
                re.search(r'def\s+(get|make|create|shared|instance|default)\w*\s*\(', text):
            found.append(_cand('singleton', _file_anchor(path, 1),
                               [_cue('@lru_cache on a getter function — a one-instance cache', path, 1, 'medium')],
                               []))
    return found


def _rule_structural(ctx: 'CodePatternCtx') -> list:
    """Structural: adapter, bridge, composite, decorator, facade, flyweight, proxy, parameter_object
    (+ dialects)."""
    found = []
    for cls in ctx.classes.values():
        file, line = cls['file'], cls['line']
        deps = ctx.typed_deps(cls)
        # adapter: wrapping one interface into another — *Adapter name + a dependency and method forwarding.
        if cls['name'].lower().endswith('adapter'):
            cues = [_suffix_cue(cls, ('adapter',), 'adapts one interface to another')]
            if deps:
                cues.append(_cue(f'accepts foreign type {", ".join(sorted(deps))} and forwards its methods',
                                 file, line, 'medium'))
            if re.search(r'__getattr__|__call\b|__get\b', cls['region']):
                cues.append(_cue('magic forwarding (__getattr__/__call) — the interface of a foreign type',
                                 file, line, 'weak'))
            found.append(_cand('adapter_via_wrappers' if deps else 'adapter', _anchor(cls), cues, [cls['name']]))
        # adapter, serializer dialect: the class implements a conversion contract and turns one type
        # into another with a method pair serialize/deserialize, normalize/denormalize, convert/transform.
        elif any(p.endswith('Interface') for p in cls['parents']):
            conv = ctx.methods_named(cls, r'^(serialize|deserialize|normalize|denormalize|convert|'
                                          r'transform|hydrate|dehydrate)[A-Z]')
            if len(conv) >= 2:
                found.append(_cand('adapter_via_wrappers', _anchor(cls),
                                   [_cue(f'converts representations with a method pair: '
                                         f'{", ".join(sorted(conv)[:4])} — one type into another', file, line, 'medium'),
                                    _cue(f'implements contract {", ".join(sorted(cls["parents"]))} — '
                                         f'a port of adaptation to a format/representation', file, line, 'medium')],
                                   [cls['name']]))
        # bridge: the abstraction holds an interface type with ≥2 implementations — two independent hierarchies.
        # An interface the class itself implements is not a bridge: that is decorator/composite territory.
        held_iface = [dep for dep in deps if dep in ctx.interfaces and len(ctx.implementors(dep)) >= 2
                      and dep not in cls['parents']]
        if held_iface:
            split = not cls['parents']  # abstraction without ancestors: the implementation is inherited independently
            found.append(_cand('bridge_via_split' if split else 'bridge', _anchor(cls),
                               [_cue(f'abstraction holds interface {", ".join(sorted(held_iface))} '
                                     f'with ≥2 implementations — the implementation changes independently of the abstraction',
                                     file, line, 'medium'),
                                _cue('two independent hierarchies: abstraction and implementation do not inherit '
                                     'each other', file, line, 'medium')],
                               [cls['name']] + sorted(held_iface)))
        # composite: a component with add/child methods and ≥2 implementations — a tree of parts.
        if ctx.methods_named(cls, r'^(add|remove|child|children|getChildren|addChild)$') and \
                len(ctx.implementors(cls['name'])) >= 2:
            tree = cls['name'].lower().endswith(('node', 'tree'))
            found.append(_cand('composite_via_tree_nodes' if tree else 'composite', _anchor(cls),
                               [_cue(f'component with add/child and {len(ctx.implementors(cls["name"]))} implementations — '
                                     'a tree of parts and leaves', file, line, 'medium'),
                                _cue('implementations substitute each other via add()/child()', file, line, 'medium')],
                               [cls['name']] + sorted(ctx.implementors(cls['name']))))
        # decorator: the same interface as the wrapped one, plus owning it; or decorator: config.
        # Structurally without a name: the class implements interface I, another class also implements I and holds
        # the wrapped one — a wrapper with the same contract, the *Decorator name is not required. The contract may be
        # vendor (outside the tree) — recognized by the `*Interface` name and lineage from implements.
        contracts = [p for p in cls['parents'] if ctx.contract(p) and ctx.holds(cls, p)]
        wrapped = [p for p in contracts if any(name != cls['name'] and p in other['parents']
                                               for name, other in ctx.classes.items())]
        config_decorator = ctx.config_refs(cls['name'], 'decorator')
        if cls['name'].lower().endswith('decorator') or config_decorator or wrapped or contracts:
            cues = []
            if cls['name'].lower().endswith('decorator'):
                cues.append(_suffix_cue(cls, ('decorator',), 'decorates behavior, keeping the interface'))
            if config_decorator:
                cues.append(_cue(f'decoration in container config: '
                                 f'{config_decorator[0]["file"]}:{config_decorator[0]["line"]} '
                                 f'(decorator:/decorates:)', file, line, 'strong'))
            if wrapped:
                cues.append(_cue(f'implements the same interface {", ".join(sorted(wrapped))}, '
                                 f'as the wrapped one — the contract is kept', file, line, 'medium'))
                if set(wrapped) & ctx.typed_deps(cls):
                    cues.append(_cue(f'the wrapped object is a typed dependency: '
                                     f'{", ".join(sorted(wrapped))}', file, line, 'medium'))
            elif contracts:
                cues.append(_cue(f'implements contract {", ".join(sorted(contracts))} and holds the wrapped '
                                 f'of the same type — the wrapper adds behavior', file, line,
                                 'medium' if contracts[0] in ctx.interfaces or wrapped else 'weak'))
                if set(contracts) & ctx.typed_deps(cls):
                    cues.append(_cue('the wrapped one is injected via constructor — behavior grows in layers',
                                     file, line, 'medium'))
            if re.search(r'decorator\s*:', cls['region']) or 'functools.wraps' in cls['region']:
                cues.append(_cue('decoration: decorator: config or a function wrapper with @wraps', file, line,
                                 'medium'))
            if cues:
                config = any('decorator:' in cue['text'] or 'wraps' in cue['text']
                             or 'container config' in cue['text'] for cue in cues)
                found.append(_cand('decorator_via_decoration' if config else 'decorator', _anchor(cls), cues,
                                   [cls['name']] + sorted(wrapped or contracts)))
        # facade: *Facade name + ≥2 collaborators; thin delegating methods — a dialect.
        if cls['name'].lower().endswith('facade'):
            thin = len(cls['methods']) >= 2 and all(
                sum(event['kind'] == 'call' for event in func['events']) <= 2 for func in cls['methods'])
            cues = [_suffix_cue(cls, ('facade',), 'a single simplified access point to a subsystem')]
            if len(deps) >= 2:
                cues.append(_cue(f'facade unites ≥2 collaborators: {", ".join(sorted(deps))}', file, line,
                                 'medium'))
            if thin:
                cues.append(_cue('thin methods: delegate calls without own logic', file, line, 'weak'))
            if cues:
                found.append(_cand('facade_via_thin_delegation' if thin and len(deps) >= 2 else 'facade',
                                   _anchor(cls), cues, [cls['name']]))
        # flyweight: a cache of shared instances by key or @lru_cache on the constructor.
        if _CODE_PATTERN_LRU.search(cls['region']) or \
                re.search(r'(?:static\s+)?\w*cache\w*\s*(?:=\s*(?:\[\]|\{\})|:\s*(?:dict|array)\s*=\s*(?:\{\}|\[\]))',
                          cls['region']):
            keyed = bool(re.search(r'\[\s*\$\w+\s*\]|\w+\[\w+\]\s*=|\.\w+\s*\]\s*=', cls['region']))
            cues = [_cue('shared instance cache: a repeated key — the same object', file, line, 'medium')]
            if keyed:
                cues.append(_cue('interning by key: instances are reused by contexts',
                                 file, line, 'medium'))
            found.append(_cand('flyweight_via_shared_cache' if _CODE_PATTERN_LRU.search(cls['region'])
                               else 'flyweight', _anchor(cls), cues, [cls['name']]))
        # proxy: an intermediary with a target: *Proxy name, or lazy initialization, or magic forwarding.
        lazy = bool(re.search(r'\b(?:None|null)\b.*\?\?=|if\s*\(\s*!\s*\$this->\w+\s*\)\s*'
                              r'\{?\s*\$this->\w+\s*=\s*new|\bif\s+self\.\w+\s+is\s+None', cls['region']))
        magic = bool(re.search(r'__getattr__|__call\b|__get\b', cls['region']))
        if cls['name'].lower().endswith('proxy') or (deps and (lazy or magic)):
            cues = []
            if cls['name'].lower().endswith('proxy'):
                cues.append(_suffix_cue(cls, ('proxy',), 'an intermediary controls access to the target'))
            if deps:
                cues.append(_cue(f'holds target {", ".join(sorted(deps))} and forwards its methods', file, line, 'medium'))
            if lazy:
                cues.append(_cue('lazy initialization: the target is created on first access', file, line, 'weak'))
            if cues:
                found.append(_cand('proxy_via_lazy_wrapper' if lazy else 'proxy', _anchor(cls), cues,
                                   [cls['name']]))
        # parameter_object: a small data carrier that bundles related values as fields instead of a
        # long parameter list — few methods, the values live in its properties or constructor.
        if cls['kind'] not in ('interface', 'trait') and len(cls['methods']) <= 4:
            values = _code_pattern_bundled_values(cls)
            if values >= 4:
                cues = [_cue(f'bundles {values} related values as fields — a data carrier, '
                             f'not a long parameter list', file, line, 'medium'),
                        _cue(f'only {len(cls["methods"])} method(s) — it holds data; the behavior '
                             f'lives in the consumer', file, line, 'medium')]
                if _CODE_PATTERN_PARAM_OBJECT_NAME.search(cls['name']):
                    cues.append(_cue(f'name: class {cls["name"]} — a parameter-object name '
                                     f'(params/options/request suffix)', file, line, 'medium'))
                if re.search(r'(?:data|info|record)$', cls['name'], re.I):
                    cues.append(_cue(f'name "{cls["name"]}" suggests a data holder', file, line, 'weak'))
                found.append(_cand('parameter_object', _anchor(cls), cues, [cls['name']]))
    return found


def _rule_behavioral(ctx: 'CodePatternCtx') -> list:
    """Behavioral: chain_of_responsibility, command, interpreter, iterator, mediator, memento,
    observer, state, strategy, template_method, visitor (+ their dialects)."""
    found = []
    for cls in ctx.classes.values():
        file, line = cls['file'], cls['line']
        handlers = ctx.methods_named(cls, r'^(handle|process|execute|run)$')
        # chain_of_responsibility: a handler with handle() and a next reference; middleware style —
        # the cor_via_middleware_stack dialect.
        nexts = bool(_CODE_PATTERN_NEXT.search(cls['region']))
        if handlers and nexts:
            middleware = bool(re.search(r'function\s+handle\s*\([^)]*\$\w+\s*,\s*\$\w+|'
                                        r'def\s+handle\s*\(\s*self\s*,[^)]*,\s*next', cls['region']))
            cues = [_method_cue(cls, handlers, 'handler receives a request and answers itself or passes it on')]
            if nexts:
                cues.append(_cue('a next handler reference and a $next call — a chain', file, line, 'strong'))
            if cls['name'].lower().endswith(('handler', 'middleware')):
                cues.append(_suffix_cue(cls, ('handler', 'middleware'), 'a link of the handler chain'))
            found.append(_cand('cor_via_middleware_stack' if middleware else 'chain_of_responsibility',
                               _anchor(cls), cues, [cls['name']]))
        elif handlers and cls['name'].lower().endswith(('handler', 'middleware')):
            found.append(_cand('command_via_handlers' if handlers[0].lower() in ('execute', 'run', 'handle')
                               else 'chain_of_responsibility', _anchor(cls),
                               [_method_cue(cls, handlers, 'command/chain handler')], [cls['name']]))
        # chain_of_responsibility, stack dialects: a link configurator (swarrot stack) — a pipeline
        # stage assembled from configuration; a compile pass — a link of the container build pipeline.
        if cls['name'].lower().endswith('configurator') or any('ConfiguratorInterface' in p
                                                               for p in cls['parents']):
            found.append(_cand('cor_via_middleware_stack', _anchor(cls),
                               [_cue('stack link configurator: assembles a handler pipeline stage — '
                                     'the layers are set by configuration', file, line, 'strong')], [cls['name']]))
        elif 'CompilerPass' in cls['name'] or any('CompilerPassInterface' in p for p in cls['parents']):
            cues = [_cue('container build pass: a compile pass is a pipeline stage, walks definitions '
                         'in priority order', file, line, 'medium')]
            if ctx.methods_named(cls, r'^process$'):
                cues.append(_cue('process() rewrites the service graph — the stage result goes to '
                                 'the next passes', file, line, 'medium'))
            found.append(_cand('chain_of_responsibility', _anchor(cls), cues, [cls['name']]))
        elif handlers and not nexts and any(p.endswith('Interface') and len(ctx.implementors(p)) >= 2
                                            for p in cls['parents']):
            # ≥2 handlers of one contract (ProcessorInterface/MiddlewareInterface) — a chain without
            # direct references: the links are assembled into a stack by the container. The instance — by the first link.
            peer = next(p for p in cls['parents'] if p.endswith('Interface')
                        and len(ctx.implementors(p)) >= 2)
            peers = sorted(ctx.implementors(peer))
            if cls['name'] == peers[0]:
                psr = 'RequestHandlerInterface' in cls['region']
                cues = [_method_cue(cls, handlers, 'handler receives a message and decides itself, '
                                                   'to process or pass it on'),
                        _cue(f'≥2 handlers of one contract {peer} — links of one queue: '
                             f'{", ".join(peers[:5])}', file, line, 'medium')]
                if psr:
                    cues.append(_cue('PSR-15 signature with RequestHandlerInterface — an explicit middleware stack',
                                     file, line, 'strong'))
                found.append(_cand('cor_via_middleware_stack' if psr else 'chain_of_responsibility',
                                   _anchor(cls), cues, peers))
        # command: execute()/run() + *Command name or command dispatch.
        if ctx.methods_named(cls, r'^(execute|run|handle)$') and \
                (cls['name'].lower().endswith('command') or _CODE_PATTERN_DISPATCH.search(cls['region'])):
            cues = [_cue('command: execute()/run() encapsulates an action as an object', file, line, 'medium')]
            if cls['name'].lower().endswith('command'):
                cues.append(_suffix_cue(cls, ('command',), 'an encapsulated action'))
            if _CODE_PATTERN_DISPATCH.search(cls['region']):
                cues.append(_cue('the command is dispatched (dispatch) — a separate sender', file, line, 'strong'))
            found.append(_cand('command_via_handlers' if cls['name'].lower().endswith('handler')
                               else 'command', _anchor(cls), cues, [cls['name']]))
        # command, messenger dialect: the publisher sends an action as a message object —
        # publish()/dispatch() instead of execute(), the parameters live on the message itself.
        senders = ctx.methods_named(cls, r'^(publish|dispatch|sendMessage|notify|handleMessage)$')
        if senders and not ctx.methods_named(cls, r'^(execute|run|handle)$') and \
                (cls['name'].lower().endswith(('publisher', 'bus')) or
                 re.search(r'->\w*(publish|dispatch|send)\s*\(', cls['region'])):
            message = bool(re.search(r'\w*Message\w*\s+\$\w+|MessageInterface\b', cls['region']))
            cues = [_cue(f'action is sent by method {senders[0]}() — encapsulated by an object '
                         f'(command)', file, line, 'medium')]
            if message:
                cues.append(_cue('the message carries its own parameters — a command object, not an in-place call',
                                 file, line, 'medium'))
            else:
                cues.append(_cue('the sender is separated from the executor', file, line, 'weak'))
            found.append(_cand('command', _anchor(cls), cues, [cls['name']]))
        # interpreter: a grammar — node classes with interpret/evaluate and dispatch by type.
        nodes = ctx.methods_named(cls, r'^(interpret|evaluate|eval|parse)$')
        siblings = [name for name, other in ctx.classes.items()
                    if name != cls['name'] and ctx.methods_named(other, r'^(interpret|evaluate|eval|parse)$')]
        if nodes and (siblings or re.search(r'isinstance\(|switch\s*\(|match\s*\(', cls['region'])):
            tree = bool(ctx.methods_named(cls, r'^(add|child|children|left|right)$'))
            found.append(_cand('interpreter_via_expression_trees' if tree else 'interpreter', _anchor(cls),
                               [_method_cue(cls, nodes, 'grammar node: interprets or evaluates itself'),
                                _cue(f'sibling nodes: {", ".join(sorted(siblings[:4])) or "dispatch by type"}',
                                     file, line, 'medium')],
                               [cls['name']] + sorted(siblings[:4])))
        # iterator: an own cursor — Iterator/IteratorAggregate/__iter__+__next__.
        if _CODE_PATTERN_ITER.search(cls['region']) or cls['name'].lower().endswith('iterator'):
            explicit = bool(re.search(r'IteratorAggregate|implements\s+Iterator\b', cls['region']))
            found.append(_cand('iterator', _anchor(cls),
                               [_cue('own iteration cursor: __iter__/__next__ or Iterator',
                                     file, line, 'strong' if explicit else 'medium')], [cls['name']]))
        # mediator: a coordinator with ≥2 colleagues it calls itself.
        if cls['name'].lower().endswith(('mediator', 'coordinator')) or \
                (len(ctx.typed_deps(cls)) >= 2 and len(ctx.call_receivers(cls)) >= 2 and
                 ctx.methods_named(cls, r'^(coordinate|mediate|orchestrate)$')):
            bus = bool(_CODE_PATTERN_DISPATCH.search(cls['region']) and
                       _CODE_PATTERN_SUBSCRIBE.search(cls['region']))
            found.append(_cand('mediator_via_bus' if bus else 'mediator', _anchor(cls),
                               [_cue(f'coordinator: holds and calls ≥2 collaborators — '
                                     f'{", ".join(sorted(ctx.typed_deps(cls) | ctx.call_receivers(cls)))[:80]}',
                                     file, line, 'medium')], [cls['name']]))
        # memento: a state snapshot — getState/setState or snapshot/restore.
        if ctx.methods_named(cls, r'^(get_state|getState|set_state|setState|snapshot|restore|save_state)$') or \
                cls['name'].lower().endswith(('memento', 'snapshot')):
            pair = bool(ctx.methods_named(cls, r'^(get_state|getState|snapshot)$')) and \
                bool(ctx.methods_named(cls, r'^(set_state|setState|restore|load_state)$'))
            snapshot = cls['name'].lower().endswith(('memento', 'snapshot'))
            found.append(_cand('memento_via_snapshots' if snapshot and pair else 'memento', _anchor(cls),
                               [_cue('state snapshot: getState/setState or snapshot/restore', file, line,
                                     'medium' if pair else 'weak')], [cls['name']]))
        # observer: subscription and notification — #[AsEventListener], subscribe/notify/emit, *Listener.
        listener = bool(_CODE_PATTERN_LISTENER.search(cls['region'])) or \
            cls['name'].lower().endswith(('listener', 'observer', 'subscriber'))
        subscribe = bool(_CODE_PATTERN_SUBSCRIBE.search(cls['region'])) or \
            bool(ctx.methods_named(cls, r'^(subscribe|unsubscribe|addEventListener)$'))
        notify = bool(ctx.methods_named(cls, r'^(notify|emit|publish)$')) or \
            bool(_CODE_PATTERN_DISPATCH.search(cls['region']))
        if listener or subscribe or notify:
            cues = []
            if listener:
                cues.append(_cue('listener: #[AsEventListener] / *Listener — a reaction to an event',
                                 file, line, 'strong' if _CODE_PATTERN_LISTENER.search(cls['region']) else 'medium'))
            if subscribe:
                cues.append(_cue('subscription: subscribe/addEventListener — listeners are registered',
                                 file, line, 'medium'))
            if notify:
                cues.append(_cue('notification: notify/emit/publish — the event goes to all subscribers',
                                 file, line, 'medium'))
            found.append(_cand('observer_via_listeners' if listener else 'observer', _anchor(cls), cues,
                               [cls['name']]))
        # state: state with transitions — *State + setState/transition or enum states.
        states = ctx.methods_named(cls, r'^(set_state|setState|transition|changeState)$')
        if cls['name'].lower().endswith('state') or states:
            enum = bool(re.search(r'enum\s+\w+\s*[:{]|case\s+\w+\s*=', cls['region'])) and \
                bool(ctx.methods_named(cls, r'^(transition|next|allow|can)$'))
            found.append(_cand('state_via_enum_transitions' if enum else 'state', _anchor(cls),
                               [_cue('state with transitions: setState/transition or enum outcomes',
                                     file, line, 'medium')], [cls['name']]))
        # strategy: an interface + ≥2 implementations + a context holding it; tags — a dialect.
        # A class that itself implements the held interface is a decorator, not a strategy.
        deps = ctx.typed_deps(cls)
        # The contract may be vendor (not declared in the tree): what matters is ≥2 interchangeable
        # implementations and a context holding the contract as a typed dependency.
        held = [dep for dep in deps if len(ctx.implementors(dep)) >= 2 and dep not in cls['parents']]
        auth = cls['name'].lower().endswith(('voter', 'authenticator', 'guard', 'checker'))
        keyed = 'findTaggedServiceIds' in cls['region'] and \
            bool(re.search(r'\$attributes\[|attributes\[|ATTRIBUTE_', cls['region']))
        if held or (cls['name'].lower().endswith('strategy') and cls['parents']) or auth or keyed:
            tagged = bool(_CODE_PATTERN_TAGGED.search(cls['region'])) and (held or keyed)
            cues = []
            if held:
                level = 'strong' if all(ctx.contract(dep) for dep in held) else 'medium'
                cues.append(_cue(f'context holds strategy {", ".join(sorted(held))} '
                                 f'(≥2 interchangeable implementations)', file, line, level))
                if any(re.search(rf'function\s+__construct\([^)]*\b{re.escape(dep)}\b|'
                                 rf'def\s+__init__\([^)]*:\s*{re.escape(dep)}\b', cls['region'])
                       for dep in held):
                    cues.append(_cue('strategy injected via constructor — the algorithm changes at the input',
                                     file, line, 'medium'))
            elif keyed:
                cues.append(_cue('tagged services are indexed by the tag key — the strategy choice '
                                 'is prepared at container build time', file, line, 'medium'))
            elif auth:
                cues.append(_cue('access strategy: interchangeable implementations of a framework '
                                 'contract (voter/authenticator)', file, line, 'medium'))
                peers = [p for p in cls['parents'] if ctx.contract(p) and len(ctx.implementors(p)) >= 2]
                cues.append(_cue('the framework iterates contract implementations until the first fitting one — '
                                 'the algorithm is chosen on the fly', file, line, 'medium' if peers else 'weak'))
            else:
                cues.append(_suffix_cue(cls, ('strategy',), 'an interchangeable algorithm'))
            if tagged:
                cues.append(_cue('tagged services — strategies are registered by tag',
                                 file, line, 'strong'))
            found.append(_cand('strategy_via_tagged_services' if tagged else 'strategy', _anchor(cls), cues,
                               [cls['name']] + sorted(held)))
        # template_method: an abstract base with abstract hooks and a template method.
        if _CODE_PATTERN_ABSTRACT.search(cls['region']):
            abstracts = len(_CODE_PATTERN_ABSTRACT.findall(cls['region']))
            concrete = len(cls['methods']) - abstracts
            if abstracts >= 2 and concrete >= 1:
                found.append(_cand('template_method_via_abstract_base', _anchor(cls),
                                   [_cue(f'abstract base: {abstracts} abstract hooks + '
                                         f'{concrete} concrete template method', file, line, 'medium'),
                                    _cue('descendants fill the hooks without changing the step order', file, line, 'medium')],
                                   [cls['name']] + sorted(ctx.implementors(cls['name']))))
            elif abstracts >= 1 and concrete >= 1:
                found.append(_cand('template_method', _anchor(cls),
                                   [_cue(f'abstract hook + {concrete} concrete template method — '
                                         'the step order is fixed by the base', file, line, 'medium'),
                                    _cue('descendants fill the hooks without changing the step order', file, line, 'medium')],
                                   [cls['name']] + sorted(ctx.implementors(cls['name']))))
        elif _CODE_PATTERN_PARENT_CALL.search(cls['region']) and cls['parents']:
            in_tree = [parent for parent in cls['parents'] if parent in ctx.classes]
            found.append(_cand('template_method', _anchor(cls),
                               [_cue('the override keeps the skeleton: a parent::() call inside a step — '
                                     'the order is set by the base', file, line, 'medium'),
                                _cue('the base class is in this same code: steps are reused without rewriting',
                                     file, line, 'medium' if in_tree else 'weak')],
                               [cls['name']] + sorted(in_tree)))
        # visitor: accept() on elements + visit_* on the visitor (double dispatch).
        accepts = ctx.methods_named(cls, r'^accept$')
        visits = ctx.methods_named(cls, r'^(visit|visit_)[A-Z_]')
        if accepts or visits:
            double = bool(accepts) and bool(visits)
            found.append(_cand('visitor_via_double_dispatch' if double else 'visitor', _anchor(cls),
                               [_cue(f'visitor: {"accept() + " if accepts else ""}'
                                     f'{", ".join(visits[:3]) or "visit_*"} — an operation over types without editing them',
                                     file, line, 'strong' if double else 'medium')], [cls['name']]))
    # Module-level iterator: generators as a data source (the iterator_via_generators dialect).
    for path, text in ctx.texts.items():
        for match in re.finditer(r'def\s+(\w+)\s*\([^)]*\)\s*(?:->\s*[\w\[\]]+\s*)?:', text):
            tail = text[match.end():]
            body = tail[:tail.find('\ndef ') if '\ndef ' in tail else len(tail)]
            if body.count('yield') >= 2 and not any(cls['file'] == path for cls in ctx.classes.values()):
                found.append(_cand('iterator_via_generators', _file_anchor(path, match.start(), match.group(1)),
                                   [_cue(f'generator {match.group(1)}(): ≥2 yield — a lazy iteration cursor',
                                         path, text[:match.start()].count('\n') + 1, 'medium'),
                                    _cue('the data source is called from ≥1 place — iteration is hidden behind a cursor',
                                         path, text[:match.start()].count('\n') + 1, 'weak')], [match.group(1)]))
    return found


def _rule_architectural(ctx: 'CodePatternCtx') -> list:
    """Framework roles: repository, service_layer, data_mapper, active_record, unit_of_work,
    registry, front_controller, mvc, dependency_injection, specification, pipeline_middleware,
    event_dispatcher."""
    found = []
    controllers = []
    for cls in ctx.classes.values():
        file, line = cls['file'], cls['line']
        deps = ctx.typed_deps(cls)
        # repository: *Repository name + ≥3 CRUD verbs or an ORM repository base.
        if cls['name'].lower().endswith('repository'):
            crud = ctx.methods_named(cls, r'^(find|get|all|save|delete|create|update|remove|add|persist|flush)'
                                          r'[A-Za-z_]*$')
            orm = any(parent in ('ServiceEntityRepository', 'Repository', 'EntityRepository', 'BaseRepository')
                      for parent in cls['parents'])
            if orm or len(crud) >= 3:
                cues = [_suffix_cue(cls, ('repository',), 'repository: entity storage and its API')]
                if len(crud) >= 3:
                    cues.append(_cue(f'CRUD set: {", ".join(crud[:5])} — hidden storage behind domain names',
                                     file, line, 'medium'))
                if orm:
                    cues.append(_cue(f'ORM repository base ({", ".join(cls["parents"])}) — a framework contract',
                                     file, line, 'strong'))
                found.append(_cand('repository', _anchor(cls), cues, [cls['name']]))
        # service_layer: *Service name + ≥2 injected collaborators; ≥3 call receivers — strong.
        if cls['name'].lower().endswith('service'):
            cues = [_suffix_cue(cls, ('service',), 'service layer: business logic over repositories')]
            if len(deps) >= 2:
                cues.append(_cue(f'orchestrates ≥2 collaborators: {", ".join(sorted(deps))}', file, line, 'medium'))
            if len(ctx.call_receivers(cls)) >= 3:
                cues.append(_cue('coordinates ≥3 dependent objects — a thin use-case scenario',
                                 file, line, 'strong'))
            found.append(_cand('service_layer', _anchor(cls), cues, [cls['name']]))
        # data_mapper: *Mapper name + paired from_*/to_* conversions or mapping methods.
        mappers = ctx.methods_named(cls, r'^(map|mapRow|from_array|fromArray|to_array|toArray|'
                                         r'serialize[A-Z]\w*|deserialize[A-Z]\w*)$')
        if cls['name'].lower().endswith('mapper') or mappers:
            pair = bool(ctx.methods_named(cls, r'^(from|map|deserialize)[A-Z_]')) and \
                bool(ctx.methods_named(cls, r'^(to|map|serialize)[A-Z_]'))
            cues = []
            if cls['name'].lower().endswith('mapper'):
                cues.append(_suffix_cue(cls, ('mapper',), 'converts storage to domain and back'))
            if pair:
                both = ctx.methods_named(cls, r'^(from|to|map|serialize|deserialize)[A-Z_]')
                cues.append(_cue(f'paired conversions: {", ".join(both[:4])} — one way and back',
                                 file, line, 'medium'))
            elif mappers:
                cues.append(_cue('methods mapping rows/arrays into entities', file, line, 'medium'))
            if cues:
                found.append(_cand('data_mapper', _anchor(cls), cues, [cls['name']]))
        # active_record: an ORM base on the model or *Model/*Entity name with saving on the model itself.
        orm = any(parent in ('Model', 'Eloquent', 'Entity', 'BaseModel', 'DbModel', 'ModelBase')
                  for parent in cls['parents'])
        model_named = cls['name'].lower().endswith(('model', 'entity')) and \
            bool(ctx.methods_named(cls, r'^(save|delete|persist)$'))
        if orm or model_named:
            found.append(_cand('active_record', _anchor(cls),
                               [_cue('ORM base on the model: the entity stores itself', file, line,
                                     'strong' if orm else 'medium'),
                                _cue('save()/delete() on the model itself — without a separate repository', file, line,
                                     'medium')], [cls['name']]))
        # unit_of_work: batch commit — commit/flush + change registration or a context manager.
        if ctx.methods_named(cls, r'^(commit|flush|begin|transaction)$') and \
                (ctx.methods_named(cls, r'^(register|track|registerNew|registerDirty|markDirty|batch)[A-Za-z_]*$')
                 or _CODE_PATTERN_CONTEXT_MGR.search(cls['region'])):
            found.append(_cand('unit_of_work', _anchor(cls),
                               [_cue('unit of work: commit/flush atomically commits a batch of changes',
                                     file, line, 'medium'),
                                _cue('change registration or a with context manager — the work boundary',
                                     file, line, 'medium')], [cls['name']]))
        # registry: a registry by key — ≥2 register/get/has methods + storage by name.
        registry_methods = ctx.methods_named(cls, r'^(register|get|has|find|all|add)$')
        if len(registry_methods) >= 2 and \
                re.search(r'(?:static\s+)?\$\w+\s*=\s*(?:\[\]|\{\})|self\._?\w+\s*=\s*(?:\{\}|\[\])|'
                          r'\w+\s*=\s*\{\s*\}', cls['region']):
            found.append(_cand('registry', _anchor(cls),
                               [_cue('registry by key: register/get/has — name lookup in a table', file, line,
                                     'medium'),
                                _cue('entity storage by name (dict/array) — a catalog, not computation',
                                     file, line, 'medium')], [cls['name']]))
        elif _CODE_PATTERN_LOCATOR.search(cls['region']):
            # Service locator: tagged services are collected by tag and embedded into a registry by key
            # (findTaggedServiceIds + addMethodCall/addTag/register*) — the registry is kept by the container.
            assembly = bool(re.search(r'addMethodCall|->addTag\(|register\w+\(|addService|setService',
                                      cls['region']))
            found.append(_cand('registry', _anchor(cls),
                               [_cue('service locator: services are collected by tag/markup '
                                     '(findTaggedServiceIds/ServiceLocator/register*)', file, line, 'medium'),
                                _cue('the found ones are embedded by key (addMethodCall/addTag/register) — '
                                     'a catalog, not computation', file, line, 'medium' if assembly else 'weak')],
                               [cls['name']]))
        # specification: *Specification name + a boolean predicate; and/or combination — reinforcement.
        if cls['name'].lower().endswith('specification') or \
                ctx.methods_named(cls, r'^(isSatisfiedBy|is_satisfied_by|matches|isMet|is_met|satisfiedBy)$'):
            combine = ctx.methods_named(cls, r'^(and|or|not|and_|or_|not_)$')
            cues = [_cue('specification: a boolean predicate over a candidate — selection by rules', file, line, 'medium')]
            if combine:
                cues.append(_cue(f'combination {", ".join(combine[:3])} — specifications compose',
                                 file, line, 'medium'))
            else:
                cues.append(_cue('the predicate is reused in different selections', file, line, 'weak'))
            found.append(_cand('specification', _anchor(cls), cues, [cls['name']]))
        if cls['name'].lower().endswith('controller'):
            controllers.append(cls)
    # front_controller: a single entry point (Kernel/Application or a dispatch method) + ≥2 controllers.
    for cls in ctx.classes.values():
        entry = cls['name'].lower().endswith(('kernel', 'application', 'app')) or \
            bool(ctx.methods_named(cls, r'^(dispatch|boot)$'))
        if entry and not cls['name'].lower().endswith(('controller', 'middleware')):
            cues = [_cue('single entry point: handle/dispatch accepts everything from outside', cls['file'], cls['line'],
                         'medium')]
            if len(controllers) >= 2:
                cues.append(_cue(f'routing to ≥2 controllers: '
                                 f'{", ".join(item["name"] for item in controllers[:3])} — a front controller',
                                 cls['file'], cls['line'], 'medium'))
            else:
                cues.append(_cue('routing by request name — a front controller', cls['file'], cls['line'],
                                 'weak'))
            found.append(_cand('front_controller', _anchor(cls), cues, [cls['name']]))
            break
    # mvc: ≥1 controller + models with saving/validation.
    if controllers:
        first = controllers[0]
        models = [name for name, other in ctx.classes.items()
                  if name != first['name'] and ctx.methods_named(other, r'^(save|validate|to_array|'
                                                                        r'toArray|fields|attributes)$')]
        found.append(_cand('mvc', _anchor(first),
                           [_cue(f'controllers: {", ".join(item["name"] for item in controllers[:4])} — '
                                 'request reception and view selection', first['file'], first['line'], 'medium'),
                            _cue(f'models: {", ".join(sorted(models[:4])) or "domain without controllers"} — '
                                 'data and rules apart from views', first['file'], first['line'], 'medium')],
                           [first['name']] + sorted(models[:4])))
    # dependency_injection: the constructor types ≥2 dependencies + container markers.
    rich = [cls for cls in ctx.classes.values() if len(ctx.typed_deps(cls)) >= 2]
    if rich:
        best = max(rich, key=lambda cls: len(ctx.typed_deps(cls)))
        container = any(_CODE_PATTERN_CONTAINER.search(cls['region']) for cls in ctx.classes.values()) \
            or ctx.has_container_config()
        found.append(_cand('dependency_injection', _anchor(best),
                           [_cue(f'dependency injection: the constructor types ≥2 dependencies — '
                                 f'{", ".join(sorted(ctx.typed_deps(best)))}', best['file'], best['line'],
                                 'medium'),
                            _cue('container markers: autowire:/factory:/decorator:, #[Autoconfigure] '
                                 'or a services.yaml config nearby', best['file'], best['line'],
                                 'medium' if container else 'weak')],
                           [best['name']]))
    # pipeline_middleware: ≥2 middleware with handle/process/call; passing on — strong.
    middlewares = [cls for cls in ctx.classes.values()
                   if cls['name'].lower().endswith('middleware') and
                   ctx.methods_named(cls, r'^(handle|process|call)$')]
    if len(middlewares) >= 2:
        chained = any(_CODE_PATTERN_NEXT.search(cls['region']) for cls in middlewares)
        found.append(_cand('pipeline_middleware', _anchor(middlewares[0]),
                           [_cue(f'middleware pipeline: '
                                 f'{", ".join(item["name"] for item in middlewares[:4])} — handlers in a chain',
                                 middlewares[0]['file'], middlewares[0]['line'], 'medium'),
                            _cue('passing on: $next/call_next — the stack grows in layers',
                                 middlewares[0]['file'], middlewares[0]['line'],
                                 'strong' if chained else 'medium')],
                           [cls['name'] for cls in middlewares]))
    # event_dispatcher: an event dispatcher + ≥2 subscribers.
    for cls in ctx.classes.values():
        if ctx.methods_named(cls, r'^(dispatch|emit|publish|fire)$') and \
                len([name for name, other in ctx.classes.items()
                     if _CODE_PATTERN_SUBSCRIBE.search(other['region']) or
                     other['name'].lower().endswith(('listener', 'observer', 'subscriber'))]) >= 2:
            found.append(_cand('event_dispatcher', _anchor(cls),
                               [_cue('event dispatcher: dispatch/emit broadcasts to subscribers', cls['file'],
                                     cls['line'], 'medium'),
                                _cue('≥2 subscribers/listeners — the event decouples sender and reaction',
                                     cls['file'], cls['line'], 'medium')], [cls['name']]))
            break
    return found


def _rule_functional(ctx: 'CodePatternCtx') -> list:
    """Framework of functional code without classes: front_controller, service_layer, registry.

    A tool module almost always repeats three roles: a single entry point `main()` with CLI parsing
    (front_controller), a set of public service functions behind one module (service_layer) and
    a dict constant catalog `NAME = {…}` with tag keys (registry). The anchor is a function or
    a constant line, the `classes` lists are empty: the scenario anchor is the module name (see the code pattern model).
    """
    found = []
    by_file = OrderedDict()
    for func in ctx.facts['funcs']:
        by_file.setdefault(func['file'], []).append(func)
    for file, funcs in by_file.items():
        text = ctx.texts.get(file, '')
        pub = [func for func in funcs if func['public']]
        if not pub:
            continue
        # front_controller: the module CLI entry — a main() function or a __main__ guard + argument parsing.
        mains = [func for func in pub if func['name'] == 'main']
        guard = re.search(r'__name__\s*==\s*[\'"]__main__', text)
        has_cli = bool(re.search(r'argparse|ArgumentParser', text))
        if (mains or guard) and (has_cli or guard):
            entry = mains[0] if mains else pub[0]
            cues = []
            if mains:
                cues.append(_cue('def main() — the single module entry point, collects arguments and runs the scenario',
                                 file, entry['line'], 'medium'))
            if guard:
                guard_line = text.count('\n', 0, guard.start()) + 1
                cues.append(_cue('__main__ — the module is a CLI entry, runs as a script', file, guard_line, 'medium'))
            if has_cli:
                cues.append(_cue('argparse — CLI argument and subcommand parsing', file, entry['line'], 'medium'))
            found.append(_cand('front_controller', _func_anchor(entry), cues, [], [entry['name']]))
        # service_layer: ≥4 public functions, ≥3 of them return data (dict/list/tuple).
        if len(pub) >= 4:
            data_ops = [func for func in pub if func['returns'] in ('dict', 'list', 'tuple')]
            stem = Path(file).stem
            cues = [_cue(f'module {stem}: {len(pub)} public functions — a service layer behind one module',
                         file, pub[0]['line'], 'medium')]
            if len(data_ops) >= 3:
                cues.append(_cue(f'{len(data_ops)} operations return data (dict/list/tuple) — service '
                                 f'operations over data', file, pub[0]['line'], 'medium'))
            found.append(_cand('service_layer', _func_anchor(pub[0]), cues, [],
                               [func['name'] for func in pub[:5]]))
        # registry: a dict constant catalog of ≥3 keys, ≥3 of them short tags.
        for match in _CODE_PATTERN_DICT_CONST.finditer(text):
            line = text.count('\n', 0, match.start()) + 1
            keys = _code_pattern_dict_keys(text, line)
            if len(keys) >= 3:
                tags = [key for key in keys if key[:1].islower()]
                cues = [_cue(f'constant {match.group(1)} — a catalog of {len(keys)} keys', file, line, 'medium')]
                if len(tags) >= 3:
                    cues.append(_cue(f'tag keys {", ".join(tags[:5])} — an entity registry by name',
                                     file, line, 'medium'))
                found.append(_cand('registry', _file_anchor(file, line, match.group(1)), cues, [], []))
    return found


# Rule run order: creational → structural → behavioral → framework → functional.
CODE_PATTERN_RULES.extend((_rule_creational, _rule_structural, _rule_behavioral,
                                  _rule_architectural, _rule_functional))
