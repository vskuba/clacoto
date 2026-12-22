# Code Latin — names in Latin letters and English words

> There is no Cyrillic in any name — in code, schema, data keys or test names. Explanations
> addressed to a human are not names and may stay in the human's language.

Search: why names stay in latin, no cyrillic in schema or dict keys, translate a cyrillic test name, transliteration is not a name

## 1. Names — Latin letters and English words only

**There is no Cyrillic in any name — nowhere, in any project.** A name is written with
Latin letters and English words, there are no other options:

| Where | Examples of names the rule covers |
|-----|---------------------------------------------------|
| Python | variables, functions, classes, methods, attributes, file and folder names, test names |
| MySQL | tables, columns, aliases, indexes, names in migrations, value-states (`status = 'new'`) |
| Data | dict and JSON keys, API fields, request parameters, `.env` and settings keys, artifact names on disk |

**There is one exception: explanations addressed to a human.** Docstrings, comments and
message text (log, error, CLI output) may be in the human's language; the layer moves them
to English area by area ([English style](english_style.md)). The rule is about names, not
about the language of explanations: `raise ValueError("Данные пусты")` is allowed,
`данные_пусты = True` is not.

Python permits Cyrillic in names, so the ban rests not on syntax but on the fact that a
name must be typed by hand:

- `pytest -k "приватные"` requires switching the keyboard layout mid-command, and the
  familiar selection by a Latin substring will not find such a name at all;
- `grep`, `git log -S` and editor search stop working from a single layout;
- in tracebacks and CI output mixed alphabets read worse, and look-alike glyphs (`с`/`c`,
  `р`/`p`, `о`/`o`) yield names distinguishable only byte-wise.

The check is `code_cyrillic` — [code cyrillic](../tool/code_cyrillic.md).

### 1.1 A database query is the same code

**A MySQL query obeys the rule in full**: the schema, the query and the values the code
branches on.

```sql
-- ❌ the name needs quotes always, and `статус = 'новый'` arrives into the code as a comparison with Cyrillic
SELECT `имя`, `статус` FROM `заказы` WHERE `статус` = 'новый';

-- ✅
SELECT name, status FROM orders WHERE status = 'new';
```

The reasons are the same as for Python names, plus two of their own:

- **a column is a key in the code**: a query row returns `row["статус"]`, and Cyrillic from
  the schema spreads across the project's code, where nobody wrote it;
- **backticks stop being optional**: a name without them breaks in a dump, in
  `mysql_query`, in a migration and in any third-party client — and people forget them
  regularly.

⚠ **The rule does not touch string contents.** A user's name, an ad's text, a comment in
data — in any language: those are data, not names. The ban is on the schema, the query and
service values that have an `if` on them.

Transliteration does not bypass the ban: `test_nezakrytuyu_schit_ne_derzhit` reads as
neither Russian nor English. **A name is translated into words**, and the prefix comes
from the module under test — by which the selection also works:

```
test_подзадача_в_планировании_меняет_тип  ->  test_task_state_type_to_plan_covers_subtask
test_ответ_не_режется                     ->  test_task_log_shell_answer_kept_whole
test_всегда_думающей_ставим_минимум       ->  test_llm_reasoning_disable_falls_back_to_minimal
```

## 2. Why

Latin names survive keyboard-layout changes, search and tooling; transliteration is not a translation.

## 3. Example

❌ `def test_nezakrytuyu():`; `data['klyuch']`
✅ `def test_task_state_late_round_skips_closed_subtask():`; `data['key']`
