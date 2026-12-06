from typing import Literal

from fastapi import APIRouter, Depends, Query, Request, Response
from fastapi.responses import JSONResponse

from app.application.storage import qr_png
from app.application.warehouse import OperationError
from app.presentation.api.dependencies import operation
from app.presentation.api.operations_schemas import (
    Bus, BusChange, Departure, Login, Notice, Person, Shipment, ShipmentChange, Trace, TransportRequest,
)
from app.security import operator, require, token_for, valid_password

router = APIRouter()


@router.post("/auth/login", tags=["Autenticación"])
def login(body: Login, request: Request):
    client = request.client.host if request.client else "local"
    with operation(request, write=True) as ops:
        if not ops.meter("login:" + client):
            return JSONResponse({"detail": "Demasiados intentos. Intenta en un minuto."}, status_code=429)
        user = ops.store.one("SELECT * FROM operators WHERE username=%s AND enabled", (body.username.lower(),))
        if not user or not valid_password(user["password_hash"], body.password):
            return JSONResponse({"detail": "Usuario o contraseña incorrectos."}, status_code=401)
        return {
            "access_token": token_for(user, request.app.state.secret), "token_type": "bearer",
            "user": {key: user[key] for key in ("id", "username", "name", "role")},
        }


@router.get("/auth/me", tags=["Autenticación"])
def me(user=Depends(operator)):
    return user


@router.get("/destinations", tags=["Envíos"])
def destinations(request: Request, _=Depends(operator)):
    with operation(request) as ops:
        return ops.store.destinations()


@router.post("/persons", status_code=201, tags=["Personas"])
def save_person(body: Person, request: Request, user=Depends(require("envios", "ventanilla"))):
    with operation(request, user, write=True) as ops:
        return ops.store.person(ops.store.save_person(body.model_dump()))


@router.get("/persons/search", tags=["Personas"])
def search_people(request: Request, q: str = Query(min_length=2, max_length=120),
                  _=Depends(require("envios", "ventanilla"))):
    with operation(request) as ops:
        return ops.store.all("""
            SELECT * FROM people WHERE full_name ILIKE %s OR identity_number ILIKE %s
            ORDER BY id DESC LIMIT 30
        """, (f"%{q}%", f"{q}%"))


@router.get("/persons/{person_id}", tags=["Personas"])
def get_person(person_id: int, request: Request, _=Depends(require("envios", "ventanilla"))):
    with operation(request) as ops:
        person = ops.store.person(person_id)
        if person is None:
            raise OperationError("No se encontró la persona.", 404)
        return person


@router.post("/shipments", status_code=201, tags=["Envíos"])
def create_shipment(body: Shipment, request: Request, user=Depends(require("envios"))):
    with operation(request, user, write=True) as ops:
        shipment = ops.create(body.model_dump())
        ops.notices.send(shipment, "registro")
        return shipment


@router.get("/shipments", tags=["Envíos"])
def shipments(request: Request, q: str = "", status: str | None = None,
              stage: Literal["transport", "reception", "warehouse", "pickup"] | None = None,
              limit: int = Query(100, ge=1, le=200), offset: int = Query(0, ge=0), _=Depends(operator)):
    with operation(request) as ops:
        return ops.store.parcels(q.strip()[:120], status, limit, offset, stage)


@router.get("/shipments/guide/{guide}", tags=["Envíos"])
def shipment_guide(guide: str, request: Request, _=Depends(operator)):
    with operation(request) as ops:
        return ops.get(guide)


@router.get("/shipments/{shipment_id}", tags=["Envíos"])
def shipment(shipment_id: int, request: Request, _=Depends(operator)):
    with operation(request) as ops:
        return ops.get(shipment_id)


@router.patch("/shipments/{shipment_id}", tags=["Envíos"])
def update_shipment(shipment_id: int, body: ShipmentChange, request: Request,
                    user=Depends(require("envios", "ventanilla"))):
    with operation(request, user, write=True) as ops:
        parcel = ops.get(shipment_id)
        package = body.model_dump(exclude_none=True, include={
            "description", "width", "height", "depth", "weight", "pieces",
            "fragile", "special_conditions", "authorized", "can_rotate",
        })
        assign_bus = bool(body.reassign_bus or body.departure_id)
        if body.cancel or assign_bus or package:
            if user["role"] not in {"admin", "envios"}:
                raise OperationError("Esta operación corresponde al área de envíos.", 403)
            if body.cancel:
                return ops.cancel(parcel)
            if package:
                parcel = ops.edit_package(parcel, package, assign_bus, body.departure_id)
            elif assign_bus:
                parcel = ops.assign(parcel, body.departure_id)
        updates = {}
        if body.observations is not None:
            updates["observations"] = body.observations
        if body.recipient_id is not None:
            if user["role"] != "admin" or parcel["recipient_id"] is not None:
                raise OperationError("Solo administración puede completar destinatarios de guías anteriores.", 403)
            if not ops.store.person(body.recipient_id):
                raise OperationError("La persona indicada no existe.", 404)
            updates["recipient_id"] = body.recipient_id
        if updates:
            ops.store.update("parcels", "id", shipment_id, updates)
            ops.store.event(parcel["guide"], "actualizacion_encomienda", user["id"])
        return ops.get(shipment_id)


@router.get("/shipments/{shipment_id}/history", tags=["Seguimiento"])
def history(shipment_id: int, request: Request, _=Depends(operator)):
    with operation(request) as ops:
        return ops.store.history(ops.get(shipment_id)["guide"])


@router.get("/shipments/{shipment_id}/qr", tags=["Envíos"], response_class=Response,
            responses={200: {"content": {"image/png": {}}}})
def identification_qr(shipment_id: int, request: Request, _=Depends(operator)):
    with operation(request) as ops:
        code = ops.get(shipment_id)["guide"]
    return Response(qr_png("SMARTLOCKER:GUIA:" + code), media_type="image/png")


@router.post("/shipments/{shipment_id}/receipt-notification", tags=["Envíos"])
def receipt_notification(shipment_id: int, body: Notice, request: Request,
                         user=Depends(require("envios"))):
    with operation(request, user, write=True) as ops:
        return ops.notices.send(ops.get(shipment_id), "registro", body.channel)


@router.get("/tracking/{guide}", response_model=Trace, tags=["Seguimiento"])
def tracking(guide: str, request: Request):
    with operation(request) as ops:
        parcel = ops.get(guide)
        return {name: parcel[name] for name in Trace.model_fields}


@router.post("/buses", status_code=201, tags=["Buses"])
def add_bus(body: Bus, request: Request, user=Depends(require("envios"))):
    with operation(request, user, write=True) as ops:
        key = ops.store.insert("buses", body.model_dump())
        return ops.store.one("SELECT * FROM buses WHERE id=%s", (key,))


@router.get("/buses", tags=["Buses"])
def buses(request: Request, _=Depends(operator)):
    with operation(request) as ops:
        return ops.store.all("SELECT * FROM buses ORDER BY code")


@router.patch("/buses/{bus_id}", tags=["Buses"])
def update_bus(bus_id: int, body: BusChange, request: Request, user=Depends(require("envios"))):
    with operation(request, user, write=True) as ops:
        changes = body.model_dump(exclude_none=True)
        for trip in ops.store.all("""
            SELECT id FROM departures WHERE bus_id=%s AND status IN ('programada','en_carga','en_transito')
        """, (bus_id,)):
            load = ops.store.trip(trip["id"])
            if (float(changes.get("max_weight_kg", load["max_weight_kg"])) < load["weight_used"]
                    or float(changes.get("max_volume_cm3", load["max_volume_cm3"])) < load["volume_used"]):
                raise OperationError("La capacidad no puede quedar por debajo de una carga asignada.")
        ops.store.update("buses", "id", bus_id, changes)
        bus = ops.store.one("SELECT * FROM buses WHERE id=%s", (bus_id,))
        if not bus:
            raise OperationError("No se encontró el bus.", 404)
        return bus


@router.post("/departures", status_code=201, tags=["Buses"])
def add_departure(body: Departure, request: Request, user=Depends(require("envios"))):
    with operation(request, user, write=True) as ops:
        if not ops.store.one("SELECT id FROM buses WHERE id=%s AND enabled", (body.bus_id,)):
            raise OperationError("Elige un bus habilitado.", 422)
        key = ops.store.insert("departures", body.model_dump())
        return ops.store.trip(key)


@router.get("/departures", tags=["Buses"])
def departures(request: Request, origin: str | None = None, destination: str | None = None,
               status: str | None = None, limit: int = Query(100, ge=1, le=200),
               offset: int = Query(0, ge=0), _=Depends(operator)):
    with operation(request) as ops:
        return ops.store.trips(origin, destination, status, limit, offset)


@router.post("/departures/recommend", tags=["Buses"])
def recommend_trip(body: TransportRequest, request: Request, _=Depends(require("envios"))):
    with operation(request) as ops:
        return ops.recommend({
            "origin": body.origin, "destination": body.destination, "weight": body.weight_kg,
            "volume_cm3": body.width_cm * body.height_cm * body.depth_cm,
        })


@router.get("/shipments/{shipment_id}/departure-options", tags=["Buses"])
def shipment_departure_options(shipment_id: int, request: Request, _=Depends(require("envios"))):
    with operation(request) as ops:
        parcel = ops.get(shipment_id)
        return ops.recommend(parcel, current_departure=parcel["departure_id"])


@router.get("/departures/{departure_id}", tags=["Buses"])
def departure(departure_id: int, request: Request, _=Depends(operator)):
    with operation(request) as ops:
        trip = ops.store.trip(departure_id)
        if not trip:
            raise OperationError("No se encontró la salida.", 404)
        return trip


@router.get("/departures/{departure_id}/shipments", tags=["Buses"])
def manifest(departure_id: int, request: Request, _=Depends(operator)):
    with operation(request) as ops:
        if not ops.store.trip(departure_id):
            raise OperationError("No se encontró la salida.", 404)
        return ops.store.trip_parcels(departure_id)


@router.post("/departures/{departure_id}/{action}", tags=["Buses"])
def progress_departure(departure_id: int, action: str, request: Request,
                       user=Depends(require("envios", "recepcion"))):
    if action not in {"load", "depart", "arrive", "cancel"}:
        raise OperationError("Operación de bus desconocida.", 404)
    with operation(request, user, write=True) as ops:
        if action == "cancel":
            trip = ops.store.trip(departure_id)
            if not trip or trip["status"] not in {"programada", "en_carga"}:
                raise OperationError("Solo se pueden cancelar salidas activas que no partieron.")
            for parcel in ops.store.trip_parcels(departure_id):
                if parcel["status"] in {"asignada_bus", "en_carga"}:
                    ops.store.update("parcels", "guide", parcel["guide"], {
                        "status": "pendiente_transporte", "departure_id": None, "bus_reference": "",
                    })
                    ops.store.event(parcel["guide"], "bus_cancelado", user["id"], parcel["status"], "pendiente_transporte")
            ops.store.update("departures", "id", departure_id, {"status": "cancelada"})
            return ops.store.trip(departure_id)
        trip = ops.update_trip(departure_id, action)
        if action == "depart":
            for parcel in ops.store.trip_parcels(departure_id):
                if parcel["status"] == "en_transito":
                    ops.notices.send(parcel, "transito")
        return trip
