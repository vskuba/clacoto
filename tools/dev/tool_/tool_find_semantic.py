"""Смысловой добор `tool_find` — блок «по смыслу:» поверх лексической выдачи.

Лексический поиск сводит слова обрывками, а человек часто называет задачу словами,
коих в описи нет: «забрать картинку с телефона» не найдёт `adb_capture`, если в его
докстринге написано «снимок экрана». Блок дописывает после лексической выдачи до
`TOOL_FIND_SEMANTIC_TOP` находок, которых она не показала: у каждой записи описи —
первая строка докстринга и каждая фраза «Ищут словами:» — свой вектор-эмбеддинг
(bge-m3, int8 ONNX, CPU, 1024 измерения), а находка функции выбирается максимумом
косинусной близости её юнитов к запросу.

⚠ Блок — добавка, а не переранжирование (решение Хозяина, замер прототипа
07.12.2026): смешение рангов эмбеддингов с лексическими роняло замер (Clacoto
23/25, Acme 7/17), а дописанный блок после лексической выдачи оставил оба зелёными
и поднял видимость верных ответов на dev-множестве с 62% до 72% (Clacoto) и с 76%
до 94% (Acme).

Добор зван лениво: индекс и кодировщик стоят процессу около двух секунд, поэтому при
уверенной лексической выдаче (`tool_find.tool_find_semantic_needed`: находок не меньше
`TOOL_FIND_SEMANTIC_HITS` и лучшее покрытие не ниже `TOOL_FIND_WEAK`) он не зовётся вовсе
— вместо блока печатается одна строка «по смыслу — `--sem`». Явно позвать его заставляет
флаг `--sem` (как и `--all`).

Мягко: нет onnxruntime/tokenizers, нет модели в `~/.cache` или сбои кодирования — блок
молча пропускается (не больше одной отладочной строки в stderr), `tool_find` работает
как раньше. Отключается `TOOL_FIND_SEMANTIC=0`. Вектора кешируются на диск по хэшу
текста каждого юнита (`~/.cache/tool_find_semantic/`), поэтому перекодируются только
изменившиеся докстринги — «застаревшего индекса» нет.

⚠ В проектном поиске индекс берёт своё дерево проекта и общий слой, но не вендоренную
копию `clacoto` отдельным корнем: 1627 юнитов общего слоя утопили бы десятки своих
(замер прототипа), и свои инструменты проекта стали бы невидимы. Замер Acme
(07.12.2026) показал продолжение той же беды: общий слой в ~9 раз больше своего дерева
(178 своих функций против ~1600 юнитов слоя), и в общем списке близостей все места
блока занимал слой — добор не добавил ни одного своего инструмента (прирост 0).
Поэтому в проектном поиске блок собирается половинами: сперва свои находки (до `TOOL_FIND_SEMANTIC_TOP`),
затем слой (до `TOOL_FIND_SEMANTIC_SHARED`); поиск по одному слою остаётся как был — топ `TOOL_FIND_SEMANTIC_TOP`.
"""
import hashlib
import os
import re
import sys
from pathlib import Path

from tool_.tool_catalog import TOOL_CATALOG_ROOT, tool_catalog
from project_.project_ import (CLACOTO_DIR, CLACOTO_SRC_LEGACY_NAME, CLACOTO_TOOLS_NAME,
                               CLACOTO_SUBMODULE_DIR,
                               PROJECT_LEGACY_SUBMODULE_DIR, project_is_layer_dir)

TOOL_FIND_SEMANTIC_ENV = 'TOOL_FIND_SEMANTIC'    # выключатель добора: `0` — блок не печатается
TOOL_FIND_SEMANTIC_TOP = 3       # находок «по смыслу:» после лексической выдачи (в проектном — своих)
TOOL_FIND_SEMANTIC_SHARED = 2    # находок общего слоя следом за своими: блок проектного поиска делится по слоям
TOOL_FIND_SEMANTIC_MIN = 0.20    # нижний порог косинуса: ниже — шум, а не смысловая близость
TOOL_FIND_SEMANTIC_BRIEF = 80    # символов строчки описания в блоке: строка — не абзац

# этажи выкладки в путях прозы — тот же рез, что в `tool_find`: вектор описания не зависит от раскладки
TOOL_FIND_SEMANTIC_FLOOR = re.compile(r'(?<![\w.-])(?:tools/[a-z0-9_]+|plugins/[^/]+/(?:harness|hooks|scripts)|hooks|scripts|harness|plugin)/')
TOOL_FIND_SEMANTIC_MODEL = 'models--gpahal--bge-m3-onnx-int8'    # bge-m3 int8 ONNX в кэше HF
TOOL_FIND_SEMANTIC_CACHE = Path.home() / '.cache' / 'tool_find_semantic' / 'vectors.npz'
TOOL_FIND_SEMANTIC_MAXLEN = 96   # обрезка токенизатора: юнит описания — строка-две, больше не нужно
TOOL_FIND_SEMANTIC_BATCH = 32    # размер партии кодировщика
TOOL_FIND_SEMANTIC_THREADS = 8   # потоков onnxruntime внутри одной операции
TOOL_FIND_SEMANTIC_VENDOR = (CLACOTO_SUBMODULE_DIR, PROJECT_LEGACY_SUBMODULE_DIR)    # копия слоя (на любой раскладке): не отдельный корень в проектном поиске
TOOL_FIND_SEMANTIC_FLAG = '--sem'    # явный зов добора: блок печатается, даже когда лексика ответила уверенно


def tool_find_semantic_hint() -> str:
    """Строка вместо блока, когда добор не звали: лексика ответила уверенно — «по смыслу — `--sem`».

    Линия печатается только при включённом доборе: при `TOOL_FIND_SEMANTIC=0` ссылаться
    не на что — флаг ничего не добавит. Решение «звать или нет» принимает вызывающий
    (`tool_find.tool_find_semantic_needed`), здесь только текст отсылки.
    """
    if not _semantic_enabled():
        return ''
    return f'  по смыслу — `{TOOL_FIND_SEMANTIC_FLAG}`'


def tool_find_semantic_block(query: str, shown=(), roots=None,
                             limit: int = TOOL_FIND_SEMANTIC_TOP) -> str:
    """Печатемый блок «по смыслу:» — до `limit` находок, которых лексическая выдача не показала.

    Args:
        query: слова запроса — о чём спрашивать смысл; каждый шаг цепочки и плоский
            запрос отдаёт свои слова, блок печатается после выдачи этого шага.
        shown: имена функций, уже видимых в лексической выдаче — их блок не повторяет.
        roots: дополнительные корни проекта (тот же смысл, что `--root` у `tool_find`);
            общий слой `clacoto` добавляется сам.
        limit: сколько находок показать в блоке.

    Returns:
        str: строки блока с шапкой «по смыслу:» — имя, метка корня, косинус и строчка
        описания; пустая строка, когда добор выключен, недоступен или ничего не нашёл:
        печатать вызывающий решает сам, что вернуть.
    """
    return tool_find_semantic_block_text(
        tool_find_semantic_hits(query, shown=shown, roots=roots, limit=limit))


def tool_find_semantic_block_text(hits: list[dict]) -> str:
    """Печатный блок «по смыслу:» из готовых смысловых находок; пусто — блок не печатать.

    Тот же формат, что у `tool_find_semantic_block`, но без поиска: вызывающий, которому
    нужны и находки (кандидаты реранкера, например), печатает блок этим хелпером один раз.
    Пустой список — пустая строка.
    """
    if not hits:
        return ''
    lines = ['  по смыслу:']
    for hit in hits:
        line = f"      🔧 {hit['name']}"
        if hit.get('root'):
            line += f"  [{hit['root']}]"
        line += f"  {hit.get('coverage', 0.0):.2f}"
        if hit.get('summary'):
            line += f"  — {hit['summary'][:TOOL_FIND_SEMANTIC_BRIEF]}"
        lines.append(line)
    return '\n'.join(lines)


def tool_find_semantic_hits(query: str, shown=(), roots=None,
                            limit: int = TOOL_FIND_SEMANTIC_TOP, encoder=None) -> list[dict]:
    """Смысловые находки запроса: записи описи с `coverage` — косинусом близости к запросу.

    Args:
        query: слова запроса; пустой запрос — пустая выдача.
        shown: имена функций, уже показанных лексикой — из смысловых они исключаются.
        roots: дополнительные корни проекта; общий слой добавляется сам, вендоренная
            копия `clacoto` отдельным корнем не индексируется.
        limit: сколько находок вернуть; в проектном поиске — сколько СВОИХ находок идёт
            первыми, слой дописывается следом (до `TOOL_FIND_SEMANTIC_SHARED`).
        encoder: callable `(texts) -> список векторов` для тестов — подменяет настоящую
            модель bge-m3; пусто — настоящий кодировщик (лениво, один на процесс).

    Returns:
        list[dict]: записи описи по убыванию близости, у каждой — `coverage` (косинус)
        и `root` (метка корня); пустой список, когда добор выключен, недоступен или
        кодирование упало — любой сбой добора не трогает лексический поиск.
    """
    if not _semantic_enabled() or not (query or '').strip():
        return []
    try:
        return _semantic_index(roots, encoder).hits(query, shown, limit)
    except Exception as exc:    # любой сбой добора — тишина; поиск работает лексически
        _semantic_debug(exc)
        return []


class ToolFindSemanticIndex:
    """Индекс описи с векторами: по вектору на юнит описания, максимум близости на функцию.

    Индекс строится один раз на набор корней и живёт столько, сколько процесс: цепочка
    и замер задают много вопросов к одной описи. Вектора кешируются на диск по хэшу
    текста юнита — при пересборке перекодируются только изменившиеся докстринги.

    Args:
        roots: корни индекса (проектные и общий слой, уже очищенные от дублей).
        encoder: callable `(texts) -> список векторов`; пусто — настоящий bge-m3.
        cache: путь файла векторов; пусто — `TOOL_FIND_SEMANTIC_CACHE`.
    """

    def __init__(self, roots, encoder=None, cache=None):
        np = _semantic_np()
        self._np = np
        self._encoder = encoder if encoder is not None else _semantic_encoder()
        self._cache = Path(cache) if cache is not None else TOOL_FIND_SEMANTIC_CACHE
        self._units: list[dict] = []
        self._matrix = np.zeros((0, 0), dtype=np.float32)
        self._build(roots)

    def hits(self, query: str, shown=(), limit: int = TOOL_FIND_SEMANTIC_TOP) -> list[dict]:
        """Топ-`limit` функций по близости к запросу; имена из `shown` не повторяются.

        Индекс, построенный поверх своего дерева проекта, отдаёт половинами: сперва свои
        находки (до `limit`, по близости), затем общий слой (до `TOOL_FIND_SEMANTIC_SHARED`):
        слой многократно больше своего дерева и в общем списке близостей занимает весь
        блок, из-за чего свои инструменты не попадают в него даже первыми в своём дереве.
        Индекс одного слоя (плоский `tool_find` без корней) — как был: топ `limit` подряд.
        """
        if not self._units or not (query or '').strip():
            return []
        np = self._np
        query_vector = np.asarray(self._encoder([query.strip()])[0], dtype=np.float32)
        norm = float(np.linalg.norm(query_vector))
        if norm:
            query_vector = query_vector / norm
        sims = self._matrix @ query_vector
        own: list[tuple[float, dict]] = []
        shared: list[tuple[float, dict]] = []
        for score, unit in sorted(((float(sims[unit['start']:unit['start'] + unit['count']].max()), unit)
                                   for unit in self._units if unit['record']['name'] not in shown),
                                  key=lambda pair: -pair[0]):
            if score < TOOL_FIND_SEMANTIC_MIN:
                break
            (shared if unit['shared'] else own).append((score, unit))
        if own:
            own, shared = own[:limit], shared[:TOOL_FIND_SEMANTIC_SHARED]
        else:
            shared = shared[:limit]     # слой один: прежний топ-`limit` подряд, без половинок
        out = []
        for score, unit in own + shared:
            hit = dict(unit['record'])
            hit['coverage'] = round(score, 2)
            hit['root'] = unit['tag']
            out.append(hit)
        return out

    def _build(self, roots) -> None:
        """Описать корни, собрать юниты описания, дорисовать векторы кэша и записать кэш."""
        np = self._np
        # Ленивый импорт: встречный импорт `tool_find` на верхнем уровне был бы циклом.
        from tool_.tool_find import _is_test, tool_find_is_self

        records = []
        shared_root = Path(TOOL_CATALOG_ROOT).resolve()   # срез: общий слой против своего дерева
        for item in roots:
            if not item:
                continue  # пустой корень — пропускаем молча
            base = Path(item)  # корень может прийти строкой или путём
            is_shared = base.resolve() == shared_root
            # метка корня: `.clacoto/tools` называют целиком — голое `tools`/`src` неотличимо
            # от прежних каталогов немигрированного проекта.
            tag = (f'{CLACOTO_DIR}/{base.name}' if base.parent.name == CLACOTO_DIR
                   and base.name in (CLACOTO_TOOLS_NAME, CLACOTO_SRC_LEGACY_NAME) else base.name)
            try:
                catalog = tool_catalog(base)
            except Exception:
                continue  # битый корень — пропускаем; остальные корни индексируются как есть
            for record in catalog:
                if (not _vendor_root(base) and any(
                        str(record['where']).startswith(one + '/')
                        for one in TOOL_FIND_SEMANTIC_VENDOR)):
                    continue  # вендоренная копия слоя внутри проекта — своих векторов не получает
                if (record['kind'] == 'func' and not _is_test(record)
                        and not tool_find_is_self(record['where']) and self._unit_texts(record)):
                    records.append((record, tag, is_shared))

        texts: list[str] = []
        for record, _, _ in records:
            texts += self._unit_texts(record)

        keys = [hashlib.sha1(text.encode('utf-8')).hexdigest() for text in texts]
        cached = self._load_cache()
        fresh = list(dict.fromkeys(text for text, key in zip(texts, keys) if key not in cached))
        encoded = {}
        if fresh:
            encoded = {text: np.asarray(vector, dtype=np.float32)
                       for text, vector in zip(fresh, self._encoder(fresh))}
        vectors = [encoded.get(text) if key not in cached else np.asarray(cached[key], dtype=np.float32)
                   for text, key in zip(texts, keys)]
        matrix = np.stack(vectors) if vectors else np.zeros((0, 0), dtype=np.float32)
        norms = np.linalg.norm(matrix, axis=1, keepdims=True)
        self._matrix = matrix / np.where(norms > 0, norms, 1.0)

        start = 0
        for record, tag, is_shared in records:
            count = len(self._unit_texts(record))
            self._units.append({'record': record, 'tag': tag, 'shared': is_shared,
                                'start': start, 'count': count})
            start += count

        pairs = {}
        for text, key, vector in zip(texts, keys, vectors):
            pairs.setdefault(key, vector)
        # Кэш общий для всех корней: векторы других корней переживают пересборку этого.
        merged = dict(cached)
        merged.update(pairs)
        self._save_cache(merged)

    @staticmethod
    def _unit_texts(record: dict) -> list[str]:
        """Юниты описания записи: первая строка докстринга и каждая фраза «Ищут словами:»."""
        parts = [record.get('summary') or '']
        parts += [part.strip() for part in (record.get('search') or '').split(';')]
        # пути в прозе — без этажей: вектор описания не должен зависеть от раскладки
        return [TOOL_FIND_SEMANTIC_FLOOR.sub('', part) for part in parts if part]

    def _load_cache(self) -> dict:
        """Хэш → вектор из файла кэша; пусто, когда файла нет или он чужой модели."""
        np = self._np
        try:
            with np.load(self._cache, allow_pickle=False) as data:
                if str(data['model']) != getattr(self._encoder, 'model_tag', 'anon'):
                    return {}
                return {str(key): vector for key, vector in zip(data['keys'], data['vectors'])}
        except (OSError, KeyError, ValueError):
            return {}

    def _save_cache(self, pairs: dict) -> None:
        """Векторы в файл кэша атомарно; ошибка записи — не беда, кэш лишь ускорение."""
        np = self._np
        if not pairs:
            return
        try:
            self._cache.parent.mkdir(parents=True, exist_ok=True)
            tmp = self._cache.with_suffix('.tmp.npz')
            np.savez(tmp, keys=np.array(list(pairs), dtype='<U40'),
                     vectors=np.stack(list(pairs.values())),
                     model=np.array(getattr(self._encoder, 'model_tag', 'anon')))
            os.replace(tmp, self._cache)
        except (OSError, ValueError):
            pass


def _semantic_enabled() -> bool:
    """Добор включён: `TOOL_FIND_SEMANTIC=0` (или `false`/`no`/`off`) выключает блок."""
    value = os.environ.get(TOOL_FIND_SEMANTIC_ENV, '1').strip().lower()
    return value not in ('0', 'false', 'no', 'off')


def _vendor_root(base) -> bool:
    """Корень — копия общего слоя (на любой раскладке: `clacoto/`, `py_modules/`,
    `.clacoto/core/`): не отдельный корень в проектном поиске."""
    return Path(base).name in TOOL_FIND_SEMANTIC_VENDOR or project_is_layer_dir(base)


def _semantic_roots(roots) -> list:
    """Корни индекса: проектные без дублей и минус вендоренная копия слоя, плюс общий слой."""
    given = [roots] if isinstance(roots, (str, Path)) else list(roots or [])
    bases: list[Path] = []
    seen: set[str] = set()
    for item in given:
        if not isinstance(item, (str, Path)) or not str(item).strip():
            continue
        base = Path(str(item)).resolve()
        if str(base) not in seen:
            seen.add(str(base))
            bases.append(base)
    if len(bases) > 1:
        # Вендоренная копия слоя внутри проекта — тот самый общий слой: отдельным
        # корнем она удвоила бы его юниты и утопила свои инструменты проекта.
        own = [base for base in bases if not _vendor_root(base)]
        bases = own or bases
    shared = TOOL_CATALOG_ROOT.resolve()
    if str(shared) not in seen:
        bases.append(shared)
    return bases


def _semantic_index(roots, encoder):
    """Индекс по набору корней; кэш процесса бережёт цепочку и замер от пересборки."""
    bases = tuple(_semantic_roots(roots))
    if encoder is not None:
        return ToolFindSemanticIndex(bases, encoder=encoder)
    index = _SEMANTIC_INDEXES.get(bases)
    if index is None:
        index = ToolFindSemanticIndex(bases)
        _SEMANTIC_INDEXES[bases] = index
    return index


def _semantic_encoder(threads: int = TOOL_FIND_SEMANTIC_THREADS):
    """Кодировщик bge-m3 (int8 ONNX, CPU): `(texts) -> список нормированных векторов`; ленивый.

    Модель ищется в кэше huggingface (`~/.cache/huggingface/hub`), скачивания нет:
    нет модели — `FileNotFoundError`, и добор молча пропускается. Партия дополняет
    последовательности до самой длинной в ней, обрезка — `TOOL_FIND_SEMANTIC_MAXLEN`.
    """
    global _SEMANTIC_ENCODER
    if _SEMANTIC_ENCODER is not None:
        return _SEMANTIC_ENCODER
    np = _semantic_np()
    import onnxruntime as ort
    from tokenizers import Tokenizer

    home = Path.home() / '.cache' / 'huggingface' / 'hub' / TOOL_FIND_SEMANTIC_MODEL / 'snapshots'
    matches = sorted(snapshot for snapshot in home.glob('*/')
                     if (snapshot / 'model_quantized.onnx').exists()
                     and (snapshot / 'tokenizer.json').exists())
    if not matches:
        raise FileNotFoundError(f'нет модели {TOOL_FIND_SEMANTIC_MODEL} в {home}')
    root = matches[-1]

    options = ort.SessionOptions()
    options.intra_op_num_threads = min(threads, os.cpu_count() or threads)
    options.inter_op_num_threads = 1
    session = ort.InferenceSession(str(root / 'model_quantized.onnx'), sess_options=options,
                                   providers=['CPUExecutionProvider'])
    outputs = session.get_outputs()
    dense = next((output for output in outputs if 'dense' in output.name), outputs[0])
    tokenizer = Tokenizer.from_file(str(root / 'tokenizer.json'))
    tokenizer.enable_truncation(TOOL_FIND_SEMANTIC_MAXLEN)
    tokenizer.enable_padding(pad_id=1)    # '[PAD]' — bge-m3, модель семейства XLM-R
    names = [entry.name for entry in session.get_inputs()]

    def encode(texts):
        vectors = []
        for start in range(0, len(texts), TOOL_FIND_SEMANTIC_BATCH):
            chunk = [text or '—' for text in texts[start:start + TOOL_FIND_SEMANTIC_BATCH]]
            encodings = tokenizer.encode_batch(chunk)
            feeds = {'input_ids': np.array([enc.ids for enc in encodings], dtype=np.int64)}
            if 'attention_mask' in names:
                feeds['attention_mask'] = np.array([enc.attention_mask for enc in encodings],
                                                   dtype=np.int64)
            if 'token_type_ids' in names:
                feeds['token_type_ids'] = np.zeros_like(feeds['input_ids'])
            result = session.run([dense.name], feeds)
            vectors.append(np.asarray(result[0], dtype=np.float32))
        matrix = np.concatenate(vectors) if vectors else np.zeros((0, 0), dtype=np.float32)
        norms = np.linalg.norm(matrix, axis=1, keepdims=True)
        return matrix / np.where(norms > 0, norms, 1.0)

    encode.model_tag = f'{TOOL_FIND_SEMANTIC_MODEL}@{root.name}'
    _SEMANTIC_ENCODER = encode
    return encode


def _semantic_np():
    """numpy лениво: добор не становится жёсткой зависимостью `tool_find`."""
    global _SEMANTIC_NP
    if _SEMANTIC_NP is None:
        import numpy
        _SEMANTIC_NP = numpy
    return _SEMANTIC_NP


_SEMANTIC_INDEXES: dict = {}     # ключ корней → готовый индекс; процесс жив — индекс живёт
_SEMANTIC_ENCODER = None         # кодировщик один на процесс: загрузка модели ~1.3 с
_SEMANTIC_NP = None              # numpy один на процесс
_SEMANTIC_WARNED = False         # отладочная строка о пропуске добора — не больше одной


def _semantic_debug(reason) -> None:
    """Не больше одной отладочной строки в stderr на процесс: слепоту добора видно, вывод не засоряет."""
    global _SEMANTIC_WARNED
    if not _SEMANTIC_WARNED:
        _SEMANTIC_WARNED = True
        print(f'tool_find: смысловой добор пропущен: {reason}', file=sys.stderr)


def _main() -> None:
    """CLI: `python3 -m tool_.tool_find_semantic «запрос» [--root DIR]` — блок один, для отладки."""
    import argparse

    ap = argparse.ArgumentParser(
        description='Смысловой добор tool_find: блок «по смыслу:» для запроса.')
    ap.add_argument('query', nargs='+', help='что нужно сделать, обычными словами')
    ap.add_argument('--root', action='append', default=[], metavar='DIR',
                    help='каталог проекта, чьи подкаталоги — namespace-ы; повторяемо')
    ns = ap.parse_args()
    print(tool_find_semantic_block(' '.join(ns.query), roots=ns.root)
          or '  (смысловой добор ничего не добавил)')


if __name__ == '__main__':
    _main()