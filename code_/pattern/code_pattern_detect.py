"""
Детектор архитектурных паттернов: факты `code_map_parse` плюс регулярные признаки по исходнику.

Ищет не логику, а **устройство**: где фабрика, где строитель, где один на всё, где интерфейс с
двумя реализациями и контекстом, который его держит. Признаки двух слоёв — имена (классы и методы
из фактов) и структура (наследование, наборы методов, вызовы, `new`, флюент-возвраты, типизация
конструктора) — и регулярные маркеры по тексту (`return $this`, `getInstance`, `__clone`,
`#[AsEventListener]`, помеченные сервисы…). Каталог паттернов — `code_pattern_catalog`.

Подсказка несёт уровень уверенности: `strong` (структура почти не оставляет сомнений), `medium`
(типичный признак, но встречается и в другом устройстве), `weak` (наметка, сама по себе ни на что
не годится). Решение об инстансе — порогом:

- ≥1 strong-подсказка → инстанс с уверенностью `high`;
- ≥2 medium-подсказки → инстанс с уверенностью `medium`;
- ровно 1 medium → подсказка `warn` (паттерн возможен, структура не подтверждена);
- только weak → подсказка `minor` (наметка, в инстанс не попал).

Один класс может подходить под несколько паттернов (сервис-оркестратор и фабрика одновременно) —
каждый паттерн даёт свой инстанс; подсказки и инстансы одного паттерна не дублируются: сработал
фреймворковый маркер — инстанс получает id диалекта вместо GoF-родителя (каталог, `dialect_of`).

Функциональный код без классов распознаётся отдельно (`_rule_functional`): модуль с `main()` и
CLI-разбором — front_controller, набор публичных сервисных функций — service_layer, словарная
константа-каталог `NAME = {…}` с ключами-тегами — registry; якорь здесь — функция или строка
константы, а не класс.

⚠ Один класс с одинаковым именем в двух файлах — берётся первое совпадение: разбор не хранит
файл на класс, а якорем инстанса служит строка объявления. Область класса — до следующего
объявления в файле, поэтому признаки не протекают между соседними классами.
"""
import re
from collections import OrderedDict
from pathlib import Path

from code_.pattern.code_pattern_catalog import CODE_PATTERN_CATALOG

# Пороги уверенности: сколько strong- и medium-подсказок нужно, чтобы из наметки получился инстанс.
CODE_PATTERN_DETECT_STRONG = 1
CODE_PATTERN_DETECT_MEDIUM = 2

# Объявления сущностей: класс, интерфейс, трейт, enum — на PHP, Python и JavaScript.
# `[ \t]*` вместо `\s*`: `\s` съел бы перевод пустой строки и номер объявления сместился бы наверх.
_CODE_PATTERN_DECL = re.compile(r'^[ \t]*(?:abstract\s+|final\s+|readonly\s+|sealed\s+)?'
                                r'(class|interface|trait|enum)\s+(\w+)', re.M)
# Флюент-возвраты: цепочка сборщик/строитель возвращает самого себя.
_CODE_PATTERN_FLUENT = re.compile(r'return\s+(?:\$this|self)\s*[;,)]')
# Инстанцирование конкретного класса: `new X` (PHP) и `X(...)` (Python) в тексте области.
_CODE_PATTERN_NEW_PHP = re.compile(r'\bnew\s+([A-Z]\w+)')
_CODE_PATTERN_NEW_PY = re.compile(r'\b([A-Z]\w+)\s*\(')
# Фреймворковые маркеры: DI-контейнер, теги Symfony, конфиг сервисов.
_CODE_PATTERN_CONTAINER = re.compile(r'autowire\s*:|factory\s*:|decorator\s*:|resource\s*:|'
                                     r'#\[Autoconfigure|container\s*->\s*get\(|Autowire\(')
_CODE_PATTERN_TAGGED = re.compile(r'#\[AutoconfigureTag|tagged_iterator|tagged_selector|->addTag\(|'
                                  r'register_tagged_iterator|EventSubscriberInterface|findTaggedServiceIds')
_CODE_PATTERN_LISTENER = re.compile(r'#\[AsEventListener|\[AsEventListener\]|listener:|on[A-Z]\w*Event\s*\(|'
                                    r'EventSubscriberInterface|getSubscribedEvents|getSubscribingMethods')
# Диалект реестра: сервис-локатор и сборка размеченных сервисов по тегу/ключу.
_CODE_PATTERN_LOCATOR = re.compile(r'findTaggedServiceIds|ServiceLocator|service_locator|->addTag\(|'
                                   r'registerSubscribingHandler|registerListener|registerAliases|tagged_iterator|'
                                   r'tagged_selector')
# Ключи конфигурации контейнера: фабрика и декоратор сервисов (YAML и XML-диалект Symfony).
_CODE_PATTERN_CONFIG_YAML = re.compile(r'^[ \t]*(factory|decorator|decorates)\s*:\s*(.*)$', re.M)
_CODE_PATTERN_CONFIG_CLASS = re.compile(r'(?:[\w]+\\)+([A-Z]\w*)|([A-Z]\w*)::')
# Ключ YAML-секции сервиса: FQCN или имя класса с заглавной — владелец следующей за ним строки.
_CODE_PATTERN_CONFIG_KEY = re.compile(r'^( *)(?:[\w]+\\)*([A-Z]\w*):(\s.*|)$')
# Тег <service> XML-конфига: id — сервис, decorates/factory — ссылки на другие классы.
_CODE_PATTERN_CONFIG_SERVICE = re.compile(r'<service\b[^>]*>')
# Сборка определений контейнера: пошаговая настройка определения сервиса и цепочка к *Builder.
_CODE_PATTERN_DEFINITION = re.compile(r'->addMethodCall\(|->addArgument\(|->setFactory\(|->addTag\(|'
                                       r'findTaggedServiceIds')
_CODE_PATTERN_BUILDER_CHAIN = re.compile(r'new\s+\w*Builder\b')
# Наследование скелета: вызов parent:: внутри переопределения (PHP) — сигнатура шаблонного метода.
_CODE_PATTERN_PARENT_CALL = re.compile(r'parent::(?!__construct\b)\w+\s*\(')  # конструктор не шаг-скелет
# Магия языка: клонирование, итераторы, контекстный менеджер, кеш.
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
# Типизация зависимостей: параметры конструктора и свойства с именем типа (PHP `Type $` / Python `: Type`).
_CODE_PATTERN_PARAMS = re.compile(r'(?:function|def)\s+\w+\s*\(([^)]*)\)')
_CODE_PATTERN_PARAM_TYPE = re.compile(r':\s*([A-Z]\w+)|\$\w+\s+([A-Z]\w+)')
_CODE_PATTERN_PROP_TYPE = re.compile(r'(?:private|protected|public)\s+(?:readonly\s+)?([A-Z]\w+)\s+\$|'
                                     r'self\.(\w+)\s*:\s*([A-Z]\w+)|^\s*(\w+)\s*:\s*([A-Z]\w+)\s*=', re.M)
# Наследование из исходника: `class X extends Y implements Z, W {` и Python `class X(Y):` —
# code_map_parse предков-интерфейсов не даёт (интерфейс — не предок), для паттернов нужен весь род.
_CODE_PATTERN_HERITAGE = re.compile(r'(?:class|interface|trait|enum)\s+\w+\s*([^{;:]*)')
# Функциональный код без классов: словарная константа-каталог `NAME = {…}` (реестр по имени) и
# её ключи-теги — по ним уззнают реестр; сервисный слой модуля — по возвращаемым типам его функций.
_CODE_PATTERN_DICT_CONST = re.compile(r'^([A-Z][A-Z0-9_]{2,})[ \t]*=[ \t]*\{', re.M)
_CODE_PATTERN_DICT_KEY = re.compile(r'^[ \t]*[\'"]([A-Za-z][A-Za-z0-9_]*)[\'"]\s*:', re.M)


def code_pattern_detect(facts: dict, texts: dict) -> dict:
    """
    Найти в разобранном коде архитектурные паттерны: инстансы (уверенность high/medium) и подсказки
    (warn/minor) по каталогу `CODE_PATTERN_CATALOG`. Два слоя признаков — имена из фактов разбора
    и регулярные маркеры по исходнику; решение — порогом уверенности (см. модульную докстрингу).

    Ищут словами: какие паттерны в коде; архитектурные паттерны; найти паттерны; где паттерн;
    паттерны проектирования; gof; detect patterns; architectural patterns; design patterns finder.

    Args:
        facts: факты `code_map_parse` — funcs, classes, consts, files, paths, langs.
        texts: исходники {путь: текст} тех же путей (для регулярных признаков по тексту).

    Returns:
        {'instances': [{id, name_en, name_ru, category, confidence, file, line, evidence,
                        classes, funcs}],
         'hints': [{id, name_ru, level, text, file, line, cues}]}
        Инстанс — подтверждённый паттерн (якорь — класс или точка в файле, evidence — подсказки
        с file:line и уровнем). Подсказка — наметка без инстанса: уровень warn (один medium)
        или minor (только weak).
    """
    ctx = _CodePatternCtx(facts, texts)
    candidates = []
    for rule in CODE_PATTERN_DETECT_RULES:
        candidates += rule(ctx)
    return _code_pattern_decide(ctx, candidates)


def _code_pattern_decide(ctx: '_CodePatternCtx', candidates: list) -> dict:
    """Превратить кандидатов в инстансы и подсказки по порогу уверенности (докстринга модуля).

    Каждый кандидат — свой паттерн на своём якоре; один класс под несколькими паттернами даёт
    несколько инстансов. Инстансы сортируются по уверенности, затем по файлу и строке.
    """
    instances, hints = [], []
    for cand in candidates:
        entry = ctx.by_id[cand['pattern']]
        counts = {'strong': 0, 'medium': 0, 'weak': 0}
        for cue in cand['cues']:
            counts[cue['level']] += 1
        anchor = cand['anchor']
        if counts['strong'] >= CODE_PATTERN_DETECT_STRONG:
            confidence = 'high'
        elif counts['medium'] >= CODE_PATTERN_DETECT_MEDIUM:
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
    """Текст подсказки: warn — «один признак, подтвердите структурой»; minor — слабая наметка."""
    cue = cand['cues'][0]['text'] if cand['cues'] else 'признак по названию'
    if level == 'warn':
        return (f'Паттерн «{entry["name_ru"]}» возможен — один признак: {cue}. '
                f'Подтвердите структурой: вторая реализация, метод-фабрика или второй уровень подписки.')
    return f'Наметка «{entry["name_ru"]}»: {cue} — слабое совпадение, в инстанс не попало.'


class _CodePatternCtx:
    """Контекст детекции: факты разбора, исходники и индекс классов с областями текста.

    Область класса — от строки объявления до следующего объявления в том же файле: по ней
    регулярные признаки (флюент, типизация, `new`) относятся к своему классу, а не ко всему файлу.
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

    def _index_classes(self) -> 'OrderedDict':
        """Индекс классов: имя → объявление (файл, строка, предки, методы, область текста).

        Имя ищется первым совпадением объявления во всех исходниках; метод класса — функция фактов
        с этим `cls` и пустым `outer` (метод верхнего уровня, не вложенная).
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
        """Найти объявление класса в исходниках: (файл, строка, ключевое слово объявления)."""
        pattern = re.compile(rf'^[ \t]*(?:abstract\s+|final\s+|readonly\s+|sealed\s+)?'
                             rf'(class|interface|trait|enum)\s+{re.escape(name)}\b', re.M)
        for path, text in self.texts.items():
            match = pattern.search(text)
            if match:
                return path, text[:match.start()].count('\n') + 1, match.group(1)
        return None

    def _heritage(self, file: str, line: int) -> list:
        """Имена предков из исходника: `extends Y`, `implements Z, W` и Python `class X(Y)`.

        code_map_parse в предков не включает интерфейсы (интерфейс — не предок), а паттернам
        нужен весь род: и базовый класс, и контракты, которые класс реализует.
        """
        lines = self.texts.get(file, '').splitlines()
        chunk = ' '.join(lines[max(line - 1, 0):max(line - 1, 0) + 3])
        match = _CODE_PATTERN_HERITAGE.search(chunk)
        if not match:
            return []
        skip = {'Implements', 'Extends', 'With', 'Abstract', 'Final', 'Readonly', 'Sealed'}
        return [name for name in re.findall(r'[A-Z]\w*', match.group(1)) if name not in skip]

    def _region(self, file: str, line: int) -> str:
        """Область текста класса: от строки объявления до следующего объявления или конца файла."""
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
        """Похож ли класс на контракт: interface/abstract, ABC/Protocol или @abstractmethod внутри."""
        if cls['kind'] in ('interface', 'trait'):
            return True
        if cls['kind'] == 'class' and any(parent in ('ABC', 'Protocol', 'ABCMeta') for parent in cls['parents']):
            return True
        return bool(_CODE_PATTERN_ABSTRACT.search(cls['region']))

    def classes_in(self, file: str) -> list:
        """Имена классов, объявленных в файле."""
        return self._by_file.get(file, [])

    def implementors(self, base: str) -> list:
        """Классы, наследующие или реализующие `base`."""
        return [name for name, cls in self.classes.items() if base in cls['parents']]

    def contract(self, name: str) -> bool:
        """Имя похоже на контракт: объявлен в разборе, кончится на `Interface` (вендорский интерфейс
        вне дерева), либо у него ≥2 реализаций. По такому контракту ищутся стратегии и декораторы:
        вендорские `UserProviderInterface`/`ProcessorInterface` в фактах не объявлены, но род по ним
        читается из `implements` в исходнике."""
        return name in self.interfaces or name.endswith('Interface') or len(self.implementors(name)) >= 2

    def config_refs(self, name: str, kind: str = '') -> list:
        """Записи конфигурации контейнера (factory:/decorator:/decorates:), ссылающиеся на класс;
        `kind` ограничивает вид ссылки ('factory' или 'decorator')."""
        return [cfg for cfg in self.configs if cfg['class'].lower() == name.lower() and
                (not kind or cfg['kind'] == kind)]

    def has_container_config(self) -> bool:
        """Есть ли в дереве разобранный конфиг контейнера хоть с одной ссылкой сервисов."""
        return bool(self.configs)

    def _load_configs(self) -> list:
        """Ссылки конфигурации контейнера из `config/` рядом с анализируемым кодом.

        Для каждого исходника поднима вверх (≤6 уровней) до каталога `config`; там читаются
        YAML/XML-файлы и вынимаются ключи `factory:`/`decorator:`/`decorates:` (и XML-атрибуты).
        YAML — через lazy-импорт PyYAML, при его отсутствии — регуляркой по строкам: нужны только
        ключ-значение, структура файла не важна. Файлы больше 512 КБ пропускаются.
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
        """Ссылки конфигурации контейнера → записи {'kind', 'class', 'file', 'line', 'wraps'}.

        `factory:` ссылается на класс-фабрику (значение ключа), `decorator:`/`decorates:` — сервис
        КЛЮЧА декорирует класс из значения: декоратором считается ключ секции, а не значение.
        В XML тег `<service id=... decorates=...>` даёт пару id↔decorates.`"""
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

    def holds(self, cls: dict, type_name: str) -> bool:
        """Держит ли класс тип как зависимость: типизация конструктора, свойства или параметра."""
        return bool(re.search(rf'\$\w+\s+{re.escape(type_name)}\b|:\s*{re.escape(type_name)}\b|'
                              rf'{re.escape(type_name)}\s*\$', cls['region']))

    def typed_deps(self, cls: dict) -> set:
        """Имена типов-зависимостей класса: типизированные параметры методов и свойства-поля."""
        deps = set()
        for match in _CODE_PATTERN_PARAMS.finditer(cls['region']):
            for pair in _CODE_PATTERN_PARAM_TYPE.findall(match.group(1)):
                deps.add(pair[0] or pair[1])
        for match in _CODE_PATTERN_PROP_TYPE.finditer(cls['region']):
            deps.add(next(group for group in match.groups() if group))
        return {dep for dep in deps if dep and dep != cls['name']}

    def fluent_returns(self, cls: dict) -> int:
        """Сколько раз область класса возвращает `$this`/`self` (флюент-цепочка)."""
        return len(_CODE_PATTERN_FLUENT.findall(cls['region']))

    def new_exprs(self, cls: dict) -> set:
        """Какие классы область инстанцирует (`new X` / `X(...)`) — пересечение с индексом классов."""
        found = set(_CODE_PATTERN_NEW_PHP.findall(cls['region'])) | set(_CODE_PATTERN_NEW_PY.findall(cls['region']))
        return {name for name in found if name in self.classes}

    def call_receivers(self, cls: dict) -> set:
        """Имена получателей вызовов методов класса (из фактов разбора) — кто ещё вовлечён."""
        receivers = set()
        for func in cls['methods']:
            for event in func['events']:
                if event['kind'] == 'call' and event.get('recv'):
                    last = re.split(r'[^A-Za-z0-9_]', str(event['recv']))[-1]
                    if last and last not in ('this', 'self'):
                        receivers.add(last)
        return receivers

    def methods_named(self, cls: dict, pattern: str) -> list:
        """Имена методов класса, подходящие под регулярное выражение `pattern`."""
        regex = re.compile(pattern, re.I)
        return [name for name in cls['method_names'] if regex.search(name)]


# --- правила по семействам паттернов; каждое возвращает список кандидатов ----------------------

def _cand(pattern: str, anchor: dict, cues: list, classes: list = (), funcs: list = ()) -> dict:
    """Кандидат в инстансы: паттерн, якорь (имя, файл, строка), подсказки, вовлечённые сущности."""
    return {'pattern': pattern, 'anchor': anchor, 'cues': cues, 'classes': list(classes), 'funcs': list(funcs)}


def _anchor(cls: dict) -> dict:
    """Якорь инстанса — класс: имя, файл, строка объявления."""
    return {'name': cls['name'], 'file': cls['file'], 'line': cls['line']}


def _file_anchor(file: str, line: int, name: str = '') -> dict:
    """Якорь инстанса — точка в файле (для паттернов уровня модуля без единственного класса)."""
    return {'name': name or Path(file).stem, 'file': file, 'line': line}


def _cue(text: str, file: str, line: int, level: str) -> dict:
    """Подсказка: текст, где найдена (file:line) и уровень уверенности strong/medium/weak."""
    return {'text': text, 'file': file, 'line': line, 'level': level}


def _suffix_cue(cls: dict, suffixes: tuple, word: str) -> dict:
    """Именной признак (medium): название класса подходит под паттерн суффиксом."""
    matched = next((suffix for suffix in suffixes if cls['name'].lower().endswith(suffix.lower())), '')
    return _cue(f'название: класс {cls["name"]} — {word} (суффикс «{matched}»)',
                cls['file'], cls['line'], 'medium')


def _method_cue(cls: dict, names: list, word: str) -> dict:
    """Именной признак метода (medium): в классе есть метод с ожидающим именем."""
    return _cue(f'метод {names[0]}() — {word}', cls['file'], cls['line'], 'medium')


def _func_anchor(func: dict) -> dict:
    """Якорь инстанса на модульной функции: имя, файл и строка объявления (функциональный код)."""
    return {'name': func['name'], 'file': func['file'], 'line': func['line']}


def _code_pattern_dict_keys(text: str, line: int) -> list:
    """Ключи словарной константы, объявленной на строке `line` (1-based): однострочный словарь
    разбирается сразу, многострочный — до закрывающей `}` (не дальше 150 строк)."""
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


def _rule_creational(ctx: '_CodePatternCtx') -> list:
    """Создающие: factory_method, abstract_factory, builder, prototype, singleton (+ их диалекты)."""
    found = []
    for cls in ctx.classes.values():
        file, line = cls['file'], cls['line']
        # factory_method: класс *Factory (не *Builder) с методом create*/make*/build*; продукт за
        # интерфейсом или с общим базой — strong, иначе medium.
        creators = ctx.methods_named(cls, r'^(create|make|build|new)[A-Z_(]')
        if (cls['name'].lower().endswith('factory') and not cls['name'].lower().endswith('builder')) or creators:
            cues = []
            if cls['name'].lower().endswith('factory'):
                cues.append(_suffix_cue(cls, ('factory',), 'фабрика создаёт продукты'))
            if creators:
                cues.append(_method_cue(cls, creators, 'метод-фабрика выбирает и возвращает продукт'))
            products = ctx.new_exprs(cls)
            if products:
                shared = len(products) >= 2 and bool(set.intersection(
                    *[set(ctx.classes[product]['parents']) for product in products if product in ctx.classes]))
                if any(product in ctx.interfaces for product in products) or shared:
                    cues.append(_cue(f'создаёт продукты одной иерархии за контрактом: '
                                     f'{", ".join(sorted(products))}', file, line, 'strong'))
                else:
                    cues.append(_cue(f'инстанцирует конкретные продукты: {", ".join(sorted(products))}',
                                     file, line, 'medium'))
            dialect = bool(_CODE_PATTERN_CONTAINER.search(cls['region']))
            config_factory = ctx.config_refs(cls['name'], 'factory')
            if config_factory:
                cues.append(_cue(f'сервис-фабрика в конфиге контейнера: '
                                 f'{config_factory[0]["file"]}:{config_factory[0]["line"]} (factory:)',
                                 file, line, 'strong'))
            found.append(_cand('factory_via_di_container' if (dialect or config_factory) else 'factory_method',
                               _anchor(cls), cues, [cls['name']], cls['method_names']))
        # abstract_factory: ≥2 фабрики одного контракта-имени *Factory или ≥2 метода-фабрики
        # разных семейств за типизированными продуктами.
        implementors = ctx.implementors(cls['name'])
        if len(implementors) >= 2 and 'factory' in cls['name'].lower():
            found.append(_cand('abstract_factory', _anchor(cls),
                               [_cue(f'контракт фабрики с {len(implementors)} реализациями: '
                                     f'{", ".join(sorted(implementors))}', file, line, 'strong')],
                               [cls['name']] + sorted(implementors)))
        elif len(creators) >= 2 and ctx.typed_deps(cls):
            found.append(_cand('abstract_factory', _anchor(cls),
                               [_method_cue(cls, creators, '≥2 метода-фабрики разных семейств продуктов'),
                                _cue(f'продукты за {len(ctx.typed_deps(cls))} интерфейсами: '
                                     f'{", ".join(sorted(ctx.typed_deps(cls)))}', file, line, 'medium')],
                               [cls['name']]))
        # builder: имя *Builder + флюент-сеттеры + терминальный build(); цепочка к *Builder или
        # пошаговая сборка определений (addMethodCall) — сборка без имени класса-строителя.
        fluent = ctx.fluent_returns(cls)
        terminal = ctx.methods_named(cls, r'^(build|make|get_result|getResult|result)$')
        chain = bool(_CODE_PATTERN_BUILDER_CHAIN.search(cls['region'])) and cls['region'].count('->') >= 4
        definition = len(_CODE_PATTERN_DEFINITION.findall(cls['region'])) >= 2
        cues = []
        if cls['name'].lower().endswith('builder'):
            cues.append(_suffix_cue(cls, ('builder',), 'пошаговая сборка продукта'))
        if fluent >= 2:
            cues.append(_cue(f'{fluent} флюент-возврата $this/self — цепочка шагов сборки', file, line, 'medium'))
        if terminal:
            cues.append(_method_cue(cls, terminal, 'терминальный build() материализует продукт'))
        if chain:
            cues.append(_cue('цепочка вызовов к *Builder: сборка идёт шагами, продукт в конце цепочки',
                             file, line, 'medium'))
        if definition:
            cues.append(_cue('пошаговая сборка определений: addMethodCall/addTag/addArgument — '
                             'объект конфигурируется последовательно', file, line, 'medium'))
            if 'findTaggedServiceIds' in cls['region']:
                cues.append(_cue('разметка собранного: найденные по тегу сервисы встраиваются в определение',
                                 file, line, 'medium'))
        if chain and re.search(r'->(build|get|create)\s*\(', cls['region']):
            cues.append(_cue('терминальный вызов цепочки материализует продукт', file, line, 'medium'))
        if cues:
            dialect = (fluent >= 3 and not terminal) or chain
            found.append(_cand('builder_via_fluent_setters' if dialect else 'builder',
                               _anchor(cls), cues, [cls['name']]))
        # prototype: клонирование как способ создания — __clone/clone/copy.
        if _CODE_PATTERN_CLONE.search(cls['region']):
            strong = bool(re.search(r'__clone|__copy__|__deepcopy__', cls['region']))
            found.append(_cand('prototype_via_clone' if strong else 'prototype', _anchor(cls),
                               [_cue('клонирование: __clone/clone/copy — продукт создаётся копией',
                                     file, line, 'strong' if strong else 'medium')], [cls['name']]))
        elif cls['name'].lower().endswith('prototype'):
            found.append(_cand('prototype', _anchor(cls),
                               [_suffix_cue(cls, ('prototype',), 'создание клонированием')], [cls['name']]))
        # singleton: getInstance или static-атрибут _instance; диалект — статическое поле.
        static = re.search(r'(?:private|protected|public)?\s*static\s+(?:\??[A-Z]\w*\s+)?\$?_?instance|'
                           r'_instance\s*=\s*(?:None|null)', cls['region'])
        getter = ctx.methods_named(cls, r'^(get_instance|getInstance|instance|shared|sharedInstance)$')
        if static or getter:
            cues = []
            if static:
                cues.append(_cue('статическое поле _instance — один общий экземпляр', file, line, 'strong'))
            if getter:
                cues.append(_method_cue(cls, getter, 'getInstance отдаёт тот же экземпляр'))
            found.append(_cand('singleton_via_static_instance' if static and not getter else 'singleton',
                               _anchor(cls), cues, [cls['name']]))
    # Singleton уровня модуля: одиночная переменная-синглтон и getter-функция под @lru_cache.
    for path, text in ctx.texts.items():
        match = re.search(r'^(\w+)\s*=\s*([A-Z]\w+)\(\s*\)', text, re.M)
        if match and match.group(2) in ctx.classes and \
                not any(cls['file'] == path for cls in ctx.classes.values()):
            found.append(_cand('singleton', _file_anchor(path, match.start(), match.group(1)),
                               [_cue(f'модульная переменная {match.group(1)} = {match.group(2)}() — '
                                     'единственный экземпляр модуля', path,
                                     text[:match.start()].count('\n') + 1, 'medium')], [match.group(2)]))
        if _CODE_PATTERN_LRU.search(text) and \
                re.search(r'def\s+(get|make|create|shared|instance|default)\w*\s*\(', text):
            found.append(_cand('singleton', _file_anchor(path, 1),
                               [_cue('@lru_cache на getter-функции — кеш одного экземпляра', path, 1, 'medium')],
                               []))
    return found


def _rule_structural(ctx: '_CodePatternCtx') -> list:
    """Структурные: adapter, bridge, composite, decorator, facade, flyweight, proxy (+ диалекты)."""
    found = []
    for cls in ctx.classes.values():
        file, line = cls['file'], cls['line']
        deps = ctx.typed_deps(cls)
        # adapter: обёртка одного интерфейса в другой — имя *Adapter + зависимость и проброс методов.
        if cls['name'].lower().endswith('adapter'):
            cues = [_suffix_cue(cls, ('adapter',), 'адаптирует один интерфейс к другому')]
            if deps:
                cues.append(_cue(f'принимает чужой тип {", ".join(sorted(deps))} и пробует его методы',
                                 file, line, 'medium'))
            if re.search(r'__getattr__|__call\b|__get\b', cls['region']):
                cues.append(_cue('магический проброс (__getattr__/__call) — интерфейс чужого типа',
                                 file, line, 'weak'))
            found.append(_cand('adapter_via_wrappers' if deps else 'adapter', _anchor(cls), cues, [cls['name']]))
        # adapter, диалект сериализатора: класс реализует контракт конвертации и переводит один тип
        # в другой парой методов serialize/deserialize, normalize/denormalize, convert/transform.
        elif any(p.endswith('Interface') for p in cls['parents']):
            conv = ctx.methods_named(cls, r'^(serialize|deserialize|normalize|denormalize|convert|'
                                          r'transform|hydrate|dehydrate)[A-Z]')
            if len(conv) >= 2:
                found.append(_cand('adapter_via_wrappers', _anchor(cls),
                                   [_cue(f'конвертирует представления парой методов: '
                                         f'{", ".join(sorted(conv)[:4])} — один тип в другой', file, line, 'medium'),
                                    _cue(f'реализует контракт {", ".join(sorted(cls["parents"]))} — '
                                         f'порт адаптации к формату/представлению', file, line, 'medium')],
                                   [cls['name']]))
        # bridge: абстракция держит интерфейс-тип с ≥2 реализациями — две независимые иерархии.
        # Интерфейс, который класс сам реализует, — не мост: это декоратор/композитная территория.
        held_iface = [dep for dep in deps if dep in ctx.interfaces and len(ctx.implementors(dep)) >= 2
                      and dep not in cls['parents']]
        if held_iface:
            split = not cls['parents']  # абстракция без предков: реализация наследуется независимо
            found.append(_cand('bridge_via_split' if split else 'bridge', _anchor(cls),
                               [_cue(f'абстракция держит интерфейс {", ".join(sorted(held_iface))} '
                                     f'с ≥2 реализациями — реализация меняется независимо от абстракции',
                                     file, line, 'medium'),
                                _cue('две независимые иерархии: абстракция и реализация не наследуют '
                                     'друг друга', file, line, 'medium')],
                               [cls['name']] + sorted(held_iface)))
        # composite: компонент с add/child-методами и ≥2 реализаций — дерево частей.
        if ctx.methods_named(cls, r'^(add|remove|child|children|getChildren|addChild)$') and \
                len(ctx.implementors(cls['name'])) >= 2:
            tree = cls['name'].lower().endswith(('node', 'tree'))
            found.append(_cand('composite_via_tree_nodes' if tree else 'composite', _anchor(cls),
                               [_cue(f'компонент с add/child и {len(ctx.implementors(cls["name"]))} реализациями — '
                                     'дерево частей и листьев', file, line, 'medium'),
                                _cue('реализации подставляют друг друга через add()/child()', file, line, 'medium')],
                               [cls['name']] + sorted(ctx.implementors(cls['name']))))
        # decorator: тот же интерфейс, что и у обёрнутого, плюс владение им; или конфиг decorator:.
        # Структурно без имени: класс реализует интерфейс I, ещё один класс тоже реализует I и держит
        # обёрнутого — обёртка с тем же контрактом, имя *Decorator не обязательно. Контракт бывает
        # вендорским (вне дерева) — узнаётся по имени `*Interface` и роду из implements.
        contracts = [p for p in cls['parents'] if ctx.contract(p) and ctx.holds(cls, p)]
        wrapped = [p for p in contracts if any(name != cls['name'] and p in other['parents']
                                               for name, other in ctx.classes.items())]
        config_decorator = ctx.config_refs(cls['name'], 'decorator')
        if cls['name'].lower().endswith('decorator') or config_decorator or wrapped or contracts:
            cues = []
            if cls['name'].lower().endswith('decorator'):
                cues.append(_suffix_cue(cls, ('decorator',), 'декорирует поведение, сохраняя интерфейс'))
            if config_decorator:
                cues.append(_cue(f'декорирование в конфиге контейнера: '
                                 f'{config_decorator[0]["file"]}:{config_decorator[0]["line"]} '
                                 f'(decorator:/decorates:)', file, line, 'strong'))
            if wrapped:
                cues.append(_cue(f'реализует тот же интерфейс {", ".join(sorted(wrapped))}, '
                                 f'что и обёрнутый — контракт сохранён', file, line, 'medium'))
                if set(wrapped) & ctx.typed_deps(cls):
                    cues.append(_cue(f'обёрнутый объект — типизированная зависимость: '
                                     f'{", ".join(sorted(wrapped))}', file, line, 'medium'))
            elif contracts:
                cues.append(_cue(f'реализует контракт {", ".join(sorted(contracts))} и держит обёрнутого '
                                 f'того же типа — обёртка наращивает поведение', file, line,
                                 'medium' if contracts[0] in ctx.interfaces or wrapped else 'weak'))
                if set(contracts) & ctx.typed_deps(cls):
                    cues.append(_cue('обёрнутый внедряется конструктором — поведение наращивается слоями',
                                     file, line, 'medium'))
            if re.search(r'decorator\s*:', cls['region']) or 'functools.wraps' in cls['region']:
                cues.append(_cue('декорирование: конфиг decorator: или обёртка функции с @wraps', file, line,
                                 'medium'))
            if cues:
                config = any('decorator:' in cue['text'] or 'wraps' in cue['text']
                             or 'конфиге контейнера' in cue['text'] for cue in cues)
                found.append(_cand('decorator_via_decoration' if config else 'decorator', _anchor(cls), cues,
                                   [cls['name']] + sorted(wrapped or contracts)))
        # facade: имя *Facade + ≥2 колорборатора; тонкие делегирующие методы — диалект.
        if cls['name'].lower().endswith('facade'):
            thin = len(cls['methods']) >= 2 and all(
                sum(event['kind'] == 'call' for event in func['events']) <= 2 for func in cls['methods'])
            cues = [_suffix_cue(cls, ('facade',), 'единая упрощённая точка доступа к подсистеме')]
            if len(deps) >= 2:
                cues.append(_cue(f'фасад объединяет ≥2 колорборатора: {", ".join(sorted(deps))}', file, line,
                                 'medium'))
            if thin:
                cues.append(_cue('методы тонкие: делегируют вызовы без своей логики', file, line, 'weak'))
            if cues:
                found.append(_cand('facade_via_thin_delegation' if thin and len(deps) >= 2 else 'facade',
                                   _anchor(cls), cues, [cls['name']]))
        # flyweight: кеш общих экземпляров по ключу или @lru_cache на конструкторе.
        if _CODE_PATTERN_LRU.search(cls['region']) or \
                re.search(r'(?:static\s+)?\w*cache\w*\s*(?:=\s*(?:\[\]|\{\})|:\s*(?:dict|array)\s*=\s*(?:\{\}|\[\]))',
                          cls['region']):
            keyed = bool(re.search(r'\[\s*\$\w+\s*\]|\w+\[\w+\]\s*=|\.\w+\s*\]\s*=', cls['region']))
            cues = [_cue('кеш общих экземпляров: повторный ключ — тот же объект', file, line, 'medium')]
            if keyed:
                cues.append(_cue('интернирование по ключу: экземпляры переиспользуются контекстами',
                                 file, line, 'medium'))
            found.append(_cand('flyweight_via_shared_cache' if _CODE_PATTERN_LRU.search(cls['region'])
                               else 'flyweight', _anchor(cls), cues, [cls['name']]))
        # proxy: посредник с целью: имя *Proxy, либо ленивая инициализация, либо магический проброс.
        lazy = bool(re.search(r'\b(?:None|null)\b.*\?\?=|if\s*\(\s*!\s*\$this->\w+\s*\)\s*'
                              r'\{?\s*\$this->\w+\s*=\s*new|\bif\s+self\.\w+\s+is\s+None', cls['region']))
        magic = bool(re.search(r'__getattr__|__call\b|__get\b', cls['region']))
        if cls['name'].lower().endswith('proxy') or (deps and (lazy or magic)):
            cues = []
            if cls['name'].lower().endswith('proxy'):
                cues.append(_suffix_cue(cls, ('proxy',), 'посредник управляет доступом к цели'))
            if deps:
                cues.append(_cue(f'держит цель {", ".join(sorted(deps))} и пробует её методы', file, line, 'medium'))
            if lazy:
                cues.append(_cue('ленивая инициализация: цель создаётся при первом обращении', file, line, 'weak'))
            if cues:
                found.append(_cand('proxy_via_lazy_wrapper' if lazy else 'proxy', _anchor(cls), cues,
                                   [cls['name']]))
    return found


def _rule_behavioral(ctx: '_CodePatternCtx') -> list:
    """Поведенческие: chain_of_responsibility, command, interpreter, iterator, mediator, memento,
    observer, state, strategy, template_method, visitor (+ их диалекты)."""
    found = []
    for cls in ctx.classes.values():
        file, line = cls['file'], cls['line']
        handlers = ctx.methods_named(cls, r'^(handle|process|execute|run)$')
        # chain_of_responsibility: обработчик с handle() и ссылкой на следующий; middleware-стиль —
        # диалект cor_via_middleware_stack.
        nexts = bool(_CODE_PATTERN_NEXT.search(cls['region']))
        if handlers and nexts:
            middleware = bool(re.search(r'function\s+handle\s*\([^)]*\$\w+\s*,\s*\$\w+|'
                                        r'def\s+handle\s*\(\s*self\s*,[^)]*,\s*next', cls['region']))
            cues = [_method_cue(cls, handlers, 'обработчик принимает запрос и отвечает сам или передаёт дальше')]
            if nexts:
                cues.append(_cue('ссылка на следующий обработчик и вызов $next — цепочка', file, line, 'strong'))
            if cls['name'].lower().endswith(('handler', 'middleware')):
                cues.append(_suffix_cue(cls, ('handler', 'middleware'), 'звено цепочки обработчиков'))
            found.append(_cand('cor_via_middleware_stack' if middleware else 'chain_of_responsibility',
                               _anchor(cls), cues, [cls['name']]))
        elif handlers and cls['name'].lower().endswith(('handler', 'middleware')):
            found.append(_cand('command_via_handlers' if handlers[0].lower() in ('execute', 'run', 'handle')
                               else 'chain_of_responsibility', _anchor(cls),
                               [_method_cue(cls, handlers, 'обработчик команд/цепочки')], [cls['name']]))
        # chain_of_responsibility, стековые диалекты: конфигуратор звена (swarrot-стек) — этап
        # конвейера, собираемый из конфигурации; компайл-пасс — звено конвейера сборки контейнера.
        if cls['name'].lower().endswith('configurator') or any('ConfiguratorInterface' in p
                                                               for p in cls['parents']):
            found.append(_cand('cor_via_middleware_stack', _anchor(cls),
                               [_cue('конфигуратор звена стека: собирает этап конвейера обработчиков — '
                                     'слои задаёт конфигурация', file, line, 'strong')], [cls['name']]))
        elif 'CompilerPass' in cls['name'] or any('CompilerPassInterface' in p for p in cls['parents']):
            cues = [_cue('проход сборки контейнера: компайл-пасс — этап конвейера, идёт по определениям '
                         'в порядке приоритета', file, line, 'medium')]
            if ctx.methods_named(cls, r'^process$'):
                cues.append(_cue('process() переписывает граф сервисов — результат этапа достается '
                                 'следующим проходам', file, line, 'medium'))
            found.append(_cand('chain_of_responsibility', _anchor(cls), cues, [cls['name']]))
        elif handlers and not nexts and any(p.endswith('Interface') and len(ctx.implementors(p)) >= 2
                                            for p in cls['parents']):
            # ≥2 обработчиков одного контракта (ProcessorInterface/MiddlewareInterface) — цепочка без
            # прямых ссылок: звенья собираются в стек контейнером. Инстанс — по первому звену.
            peer = next(p for p in cls['parents'] if p.endswith('Interface')
                        and len(ctx.implementors(p)) >= 2)
            peers = sorted(ctx.implementors(peer))
            if cls['name'] == peers[0]:
                psr = 'RequestHandlerInterface' in cls['region']
                cues = [_method_cue(cls, handlers, 'обработчик принимает сообщение и сам решает, '
                                                   'обработать или передать дальше'),
                        _cue(f'≥2 обработчиков одного контракта {peer} — звенья одной очереди: '
                             f'{", ".join(peers[:5])}', file, line, 'medium')]
                if psr:
                    cues.append(_cue('подпись PSR-15 с RequestHandlerInterface — явный стек middleware',
                                     file, line, 'strong'))
                found.append(_cand('cor_via_middleware_stack' if psr else 'chain_of_responsibility',
                                   _anchor(cls), cues, peers))
        # command: execute()/run() + имя *Command или диспетчеризация команды.
        if ctx.methods_named(cls, r'^(execute|run|handle)$') and \
                (cls['name'].lower().endswith('command') or _CODE_PATTERN_DISPATCH.search(cls['region'])):
            cues = [_cue('команда: execute()/run() инкапсулирует действие как объект', file, line, 'medium')]
            if cls['name'].lower().endswith('command'):
                cues.append(_suffix_cue(cls, ('command',), 'инкапсулированное действие'))
            if _CODE_PATTERN_DISPATCH.search(cls['region']):
                cues.append(_cue('команду диспетчеризуют (dispatch) — отдельный отправитель', file, line, 'strong'))
            found.append(_cand('command_via_handlers' if cls['name'].lower().endswith('handler')
                               else 'command', _anchor(cls), cues, [cls['name']]))
        # command, диалект мессенджера: издатель отправляет действие объектом-сообщением —
        # publish()/dispatch() вместо execute(), параметры у самого сообщения.
        senders = ctx.methods_named(cls, r'^(publish|dispatch|sendMessage|notify|handleMessage)$')
        if senders and not ctx.methods_named(cls, r'^(execute|run|handle)$') and \
                (cls['name'].lower().endswith(('publisher', 'bus')) or
                 re.search(r'->\w*(publish|dispatch|send)\s*\(', cls['region'])):
            message = bool(re.search(r'\w*Message\w*\s+\$\w+|MessageInterface\b', cls['region']))
            cues = [_cue(f'действие отправляется методом {senders[0]}() — инкапсулировано объектом '
                         f'(команда)', file, line, 'medium')]
            if message:
                cues.append(_cue('сообщение несёт свои параметры — объект-команда, а не вызов на месте',
                                 file, line, 'medium'))
            else:
                cues.append(_cue('отправитель отделён от исполнителя', file, line, 'weak'))
            found.append(_cand('command', _anchor(cls), cues, [cls['name']]))
        # interpreter: грамматика — классы узлов с interpret/evaluate и диспетч по типам.
        nodes = ctx.methods_named(cls, r'^(interpret|evaluate|eval|parse)$')
        siblings = [name for name, other in ctx.classes.items()
                    if name != cls['name'] and ctx.methods_named(other, r'^(interpret|evaluate|eval|parse)$')]
        if nodes and (siblings or re.search(r'isinstance\(|switch\s*\(|match\s*\(', cls['region'])):
            tree = bool(ctx.methods_named(cls, r'^(add|child|children|left|right)$'))
            found.append(_cand('interpreter_via_expression_trees' if tree else 'interpreter', _anchor(cls),
                               [_method_cue(cls, nodes, 'узел грамматики: интерпретирует или вычисляет себя'),
                                _cue(f'родственные узлы: {", ".join(sorted(siblings[:4])) or "диспетч по типам"}',
                                     file, line, 'medium')],
                               [cls['name']] + sorted(siblings[:4])))
        # iterator: собственный курсор — Iterator/IteratorAggregate/__iter__+__next__.
        if _CODE_PATTERN_ITER.search(cls['region']) or cls['name'].lower().endswith('iterator'):
            explicit = bool(re.search(r'IteratorAggregate|implements\s+Iterator\b', cls['region']))
            found.append(_cand('iterator', _anchor(cls),
                               [_cue('собственный курсор перебора: __iter__/__next__ или Iterator',
                                     file, line, 'strong' if explicit else 'medium')], [cls['name']]))
        # mediator: координатор с ≥2 коллегами, которых сам и дёргает.
        if cls['name'].lower().endswith(('mediator', 'coordinator')) or \
                (len(ctx.typed_deps(cls)) >= 2 and len(ctx.call_receivers(cls)) >= 2 and
                 ctx.methods_named(cls, r'^(coordinate|mediate|orchestrate)$')):
            bus = bool(_CODE_PATTERN_DISPATCH.search(cls['region']) and
                       _CODE_PATTERN_SUBSCRIBE.search(cls['region']))
            found.append(_cand('mediator_via_bus' if bus else 'mediator', _anchor(cls),
                               [_cue(f'координатор: держит и вызывает ≥2 колорборатора — '
                                     f'{", ".join(sorted(ctx.typed_deps(cls) | ctx.call_receivers(cls)))[:80]}',
                                     file, line, 'medium')], [cls['name']]))
        # memento: снимок состояния — getState/setState или snapshot/restore.
        if ctx.methods_named(cls, r'^(get_state|getState|set_state|setState|snapshot|restore|save_state)$') or \
                cls['name'].lower().endswith(('memento', 'snapshot')):
            pair = bool(ctx.methods_named(cls, r'^(get_state|getState|snapshot)$')) and \
                bool(ctx.methods_named(cls, r'^(set_state|setState|restore|load_state)$'))
            snapshot = cls['name'].lower().endswith(('memento', 'snapshot'))
            found.append(_cand('memento_via_snapshots' if snapshot and pair else 'memento', _anchor(cls),
                               [_cue('снимок состояния: getState/setState или snapshot/restore', file, line,
                                     'medium' if pair else 'weak')], [cls['name']]))
        # observer: подписка и оповещение — #[AsEventListener], subscribe/notify/emit, *Listener.
        listener = bool(_CODE_PATTERN_LISTENER.search(cls['region'])) or \
            cls['name'].lower().endswith(('listener', 'observer', 'subscriber'))
        subscribe = bool(_CODE_PATTERN_SUBSCRIBE.search(cls['region'])) or \
            bool(ctx.methods_named(cls, r'^(subscribe|unsubscribe|addEventListener)$'))
        notify = bool(ctx.methods_named(cls, r'^(notify|emit|publish)$')) or \
            bool(_CODE_PATTERN_DISPATCH.search(cls['region']))
        if listener or subscribe or notify:
            cues = []
            if listener:
                cues.append(_cue('слушатель: #[AsEventListener] / *Listener — реакция на событие',
                                 file, line, 'strong' if _CODE_PATTERN_LISTENER.search(cls['region']) else 'medium'))
            if subscribe:
                cues.append(_cue('подписка: subscribe/addEventListener — слушатели регистрируются',
                                 file, line, 'medium'))
            if notify:
                cues.append(_cue('оповещение: notify/emit/publish — событие уходит всем подписчикам',
                                 file, line, 'medium'))
            found.append(_cand('observer_via_listeners' if listener else 'observer', _anchor(cls), cues,
                               [cls['name']]))
        # state: состояние с переходами — *State + setState/transition или enum-состояния.
        states = ctx.methods_named(cls, r'^(set_state|setState|transition|changeState)$')
        if cls['name'].lower().endswith('state') or states:
            enum = bool(re.search(r'enum\s+\w+\s*[:{]|case\s+\w+\s*=', cls['region'])) and \
                bool(ctx.methods_named(cls, r'^(transition|next|allow|can)$'))
            found.append(_cand('state_via_enum_transitions' if enum else 'state', _anchor(cls),
                               [_cue('состояние с переходами: setState/transition или enum-исходы',
                                     file, line, 'medium')], [cls['name']]))
        # strategy: интерфейс + ≥2 реализаций + контекст, который его держит; теги — диалект.
        # Класс, сам реализующий держимый интерфейс, — декоратор, не стратегия.
        deps = ctx.typed_deps(cls)
        # Контракт может быть вендорским (не объявлен в дереве): значимы ≥2 взаимозаменяемые
        # реализации и контекст, который держит контракт типизированной зависимостью.
        held = [dep for dep in deps if len(ctx.implementors(dep)) >= 2 and dep not in cls['parents']]
        auth = cls['name'].lower().endswith(('voter', 'authenticator', 'guard', 'checker'))
        keyed = 'findTaggedServiceIds' in cls['region'] and \
            bool(re.search(r'\$attributes\[|attributes\[|ATTRIBUTE_', cls['region']))
        if held or (cls['name'].lower().endswith('strategy') and cls['parents']) or auth or keyed:
            tagged = bool(_CODE_PATTERN_TAGGED.search(cls['region'])) and (held or keyed)
            cues = []
            if held:
                level = 'strong' if all(ctx.contract(dep) for dep in held) else 'medium'
                cues.append(_cue(f'контекст держит стратегию {", ".join(sorted(held))} '
                                 f'(≥2 взаимозаменяемых реализации)', file, line, level))
                if any(re.search(rf'function\s+__construct\([^)]*\b{re.escape(dep)}\b|'
                                 rf'def\s+__init__\([^)]*:\s*{re.escape(dep)}\b', cls['region'])
                       for dep in held):
                    cues.append(_cue('стратегия внедряется конструктором — алгоритм меняется на входе',
                                     file, line, 'medium'))
            elif keyed:
                cues.append(_cue('размеченные сервисы индексируются ключом из тега — выбор стратегии '
                                 'готовится на этапе сборки контейнера', file, line, 'medium'))
            elif auth:
                cues.append(_cue('стратегия доступа: взаимозаменяемые реализации фреймворкового '
                                 'контракта (voter/authenticator)', file, line, 'medium'))
                peers = [p for p in cls['parents'] if ctx.contract(p) and len(ctx.implementors(p)) >= 2]
                cues.append(_cue('фреймворк перебирает реализации контракта до первой подходящей — '
                                 'алгоритм выбирается на ходу', file, line, 'medium' if peers else 'weak'))
            else:
                cues.append(_suffix_cue(cls, ('strategy',), 'взаимозаменяемый алгоритм'))
            if tagged:
                cues.append(_cue('помеченные сервисы (tagged services) — стратегии регистрируются тегом',
                                 file, line, 'strong'))
            found.append(_cand('strategy_via_tagged_services' if tagged else 'strategy', _anchor(cls), cues,
                               [cls['name']] + sorted(held)))
        # template_method: абстрактная база с абстрактными хуками и методом-шаблоном.
        if _CODE_PATTERN_ABSTRACT.search(cls['region']):
            abstracts = len(_CODE_PATTERN_ABSTRACT.findall(cls['region']))
            concrete = len(cls['methods']) - abstracts
            if abstracts >= 2 and concrete >= 1:
                found.append(_cand('template_method_via_abstract_base', _anchor(cls),
                                   [_cue(f'абстрактная база: {abstracts} абстрактных хука + '
                                         f'{concrete} конкретный метод-шаблон', file, line, 'medium'),
                                    _cue('наследчики заполняют хуки, не меняя порядок шагов', file, line, 'medium')],
                                   [cls['name']] + sorted(ctx.implementors(cls['name']))))
            elif abstracts >= 1 and concrete >= 1:
                found.append(_cand('template_method', _anchor(cls),
                                   [_cue(f'абстрактный хук + {concrete} конкретный метод-шаблон — '
                                         'порядок шагов фиксирует база', file, line, 'medium'),
                                    _cue('наследники заполняют хуки, не меняя порядок шагов', file, line, 'medium')],
                                   [cls['name']] + sorted(ctx.implementors(cls['name']))))
        elif _CODE_PATTERN_PARENT_CALL.search(cls['region']) and cls['parents']:
            in_tree = [parent for parent in cls['parents'] if parent in ctx.classes]
            found.append(_cand('template_method', _anchor(cls),
                               [_cue('переопределение сохраняет скелет: вызов parent::() внутри шага — '
                                     'порядок задаёт база', file, line, 'medium'),
                                _cue('базовый класс в этом же коде: шаги переиспользуются без переписывания',
                                     file, line, 'medium' if in_tree else 'weak')],
                               [cls['name']] + sorted(in_tree)))
        # visitor: accept() на элементах + visit_* на посетителе (двойная диспетчеризация).
        accepts = ctx.methods_named(cls, r'^accept$')
        visits = ctx.methods_named(cls, r'^(visit|visit_)[A-Z_]')
        if accepts or visits:
            double = bool(accepts) and bool(visits)
            found.append(_cand('visitor_via_double_dispatch' if double else 'visitor', _anchor(cls),
                               [_cue(f'посетитель: {"accept() + " if accepts else ""}'
                                     f'{", ".join(visits[:3]) or "visit_*"} — операция над типами без их правки',
                                     file, line, 'strong' if double else 'medium')], [cls['name']]))
    # Iterator уровня модуля: генераторы как источник данных (диалект iterator_via_generators).
    for path, text in ctx.texts.items():
        for match in re.finditer(r'def\s+(\w+)\s*\([^)]*\)\s*(?:->\s*[\w\[\]]+\s*)?:', text):
            tail = text[match.end():]
            body = tail[:tail.find('\ndef ') if '\ndef ' in tail else len(tail)]
            if body.count('yield') >= 2 and not any(cls['file'] == path for cls in ctx.classes.values()):
                found.append(_cand('iterator_via_generators', _file_anchor(path, match.start(), match.group(1)),
                                   [_cue(f'генератор {match.group(1)}(): ≥2 yield — ленивый курсор перебора',
                                         path, text[:match.start()].count('\n') + 1, 'medium'),
                                    _cue('источник данных зовётся из ≥1 места — перебор скрыт за курсором',
                                         path, text[:match.start()].count('\n') + 1, 'weak')], [match.group(1)]))
    return found


def _rule_architectural(ctx: '_CodePatternCtx') -> list:
    """Каркасные роли: repository, service_layer, data_mapper, active_record, unit_of_work,
    registry, front_controller, mvc, dependency_injection, specification, pipeline_middleware,
    event_dispatcher."""
    found = []
    controllers = []
    for cls in ctx.classes.values():
        file, line = cls['file'], cls['line']
        deps = ctx.typed_deps(cls)
        # repository: имя *Repository + ≥3 CRUD-глагола или ORM-база репозитория.
        if cls['name'].lower().endswith('repository'):
            crud = ctx.methods_named(cls, r'^(find|get|all|save|delete|create|update|remove|add|persist|flush)'
                                          r'[A-Za-z_]*$')
            orm = any(parent in ('ServiceEntityRepository', 'Repository', 'EntityRepository', 'BaseRepository')
                      for parent in cls['parents'])
            if orm or len(crud) >= 3:
                cues = [_suffix_cue(cls, ('repository',), 'репозиторий: хранилище сущностей и его API')]
                if len(crud) >= 3:
                    cues.append(_cue(f'CRUD-набор: {", ".join(crud[:5])} — скрытое хранилище за доменными именами',
                                     file, line, 'medium'))
                if orm:
                    cues.append(_cue(f'ORM-база репозитория ({", ".join(cls["parents"])}) — фреймворковый контракт',
                                     file, line, 'strong'))
                found.append(_cand('repository', _anchor(cls), cues, [cls['name']]))
        # service_layer: имя *Service + ≥2 внедрённых колорборатора; ≥3 получателя вызовов — strong.
        if cls['name'].lower().endswith('service'):
            cues = [_suffix_cue(cls, ('service',), 'сервисный слой: бизнес-логика поверх репозиториев')]
            if len(deps) >= 2:
                cues.append(_cue(f'оркестрирует ≥2 колорборатора: {", ".join(sorted(deps))}', file, line, 'medium'))
            if len(ctx.call_receivers(cls)) >= 3:
                cues.append(_cue('координирует ≥3 зависимых объекта — тонкий сценарий использования',
                                 file, line, 'strong'))
            found.append(_cand('service_layer', _anchor(cls), cues, [cls['name']]))
        # data_mapper: имя *Mapper + парные преобразования from_*/to_* или методы маппинга.
        mappers = ctx.methods_named(cls, r'^(map|mapRow|from_array|fromArray|to_array|toArray|'
                                         r'serialize[A-Z]\w*|deserialize[A-Z]\w*)$')
        if cls['name'].lower().endswith('mapper') or mappers:
            pair = bool(ctx.methods_named(cls, r'^(from|map|deserialize)[A-Z_]')) and \
                bool(ctx.methods_named(cls, r'^(to|map|serialize)[A-Z_]'))
            cues = []
            if cls['name'].lower().endswith('mapper'):
                cues.append(_suffix_cue(cls, ('mapper',), 'преобразует хранилище в домен и обратно'))
            if pair:
                both = ctx.methods_named(cls, r'^(from|to|map|serialize|deserialize)[A-Z_]')
                cues.append(_cue(f'парные преобразования: {", ".join(both[:4])} — в одну сторону и обратно',
                                 file, line, 'medium'))
            elif mappers:
                cues.append(_cue('методы маппинга строк/массивов в сущности', file, line, 'medium'))
            if cues:
                found.append(_cand('data_mapper', _anchor(cls), cues, [cls['name']]))
        # active_record: ORM-база на модели или имя *Model/*Entity с сохранением на самой модели.
        orm = any(parent in ('Model', 'Eloquent', 'Entity', 'BaseModel', 'DbModel', 'ModelBase')
                  for parent in cls['parents'])
        model_named = cls['name'].lower().endswith(('model', 'entity')) and \
            bool(ctx.methods_named(cls, r'^(save|delete|persist)$'))
        if orm or model_named:
            found.append(_cand('active_record', _anchor(cls),
                               [_cue('ORM-база на модели: сущность хранит себя сама', file, line,
                                     'strong' if orm else 'medium'),
                                _cue('save()/delete() на самой модели — без отдельного репозитория', file, line,
                                     'medium')], [cls['name']]))
        # unit_of_work: batch-коммит — commit/flush + регистрация изменений или контекстный менеджер.
        if ctx.methods_named(cls, r'^(commit|flush|begin|transaction)$') and \
                (ctx.methods_named(cls, r'^(register|track|registerNew|registerDirty|markDirty|batch)[A-Za-z_]*$')
                 or _CODE_PATTERN_CONTEXT_MGR.search(cls['region'])):
            found.append(_cand('unit_of_work', _anchor(cls),
                               [_cue('единичная работа: commit/flush атомарно фиксирует пачку изменений',
                                     file, line, 'medium'),
                                _cue('регистрация изменений или контекстный менеджер with — граница работы',
                                     file, line, 'medium')], [cls['name']]))
        # registry: реестр по ключу — ≥2 метода register/get/has + хранилище по имени.
        registry_methods = ctx.methods_named(cls, r'^(register|get|has|find|all|add)$')
        if len(registry_methods) >= 2 and \
                re.search(r'(?:static\s+)?\$\w+\s*=\s*(?:\[\]|\{\})|self\._?\w+\s*=\s*(?:\{\}|\[\])|'
                          r'\w+\s*=\s*\{\s*\}', cls['region']):
            found.append(_cand('registry', _anchor(cls),
                               [_cue('реестр по ключу: register/get/has — поиск имени в таблице', file, line,
                                     'medium'),
                                _cue('хранилище сущностей по имени (dict/array) — каталог, а не вычисление',
                                     file, line, 'medium')], [cls['name']]))
        elif _CODE_PATTERN_LOCATOR.search(cls['region']):
            # Сервис-локатор: размеченные сервисы собираются по тегу и встраиваются в реестр по ключу
            # (findTaggedServiceIds + addMethodCall/addTag/register*) — реестр ведёт контейнер.
            assembly = bool(re.search(r'addMethodCall|->addTag\(|register\w+\(|addService|setService',
                                      cls['region']))
            found.append(_cand('registry', _anchor(cls),
                               [_cue('сервис-локатор: сервисы собираются по тегу/разметке '
                                     '(findTaggedServiceIds/ServiceLocator/register*)', file, line, 'medium'),
                                _cue('найденное встраивается по ключу (addMethodCall/addTag/register) — '
                                     'каталог, а не вычисление', file, line, 'medium' if assembly else 'weak')],
                               [cls['name']]))
        # specification: имя *Specification + булев предикат; комбинация and/or — усиление.
        if cls['name'].lower().endswith('specification') or \
                ctx.methods_named(cls, r'^(isSatisfiedBy|is_satisfied_by|matches|isMet|is_met|satisfiedBy)$'):
            combine = ctx.methods_named(cls, r'^(and|or|not|and_|or_|not_)$')
            cues = [_cue('спецификация: булев предикат над кандидатом — отбор по правилам', file, line, 'medium')]
            if combine:
                cues.append(_cue(f'комбинация {", ".join(combine[:3])} — спецификации складываются',
                                 file, line, 'medium'))
            else:
                cues.append(_cue('предикат переиспользуется в разных отборах', file, line, 'weak'))
            found.append(_cand('specification', _anchor(cls), cues, [cls['name']]))
        if cls['name'].lower().endswith('controller'):
            controllers.append(cls)
    # front_controller: единая точка входа (Kernel/Application или dispatch-метод) + ≥2 контроллера.
    for cls in ctx.classes.values():
        entry = cls['name'].lower().endswith(('kernel', 'application', 'app')) or \
            bool(ctx.methods_named(cls, r'^(dispatch|boot)$'))
        if entry and not cls['name'].lower().endswith(('controller', 'middleware')):
            cues = [_cue('единая точка входа: handle/dispatch принимает всё наружу', cls['file'], cls['line'],
                         'medium')]
            if len(controllers) >= 2:
                cues.append(_cue(f'маршрутизация к ≥2 контроллерам: '
                                 f'{", ".join(item["name"] for item in controllers[:3])} — фронт-контроллер',
                                 cls['file'], cls['line'], 'medium'))
            else:
                cues.append(_cue('маршрутизация по имени запроса — фронт-контроллер', cls['file'], cls['line'],
                                 'weak'))
            found.append(_cand('front_controller', _anchor(cls), cues, [cls['name']]))
            break
    # mvc: ≥1 контроллер + модели с сохранением/валидацией.
    if controllers:
        first = controllers[0]
        models = [name for name, other in ctx.classes.items()
                  if name != first['name'] and ctx.methods_named(other, r'^(save|validate|to_array|'
                                                                        r'toArray|fields|attributes)$')]
        found.append(_cand('mvc', _anchor(first),
                           [_cue(f'контроллеры: {", ".join(item["name"] for item in controllers[:4])} — '
                                 'приём запроса и выбор представления', first['file'], first['line'], 'medium'),
                            _cue(f'модели: {", ".join(sorted(models[:4])) or "домен без контроллеров"} — '
                                 'данные и правила отдельно от views', first['file'], first['line'], 'medium')],
                           [first['name']] + sorted(models[:4])))
    # dependency_injection: конструктор типизирует ≥2 зависимости + маркеры контейнера.
    rich = [cls for cls in ctx.classes.values() if len(ctx.typed_deps(cls)) >= 2]
    if rich:
        best = max(rich, key=lambda cls: len(ctx.typed_deps(cls)))
        container = any(_CODE_PATTERN_CONTAINER.search(cls['region']) for cls in ctx.classes.values()) \
            or ctx.has_container_config()
        found.append(_cand('dependency_injection', _anchor(best),
                           [_cue(f'внедрение зависимостей: конструктор типизирует ≥2 зависимости — '
                                 f'{", ".join(sorted(ctx.typed_deps(best)))}', best['file'], best['line'],
                                 'medium'),
                            _cue('маркеры контейнера: autowire:/factory:/decorator:, #[Autoconfigure] '
                                 'или конфиг services.yaml рядом', best['file'], best['line'],
                                 'medium' if container else 'weak')],
                           [best['name']]))
    # pipeline_middleware: ≥2 middleware с handle/process/call; передача дальше — strong.
    middlewares = [cls for cls in ctx.classes.values()
                   if cls['name'].lower().endswith('middleware') and
                   ctx.methods_named(cls, r'^(handle|process|call)$')]
    if len(middlewares) >= 2:
        chained = any(_CODE_PATTERN_NEXT.search(cls['region']) for cls in middlewares)
        found.append(_cand('pipeline_middleware', _anchor(middlewares[0]),
                           [_cue(f'конвейер middleware: '
                                 f'{", ".join(item["name"] for item in middlewares[:4])} — обработчики по цепочке',
                                 middlewares[0]['file'], middlewares[0]['line'], 'medium'),
                            _cue('передача дальше: $next/call_next — стек обрастает слоями',
                                 middlewares[0]['file'], middlewares[0]['line'],
                                 'strong' if chained else 'medium')],
                           [cls['name'] for cls in middlewares]))
    # event_dispatcher: диспетчер событий + ≥2 подписчика.
    for cls in ctx.classes.values():
        if ctx.methods_named(cls, r'^(dispatch|emit|publish|fire)$') and \
                len([name for name, other in ctx.classes.items()
                     if _CODE_PATTERN_SUBSCRIBE.search(other['region']) or
                     other['name'].lower().endswith(('listener', 'observer', 'subscriber'))]) >= 2:
            found.append(_cand('event_dispatcher', _anchor(cls),
                               [_cue('диспетчер событий: dispatch/emit рассылает подписчикам', cls['file'],
                                     cls['line'], 'medium'),
                                _cue('≥2 подписчика/слушателя — событие развязывает отправителя и реакцию',
                                     cls['file'], cls['line'], 'medium')], [cls['name']]))
            break
    return found


def _rule_functional(ctx: '_CodePatternCtx') -> list:
    """Каркас функционального кода без классов: front_controller, service_layer, registry.

    Модуль-инструмент почти всегда повторяет три роли: единая точка входа `main()` с CLI-разбором
    (front_controller), набор публичных сервисных функций за одним модулем (service_layer) и
    словарная константа-каталог `NAME = {…}` с ключами-тегами (registry). Якорь — функция или
    строка константы, списки `classes` пусты: якорем сценария служит имя модуля (см. код-паттерн-модель).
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
        # front_controller: CLI-вход модуля — функция main() или guard __main__ + разбор аргументов.
        mains = [func for func in pub if func['name'] == 'main']
        guard = re.search(r'__name__\s*==\s*[\'"]__main__', text)
        has_cli = bool(re.search(r'argparse|ArgumentParser', text))
        if (mains or guard) and (has_cli or guard):
            entry = mains[0] if mains else pub[0]
            cues = []
            if mains:
                cues.append(_cue('def main() — единая точка входа модуля, собирает аргументы и запускает сценарий',
                                 file, entry['line'], 'medium'))
            if guard:
                guard_line = text.count('\n', 0, guard.start()) + 1
                cues.append(_cue('__main__ — модуль — CLI-вход, запускается как скрипт', file, guard_line, 'medium'))
            if has_cli:
                cues.append(_cue('argparse — разбор аргументов и подкоманд CLI', file, entry['line'], 'medium'))
            found.append(_cand('front_controller', _func_anchor(entry), cues, [], [entry['name']]))
        # service_layer: ≥4 публичных функции, ≥3 из них возвращают данные (dict/list/tuple).
        if len(pub) >= 4:
            data_ops = [func for func in pub if func['returns'] in ('dict', 'list', 'tuple')]
            stem = Path(file).stem
            cues = [_cue(f'модуль {stem}: {len(pub)} публичных функций — сервисный слой за одним модулем',
                         file, pub[0]['line'], 'medium')]
            if len(data_ops) >= 3:
                cues.append(_cue(f'{len(data_ops)} операций возвращают данные (dict/list/tuple) — сервисные '
                                 f'операции над данными', file, pub[0]['line'], 'medium'))
            found.append(_cand('service_layer', _func_anchor(pub[0]), cues, [],
                               [func['name'] for func in pub[:5]]))
        # registry: словарная константа-каталог ≥3 ключей, ≥3 из них — короткие теги.
        for match in _CODE_PATTERN_DICT_CONST.finditer(text):
            line = text.count('\n', 0, match.start()) + 1
            keys = _code_pattern_dict_keys(text, line)
            if len(keys) >= 3:
                tags = [key for key in keys if key[:1].islower()]
                cues = [_cue(f'константа {match.group(1)} — каталог из {len(keys)} ключей', file, line, 'medium')]
                if len(tags) >= 3:
                    cues.append(_cue(f'ключи-теги {", ".join(tags[:5])} — реестр сущностей по имени',
                                     file, line, 'medium'))
                found.append(_cand('registry', _file_anchor(file, line, match.group(1)), cues, [], []))
    return found


# Порядок прогона правил: создающие → структурные → поведенческие → каркасные → функциональные.
CODE_PATTERN_DETECT_RULES = (_rule_creational, _rule_structural, _rule_behavioral, _rule_architectural,
                             _rule_functional)
