"""After how many days without use a tool, a recipe or a memory record is called unused.

Search: unused tool days setting, when is a recipe unused, unused badge threshold, old memory record.
Documentation: tool_loop

The four numbers are settings (`unused.recipe_days`, `unused.project_days`, `unused.universal_days`,
`unused.memory_days`); the report carries them to the dashboard, which draws the badge. The badge
only names what nobody used: a rare tool is normal, nothing is removed by it.
"""
from clacoto_tools.config_.config_setting import config_setting_get

TOOL_UNUSED_DAYS_SETTINGS = {
    'recipe': 'unused.recipe_days', 'project': 'unused.project_days',
    'universal': 'unused.universal_days', 'memory': 'unused.memory_days',
}
TOOL_UNUSED_DAYS = {'recipe': 30, 'project': 45, 'universal': 90, 'memory': 60}
TOOL_UNUSED_DAYS_BOUNDS = (1, 3650)


def tool_unused_days() -> dict:
    """The days without use per kind: `{recipe, project, universal, memory}`, clamped to the bounds.

    Search: unused days per kind, read the unused settings, unused threshold of tools and recipes.
    """
    floor, ceiling = TOOL_UNUSED_DAYS_BOUNDS
    out = {}
    for kind, default in TOOL_UNUSED_DAYS.items():
        try:
            number = int(config_setting_get(TOOL_UNUSED_DAYS_SETTINGS[kind]))
        except (TypeError, ValueError):
            number = default
        out[kind] = max(floor, min(ceiling, number))
    return out
