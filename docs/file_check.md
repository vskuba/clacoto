# Is the file intact: stub, stub-length, head swap

> `file_check(file)` answers the second question — not "the file exists" (`is_file()`) but
> "the file is intact": non-empty, the magic head matches the extension, the bytes and
> hash — match the expectation. A stub taken for a lora is fixed by one line instead of three
> checks in every executor. The tool — `clacoto_tools/file_/file_check.py`,
> CLI: `python3 -m clacoto_tools.file_.file_check file... [--size N] [--sha HASH]`.

## 1. What is caught

- **a stub** (0 bytes) — a remnant of a failed download;
- **a cross remnant**: for `.safetensors` the first 8 bytes — the JSON header's length;
  a file shorter than the header promises — under-downloaded;
- **a head swap**: a jpg with a PNG head — the content is not what the system thinks.

## 2. The reverse question: what is this, if you do not trust the label

`file_check` compares the head **with the expected extension**; when the extension IS
the question, `file_.file_kind` works — the same magic table, flipped to
"content → format": it shows that a JPEG lies in a `.png`, and offers the correct
name. The table is shared by the two (`FILE_CHECK_MAGIC`), so they have nowhere to drift.
CLI: `python3 -m clacoto_tools.file_.file_kind file...`, the exit code — "there is an assembled
extension".

## Rakes

- `is_file()` answers "the file exists", and that is not "the file is intact": the chain "a stub
  was taken for a lora" lived exactly on this substitution in three places at once.