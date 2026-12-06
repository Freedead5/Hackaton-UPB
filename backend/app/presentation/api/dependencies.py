from contextlib import contextmanager

from fastapi import Request

from app.application.storage import Storage
from app.infrastructure.operations_store import OperationsStore


@contextmanager
def operation(request: Request, user=None, write=False):
    state = request.app.state
    with state.database.session(write=write) as repository:
        yield Storage(
            OperationsStore(repository.connection), user["id"] if user else None,
            state.load_minutes, state.qr_minutes, state.simulated,
        )
