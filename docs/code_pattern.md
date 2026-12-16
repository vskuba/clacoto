# Code patterns — graduated to an extension plugin

> The code-patterns → report tool (`code_pattern`) has graduated from the base: its
> modules, its CLI and its full docs now live in an extension plugin, discovered through
> the standard `clacoto.extensions` entry-point group. Install the plugin next to the
> base and `cct find "code pattern"` resolves the tool again; the complete page on it
> ships inside the plugin (`docs/code_pattern.md` there). How graduation works and what
> the contract is — `docs/ecosystem.md`.
