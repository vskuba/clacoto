"""Live: real documents through mcp_openapi.

Run with MCP_OPENAPI_LIVE=1 — skipped otherwise. Loads api.weather.gov's own
OpenAPI document, registers three supported read tools, and calls one that needs
no required arguments (the alerts list). The Stripe and GitHub documents are the
size test: they load and list within seconds and well under 500 MB, and adding
three operations stays under 2 s — no calls to those APIs, just their documents.
No personal data goes out: the default generic User-Agent is used and no auth is sent.
"""

import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import pytest
import resource

from clacoto_tools.mcp_.mcp_openapi import (mcp_openapi_input_schema, mcp_openapi_load,
                                            mcp_openapi_operations)
from clacoto_tools.mcp_.mcp_openapi_add import mcp_openapi_add
from clacoto_tools.mcp_.mcp_server import mcp_server_new
from clacoto_tools.mcp_.mcp_testing import mcp_testing_call, mcp_testing_tools

pytestmark = pytest.mark.skipif(os.environ.get('MCP_OPENAPI_LIVE') != '1',
                                reason='set MCP_OPENAPI_LIVE=1 for the live weather.gov run')

WEATHER_URL = 'https://api.weather.gov/openapi.json'
BIG_DOCUMENTS = {
    'stripe': ('https://raw.githubusercontent.com/stripe/openapi/master/openapi/spec3.json',
               'https://api.stripe.com'),
    'github': ('https://raw.githubusercontent.com/github/rest-api-description/main/'
               'descriptions/api.github.com/api.github.com.json', 'https://api.github.com'),
}


def test_live_weather_gov_read_tools():
    """Load the document, register 3 read tools, call a no-required-argument one."""
    spec = mcp_openapi_load(WEATHER_URL)
    overview = mcp_openapi_operations(spec)
    reads = [entry for entry in overview if entry['supported'] and entry['read_only']]
    assert len(reads) >= 3, f'expected at least 3 supported reads, got {len(reads)}'

    # A tool the agent can call with no arguments at all, so the call needs no guesses.
    free = None
    for entry in reads:
        plan = mcp_openapi_input_schema(spec, entry['method'], entry['path'])
        if plan['issue'] is None and not plan['schema'].get('required'):
            free = entry
            break
    assert free is not None, 'no supported read operation with an empty required set'

    chosen = [free, *[entry for entry in reads if entry is not free][:2]]
    server = mcp_server_new('weather-live', '0.1')
    result = mcp_openapi_add(server, spec, base_url='https://api.weather.gov',
                             include=[entry['operation_id'] for entry in chosen])
    assert len(result['registered']) == 3
    tools = mcp_testing_tools(server)
    assert len(tools) == 3 and all(tool.get('title') for tool in tools)

    # `free` was registered under its operation_id (or a sanitized variant of it).
    name = next(entry['name'] for entry in result['registered']
                if entry['operation_id'] == free['operation_id'])
    answer = mcp_testing_call(server, name, {})
    assert answer['is_error'] is False, answer['text']
    assert answer['structured'] is not None


@pytest.mark.parametrize('name,url_base', [(label, pair) for label, pair in BIG_DOCUMENTS.items()],
                         ids=list(BIG_DOCUMENTS))
def test_live_big_document_loads_lists_and_adds(name, url_base):
    """Stripe and GitHub documents: load + list < 5 s and < 500 MB; adding 3 operations < 2 s.

    The memory delta is the RSS growth of this process across the load + overview.
    """
    url, base_url = url_base
    before_rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    start = time.perf_counter()
    spec = mcp_openapi_load(url)
    overview = mcp_openapi_operations(spec)
    elapsed = time.perf_counter() - start
    delta_mb = (resource.getrusage(resource.RUSAGE_SELF).ru_maxrss - before_rss) / 1024
    assert elapsed < 5, f'{name} load + overview took {elapsed:.2f}s'
    assert delta_mb < 500, f'{name} load + overview grew RSS by {delta_mb:.1f} MB'
    assert len(overview) > 100, f'{name}: expected a large overview, got {len(overview)}'

    reads = [entry for entry in overview if entry['supported'] and entry['read_only']
             and entry['operation_id']]
    assert len(reads) >= 3
    server = mcp_server_new(f'{name}-live', '0.1')
    start = time.perf_counter()
    result = mcp_openapi_add(server, spec, base_url=base_url,
                             include=[entry['operation_id'] for entry in reads[:3]])
    assert time.perf_counter() - start < 2
    assert len(result['registered']) == 3, result
