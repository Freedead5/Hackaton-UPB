from contextlib import contextmanager

from fastapi import Request

from app.application.storage import Storage
from app.infrastructure.operations_store import OperationsStore


@contextmanager
def operation(request: Request, user=None, write=False, public_access=False, global_admin=False):
    state = request.app.state
    with state.database.session(write=write) as repository:
        actor = user or getattr(request.state, "operator_user", None)
        connection = repository.connection
        connection.execute("SELECT set_config('smartlocker.company_id', %s, true)",
                           (actor["company_id"] if actor and actor["company_id"] else "",))
        connection.execute("SELECT set_config('smartlocker.global_admin', %s, true)",
                           ("on" if global_admin and actor and actor["role"] == "admin" and not actor["company_id"] else "off",))
        connection.execute("SELECT set_config('smartlocker.public_access', %s, true)",
                           ("on" if public_access else "off",))
        connection.execute("SELECT set_config('smartlocker.schedule_access', %s, true)",
                           ("on" if actor and not public_access else "off",))
        connection.execute("SELECT set_config('smartlocker.site_code', %s, true)",
                           (actor["site_code"] if actor and actor["site_code"] else "BIMODAL",))
        connection.execute("SELECT set_config('smartlocker.fixed_site', %s, true)",
                           (actor["site_code"] or "" if actor and actor["role"] != "admin" and not public_access else "",))
        yield Storage(
            OperationsStore(connection), actor["id"] if actor else None,
            state.load_minutes, state.qr_minutes, state.simulated,
        )
