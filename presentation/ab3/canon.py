"""Канонизация артефактов A/B: сравниваем байты, а не «похоже ли».

Успех прогона — равенство с golden-файлом. Raw-сравнение честно только для текста;
в PDF и PNG браузер сам меняет служебные поля от запуска к запуску, и их набор
назван эмпирически: эталонный путь прогоняется дважды, и канонизируются ровно те
поля, в которых эти два запуска разошлись (и больше ничего):

* `text` — ничего, сравнение посимвольное;
* `png`  — вне сравнения chunks `tEXt`/`iTXt`/`zTXt`/`tIME` (метка времени и
  подпись сборщика; пиксели и IHDR остаются);
* `pdf`  — вне сравнения `/CreationDate`, `/ModDate`, `/ID` и `/Producer`
  (в них дата сборки и build id браузера).

Своё поле, попавшее в канонизацию «на всякий случай», — это спрятанное расхождение,
поэтому набор полей проверяется тестом: `selftest()` на паре эталонных запусков
показывает, какие байты различаются до канонизации, и требует, чтобы после неё они
совпали; второй тест утверждает, что намеренно испорченный выход НЕ совпадает.
"""
from __future__ import annotations

import re
import subprocess
from pathlib import Path

KINDS = ('text', 'png', 'pdf')

# Поля PDF, которые сам эталон меняет между запусками; значения заменяются токеном.
_PDF_FIELDS = (b'CreationDate', b'ModDate', b'Producer', b'Creator')
_PDF_ID = re.compile(rb'/ID\s*\[\s*<[0-9A-Fa-f]*>\s*<[0-9A-Fa-f]*>\s*\]')
_PNG_DROP = {b'tEXt', b'iTXt', b'zTXt', b'tIME'}


def canon(data: bytes, kind: str) -> bytes:
    """Свести артефакт к сравниваемому виду; kind — text | png | pdf.

    Args:
        data: байты файла как есть.
        kind: тип артефакта из `KINDS`.

    Returns:
        bytes: те же байты без полей, которые эталон меняет сам.
    """
    if kind == 'text':
        return data
    if kind == 'pdf':
        return canon_pdf(data)
    if kind == 'png':
        return canon_png(data)
    raise ValueError(f'типа {kind!r} нет; есть {", ".join(KINDS)}')


def canon_pdf(data: bytes) -> bytes:
    """Обнулить в PDF только непостоянную метадату: даты, /ID, строку сборщика."""
    for field in _PDF_FIELDS:
        data = re.sub(re.escape(field) + rb'\s*\((?:\\.|[^\\()])*\)',
                      field + b'(X)', data)
    return _PDF_ID.sub(b'/ID [<X> <X>]', data)


def canon_png(data: bytes) -> bytes:
    """Выбросить из PNG служебные chunks; геометрию и пиксели оставить как есть."""
    if not data.startswith(b'\x89PNG\r\n\x1a\n'):
        return data
    out, pos = bytearray(data[:8]), 8
    while pos + 8 <= len(data):
        size = int.from_bytes(data[pos:pos + 4], 'big')
        ctype = data[pos + 4:pos + 8]
        end = pos + 12 + size
        if ctype not in _PNG_DROP:
            out += data[pos:end]
        pos = end
        if ctype == b'IEND':
            break
    return bytes(out)


def compare(raw: bytes, golden: bytes, kind: str) -> dict:
    """Сравнить артефакт с golden: равенство байтов, равенство после канонизации, diff.

    Args:
        raw: что получилось у прогона.
        golden: эталонный fixture.
        kind: тип артефакта.

    Returns:
        dict: `{exact, canonical, note}` — note пусто, когда совпало, иначе короткое
        описание различий (текстовый diff / pdftotext diff / число иных пикселей).
    """
    exact = raw == golden
    canonical = exact or canon(raw, kind) == canon(golden, kind)
    return {'exact': exact, 'canonical': canonical,
            'note': '' if canonical else _note(raw, golden, kind)}


def _note(raw: bytes, golden: bytes, kind: str) -> str:
    """Одна строка о том, чем различаются артефакты, — средством по типу артефакта."""
    if kind == 'text':
        a, b = raw.decode('utf-8', 'replace'), golden.decode('utf-8', 'replace')
        a, b = a.splitlines(), b.splitlines()
        diff = [ln[:80] for ln in _unified(b, a)[:6]]
        return f'строк {len(a)} против {len(b)} в эталоне; ' + (' | '.join(diff) or 'пусто')
    if kind == 'png':
        return _png_note(raw, golden)
    return _pdf_note(raw, golden)


def _unified(want: list[str], got: list[str]) -> list[str]:
    import difflib
    return [ln for ln in difflib.unified_diff(want, got, 'golden', 'run', lineterm='', n=0)
            if ln[:1] in '+-@']


def _png_note(raw: bytes, golden: bytes) -> str:
    try:
        import io

        from PIL import Image
        a, b = Image.open(io.BytesIO(raw)).convert('RGBA'), Image.open(io.BytesIO(golden)).convert('RGBA')
        if a.size != b.size:
            return f'кадр {a.size[0]}x{a.size[1]} против {b.size[0]}x{b.size[1]}'
        pa, pb = a.tobytes(), b.tobytes()
        bad = sum(1 for i in range(0, len(pa), 4) if pa[i:i + 4] != pb[i:i + 4])
        return f'разных пикселей {bad} из {len(pa) // 4} при кадре {a.size[0]}x{a.size[1]}'
    except Exception as err:                                      # noqa: BLE001
        return f'png не читается: {type(err).__name__}'


def _pdf_note(raw: bytes, golden: bytes) -> str:
    import tempfile

    def text(data: bytes) -> list[str]:
        with tempfile.NamedTemporaryFile(suffix='.pdf', delete=False) as fh:
            fh.write(data)
            path = fh.name
        got = subprocess.run(['pdftotext', '-layout', path, '-'], capture_output=True, text=True)
        Path(path).unlink(missing_ok=True)
        return got.stdout.splitlines()

    a, b = text(raw), text(golden)
    pages = raw.count(b'/Type /Page') or raw.count(b'/Type/Page')
    diff = [ln[:80] for ln in _unified(b, a)[:6]]
    return f'текст PDF: строк {len(a)} против {len(b)}, страниц~{pages}; ' + (diff and ' | '.join(diff) or 'текст совпал')


def selftest(pairs: list[tuple[str, bytes, bytes, bytes]]) -> list[dict]:
    """Проверка самой канонизации на парах «эталон-1, эталон-2, испорченный».

    Args:
        pairs: `(имя, эталон_1, эталон_2, испорченный)` — эталоны разнятся только
            непостоянной метадатой.

    Returns:
        list[dict]: по строке на пару: `{task, run1_run2, altered, raw_delta}` —
        `raw_delta` сколько байтов отличалось до канонизации.
    """
    rows = []
    for name, first, second, altered in pairs:
        kind = 'pdf' if first[:4] == b'%PDF' else 'png' if first[:8] == b'\x89PNG\r\n\x1a\n' else 'text'
        left, right = canon(first, kind), canon(second, kind)
        # до канонизации считаем по сырым байтам: это и есть то, что канонизация съела
        raw_delta = sum(1 for a, b in zip(first, second) if a != b) + abs(len(first) - len(second))
        rows.append({'task': name,
                     'run1_run2': compare(second, first, kind)['canonical'],
                     'altered': compare(altered, first, kind)['canonical'],
                     'raw_delta': raw_delta,
                     'canon_delta': sum(1 for a, b in zip(left, right) if a != b)})
    return rows
