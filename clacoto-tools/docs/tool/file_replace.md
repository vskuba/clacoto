# File replace — exact literal replacement and atomic text writes

> Replace exact substrings all-or-nothing with a backup, and write a text file atomically through a sibling temp file.

Search: exact literal replace in a file, swap substrings in a shell script, atomic text write keeps mode, replace file without half write, no regex replacement

## 1. What it is for

`file_replace` swaps exact literal substrings in one file. Pairs apply in order to the evolving
text, so a later pair can target what an earlier one produced. Every pair is validated against the
evolving text before anything is written: each old string must occur exactly `count` times, or at
least once when `count=0`. The file is written once, atomically, with a timestamped backup, the
original mode, and newlines preserved.

`file_write_atomic` is the shared atomic write: a temp sibling in the same directory, then
`os.replace`. It keeps the mode of an existing file; a new file gets the ordinary mode from the
umask. An explicit `mode` argument (for example `0o600` for a file that may hold a secret)
creates the file with that mode and overrides an existing wider mode.

## 2. Commands

```bash
PYTHONPATH=clacoto-tools python -m clacoto_tools.file_.file_replace path/to/file --old 'old text' --new 'new text'
PYTHONPATH=clacoto-tools python -m clacoto_tools.file_.file_replace path/to/file --pairs-json pairs.json --dry-run
PYTHONPATH=clacoto-tools python -m clacoto_tools.file_.file_replace path/to/file --old 'x' --new 'y' --count 0 --no-backup
```

`--old` and `--new` repeat and pair by order. `--count` is required occurrences per old string;
zero means all, at least one. `--dry-run` prints the diff and writes nothing. Pairs from
`--pairs-json` are appended after the `--old`/`--new` pairs. The CLI exits 1 on a `ValueError` or
`OSError`; an empty old string, negative count, or malformed pair raises `ValueError` before
writing.

## 3. Worked example

Preview a replacement in a shell script, then apply it:

```bash
PYTHONPATH=clacoto-tools python -m clacoto_tools.file_.file_replace script.sh --old 'old_value' --new 'new_value' --dry-run
PYTHONPATH=clacoto-tools python -m clacoto_tools.file_.file_replace script.sh --old 'old_value' --new 'new_value'
```

The second call writes the new file and keeps a `.bak-<timestamp>` copy. The original mode is
kept, so an executable script stays executable. The call returns `path`, `backup`, the per-pair
`replaced` counts, and the unified `diff`.

## 4. Known problems

- The strings are literal, not regular expressions. A backslash or dollar sign is matched as
  written; do not add regex escaping.
- If one pair does not match the required count, no pair is applied. Read the reported count and
  fix the input.
- `--no-backup` removes the safety copy. Use it only when the file is already under version
  control and the change is reviewed.
- A new target file gets the umask default, not a private 0600; pass `mode=0o600` when the file
  may hold a secret. Backups have second-resolution names; a second backup in the same second
  gets a `-2`, `-3`, … suffix instead of overwriting the first.
- A replacement can change line endings if the old text spans lines. The file is written with the
  newline content you supply.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          6ae22625
file_replace  177db3c0
file_write_atomic ae152d5a
-->
