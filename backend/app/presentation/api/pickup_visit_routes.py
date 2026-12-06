from datetime import datetime

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse
from pydantic import AwareDatetime, Field

from app.application.pickup_visits import PickupVisits
from app.application.warehouse import OperationError
from app.presentation.api.dependencies import operation
from app.presentation.api.operations_schemas import ParcelRef
from app.security import operator, require

router = APIRouter(tags=["Citas de retiro"])
staff = require("recepcion", "ventanilla")


class ClientAccess(ParcelRef):
    code: str = Field(pattern=r"^[a-fA-F0-9]{32}$")


class Schedule(ClientAccess):
    scheduled_at: AwareDatetime


def public_visit(guide, visit):
    return {
        "guide": guide,
        "reference": f"R-{visit['id']:06d}" if visit else None,
        **{key: visit[key] if visit else None for key in ("scheduled_at", "arrived_at", "acknowledged_at")},
    }


@router.get("/inbox/counts")
def inbox_counts(request: Request, _=Depends(operator)):
    with operation(request) as ops:
        return ops.store.inbox_counts()


@router.get("/pickup/visits")
def pickup_visits(request: Request, _=Depends(staff)):
    with operation(request) as ops:
        return ops.store.pickup_visits()


@router.post("/pickup/visits/access-code")
def access_code(body: ParcelRef, request: Request, user=Depends(staff)):
    with operation(request, user, write=True) as ops:
        visits = PickupVisits(ops.store, request.app.state.secret, user["id"])
        guide = body.guide.upper()
        parcel = visits.active_parcel(guide)
        if not parcel:
            raise OperationError("El código se puede compartir cuando la encomienda está disponible en un rack.", 409)
        ops.store.event(guide, "codigo_cliente_consultado", user["id"], slot=parcel["slot_code"])
        return JSONResponse({"guide": guide, "code": visits.access_code(guide)}, headers={"Cache-Control": "no-store"})


@router.post("/pickup/visits/acknowledge")
def acknowledge(body: ParcelRef, request: Request, user=Depends(staff)):
    with operation(request, user, write=True) as ops:
        return PickupVisits(ops.store, request.app.state.secret, user["id"]).acknowledge(body.guide.upper())


@router.post("/customer/pickup/access")
def client_access(body: ClientAccess, request: Request):
    return client_action(body, request)


@router.post("/customer/pickup/schedule")
def schedule(body: Schedule, request: Request):
    return client_action(body, request, scheduled_at=body.scheduled_at)


@router.post("/customer/pickup/arrive")
def arrive(body: ClientAccess, request: Request):
    return client_action(body, request, arrival=True)


def client_action(body, request, scheduled_at: datetime | None = None, arrival=False):
    guide = body.guide.upper()
    ip = request.client.host if request.client else "local"
    with operation(request, write=True) as ops:
        if not ops.meter("rack-visit:" + ip):
            return JSONResponse({"detail": "Demasiados intentos. Vuelve a intentar en un minuto."}, status_code=429)
        visits = PickupVisits(ops.store, request.app.state.secret)
        parcel = visits.authorize(guide, body.code)
        if not parcel:
            return JSONResponse({"detail": "Verifica el código y que la encomienda esté disponible para retiro en rack."},
                                status_code=403)
        if arrival:
            visit = visits.arrive(parcel)
        elif scheduled_at:
            visit = visits.schedule(parcel, scheduled_at)
        else:
            visit = ops.store.pickup_visit(guide)
        return public_visit(guide, visit)
