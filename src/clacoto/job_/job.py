"""The jobs the core declares: none today, in the one spelling the release discovers.

Search: core job declarations, clacoto.jobs entry point, job JOBS list.

Documentation: token_api
Registry: clacoto.job_.job:JOBS

The core registers the entry point `clacoto.jobs` as
`clacoto = "clacoto.job_.job:JOBS"`, the same shape every add-on uses. The list is empty
until the core has a job of its own.
"""
from clacoto.job_.job_record import JobRecord

JOBS = []
