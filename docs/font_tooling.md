# Font tooling — graduated to an extension plugin

> The font inspection tools (`font_`, `font_compare`, `font_info`, `font_text_diff`) have
> graduated from the base: their modules, their CLI and their full docs now live in an
> extension plugin, discovered through the standard `clacoto.extensions` entry-point
> group. The one piece the base keeps is `image_/image_font_pick.py` — the font line-up
> the image checks use, which no longer imports any font package. Install the plugin next
> to the base and `cct find "font compare"` resolves the tools again; the complete page
> ships inside the plugin (`docs/font_tooling.md` there). How graduation works and what
> the contract is — `docs/ecosystem.md`.
