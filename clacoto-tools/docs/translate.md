# Proofreading a translation: spelling, false friends, meaning

A site's translation from Russian into Ukrainian (wt-intel, 170 thousand characters) went
through three rounds of edits. Each caught its own, and not one tool alone coped
on its own. Hence a pipeline of four modules: three search, one merges.

| Step | Module | What it catches | What it does not catch |
|-----|--------|-----------|---------------|
| 1 | `clacoto_tools/text_/text_grammar.py check` | words not from the dictionary («вопрос», «именно» — Russian words inside Ukrainian text), agreement («без всякій теми»), the u/v alternation, і/й | a word that exists in Ukrainian but means something else |
| 2 | `clacoto_tools/translate_/translate_falsefriend.py scan` | false friends and calques by a dictionary: «лист» (a letter, not a sheet), «маєток» (an estate, not a property), «сварка» (a quarrel), «ні один», «поза панелі» | something new that is not in the dictionary |
| 3 | `clacoto_tools/translate_/translate_review.py` | meaning: nonsense, a botched gender, an inverted phrase — a model, under a guard | nothing reliably: these are candidates, the list is read |
| 4 | `clacoto_tools/translate_/translate_fixes.py merge` | merges the edits of all hands | — |
| 5 | `clacoto_tools/text_/text_grammar.py apply` | applies only to the visible text | — |

```bash
cd clacoto; export PYTHONPATH=.
python3 -m clacoto_tools.text_.text_grammar check site/index.html --json lt.json
python3 -m clacoto_tools.translate_.translate_falsefriend scan site/index.html --fixes ff.json
set -a; . .clacoto/.env; set +a
.venv/bin/python3 -m clacoto_tools.translate_.translate_review site/index.html --out rv.json
python3 -m clacoto_tools.translate_.translate_fixes merge ff.json rv.json agent*.json --file site/index.html --out ok.json
python3 -m clacoto_tools.text_.text_grammar apply site/index.html --fixes ok.json
```

## ⚠⚠ The pitfalls this already cost time on

- **A straight apostrophe in a JS literal** («зв'язує» inside `'…'`) closed the string and
  dropped the whole map script — the graph would have stopped working. `apply` now
  escapes the replacement in place, `merge` turns a `'` between letters into a `’`.
- **A short edit before a long one** ("Кіев→Київ" before "Кіев, тел.→Київ, тел.")
  gave 93 misses out of 1642. `merge` sorts from a long `from` to a short one.
- **LanguageTool suggests the nearest by letters**, not by meaning: "вопрос →
  ворог" (it proposed "enemy" for "question"). The hint is chosen by the reader.
- **After three rounds LanguageTool, on text clean by its measure, was full of false friends**
  («Правило листа», «аналітика з одного маєтку», «сварка, садова техніка»,
  «студія названа ім'ям господині» — about a real person; they all mean something else than they look). They were seen only by a human at
  the proofread — hence the `translate_falsefriend`. A type of error found by an eye
  is entered as a rule into `translate_falsefriend_ru_uk.json`, so that next
  time the mechanics catch it.
- **Quotes of sources** («Звоните», «собираем, ось-ось отправим» — Russian client quotes) are Russian
  deliberately. Neither a dictionary nor a model tells a quote from the author's text.
- **A check after apply is mandatory**: the markup's skeleton (everything except the visible
  text) is reconciled with the original byte for byte, JS is parsed by `node -e "new Function(…)"`.
- **To a sub-agent — a piece of ~600 lines, not 1500**: pieces of 570 finds went
  for more than an hour each, and the fanout by default waited an hour.
