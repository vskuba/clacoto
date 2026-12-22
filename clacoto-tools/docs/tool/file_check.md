# Is the file intact: stub, stub-length, head swap — detect a placeholder, a short download, or a mismatched head

> Check that a file is non-empty, its magic head matches its extension, and its size and hash match expectations.

Search: is file intact, file stub detection, magic bytes extension mismatch, file kind by content, safetensors header check

## 1. What it is for

`file_check(file)` answers not "the file exists" but "the file is intact": non-empty, the magic
head matches the extension where the table knows it, and, when given, the size and hash match
the expectation. `file_kind` answers the reverse question: what is this file if you do not trust
the label. Both share one magic table, `FILE_CHECK_MAGIC`.

## 2. Commands

```bash
PYTHONPATH=clacoto-tools python -m clacoto_tools.file_.file_check model.safetensors --size 1048576 --sha <hash>
PYTHONPATH=clacoto-tools python -m clacoto_tools.file_.file_check image.jpg image.png
PYTHONPATH=clacoto-tools python -m clacoto_tools.file_.file_kind image.png
```

`file_check` takes one or more files. `--size` and `--sha` compare against expectations; `--json`
prints machine output. It exits with the number of not-intact files (capped at 125). `file_kind`
exits nonzero when a known binary signature disagrees with the extension; text and unknown binary
content are accepted with `ok: true`.

## 3. What is caught

- A stub (0 bytes), a remnant of a failed download.
- A cross remnant: for `.safetensors`, the first 8 bytes are the JSON header length; a file
  shorter than the header promises, with a zero length, or whose header does not start with `{`,
  is under-downloaded or malformed.
- A head swap: a JPEG with a PNG head, where the content is not what the system thinks.

## 4. The reverse question: what is this, if you do not trust the label

`file_check` compares the head with the expected extension. When the extension itself is the
question, `file_kind` uses the shared magic table flipped to "content to format": it shows that a
JPEG lies in a `.png` and offers the correct name. The base table is shared; `file_kind` adds
BMP/TIFF and its own aliases. It raises `FileNotFoundError` when the path is missing. `file_kind`
exits nonzero only when a known binary signature lies; text and unknown binary are not flagged.

## 5. Worked example

Check a downloaded model and a suspicious image:

```bash
PYTHONPATH=clacoto-tools python -m clacoto_tools.file_.file_check model.safetensors --size 1048576
PYTHONPATH=clacoto-tools python -m clacoto_tools.file_.file_kind image.png
```

A zero-length file, a truncated header, or a mismatch is named. `file_kind` reports the real
format when a known binary signature disagrees with the extension.

## 6. Pitfalls

- `is_file()` answers "the file exists", and that is not "the file is intact". A stub can be taken
  for a model when only existence is checked.
- A size check alone does not prove the content. Use `--sha` when a trusted hash exists.
- `file_kind` compares signatures, not every byte. A file with the right head can still be corrupt
  later. Text content is never flagged by extension. A `.mov` with the QuickTime `ftypqt  ` brand
  is reported as `mov`; an `.mp4` label with that brand is corrected to `.mov`.
- A `.safetensors` file shorter than its header promises is under-downloaded; do not retry the
  parser.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          5088cef5
file_check    9ad7c847
file_kind     78a079a6
-->
