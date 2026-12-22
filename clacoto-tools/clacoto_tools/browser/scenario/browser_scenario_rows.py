"""Row-by-row collecting: a list of records from the page, not parallel lists.

Search: row by row collecting records from the page, collect a list of rows not parallel lists, scrape page rows
Documentation: browser_scenario

As separate `extract` steps the fields come as two lists — names and numbers — and
the client has to stitch them by position. A skipped value shifts everything
after, and this cannot be noticed: empty values from the gluing are thrown away, and a line
break inside a cell is indistinguishable from a record separator. On a live card list
two different records wear the same name as often as not, so the wrong pair cannot be
told apart even by eye.

Here a field is tied to its own row by markup, and the stitching is structural: a row
of the list is a record, the fields are looked for **inside it**.
"""

from clacoto_tools.browser.scenario.browser_scenario import (BROWSER_SCENARIO_ATTR_VALUE,
                                       BROWSER_SCENARIO_ROWS_LIMIT)

# How long we wait for reading one field inside an already found row. A second suffices with
# room: the node is in the tree — its presence is checked by a count, — and all that is left is to read.
# The step's overall timeout does not fit here: it would multiply by the number of rows.
BROWSER_SCENARIO_ROWS_FIELD_TIMEOUT_MS = 1000


async def browser_scenario_rows_collect(rows, fields, timeout: int, depth: int) -> list:
    """
    The list of records: one row per `rows` match, the fields are looked for inside the row.

    Search: one record per row match fields inside the row, collect page rows, scrape rows into records

    We wait for the first row to appear, not each one: a list is either drawn or it is not, and
    a wait per element would stretch the step into a timeout per row.

    An empty list is not an error: "there are no records" is the same answer as "there are
    thirteen records", and falling here would mean making the client tell a breakdown from
    emptiness by the text.
    """
    try:
        await rows.first.wait_for(timeout=timeout)
    except Exception:
        return []

    total = min(await rows.count(), BROWSER_SCENARIO_ROWS_LIMIT)
    out = []
    for index in range(total):
        row = rows.nth(index)
        record, keep = {}, True
        for field in fields:
            value = await _field_value(row, field, timeout, depth)
            # A mandatory field is empty — the row fit the row selector by a substring match:
            # a table header, a separator, an ad block. We do not count it a record,
            # otherwise there would be nothing to tell such a row from a real one.
            if field.mandatory and not value:
                keep = False
                break
            record[field.name] = value
        if keep:
            out.append(record)

    return out


async def _field_value(row, field, timeout: int, depth: int):
    """
    One field's value inside a row: text, attribute, or a nested list.

    **Inside the row we wait for nothing.** We have already waited for the row, the markup is drawn;
    a field that is not there now will not be there in ten seconds either. Waiting here is
    not just useless — it adds up: a missing field, multiplied by the number
    of rows, gives a step hours long. Caught on a live page: a trial collect with a wide
    row selector did not fit even in two minutes. So we check presence by a count, and
    read with a short deadline — the node is already in the tree.

    The absence of an element — an empty string, not a refusal: for a field without a
    `mandatory` mark a skip is legal, and half of the cards in a list usually differ
    from the other half by something.

    We count the depth here too, although the schema has already checked it: the collect is called
    recursively, and a second counter costs less than trusting that nothing up top
    will change.
    """
    if field.fields and depth > 0:
        return await browser_scenario_rows_collect(
            row.locator(field.selector), field.fields, timeout, depth - 1)

    found = row.locator(field.selector)
    try:
        if await found.count() == 0:
            return ''

        target = found.first
        if field.attribute == BROWSER_SCENARIO_ATTR_VALUE:
            # The value of a form field, not a markup attribute: see the note at the constant.
            return (await target.input_value(
                timeout=BROWSER_SCENARIO_ROWS_FIELD_TIMEOUT_MS) or '').strip()

        if field.attribute:
            return (await target.get_attribute(
                field.attribute, timeout=BROWSER_SCENARIO_ROWS_FIELD_TIMEOUT_MS) or '').strip()

        return (await target.inner_text(
            timeout=BROWSER_SCENARIO_ROWS_FIELD_TIMEOUT_MS)).strip()
    except Exception:
        return ''
