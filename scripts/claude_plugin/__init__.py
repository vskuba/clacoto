"""The plugin plumbing of Claude Code: the launcher, the runtime environment, the session start."""


def __getattr__(name):
    """The former address of the extension points: `from claude_plugin import claude_plugin_ext`.

    They live in `clacoto.claude_.claude_plugin_ext`; the row in the alias registry names the day
    this address goes. Lazy: the launcher runs on a bare python3 and never asks for them.
    """
    if name == 'claude_plugin_ext':
        from clacoto.claude_ import claude_plugin_ext                 # noqa: PLC0415
        return claude_plugin_ext
    raise AttributeError(name)
