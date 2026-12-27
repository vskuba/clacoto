"""The core's one declared service: the protected API listening on 127.0.0.1.

Search: core service record, API service declaration, systemd user unit for API.

Documentation: token_api
Registry: clacoto.service_.service:SERVICES

The core declares its API process here, in the one spelling the release pipeline discovers:
the `clacoto.services` entry point `clacoto = "clacoto.service_.service:SERVICES"`. The
record's port is 0 because the listening port comes from the `api.port` setting at start;
the release pipeline installs and restarts the user unit like any other declared service.
"""
from clacoto_tools.systemd_.systemd_service_record import ServiceRecord

SERVICES = [
    ServiceRecord(
        name='clacoto-api',
        description='Clacoto protected API: events and jobs on 127.0.0.1',
        command='clacoto-api',
        port=0,
        health='',
        may_restart=True,
        wait_s=2,
    ),
]
