from datetime import datetime
from base64 import b64encode

from fastapi import APIRouter, Depends, Query, Request
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse
from pydantic import AwareDatetime, Field

from app.application.pickup_visits import PickupVisits
from app.application.storage import qr_png
from app.application.warehouse import OperationError
from app.domain.logistics import utcnow
from app.presentation.api.dependencies import operation
from app.presentation.api.operations_schemas import (
    LockerAppointmentAccess, LockerAppointmentRequest, ParcelRef,
)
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


@router.get("/customer/shipments")
def customer_shipments(request: Request, guide: str = Query(min_length=2, max_length=100)):
    reference = guide.strip().upper()
    with operation(request, public_access=True) as ops:
        results = ops.store.all("""
            SELECT p.guide,p.company_id,c.name AS company_name,p.carrier_company_id,
                carrier.name AS carrier_name,p.carrier_reference,p.origin,p.destination,
                p.transport_mode,p.service_type,p.status,p.site_code,s.kind AS slot_kind,
                w.label AS site_name,w.timezone,w.opening_time,w.closing_time,
                w.sunday_opening_time,w.sunday_closing_time,w.holiday_opening_time,w.holiday_closing_time,
                CASE WHEN la.status='scheduled' AND la.expires_at<=clock_timestamp()
                    THEN 'expired' ELSE la.status END AS appointment_status
            FROM parcels p
            JOIN companies c ON c.id=p.company_id
            LEFT JOIN companies carrier ON carrier.id=p.carrier_company_id
            LEFT JOIN slots s ON s.code=p.slot_code
            LEFT JOIN warehouses w ON w.code=p.site_code
            LEFT JOIN locker_appointments la ON la.guide=p.guide
            WHERE upper(p.guide)=%s OR upper(COALESCE(p.carrier_reference,''))=%s
            ORDER BY CASE WHEN upper(p.guide)=%s THEN 0 ELSE 1 END,p.registered_at DESC
            LIMIT 10
        """, (reference, reference, reference))
    return JSONResponse(
        content=jsonable_encoder({"results": results}),
        headers={"Cache-Control": "no-store"},
    )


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


@router.post("/pickup/locker/access-code")
def locker_access_code(body: ParcelRef, request: Request, user=Depends(staff)):
    with operation(request, user, write=True) as ops:
        visits = PickupVisits(ops.store, request.app.state.secret, user["id"])
        guide = body.guide.upper()
        if not visits.active_locker_parcel(guide):
            raise OperationError("El acceso de cita requiere una encomienda elegible en un casillero.", 409)
        return JSONResponse(
            {"guide": guide, "code": visits.locker_access_code(guide)},
            headers={"Cache-Control": "no-store"},
        )


@router.post("/customer/locker/appointment")
def locker_appointment(body: LockerAppointmentAccess, request: Request):
    with operation(request, public_access=True) as ops:
        visits = PickupVisits(ops.store, request.app.state.secret)
        parcel = visits.authorize_locker(body.guide.upper(), body.code)
        if not parcel:
            return JSONResponse({"detail": "Verifica el código y que la encomienda siga disponible en casillero."},
                                status_code=403)
        appointment = ops.store.one(
            "SELECT scheduled_at,expires_at,status FROM locker_appointments WHERE guide=%s",
            (parcel["guide"],),
        )
        status = appointment["status"] if appointment else "requires_appointment"
        if appointment and status == "scheduled" and appointment["expires_at"] <= utcnow():
            status = "expired"
        return {
            "guide": parcel["guide"], "slot_code": parcel["slot_code"],
            "status": status,
            "scheduled_at": appointment["scheduled_at"] if appointment else None,
            "expires_at": appointment["expires_at"] if appointment else None,
            "window_hours": 24, "site_code": parcel["site_code"],
        }


@router.post("/customer/locker/schedule")
def schedule_locker_appointment(body: LockerAppointmentRequest, request: Request):
    ip = request.client.host if request.client else "local"
    with operation(request, write=True, public_access=True) as ops:
        if not ops.meter("locker-appointment:" + ip):
            return JSONResponse({"detail": "Demasiados intentos. Vuelve a intentar en un minuto."}, status_code=429)
        visits = PickupVisits(ops.store, request.app.state.secret)
        parcel = visits.authorize_locker(body.guide.upper(), body.code)
        if not parcel:
            return JSONResponse({"detail": "Verifica el código y que la encomienda siga disponible en casillero."},
                                status_code=403)
        ops.store.run("SELECT set_config('smartlocker.public_access','off',true)")
        ops.store.run("SELECT set_config('smartlocker.company_id',%s,true)", (parcel["company_id"],))
        ops.store.run("SELECT set_config('smartlocker.site_code',%s,true)", (parcel["site_code"],))
        result = ops.schedule_locker_appointment(parcel, body.scheduled_at)
        credential = result["credential"]
        if credential:
            credential["image"] = "data:image/png;base64," + b64encode(qr_png(credential["token"])).decode()
        appointment = result["appointment"]
        return {
            "guide": parcel["guide"], "slot_code": appointment["slot_code"],
            "status": appointment["status"], "scheduled_at": appointment["scheduled_at"],
            "expires_at": appointment["expires_at"], "window_hours": 24,
            "credential": credential,
        }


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
    with operation(request, write=True, public_access=True) as ops:
        if not ops.meter("rack-visit:" + ip):
            return JSONResponse({"detail": "Demasiados intentos. Vuelve a intentar en un minuto."}, status_code=429)
        visits = PickupVisits(ops.store, request.app.state.secret)
        parcel = visits.authorize(guide, body.code)
        if not parcel:
            return JSONResponse({"detail": "Verifica el código y que la encomienda esté disponible para retiro en rack."},
                                status_code=403)
        ops.store.run("SELECT set_config('smartlocker.public_access','off',true)")
        ops.store.run("SELECT set_config('smartlocker.company_id',%s,true)", (parcel["company_id"],))
        ops.store.run("SELECT set_config('smartlocker.site_code',%s,true)", (parcel["site_code"],))
        if arrival:
            visit = visits.arrive(parcel)
        elif scheduled_at:
            visit = visits.schedule(parcel, scheduled_at)
        else:
            visit = ops.store.pickup_visit(guide)
        return public_visit(guide, visit)
