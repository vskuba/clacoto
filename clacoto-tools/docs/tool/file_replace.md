# File replace — exact literal replacement and atomic text writes

> Replace exact substrings all-or-nothing with a backup, and write a text file atomically through a sibling temp file.

Search: exact literal replace in a file, swap substrings in a shell script, atomic text write keeps mode, replace file without half write, no regex replacement

## 1. What it is for

`file_replace` swaps exact literal substrings in one file. Every pair is validated against the
evolving text before anything is written: each old string must occur exactly `count` times, or at
least once when `count=0`. The file is written once, atomically, with a timestamped backup, the
original mode, and newlines preserved.

`file_write_atomic` is the shared atomic write: a temp sibling in the same directory, then
`os.replace`. It keeps the mode of an existing file.

## 2. Commands

```bash
PYTHONPATH=clacoto-tools python -m clacoto_tools.file_.file_replace path/to/file --old 'old text' --new 'new text'
PYTHONPATH=clacoto-tools python -m clacoto_tools.file_.file_replace path/to/file --pairs-json pairs.json --dry-run
PYTHONPATH=clacoto-tools python -m clacoto_tools.file_.file_replace path/to/file --old 'x' --new 'y' --count 0 --no-backup
```

`--old` and `--new` repeat and pair by order. `--count` is required occurrences per old string;
zero means all, at least one. `--dry-run` prints the diff and writes nothing.

## 3. Worked example

Preview a replacement in a shell script, then apply it:

```bash
PYTHONPATH=clacoto-tools python -m clacoto_tools.file_.file_replace script.sh --old 'old_value' --new 'new_value' --dry-run
PYTHONPATH=clacoto-tools python -m clacoto_tools.file_.file_replace script.sh --old 'old_value' --new 'new_value'
```

The second call writes the new file and keeps a `.bak-<timestamp>` copy. The original mode is
kept, so an executable script stays executable.

## 4. Known problems

- The strings are literal, not regular expressions. A backslash or dollar sign is matched as
  written; do not add regex escaping.
- If one pair does not match the required count, no pair is applied. Read the reported count and
  fix the input.
- `--no-backup` removes the safety copy. Use it only when the file is already under version
  control and the change is reviewed.
- A replacement can change line endings if the old text spans lines. The file is written with the
  newline content you supply.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          a5bf6c73
file_replace  0f2f13ca  unverified
file_write_atomic f4a565ba  unverified
-->
