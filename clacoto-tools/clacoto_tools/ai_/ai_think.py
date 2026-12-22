"""Thinking tail in the model answer: cut at the entrance, by one rule.

Search: thinking tail in model answers, cut the think block at the entrance, strip reasoning preamble from the reply
Documentation: ai_think

## ⚠⚠ WHY: the closing tag arrives without an opening one

Reasoning models write the train of thought in `think>…</think>` and only then the answer.
Usually the engine separates it itself and puts it into `reasoning_content`, leaving
clean text in `content`. But when thinking is **cut off** — by a limit or because
it was switched off for good — the server appends its farewell phrase and closes
the tag, while the opening one is absent from the output entirely:

    exceeded, let's stop and write the final answer now.</think>

    I was thinking about our last chat…

⚠ On llama.cpp this is **not a rare case but every answer**. Thinking there is extinguished by
`--reasoning-budget 0`, and the "budget exhausted" branch fires immediately, before the first
token: the phrase from `--reasoning-budget-message` always arrives. Measured on
prod — 5601 answers out of 5601, including all successful ones.

## ⚠ Why "everything after the last tag", not a pair

The temptation is the regex `think>.*?</think>`. It requires a **pair**, and there is no pair here,
so it silently finds nothing: the string passes on as is. That is what happened —
`_json_str_clean` had exactly such a one, and JSON parsing was saved only by the brace search
`{…}`, which discarded the garbage along the way. A text answer had nothing to save it, and into the letter pool
went a draft starting with "exceeded, let's stop…".

So we look for the **last** closing tag and take everything after it. No tag —
the text is not touched.

⚠ Exactly the last, not the first: a model, while thinking, can write `</think>`
inside the reasoning (for example, retelling markup). Take the first —
and we would cut the answer in the middle of a foreign quote.

## ⚠ This is protection, not treatment

The right place for the fix is server settings: an empty
`--reasoning-budget-message` or a format where the engine itself carries the block into
`reasoning_content`. But the server lives apart from the code and survives its deployments, and
the price of a miss here is text going to a live person. So we cut on our side, at
the boundary where the model answer first becomes ours.
"""

# Closing thinking tag. The opening one is not needed: on a cut-off it is absent.
AI_THINK_MARK = '</think>'


def ai_think_strip(text: str) -> str:
    """Model answer without the thinking tail.

    Search: answer without the thinking tail, cut think tags from the model reply, remove the reasoning block

    Args:
        text: what the model returned.

    Returns:
        str: everything after the last `</think>`, trimmed at the edges. No tag —
        the same text, only without edge whitespace.

    ⚠ A non-string is returned as an empty string, not dropping the call: what arrives here
    is a model answer, and `None` on a connection break is an ordinary outcome.
    """
    if not isinstance(text, str) or not text:
        return ''

    marker = text.rfind(AI_THINK_MARK)

    return (text[marker + len(AI_THINK_MARK):] if marker >= 0 else text).strip()
