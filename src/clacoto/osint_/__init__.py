"""OSINT censuses: where the network glowed and what it shows without keys.

`net_` answers "where do you live", `web_` — "what is the site like". Here sit
the intelligence questions about foreign infrastructure as a whole: which names
were ever issued for roots (CT), what a root serves today without path guesses
(the response flavor), what the archive kept of it, what a telegram storefront
publishes. All without keys or accounts; everywhere — batches, pauses, and
resilience to unlimited free APIs banning in silence.

## What is here

* `osint_ct` — name census over the CT log (crt.sh) with the `%.<root>` mask;
* `osint_flavor` — name census by response flavor: ghost/congrats/landing/
  shop + utm-cookie fingerprinting with a probe;
* `osint_arch` — Wayback snapshots: listing, first/last, raw copy;
* `osint_keys` — a registry of page identifiers: map keys, pixels, containers
  and payment merchants — what the site uses (a find ≠ a publication);
* `osint_shop` — a storefront map from open corners: platform, sitemap, product
  shelf and the model set without API keys;
* `osint_wiki` — Wikipedia extracts: who stands behind a brand name, politely
  through the API (bare fetch gets rebuffed, the API does not).
"""
