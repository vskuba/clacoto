"""Every event of the catalogue has its guide, and the guide names what the catalogue names.

Search: hook event guide tests, every hook event is described
"""
import re

import pytest

from clacoto.hook_.hook_event import HOOK_EVENTS, clacoto_hook_events
from clacoto.hook_.hook_event_guide import HOOK_EVENT_GUIDES, hook_event_guide


def test_every_event_has_a_guide_and_no_guide_is_left_over():
    """The two lists name the same events; an unknown event has an empty guide."""
    assert sorted(HOOK_EVENT_GUIDES) == sorted(one.name for one in HOOK_EVENTS)
    assert hook_event_guide('NoSuchEvent') == {}


@pytest.mark.parametrize('event', HOOK_EVENTS, ids=lambda one: one.name)
def test_a_guide_has_four_texts_and_names_every_outcome(event):
    """Four full texts; every outcome of the catalogue is named in `answers`, so the page explains its own table."""
    guide = hook_event_guide(event.name)
    assert list(guide) == ['runs', 'matcher', 'receives', 'answers']
    assert all(text.strip() == text and text for text in guide.values())
    assert guide['runs'].startswith('Runs ') and guide['runs'].endswith('.')
    for outcome in event.outcomes:
        if outcome not in ('no answer', 'hook failed'):
            word = outcome.split(': ')[-1]
            assert re.search(r'\b' + word + r'\b', guide['answers']), (event.name, outcome)


def test_the_guide_travels_with_the_events():
    """`clacoto_hook_events` hands every event over with its guide."""
    assert {one['name']: one['guide'] for one in clacoto_hook_events()['events']} == {
        name: hook_event_guide(name) for name in HOOK_EVENT_GUIDES}
