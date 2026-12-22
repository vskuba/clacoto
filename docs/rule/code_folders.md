# Code Folders — when a subfolder earns its place

> A folder is a chain object; a subfolder appears only when the chain holds three or more
> objects and the sub-object has more than two leaf objects. A file in a subfolder keeps
> the whole chain in its name.

Search: when to make a subfolder, folder named by its subject, how many files make a folder, keep the whole name in a subfolder

## 1. Folders are chain objects; a subfolder when there are more than two leaf objects

**A folder is named by an object** — the same word standing in the name's chain. The root
object — a top-level folder (in the layer with a trailing `_`, so as not to fight with a
package or a built-in module: `http_/`, `mysql_/`; [code](code.md) §2.1).

**When a sub-object's folder is introduced** — two conditions at once:

1. the chain holds **three or more objects** (the action does not count):
   `http_log_json_open` — objects `http` → `log` → `json`, action `open`;
2. the sub-object has **more than two leaf objects** — three or more neighbors:
   `http_log_json`, `http_log_xml`, `http_log_csv`.

Then the sub-object gets a folder inside the root object's folder:

```
http/log/http_log_json.py   ->  http_log_json_open()
http/log/http_log_xml.py    ->  http_log_xml_open()
http/log/http_log_csv.py    ->  http_log_csv_open()
```

If at least one condition is not met — the file lies right in the root object's folder:

```
http/http_log_json.py       ->  http_log_json_open()     # log has only one leaf object so far
```

**⚠⚠ A file's name in a subfolder keeps the whole chain of objects** — `http/log/http_log_json.py`,
not `http/log/log_json.py`. The path adds a folder but does not shorten the name: the file's
name and the functions are self-sufficient. By the import, the traceback and
`grep http_log_` the area is visible without the path, and the function
`http_log_json_open()` is named the same wherever the file lies — moving into a subfolder
does not change public function names. The reason: the path is not read at the call site,
the name is.

The layer is arranged this way:

```
comfyui_/trainer/comfyui_trainer_lora.py     comfyui_/trainer/comfyui_trainer_toolkit.py
mysql_/migration/mysql_migration_up.py       mysql_/migration/mysql_migration_seed.py
ai_/vision/ai_vision_json.py                  ai_/framework/ai_framework_manager.py
```

**The rule works at any level.** If an object inside a subfolder again has three or more
leaf objects with a chain of three or more — the next folder is introduced:
`http/log/json/http_log_json_stream.py`, `…_batch.py`, `…_line.py`.

### 1.1 Why "more than two", not "when it becomes many"

Two files with a common start are still a pair; a folder of two names nothing. A third
leaf object is already a group: the neighbors' names differ in the last word, and the eye
looks for the difference at the tail, having read the identical start for the third time.
The threshold is stated as a number on purpose: "when it becomes many" seems like the
fifth file to the author, the third to the reader, and in code review it seems so to
nobody — there they discuss the edit, not the folder.

### 1.2 What it costs and when to pay

Moving a file into a subfolder changes the **import path** (function names — not, see
above), that is, it still touches the callers. In a shared library this is an edit to every
project at once; in a project — imports across the code.

Hence the order:

- **a new group of files** — a subfolder right away, if it is already visible that there
  will be more than two leaf objects;
- **an existing group** — moves when it is being edited anyway, not in a separate pass
  "to tidy up": renaming for style costs conflicts in others' branches more than it
  delivers.

⚠ **One long file does not require a folder.** The feature is exactly **a group**: three or
more leaf objects of one sub-object. A lonely `http_log_json.py` has nowhere to move.

## 2. Example

❌ `http/log/http_log_json.py` with a subfolder for one leaf object.
✅ `http/http_log_json.py` until the chain holds three objects and a sub-object has more than two leaves.
