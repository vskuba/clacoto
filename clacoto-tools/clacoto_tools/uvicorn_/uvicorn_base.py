"""The base path: under which URI the panel is visible from outside.

Search: base path of the panel under a shared domain, app served under a uri prefix, the root path variable of a panel
Documentation: uvicorn_panel

Projects on a shared server regularly split one domain divided by path
(`/app`, `/shop`), and later get their own name and move to the root. The variable
is not there as a spare: sorting paths out retrospectively would take all templates at
once.

## ⚠⚠ The application does not see the prefix — the proxy cuts it off

The application itself always works from the root: `/api/…`, `/static/js/api.js`. The
trouble is only in **the markup**: the browser requests what is written in the HTML, and
`/static/...` from a page under a prefix would go to the neighbor on the domain, not to us.

Hence the rule: **in templates paths are written with `{{ base }}`**, in code — as is.
An empty `BASE_PATH` gives the same absolute paths, and the difference disappears.

⚠ The trailing slash is removed: templates write `{{ base }}/static/...`, and a second
slash would give `//static`, which the browser treats as an address of another host.
"""

from clacoto_tools.config_.config_ import config_get

# Under which URI the project is visible from outside. Empty — at the domain root.
# We drop the trailing slash: templates write `{{ base }}/static/...`, and a second
# slash would give `//static`, which the browser treats as an address of another host.
UVICORN_BASE_PATH = '/' + str(config_get('BASE_PATH', '')).strip().strip('/') \
    if str(config_get('BASE_PATH', '')).strip().strip('/') else ''


def uvicorn_base_path() -> str:
    """The base path for templates. Usually empty; if set — without a trailing slash.

    Search: base path for templates, panel visible under which uri, prefix without a trailing slash
    """
    return UVICORN_BASE_PATH
