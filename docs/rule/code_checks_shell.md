# Code Checks Shell — the fallback recipes for a tree without the layer

> The shell recipes that check the code rules by hand. `code_lint` covers the same ground
> in a tree that has the layer; these stay for a tree without it.

Search: shell recipe for prefix rule, find files with an action in the name, grep cyrillic in sql, find duplicate function bodies

## 1. The prefix rule

Functions violating the prefix rule, in a specific directory:

```bash
for f in <dir>/*.py; do
  base=$(basename "$f" .py); base=${base%_}   # strip the trailing underscore
  pub=$(grep -oP '^(async )?def \K[a-z_0-9]+' "$f" | grep -v "^_" || true)
  # One public function named after the file is an exception to the rule:
  # the module is already visible from the name, there is no verb to add.
  [ "$(echo "$pub" | grep -c .)" = "1" ] && [ "$pub" = "$base" ] && continue
  bad=$(echo "$pub" | grep -v "^${base}_" || true)
  [ -n "$bad" ] && echo "$f: $(echo $bad)"
done
```

The only allowed match in the output is `main` at a scheduler entry point.

## 2. Folders that outgrew a subfolder

Groups of files that outgrew a subfolder ([code folders](code_folders.md) §1) — three or more neighbors with a common start (sub-object) whose chain stretches to three or more objects:

```bash
for d in $(find <code_dirs> -type d -not -path '*/__pycache__/*'); do
  base=$(basename "$d"); base=${base%_}          # the folder is already named by the sub-object — do not count
  ls "$d"/*.py 2>/dev/null | xargs -rn1 basename | sed 's/\.py$//; s/_$//' \
    | awk -F_ -v base="$base" 'NF>=3 && $2!=base && $1"_"$2!=base {print $1"_"$2"\t"$3}' \
    | sort -u \
    | awk -F'\t' -v d="$d" '{n[$1]++} END {for (k in n) if (n[k] >= 3)
               print d": "k"_* — "n[k]" leaf objects, time for a folder "k}'
done
```

⚠ Leaf objects are counted **distinctly** (`http_log_json` and `http_log_json_open` — one object `json`): a group is made by the number of neighbor objects, not files.

⚠ A folder already named by the sub-object (`http/log/` with `http_log_*` files) is not counted: its files must repeat the chain ([code folders](code_folders.md) §1).

⚠ **This is a hint, not a ban.** The output here need not be empty: a move breaks the callers, and a group moves when it is being edited anyway (see [code folders](code_folders.md) §1.2). A line in the output means "look here", not "broken".

## 3. File and function names

Files whose name carries an action ([code](code.md) §2.1, rule 4). The output — candidates: twin words (`record`, `query`, `scan`, `watch`) can be a subject, the question "what the file is about" decides:

```bash
V='get|set|create|make|load|save|open|read|write|run|check|build|parse|send|fetch|update|delete|add|remove|copy|find|start|stop|close|generate|process|handle|convert|format|render|show|list|count|wait|apply|ensure|validate|up|down|fix|sync|import|export|edit|extract|merge|split|upload|download|install|push|pull'
find <code_dirs> -name '*.py' -not -name '__init__.py' -not -name '*_test.py' \
  | awk -F/ '{print $NF}' | sed 's/\.py$//; s/_$//' | grep -E "(^|_)(${V})(_|$)"
```

Public functions whose action stands before the object ([code](code.md) §2.1, rule 2). The output must be empty — except the entry point's `main` and names the framework calls by name (router handlers, fixtures):

```bash
V='get|set|create|make|load|save|open|read|write|run|check|build|parse|send|fetch|update|delete|add|remove|copy|find|start|stop|close|generate|process|handle|convert|format|render|show|list|count|wait|apply|ensure|validate'
grep -rnP "^(async )?def (${V})_[a-z0-9_]+" --include='*.py' <code_dirs>
```

## 4. Cyrillic names

Function names and dictionary keys in Cyrillic — across all code at once. The output must be empty. The tool parses `*.py` as a tree and therefore does not guess by layout; it catches mixed names too (`test_metadata_строкой_из_mysql`):

```bash
PYTHONPATH=. python3 -m clacoto.tool_.tool_typo --cyrillic
```

The same Cyrillic in **prose** — docstrings, comments, strings — is guarded by the whole-repo test `src/clacoto/tool_/tool_find_cyrillic_test.py` against its allowlist, not by a grep (see [code checks](code_checks.md) §3).

⚠ The tree does not see classes — the pattern catches them (`\w*` — so that mixed names do not slip away):

```bash
grep -rnP '^\s*class\s+\w*[а-яА-ЯёЁ]' --include=*.py . | grep -v "\.venv\|__pycache__"
```

Variables — by assignment. The pattern does not catch strings and comments: the name must stand as the first word in the line, and a comment starts with `#`:

```bash
grep -rnP '^\s*\w*[а-яА-ЯёЁ][\w]*\s*=[^=]' --include=*.py . \
  | grep -v "\.venv\|__pycache__"
```

Names in SQL — in code and in migrations at once. `\b` before the keyword is mandatory: without it `probe_table обязателен` from an error text counts as a table:

```bash
grep -rnP '\b(FROM|JOIN|INTO|UPDATE|TABLE|SELECT|WHERE|GROUP BY|ORDER BY)\s+`?\w*[а-яА-ЯёЁ]' \
  --include=*.py --include=*.sql . | grep -v "\.venv\|__pycache__"
```

## 5. Privates and the `__main__` hook

Files where a private function stands above a public one. ⚠ The recipe is crude and kept as a fallback: it does not see classes, methods inside classes and the `__main__` hook — the check for that is `code_.code_lint` ([code layout](code_layout.md) §1).

```bash
find <code_dirs> -name '*.py' -not -path '*/__pycache__/*' | while read -r f; do
  last_pub=$(grep -nP '^(async )?def [a-z]' "$f" | tail -1 | cut -d: -f1)
  first_priv=$(grep -nP '^(async )?def _' "$f" | head -1 | cut -d: -f1)
  [ -n "$last_pub" ] && [ -n "$first_priv" ] && [ "$first_priv" -lt "$last_pub" ] && echo "$f"
done
```

Files where the `__main__` hook does not stand at the end (check: the `if` exactly one line above the last, the file ending with a newline):

```bash
for f in $(git ls-files '*.py'); do
  ln=$(grep -n '^if __name__ == "__main__":' "$f" | cut -d: -f1)
  [ -n "$ln" ] && [ "$ln" -ne $(( $(wc -l < "$f") - 1 )) ] && echo "$f"
done
```

## 6. Docstrings and matching bodies

Public functions without a docstring ([code docstring](code_docstring.md) §1). A docstring cannot be reliably seen by a text pattern — the check parses the syntax tree:

```bash
python - <<'PY'
import ast, pathlib
for p in sorted(pathlib.Path('.').rglob('*.py')):
    if '.venv' in p.parts or '__pycache__' in p.parts: continue
    try: tree = ast.parse(p.read_text(encoding='utf-8'))
    except SyntaxError: continue
    for n in tree.body:
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) \
                and not n.name.startswith('_') and not ast.get_docstring(n):
            print(f'{p}:{n.lineno} {n.name}')
PY
```

**Module-level** functions are checked — those visible by import and subject to the prefix rule [code](code.md) §2.2. Class methods are deliberately excluded: the class describes them.

Candidates for splitting:

```bash
find <code_dirs> -name '*.py' -exec wc -l {} + | sort -rn | head -20
```

Functions with matching bodies — candidates into one pattern ([code structure](code_structure.md) §3). The trees are compared, not the text, so indentation and the docstring do not interfere:

```bash
python - <<'PY'
import ast, pathlib, collections
seen = collections.defaultdict(list)
for p in sorted(pathlib.Path('.').rglob('*.py')):
    if '.venv' in p.parts or '__pycache__' in p.parts: continue
    try: tree = ast.parse(p.read_text(encoding='utf-8'))
    except SyntaxError: continue
    for n in ast.walk(tree):
        if not isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)): continue
        body = n.body[1:] if ast.get_docstring(n) else n.body
        if len(body) < 5: continue          # short matches are noise, not a copy
        seen[ast.dump(ast.Module(body=body, type_ignores=[]))].append(f'{p}:{n.lineno} {n.name}')
for places in seen.values():
    if len(places) > 1: print(' == '.join(places))
PY
```

⚠ **This is a hint, not a ban** — like the group check above. On every found line either merge it into a pattern or explain it in the docstring ([code structure](code_structure.md) §3); do not merge across the base boundary.

⚠ Only a literal copy is caught: bodies with renamed variables the trees tell apart, and "similar with two other words" the check will miss. The features of such — by eye, per the table in [code structure](code_structure.md) §5.

## 7. Scheduler entry points

Files in the scheduler branch that are not entry points:

```bash
find <root>/cronjob -name '*.py' -not -path '*__pycache__*' \
  | while read -r f; do grep -q "__main__" "$f" || echo "not an entry point: $f"; done
```

## 8. What the recipes miss

The recipes are a fallback, not the contract: `code_lint` sees classes, methods inside a class, constants and a misplaced `__main__` hook, and it does not guess by layout. In a tree with the layer, use the machine check ([code checks](code_checks.md) §1).

## 9. Why

A tree without the layer still needs the same checks; the shell recipes cover the ground until `code_lint` is available.

## 10. Example

❌ Relying on a review to catch a missing prefix.
✅ Run the prefix recipe over the folder, then fix the function name.
