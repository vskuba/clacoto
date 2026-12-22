"""All routers of the browser container in one include.

Search: all routers of the browser container in one include, combine the container routes, the browser api router bundle
Documentation: browser_control

A project's entry point has no reason to know which files the container is made of: it raises
Chromium (`browser_pool_start`) and includes this one router. A new skill added
here appears in all projects at once — without editing their
`main_browser.py`, which one would have to remember and would forget in the first.

The include order doesn't matter: the paths don't intersect. The list is assembled by
responsibilities — sessions, page, window, scenario, snapshot, recording, socket.
"""

from fastapi import APIRouter

from clacoto_tools.browser.browser_api import router as browser_api_router
from clacoto_tools.browser.browser_api_page import router as browser_api_page_router
from clacoto_tools.browser.browser_record import router as browser_record_router
from clacoto_tools.browser.scenario.browser_scenario_run import router as browser_scenario_run_router
from clacoto_tools.browser.browser_snapshot import router as browser_snapshot_router
from clacoto_tools.browser.browser_view import router as browser_view_router
from clacoto_tools.browser.browser_ws import router as browser_ws_router

router = APIRouter()

router.include_router(browser_api_router)
router.include_router(browser_api_page_router)
router.include_router(browser_view_router)
router.include_router(browser_ws_router)
router.include_router(browser_scenario_run_router)
router.include_router(browser_snapshot_router)
router.include_router(browser_record_router)
