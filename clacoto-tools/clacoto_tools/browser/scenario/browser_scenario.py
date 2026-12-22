"""A scenario is a sequence of actions on a page and their verification.

Search: scenario is a sequence of actions and verification, define a page scenario, steps and their checks
Documentation: browser_scenario

Only the scenario's schema and variable substitution live here. No Playwright, no MySQL:
both sides read the file — the one that executes the scenario (`browser_scenario_run` in
the container), and the one that stores it and checks it on saving (the web app with
the database). Two copies of one schema would diverge at the first edit.

A scenario is deterministic: no step "looks for something similar". The selector must match
exactly one element (`page.locator` in strict mode), the waiting is set explicitly,
and the timeout — each step has its own. A scenario that worked by accident is worse
than a fallen one: a fallen one opens a task for rewriting, an accidental one silently lies.

**A password is not stored in a scenario.** The values arrive at the run: `variables`
land in the journal, `secrets` — do not, they are smeared out in the error texts
(`browser_scenario_mask`), and the step itself is journaled before the substitution, that is as
`{{password}}`.
"""

import random
import re

from pydantic import BaseModel, Field, field_validator, model_validator

# Action → the fields without which it is meaningless. The list is closed: what is not here,
# a scenario cannot do, and the scenario's author (a person in a form or an LLM)
# will see the schema's refusal, not a silently skipped step.
BROWSER_SCENARIO_ACTIONS = {
    'goto':        ('url',),
    # A click at the element's center; `value` "x,y" — at the element's point (pixels from its
    # top left corner). A point clicks what the selector does not reach:
    # the captcha widget's cross-domain iframe is hit through a mouse hit-test.
    'click':       ('selector',),
    # Hovering is a separate action, not "a click without pressing": submenus and pop-up
    # tooltips open exactly by `mouseover`, and a click at an item that is not yet
    # on screen falls before the page has time to show it.
    'hover':       ('selector',),
    'fill':        ('selector', 'value'),
    'type':        ('selector', 'value'),
    'press':       ('key',),
    'select':      ('selector', 'value'),
    'wait_for':    ('selector',),
    'wait_url':    ('url',),
    'wait_ms':     ('value',),
    # Waiting by a sign, not by the clock. `wait_ms` is "wait just in
    # case": on a fast page it wastes time, on a slow one it
    # does not wait enough. These two wait exactly for what they wait for.
    'wait_stable': (),              # value — how many ms of DOM calm to count as the end of drawing
    'wait_text':   ('value',),      # selector is optional: empty — search across the whole page
    # Waiting for the human before the Turnstile captcha. `selector` — the token field, `value`
    # "grace_ms,budget_ms": how long to wait for a quiet pass and how much total to give
    # the person (wall clock, not `timeout_ms` — that one is cut by the engine to 45–120 s).
    'wait_turnstile': ('selector',),
    'scroll':      ('value',),
    'extract':     ('selector', 'name'),
    # Row-by-row collect: `selector` — the list's row, `fields` — what to take inside it.
    # A separate action, not a mode of `extract`, because it returns something else:
    # `extract` gives a string, this one — a list of records.
    'extract_rows': ('selector', 'name', 'fields'),
    # The page's readable text under the name `name` — what a person sees, without
    # the markup. `extract` does not fit this: it answers the question "what is in this
    # element", and here the question is "what is this page about at all", and the answer to it is needed
    # by the model, not by a selector.
    'read_text':   ('name',),
    'assert_text': ('selector', 'value'),
    # Files. The path — inside the very container where the browser lives: into the form field
    # a file of its filesystem is substituted, and what is downloaded lands there too.
    'upload':      ('selector', 'value'),   # value — a path; several — comma-separated
    'download':    ('selector', 'name'),    # press and await a file, the name and path → into `name`
    # The network intercept: with what the page talks to the server.
    #
    # WHY. A scenario can press a button, but cannot answer the question "and where does it
    # post to". Meanwhile that is exactly what is needed when a scenario wants to be **replaced**
    # by an HTTP request: a chat page, sending a message, adding to favorites —
    # all of them are expensive (tens of seconds of a live browser), and all reduce to one
    # request, if this request is known.
    #
    # A live case: sending a line into a third-party site's chat by a scenario cost 60
    # seconds per message (a run's measurement). The site has no chat API documentation
    # at all, the page is single-page, and there was nothing to find the posting address with: `extract`
    # awaits the element **visible**, and `<script>` and `input[type=hidden]` are invisible
    # always. Hence these two actions.
    #
    # ⚠ There are two of them, not one, and this reads as work: "watching → click → capture".
    # With one action one would have to either write always (extra records in the journal
    # of every run) or guess when to stop.
    'net_watch': (),            # value — a filter by URL; empty — write everything
    'net_dump': ('name',),      # name — where to lay it; value — a filter over what was captured
    # The page's own journal — with the same pair "watching → capture". It answers the question
    # the step's trace cannot answer: a step fell not because the selector
    # is bad, but because the page's own JavaScript did not work.
    'console_watch': (),        # value — a filter by text; empty — write everything
    'console_dump': ('name',),  # name — where to lay it; value — a filter over what was captured
}

# What the action lays into `extract` and in what form. ⚠ **One source of truth for two
# shores.** The answer's form is asked not only by the run, but also by the one handing
# clients the list "what this scenario can return"; a copied fork of
# `if action == …` assembled there would lag behind this table on every new action —
# and a new data collect would silently not appear in the list.
#
# `text` — a string (several matches glued by newlines), `rows` — a list of records.
BROWSER_SCENARIO_RETURNS = {
    'extract': 'text',
    'extract_rows': 'rows',
    'read_text': 'text',
    'download': 'text',
    'net_dump': 'rows',
    'console_dump': 'rows',
}

# How many requests we keep per run. A chat page sends dozens of them (pictures,
# analytics, status polls), and without a cap the run's trace would swell to
# uselessness. Two hundred — with a margin for any parsing.
BROWSER_SCENARIO_NET_LIMIT = 200

# How many characters of the request's body we take. The body is needed to repeat the request on one's own
# strength; whole it can be a megabyte (a file upload), and such has no place
# in the journal.
BROWSER_SCENARIO_NET_BODY_LIMIT = 4000

# Which headers we record. ⚠ **The list is closed, and this is about safety, not
# about volume.** The headers host `cookie` and `authorization` — the session itself; should
# they leave into `extract`, someone else's session would land in our database and in the API answer in open
# text. Here only what is needed to repeat the request: how the body
# is encoded and with what the page declares itself.
# Whose answers' bodies we read. ⚠ Not all: downloading pictures and scripts would mean
# holding megabytes for a journal record nobody will read. The application's refusal
# lives in JSON or in text.
BROWSER_SCENARIO_NET_BODY_TYPES = ('json', 'text/', 'xml')

BROWSER_SCENARIO_NET_HEADERS = ('content-type', 'x-requested-with', 'accept',
                                'origin', 'referer')

# 10 s per step: that is how long Playwright awaits an element's appearance before admitting
# that the layout changed. More — and a fallen scenario hangs for minutes instead of
# quickly opening a task for repair.
BROWSER_SCENARIO_STEP_TIMEOUT_MS = 10000

BROWSER_SCENARIO_STEP_LIMIT = 100

# The pace: a pause before each step, random within these bounds (`browser_scenario_pace`).
#
# ⚠⚠ Not zero. A browser without pauses does a dozen actions per second — a person cannot
# do that, and for a site this is a tell brighter than any header: the print
# can be faked, a non-human rhythm — cannot.
#
# ⚠ The numbers — from watching a person at a form: read a field, move the gaze,
# type — that is hundreds of milliseconds, not units. The upper bound is held within
# two seconds, so a ten-step scenario does not drag out for half a minute.
# The actions next to which a human pause is not placed: they are
# a wait themselves, and a pace around them would give a pause before a pause (see
# `browser_scenario_pace`).
BROWSER_SCENARIO_PACE_SKIP = ('wait_ms', 'wait_for', 'wait_stable')

BROWSER_SCENARIO_PACE_MIN_MS = 400
BROWSER_SCENARIO_PACE_MAX_MS = 1800

# Under which layout the scenario was written.
#
# ⚠⚠ This is the SCENARIO's property, not a launch's whim. A site serves a phone another
# layout: columns into one, step buttons drawn twice and the extra one hidden,
# some blocks collapse. Steps written by the desktop markup, in a narrow
# window find the wrong thing or find nothing at all — and fall by timeout, and it looks
# like "the site broke".
#
# ⚠ `any` — the default and means "the layout plays no role": so are marked
# the probe, the category collect, the checks. It does not lift a ban, but says
# there is nothing to pick from.
#
# ⚠ The print and the scenario are a pair. Who hands a phone print to a card,
# owes it a mobile scenario too; the other way round — likewise.
BROWSER_SCENARIO_DEVICES = ('any', 'desktop', 'mobile')

# The variable names — letters, digits and an underscore only: the substitution goes into
# selectors and URLs, where curly braces occur on their own there too (CSS, JSON).
BROWSER_SCENARIO_VAR_RE = re.compile(r'\{\{\s*([A-Za-z0-9_]+)\s*\}\}')

# `value: "@src"` at `extract` — take the attribute, not the text. Otherwise a picture's address
# is unreachable: `<img>` has no text, and the step would return an empty string.
BROWSER_SCENARIO_ATTR_MARK = '@'

# The name `value` — a special one: at a form field we read not the attribute, but the current value.
# `get_attribute('value')` returns what stood in the markup on load, and at fields
# filled by a script it returns empty. In the wild this is how any card drawn
# by JavaScript behaves: in the accessibility tree the value is visible (`textbox: Vera`),
# and the attribute is not there at all — the collect would silently return empty strings. `<input>` has no text either,
# so without this branch a form field's values are unreachable by anything.
BROWSER_SCENARIO_ATTR_VALUE = 'value'

# The fields' nesting cap at `extract_rows`. Nesting is needed for a list inside
# a record — a card's photographs, its labels — and two levels suffice for it.
# The limit is not from greed: each level multiplies the page's request count by
# the found rows' count, and a tree downward turns one step into thousands of calls.
BROWSER_SCENARIO_FIELDS_DEPTH = 3

# How many rows we take from one `extract_rows`. A site's list can be endless
# (a feed with lazy loading), and without a cap the step would drag the whole feed into one answer.
BROWSER_SCENARIO_ROWS_LIMIT = 500


class BrowserScenarioField(BaseModel):
    """
    One record field of `extract_rows`: what to take inside a list's row.

    The selector here is **relative** — searched inside its own row, not across the whole
    page. That is the whole point of the row-by-row collect: the fields' suture comes out
    structural, not positional. As separate `extract` steps it is positional —
    the names and cities arrive as two lists the client sutures by number, and
    an empty value in one of them shifts everything after it, without a single error.

    `attribute` — take the attribute instead of the text (`href`, `src`). At `extract`
    an `@` mark in the value serves this; here the field is separate, because the field's description is
    a structure anyway, and hiding the meaning in a string's prefix is worth nothing.

    `mandatory` — a row without this field is not a record and does not land in the answer.
    Needed to filter out what matched the row's selector by coincidence:
    a table's heading, a separator, an ad block. Without such a sign they
    would arrive as records with empty fields, and telling them from real ones would be
    impossible.

    `fields` — a nested list: the field is itself a list of records (a card's
    photographs, its labels). The depth is limited by `BROWSER_SCENARIO_FIELDS_DEPTH`.
    """

    name: str = Field(min_length=1, max_length=50)
    selector: str = Field(min_length=1, max_length=500)
    attribute: str = Field('', max_length=50, description='Take the attribute instead of the text')
    mandatory: bool = Field(False, description='No value — the row is not a record')
    fields: list['BrowserScenarioField'] = Field(default_factory=list)


class BrowserScenarioStep(BaseModel):
    """One step. The fields are common for all actions, the required ones — by the table above."""

    action: str
    selector: str = Field('', max_length=500, description='CSS or text=… — exactly one element')
    url: str = Field('', max_length=1000)
    value: str = Field('', max_length=2000,
                       description='Text, list option, ms, pixels; for extract "@src" — the '
                                   'attribute, for click "x,y" — a point inside the element')
    key: str = Field('', max_length=50, description='Enter, Control+a')
    name: str = Field('', max_length=50, description='Under which name to lay the extract result')
    timeout_ms: int = Field(BROWSER_SCENARIO_STEP_TIMEOUT_MS, ge=100, le=120000)
    optional: bool = Field(False, description='The step may not fire — the run will continue')
    # ⚠⚠ The sign of the **last, irreversible** step: pressing "Place order",
    # "Send", "Pay". Before it the scenario can be run as many times
    # as one likes — it only looks and fills; after it, on that side, a
    # order appeared, and it cannot be cancelled.
    #
    # The field is read by OUR executor, not the container: it simply does not send
    # the tail, starting from this step. That is how the rehearsal ("fill and show") and
    # the sending are one and the same scenario, not two diverging ones.
    submit: bool = Field(False, description='The irreversible step: pressing "checkout"')
    # ⚠⚠ A frame AFTER this step. It is needed where a form is filled in several
    # sittings: the delivery page, the payment page, the confirmation. One frame at the
    # end shows the last of them, and there is nothing to check what left
    # on the first one with — and the mistakes usually live there.
    #
    # The field is read by OUR executor: it cuts the scenario by these steps and shoots
    # a frame between the segments, on one live session. The container about the scenario's
    # frames knows nothing.
    shot: str = Field('', max_length=120,
                      description='Shoot a frame after the step; the text — a signature')
    # ⚠⚠ WHAT to shoot, not only how to sign it. A frame of the whole page
    # answers the question "what is going on", but poorly answers "what
    # got filled": a long form shrinks in the preview so that four frames
    # of different steps look the same — a white top, a dark bottom. Caught
    # by eye on live checkout frames.
    #
    # ⚠ Empty — the whole page, as it was: the sign is additional, and scenarios
    # without it keep working as before.
    shot_selector: str = Field(
        '', max_length=400,
        description='What to shoot in the frame; empty — the page whole')
    fields: list[BrowserScenarioField] = Field(
        default_factory=list, description='Only at extract_rows: what to take inside a row')

    @field_validator('action')
    @classmethod
    def _action_check(cls, value: str) -> str:
        if value not in BROWSER_SCENARIO_ACTIONS:
            raise ValueError(f'action: expected one of {", ".join(sorted(BROWSER_SCENARIO_ACTIONS))}')
        return value

    @model_validator(mode='after')
    def _fields_check(self):
        for field in BROWSER_SCENARIO_ACTIONS.get(self.action, ()):
            value = getattr(self, field, '')
            # We check lists as lists. Through `str()` an empty list gives "[]" —
            # a non-empty string, — and the required field `fields` would count as
            # filled: `extract_rows` without a single field would pass the schema and
            # return records without content.
            empty = not value if isinstance(value, list) else not str(value).strip()
            if empty:
                raise ValueError(f'{self.action}: field {field} is not filled')
        if self.action in ('wait_ms', 'scroll') and not self.value.strip().lstrip('-').isdigit():
            raise ValueError(f'{self.action}: value must be a number')
        # At `wait_stable` the number is optional (empty — the calm's default), but if
        # it is there, it must be a number: "2s" would pass the schema and fall at the
        # run, having spent a session.
        if self.action == 'wait_stable' and self.value.strip() and not self.value.strip().isdigit():
            raise ValueError('wait_stable: value must be a number of milliseconds')
        # Fields belong to their own action only: at the neighbors they would silently do nothing, and
        # the scenario's author would think the collect is configured.
        if self.fields and self.action != 'extract_rows':
            raise ValueError(f'{self.action}: fields belong to extract_rows only')
        if self.action == 'extract_rows':
            _fields_depth_check(self.fields, BROWSER_SCENARIO_FIELDS_DEPTH)
        return self


class BrowserScenario(BaseModel):
    """The scenario whole. `goal` is no decoration: by it the agent will rewrite the steps,
    when the site's layout changes and the goal stays the same."""

    name: str = Field(..., min_length=1, max_length=100)
    goal: str = Field('', max_length=255)
    # Under which layout the steps were written; `any` — the layout plays no role.
    #
    # ⚠⚠ The run itself does not steer by this field: the container will execute what it is given, with any
    # window. The field answers the question "whom to give this scenario to", and
    # the one who picks a scenario for a card asks it.
    device: str = Field('any', max_length=10)
    steps: list[BrowserScenarioStep] = Field(..., min_length=1, max_length=BROWSER_SCENARIO_STEP_LIMIT)

    @field_validator('device')
    @classmethod
    def _device_check(cls, value: str) -> str:
        if value and value not in BROWSER_SCENARIO_DEVICES:
            raise ValueError(
                f'device not in the list: {", ".join(BROWSER_SCENARIO_DEVICES)}')

        return value or 'any'


def browser_scenario_split(steps: list) -> tuple:
    """To split the steps into "before the sending" and "the sending itself".

    Search: split steps into before sending and the sending, separate the submit step, split scenario at the send

    Returns:
        `(before, sending)` — two lists. There is no `submit` step at all: the whole work
        lands in the first list, the second is empty.

    ⚠⚠ This is done by OUR code, not the container. The rehearsal is not a separate browser
    mode, but the same scenario without the tail: fill the form, shoot a frame and
    stop before the button. Two different scenarios ("with a press" and "without")
    would diverge at the selector's first edit, and the rehearsal would check not what
    goes to the site.

    ⚠ It splits by the FIRST `submit`: everything after it — is also the sending (the
    "thank you" page, the order number's check), and running that without a press
    is meaningless.
    """
    rows = list(steps or [])
    for at, step in enumerate(rows):
        flag = step.get('submit') if isinstance(step, dict) else getattr(step, 'submit', False)
        if flag:
            return rows[:at], rows[at:]

    return rows, []


def browser_scenario_pace(steps: list, low: int = BROWSER_SCENARIO_PACE_MIN_MS,
                          high: int = BROWSER_SCENARIO_PACE_MAX_MS) -> list:
    """The same steps, but with human pauses between them; a new list.

    Search: steps with human pauses between them, add human pacing to steps, pace the scenario

    Args:
        steps: the scenario's steps as dicts.
        low, high: the pause's bounds in milliseconds. Both zeros — return as is.

    Returns:
        A list of steps where between neighbors a `wait_ms` is inserted with a random
        duration from the range.

    ⚠⚠ THE SITE SEES THE RHYTHM. A browser without pauses does a dozen actions per second —
    a person cannot do that, and for a protection this is a tell brighter than any header:
    the print is forged by headers, a non-human rhythm — is not. Protections
    look exactly here, because such a rhythm does not arise by accident.

    ⚠⚠ The pauses are inserted as STEPS, not as waiting inside the executor. Three
    reasons, and each is weightier than convenience: `wait_ms` understands ANY container
    version (and it can be someone else's and updates not on our schedule);
    the pause is visible in the run's trace, that is a person sees it was there; and
    the scenario's split into segments (`browser_scenario_stages`) keeps
    working — the pauses travel with their own steps.

    ⚠ The spread is obligatory. An even 800 ms between each step — as much a machine's
    tell as their absence: a live rhythm is uneven.

    ⚠ There is no pause before the first step: the page is not open yet, there is nothing
    to wait for there and nobody.

    ⚠⚠ NEXT TO SOMEONE ELSE'S PAUSE one's own is not placed. A scenario is written with its own
    waits ("after the transition wait 4 s until it draws"), and a pace
    inserted mechanically before each step ringed them with its own: in the trace
    went "pause 0.9 s → pause 4.0 s → pause 1.6 s", three lines where the meaning
    is one. A measurement on a live scenario: 40 steps turned into 79, and 25 of them
    were pauses flush against pauses.

    The price is not only in reading. A long scenario is run ONE STEP per trip into
    the container — every extra pause is an extra HTTP query and an extra record
    in the runs' journal.

    ⚠ The rhythm does not suffer meanwhile: someone else's pause IS a pause, the site sees it
    the same. The delay between two actions stays always — only it changes, that
    we do not add a second one to an already existing.

    ⚠ Inverted bounds are straightened silently — that is a typo in a setting, not
    a reason not to let the scenario pass.
    """
    rows = list(steps or [])
    low, high = max(0, int(low or 0)), max(0, int(high or 0))
    if low > high:
        low, high = high, low
    if not high or len(rows) < 2:
        return rows

    out = [rows[0]]
    for step in rows[1:]:
        # ⚠ We look at BOTH sides: a pause is needed neither before a step that is
        # a wait itself, nor after such a step. Checking one side would have left
        # half of the extras — those that go after someone else's pause.
        if not _pace_waits(out[-1]) and not _pace_waits(step):
            out.append({'action': 'wait_ms',
                        'value': str(random.randint(low, high)),
                        # ⚠ The pause must not drop the run: it is a rhythm's decoration,
                        # not work, and its refusal is no reason not to place an order.
                        'optional': True})
        out.append(step)

    return out


def browser_scenario_stages(steps: list) -> list:
    """To cut the steps into segments by the `shot` sign.

    Search: cut steps into segments by the shot sign, split scenario into stages, segment steps by screenshots

    Returns:
        `[(steps, signature, selector), …]`. The selector — what to shoot in the frame;
        empty means "the page whole".

    A shop's form is rarely filled in one sitting: the product page, the delivery
    page, the payment page. One frame at the end shows the last one, and
    checking what left on the first one is impossible — and the mistakes usually live there.

    Returns:
        A list of pairs. The last segment's signature is empty, if there is no step with
        `shot` on it — such a frame the caller signs himself ("the form is filled").

    ⚠⚠ It cuts by OUR code, not the container. The segments are run in turn on ONE
    live session (`keep_session`), and between them a frame is shot. Were we to ask
    the container for the frames, it would have to know where to lay them and under what
    name — that is, to know about orders.

    ⚠ A step with `shot` enters its OWN segment, not starts the next: a frame
    is shot after it, and "filled the name → shot" reads exactly so.
    """
    stages, batch = [], []
    for step in list(steps or []):
        batch.append(step)
        mark = (step.get('shot') if isinstance(step, dict)
                else getattr(step, 'shot', ''))
        if mark:
            # ⚠ The frame's selector travels with the signature: the caller shoots by
            # it and must not know from which step it came.
            where = (step.get('shot_selector') if isinstance(step, dict)
                     else getattr(step, 'shot_selector', ''))
            stages.append((batch, str(mark), str(where or '')))
            batch = []

    if batch:
        stages.append((batch, '', ''))

    return stages


def browser_scenario_variables_used(scenario: BrowserScenario) -> list[str]:
    """The names of all the scenario's `{{variables}}` in order of appearance, without repeats.

    Search: names of all scenario variables in order, which variables does the scenario use, list scenario placeholders
    """
    names: list[str] = []

    for step in scenario.steps:
        for text in (step.selector, step.url, step.value, step.key):
            for name in BROWSER_SCENARIO_VAR_RE.findall(text):
                if name not in names:
                    names.append(name)
        for name in _fields_variables(step.fields):
            if name not in names:
                names.append(name)

    return names


def browser_scenario_variables_missing(scenario: BrowserScenario, values: dict) -> list[str]:
    """What is missing for the run.

    Search: what is missing for the run, missing scenario variables, which values are not provided

    It is checked before the first step, not along the way: otherwise a login scenario would have
    had time to open the form and only at the password to report that it was not passed.
    """
    return [name for name in browser_scenario_variables_used(scenario) if name not in values]


def browser_scenario_render(text: str, values: dict) -> str:
    """Substitutes the values. An unknown name stays as is — about it already
    said `browser_scenario_variables_missing`, and falling a second time is worth nothing.

    Search: substitute values into the scenario, fill scenario variables, render the scenario with values

    """
    if not text:
        return text

    return BROWSER_SCENARIO_VAR_RE.sub(lambda m: str(values.get(m.group(1), m.group(0))), text)


def browser_scenario_step_target(step: BrowserScenarioStep) -> str:
    """What the step looked at — for the journal. A string before the substitution: the values
    of variables do not land in the journal, and `{{password}}` reads as it is.

    Search: what the step looked at for the journal, step target before substitution, the step target label

    """
    return step.url or step.selector or step.key or step.value


def _fields_variables(fields) -> list[str]:
    """The `{{variables}}` in the fields' tree selectors, nested lists included, without repeats."""
    names: list[str] = []
    for field in fields or ():
        for name in BROWSER_SCENARIO_VAR_RE.findall(field.selector):
            if name not in names:
                names.append(name)
        for name in _fields_variables(field.fields):
            if name not in names:
                names.append(name)
    return names


def _fields_depth_check(fields: list, left: int) -> None:
    """
    The fields' nesting no deeper than allotted. Otherwise — the schema's refusal, not silence.

    We count at parsing, not at the run: a scenario with a fields' tree downward would have passed
    the save and fallen only at the client, mid-collect. Each level multiplies
    the page's call count by the found rows' count, and the depth here is not taste, but
    a limit, past which one step turns into thousands of queries.
    """
    if not fields:
        return
    if left <= 0:
        raise ValueError(f'extract_rows: fields nested deeper than {BROWSER_SCENARIO_FIELDS_DEPTH} levels')
    for field in fields:
        _fields_depth_check(getattr(field, 'fields', None) or [], left - 1)


def _pace_waits(step) -> bool:
    """Is this step a wait itself? Then a pace next to it is not needed.

    ⚠ We take three actions, not one `wait_ms`: a wait by a sign
    (`wait_for`, `wait_stable`) delays the same, and a pause before it — the same
    pause before a pause. `wait_url` and `wait_text` are NOT included here on purpose: they
    await an event that may indeed not happen instantly, and a human
    delay before them is meaningful.

    ⚠ A step arrives both as a dict (that is how `browser_scenario_pace` edits it) and
    as a model — hence `get` with a backup `getattr`.
    """
    action = step.get('action') if isinstance(step, dict) \
        else getattr(step, 'action', '')

    return str(action or '') in BROWSER_SCENARIO_PACE_SKIP
