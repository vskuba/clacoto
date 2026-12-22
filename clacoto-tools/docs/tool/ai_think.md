# Model answer and enum grammar — cut the thinking tail, force one value

> `ai_think_strip` keeps the text after the last closing thinking tag; `ai_gbnf_enum_grammar`
> builds a GBNF root that lets llama.cpp output exactly one of the listed answers.

Search: strip reasoning tail from a model reply, cut a think block without its opening tag, gbnf grammar for an enum answer, force a yes no answer from a local model

## 1. Purpose

Reasoning models sometimes close a thinking block without ever opening it in the delivered text
(the opening was consumed by the engine or the budget ran out). `ai_think_strip` removes that
tail at the boundary where the answer becomes ours. `ai_gbnf_enum_grammar` turns an answer list
into a grammar, so the model cannot emit anything outside the enum.

## 2. How to run

```python
from clacoto_tools.ai_.ai_think import ai_think_strip
from clacoto_tools.ai_.ai_gbnf import ai_gbnf_enum_grammar

clean = ai_think_strip('exceeded, let us stop.</think>\n\nI was thinking about our last chat...')
grammar = ai_gbnf_enum_grammar(['yes', 'no'])
# root ::= "yes" | "no"
```

There is no CLI; both functions are called at the model boundary.

## 3. How it works

`ai_think_strip` finds the **last** `</think>` and returns everything after it, trimmed. No tag
means the text is returned unchanged apart from edge whitespace; a non-string returns an empty
string. It does not look for a pair, because the opening tag is exactly what is missing on a
cut-off answer. `ai_gbnf_enum_grammar` strips and deduplicates values, escapes backslashes and
quotes, and joins them as a GBNF alternation; an empty list gives an empty string.

## 4. Known problems

1. **The closing tag arrives without an opening one.** A regex requiring a pair silently does
   nothing; look for the last closing tag instead.
2. **The last tag, not the first.** A model can quote the closing tag inside its reasoning; the
   first one would cut the answer in the middle of a quote.
3. **This is protection, not treatment.** The right fix is a server setting (an empty budget
   message or a format that carries the block into `reasoning_content`), but the server outlives
   deployments and a miss reaches a live reader.
4. **Grammar and thinking are incompatible.** With thinking enabled the model returns empty
   content; the provider turns thinking off for a grammar call, not the calling step.
5. **An empty answer list is not a grammar.** It returns `''`, which means "no constraint", not
   "no valid answer".

<!-- docs_lint:synced — written by docs_lint, do not edit
page          8e074238
ai_gbnf       c9818df1  unverified
ai_think      740a502b  unverified
-->
