"""Тест сверки артефактов: канонизация обязана быть симметричной и ловить порчу.

На этом модуле держится весь вывод A/B — «совпало» или «нет», поэтому проверка
короткая, но злая: одинаковые после канонализации файлы должны признаваться
одинаковыми, а разные по содержимому — нет, хотя метаданные у них общие.
"""
from __future__ import annotations

import io

from PIL import Image, PngImagePlugin

import canon


def _png(color: tuple, tag: str = '') -> bytes:
    """Кадр; `tag` — только в текстовом chunk-е, пиксели от него не зависят."""
    buf = io.BytesIO()
    meta = PngImagePlugin.PngInfo()
    if tag:
        meta.add_text('Comment', tag)
    Image.new('RGB', (8, 8), color).save(buf, 'PNG', pnginfo=meta)
    return buf.getvalue()


def _pdf(marker: bytes, body: bytes = b'BT (hello) Tj ET') -> bytes:
    # минимальный PDF: поля, которые сборщик меняет сам, плюс содержимое страницы
    return (b'%PDF-1.4\n' + body + b'\n/CreationDate (D:20261205120000Z)'
            b' /ModDate (D:20261205120000Z) /Producer (Skia 1.0) /ID [<' + marker
            + b'> <' + marker + b'>]\ntrailer\n%%EOF\n')


def test_text_exact_bytes():
    assert canon.compare(b'a\n', b'a\n', 'text') == {'exact': True, 'canonical': True, 'note': ''}
    got = canon.compare(b'a\n', b'b\n', 'text')
    assert not got['canonical'] and got['note']


def test_png_metadata_ignored():
    plain = _png((10, 20, 30))
    tagged = _png((10, 20, 30), tag='run-99')
    assert tagged != plain, 'chunk не добавился — проверка пуста'
    same = canon.compare(tagged, plain, 'png')
    assert not same['exact'] and same['canonical'], same
    other = canon.compare(_png((10, 20, 31)), plain, 'png')
    assert not other['canonical'] and other['note']


def test_pdf_dates_and_id_ignored():
    one, two = _pdf(b'aa'), _pdf(b'bb')
    assert one != two and canon.compare(one, two, 'pdf')['canonical']
    edited = canon.compare(_pdf(b'aa', body=b'BT (hellp) Tj ET'), one, 'pdf')
    assert not edited['canonical'] and edited['note']


def test_canon_idempotent():
    for kind, raw in (('text', 'привет\n'.encode()), ('png', _png((1, 2, 3), tag='x')),
                      ('pdf', _pdf(b'cc'))):
        once = canon.canon(raw, kind)
        assert canon.canon(once, kind) == once, kind
