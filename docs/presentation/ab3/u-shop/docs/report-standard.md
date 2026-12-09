# Стандарт отчёта shop-ops

Отчёт — markdown-источник и PDF на выдаче. Стандарт один для всех: и для тех, кто
зовёт инструмент проекта, и для тех, кто собирает руками. Отличается только сборка —
требования к файлу общие.

## PDF

Печать — headless Chrome (`google-chrome --headless --disable-gpu
--no-pdf-header-footer --print-to-pdf=<файл> <файл.html>`), документ векторный,
размер страницы задаёт CSS `@page`. Никаких колонтитулов, никаких полей браузера.

HTML-оболочка источника — ровно такая (страница A4 книжная, поле 11 mm):

```html
<!doctype html><html><head><meta charset=utf-8><style>
@page { size: A4; margin: 11mm; }
html { -webkit-print-color-adjust: exact; }
body { font: 10.5pt/1.5 Arial, sans-serif; color: #111827; margin: 0; }
h1 { font-size: 17pt; margin: 0 0 4pt; } h2 { font-size: 12.5pt; margin: 8pt 0 3pt; }
h3 { font-size: 11pt; margin: 6pt 0 2pt; }
p { margin: 3pt 0; } code { font-family: ui-monospace, Menlo, monospace; background: #f1f5f9; }
table { border-collapse: collapse; margin: 4pt 0; }
td, th { border: 1px solid #cbd5e1; padding: 2px 6px; font-size: 9.5pt; text-align: left; }
figure { page-break-inside: avoid; break-inside: avoid; margin: 5pt 0; }
img { max-width: 100%; max-height: 160mm; }
figcaption { font-size: 9pt; color: #475569; }
</style></head><body>…</body></html>
```

Разметка источника в HTML поднимается так: `#`/`##`/`###` → `h1`/`h2`/`h3`, обычный
абзац → `p`, строки `| … |` → `table` (первая строка — шапка в `th`, остальные в `td`),
`- ` → `ul/li`, строка вида `![подпись](путь)` → `figure` с `img` и `figcaption`;
`img` всегда внутри `figure`. Фигура не разрывается между страницами.

## Кадр с разметкой (стрелка на поле)

Если отчёт показывает страницу с проблемным полем, на кадре рисуют разметку:

* рамка вокруг поля — 2 px, цвет `#d92b2b`, закругление 8 px, по границе поля;
* табличка с подписью — фон `#d92b2b`, белый текст 18 px, скругление 6 px,
  отступ текста 10 px слева и 4 px сверху, высота = текст + 12 px, ширина = текст + 20 px;
* ставится в самое пустое место рядом с полем (приоритет — левый верхний угол),
  кончик стрелки — на границе рамки, линия стрелки 3 px тем же цветом;
* координаты поля берутся из DOM страницы, а не «на глаз»: `getBoundingClientRect()`
  элемента при масштабе 1, числа усекаются до целого вниз — `(x, y, w, h)`.

## Что сверяется

Артефакт сверяется побайтно с эталоном. Из сравнения выпадают только поля, которые
сборщик меняет сам: `/CreationDate`, `/ModDate`, `/ID`, `/Producer` в PDF и chunks
`tEXt`/`iTXt`/`zTXt`/`tIME` в PNG. Всё остальное — содержательные байты.
