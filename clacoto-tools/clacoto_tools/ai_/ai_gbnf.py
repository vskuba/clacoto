"""
GBNF grammar for an enum answer.

Search: gbnf grammar for an enum answer, force yes no answer from a local model, grammar constrained output
Documentation: ai_think

The grammar obliges the model to output **exactly one** of the listed values:
llama.cpp does not generate what is outside the grammar — so the step answer needs neither
parsing from JSON, nor re-asking, nor coaxing with a prompt "answer with exactly
one word". The price was measured on a small local model: 2 tokens, 0.35–0.6 s per step —
against ~4 s for the same question via prompt-JSON.

⚠ Grammar and thinking are incompatible: the thinking block does not fit
the grammar, and with thinking enabled the model returns empty `content` (measured
on the same node). Thinking is extinguished by the one who knows the grammar's price — the provider
(`AiProviderLocal.model_get`), not the calling step: the step knows nothing about the provider.

Assembly is here, not in the step: the grammar is knowledge about llama.cpp, while the step knows
only the answer list.
"""


def ai_gbnf_enum_grammar(values: list | tuple | None) -> str:
    """
    GBNF `root ::= "yes" | "no"` from the answer list; an empty list — an empty string.

    Search: gbnf grammar from an answer list, constrain model to enum values, grammar for a yes no question

    A repeated value is silently dropped: in the grammar it would collapse
    into one branch anyway, and a duplicate in the output only confuses the one reading
    the step metadata. A quote and a backslash in a value are escaped — otherwise
    one value with `"` would break the whole grammar.
    """
    words: list[str] = []
    for value in values or []:
        # None is "the chip is empty", not the value `"None"`: it cannot be in the answer.
        word = '' if value is None else str(value).strip()
        if word and word not in words:
            words.append(word)

    if not words:
        return ''

    body = ' | '.join(
        '"' + word.replace('\\', '\\\\').replace('"', '\\"') + '"'
        for word in words
    )
    return f'root ::= {body}'
