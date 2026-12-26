"""Shared fixtures of the deploy tests.

Search: deploy tests fixtures, checks environment in tests, synthetic landing.
"""
import os

import pytest

from clacoto.pipeline_ import pipeline_step_checks


@pytest.fixture(autouse=True)
def _core_checks_find_nothing(monkeypatch, tmp_path_factory):
    """In a synthetic landing the core checks answer "nothing found".

    A real landing builds their environment from the core's main checkout. A test must not
    reach that checkout: it belongs to the person, and its code is another version than the one
    under test. The checks themselves have their own tests.
    """
    def launch(core_root, checks_land):
        answer = tmp_path_factory.mktemp('checks') / 'python'
        answer.write_text("#!/bin/sh\necho 'CLACOTO_JSON:[]'\n", encoding='utf-8')
        answer.chmod(0o755)
        env = {name: value for name, value in os.environ.items()
               if name != 'CLACOTO_TESTS_FULL'}      # the real launch drops the mark too
        return {'python': str(answer), 'env': env}

    monkeypatch.setattr(pipeline_step_checks, '_integrate_checks_launch', launch)
