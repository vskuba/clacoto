"""Masking secrets in everything that leaves a run outward.

Search: mask secrets in everything leaving a run, scrub secrets from output, hide secret values in traces
Documentation: browser_scenario

**Every** line a run hands the caller passes through this: the step's trace,
the error text, the collected data. The reason is one and it is not about neatness:
Playwright quotes what was typed in its own messages (`fill("hunter2")` in the text
of a timeout), and the page shows what we ourselves typed into it — the login in the header
of the account, the mail address in the profile field. Without masking, a foreign site's password would leave
into the database through an error text and into the API answer through collected records, past all the
protection the values are encrypted for (`browser_secret`).
"""

BROWSER_SCENARIO_MASK = '***'

# A secret shorter than this is not masked: overwriting every "1" or "ok" in a text
# is more harmful than leaving it — with such a mask the journal stops being readable.
BROWSER_SCENARIO_MASK_MIN_LEN = 4


def browser_scenario_mask(text: str, secrets: dict) -> str:
    """Masks the secrets' values in a text — the journal and errors go through this.

    Search: mask secret values in a text, scrub secrets from journal and errors, hide secrets in text
    """
    if not text:
        return text

    # ⚠ Long values go first: a short login lives inside a long password
    # (`ivan` inside `ivan2024`), and masked first it would have left in the journal
    # a tail of the password (`***2024`) — exactly the thing the secret is hidden for.
    for value in sorted((str(v) for v in secrets.values()), key=len, reverse=True):
        if len(value) >= BROWSER_SCENARIO_MASK_MIN_LEN:
            text = text.replace(value, BROWSER_SCENARIO_MASK)

    return text


def browser_scenario_mask_data(data, secrets: dict):
    """
    The same masking, but over the tree of collected records.

    Search: mask secrets over the tree of records, scrub secrets from collected data, hide secrets in records

    It is needed because data arrives not as a string but as a list of dicts (`extract_rows`,
    `net_dump`, `console_dump`), and a deep walk here is not over-caution: in the login request's
    body lies a password, and in a console record — what the page printed about it.
    A flat masking would have missed both.
    """
    if isinstance(data, str):
        return browser_scenario_mask(data, secrets)
    if isinstance(data, list):
        return [browser_scenario_mask_data(item, secrets) for item in data]
    if isinstance(data, dict):
        return {key: browser_scenario_mask_data(value, secrets) for key, value in data.items()}

    return data
