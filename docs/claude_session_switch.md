# Claude Code sessions panel — graduated to an extension plugin

> The session machinery (the live table, the click-switch panel, tokens, names, goals,
> pins, close, restore, the status line and the session hooks) has graduated from the
> base: its modules, its CLI and its full docs now live in an extension plugin,
> discovered through the standard `clacoto.extensions` entry-point group. Install the
> plugin next to the base and the panel's console entry serves the table again; the
> complete page on it ships inside the plugin (`docs/claude_session_switch.md` there).
> How graduation works and what the contract is — `docs/ecosystem.md`.
>
> What stays in the base: the transcript locator
> (`clacoto.claude_.session.claude_session_transcript` — `tool_missing` and `tool_stats`
> read it) and the per-session journal counts (`clacoto.tool_.tool_usage_session`,
> `tool_usage_session_counts`) — the frozen plugin-facing surface, `docs/ecosystem.md`
> §4.1.