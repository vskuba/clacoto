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
prints machine output. `file_kind` exits nonzero when the extension and content disagree.

## 3. What is caught

- A stub (0 bytes), a remnant of a failed download.
- A cross remnant: for `.safetensors`, the first 8 bytes are the JSON header length; a file
  shorter than the header promises is under-downloaded.
- A head swap: a JPEG with a PNG head, where the content is not what the system thinks.

## 4. The reverse question: what is this, if you do not trust the label

`file_check` compares the head with the expected extension. When the extension itself is the
question, `file_kind` uses the same magic table flipped to "content to format": it shows that a
JPEG lies in a `.png` and offers the correct name. The table is shared, so the two cannot drift.
`file_kind` exits nonzero when the extension lies.

## 5. Worked example

Check a downloaded model and a suspicious image:

```bash
PYTHONPATH=clacoto-tools python -m clacoto_tools.file_.file_check model.safetensors --size 1048576
PYTHONPATH=clacoto-tools python -m clacoto_tools.file_.file_kind image.png
```

A zero-length file, a truncated header, or a mismatch is named. `file_kind` reports the real
format when the extension lies.

## 6. Pitfalls

- `is_file()` answers "the file exists", and that is not "the file is intact". A stub can be taken
  for a model when only existence is checked.
- A size check alone does not prove the content. Use `--sha` when a trusted hash exists.
- `file_kind` compares signatures, not every byte. A file with the right head can still be corrupt
  later.
- A `.safetensors` file shorter than its header promises is under-downloaded; do not retry the
  parser.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          8f5055d4
file_check    9ad7c847  unverified
file_kind     78a079a6  unverified
-->
