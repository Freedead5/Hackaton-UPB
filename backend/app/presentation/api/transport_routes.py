from datetime import timedelta
from fastapi.encoders import jsonable_encoder
from psycopg.types.json import Jsonb
from hashlib import sha256
from typing import Literal
from urllib.parse import urlparse

from fastapi import APIRouter, Depends, Query, Request, Response
from fastapi.responses import JSONResponse

from app.application.pricing import calculate_quote
from app.application.storage import qr_png
from app.application.warehouse import OperationError
from app.domain.logistics import utcnow
from app.presentation.api.dependencies import operation
from app.presentation.api.operations_schemas import (
    Bus, BusChange, Departure, DepartureChange, Login, Notice, Person, ScheduleImport, Shipment, ShipmentChange, Trace,
    TransportRequest,
)
from app.security import authenticated_operator, operator, require, token_for, valid_password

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
            "user": {key: user[key] for key in ("id", "username", "name", "role", "company_id", "site_code")},
        }


@router.get("/auth/me", tags=["Autenticación"])
def me(user=Depends(authenticated_operator)):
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


@router.post("/quotes", tags=["Envíos"])
def quote(body: TransportRequest, request: Request, _=Depends(require("envios"))):
    with operation(request) as ops:
        return calculate_quote(ops.store, body.model_dump())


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
            "fragile", "special_conditions", "authorized", "can_rotate", "service_type", "is_moving",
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
    with operation(request, public_access=True) as ops:
        parcel = ops.get(guide)
        return {name: parcel[name] for name in Trace.model_fields}


@router.post("/buses", status_code=201, tags=["Buses"])
def add_bus(body: Bus, request: Request, user=Depends(require("envios"))):
    if body.transport_mode != "terrestre":
        raise OperationError("El piloto registra solamente buses terrestres.", 422)
    with operation(request, user, write=True) as ops:
        company = ops.store.tenant()["company_id"]
        key = ops.store.insert("buses", {
            **body.model_dump(), "company_id": company, "source_kind": "registered",
            "capacity_confirmed": True, "plate_confirmed": True,
        })
        return ops.store.one("SELECT * FROM buses WHERE id=%s AND company_id=%s", (key, company))


@router.get("/buses", tags=["Buses"])
def buses(request: Request, _=Depends(operator)):
    with operation(request) as ops:
        return ops.store.all("SELECT * FROM buses WHERE company_id=%s AND transport_mode='terrestre' ORDER BY code",
                             (ops.store.tenant()["company_id"],))


@router.patch("/buses/{bus_id}", tags=["Buses"])
def update_bus(bus_id: int, body: BusChange, request: Request, user=Depends(require("envios"))):
    with operation(request, user, write=True) as ops:
        if not ops.store.one("SELECT id FROM buses WHERE id=%s AND company_id=%s",
                             (bus_id, ops.store.tenant()["company_id"])):
            raise OperationError("No se encontró el bus en tu empresa.", 404)
        changes = body.model_dump(exclude_none=True)
        if {"max_weight_kg", "max_volume_cm3"}.intersection(changes):
            changes["capacity_confirmed"] = True
        if "plate" in changes:
            changes["plate_confirmed"] = True
        for trip in ops.store.all("""
            SELECT id FROM departures WHERE bus_id=%s AND status IN ('programada','en_carga','en_transito')
        """, (bus_id,)):
            load = ops.store.trip(trip["id"])
            if (float(changes.get("max_weight_kg", load["max_weight_kg"])) < load["weight_used"]
                    or float(changes.get("max_volume_cm3", load["max_volume_cm3"])) < load["volume_used"]):
                raise OperationError("La capacidad no puede quedar por debajo de una carga asignada.")
        ops.store.update("buses", "id", bus_id, changes | {"last_updated_at": utcnow()})
        bus = ops.store.one("SELECT * FROM buses WHERE id=%s", (bus_id,))
        if not bus:
            raise OperationError("No se encontró el bus.", 404)
        return bus


@router.post("/departures", status_code=201, tags=["Buses"])
def add_departure(body: Departure, request: Request, user=Depends(require("envios"))):
    if body.scheduled_at <= utcnow():
        raise OperationError("Registra una hora de salida futura.", 422)
    with operation(request, user, write=True) as ops:
        company = ops.store.tenant()["company_id"]
        if not ops.store.one("""
            SELECT id FROM buses WHERE id=%s AND company_id=%s AND transport_mode='terrestre'
            AND enabled AND capacity_confirmed
        """, (body.bus_id, company)):
            raise OperationError("Selecciona un bus habilitado de tu empresa.", 422)
        if not all(ops.store.one("SELECT code FROM destinations WHERE code=%s", (city,))
                   for city in (body.origin, body.destination)):
            raise OperationError("Selecciona ciudades registradas.", 422)
        values = body.model_dump() | {"company_id": company, "source_kind": "registered"}
        departure_id = ops.store.insert("departures", values)
        trip_event(ops, departure_id, user["id"], "viaje_registrado", values)
        return ops.store.trip(departure_id)


def trip_event(ops, departure_id, actor, action, details):
    ops.store.insert("trip_events", {
        "departure_id": departure_id, "operator_id": actor, "action": action,
        "details": Jsonb(jsonable_encoder(details)),
    })


@router.get("/managed-departures", tags=["Buses"])
def managed_departures(request: Request, _=Depends(operator)):
    with operation(request) as ops:
        return ops.store.trips(company_id=ops.store.tenant()["company_id"], transport_mode="terrestre", limit=200)


@router.patch("/departures/{departure_id}", tags=["Buses"])
def edit_departure(departure_id: int, body: DepartureChange, request: Request,
                   user=Depends(require("envios"))):
    if body.scheduled_at <= utcnow():
        raise OperationError("Registra una hora de salida futura.", 422)
    with operation(request, user, write=True) as ops:
        trip = ops.store.trip(departure_id)
        if not trip or trip["company_id"] != ops.store.tenant()["company_id"]:
            raise OperationError("No se encontró el viaje en tu empresa.", 404)
        if trip["status"] != "programada" or body.parcel_limit < trip["parcel_count"]:
            raise OperationError("Solo puedes editar un viaje programado y conservar el cupo ya utilizado.")
        if trip["parcel_count"] and body.scheduled_at < utcnow() + timedelta(hours=2):
            raise OperationError("El viaje con guías vinculadas debe mantener dos horas de anticipación.")
        changes = body.model_dump()
        ops.store.update("departures", "id", departure_id, changes | {"last_updated_at": utcnow()})
        trip_event(ops, departure_id, user["id"], "viaje_editado", changes)
        return ops.store.trip(departure_id)


@router.get("/departures/{departure_id}/history", tags=["Buses"])
def trip_history(departure_id: int, request: Request, _=Depends(operator)):
    with operation(request) as ops:
        return ops.store.all("""
            SELECT e.id,e.action,e.details,e.occurred_at,o.name AS operator
            FROM trip_events e JOIN operators o ON o.id=e.operator_id
            WHERE e.departure_id=%s ORDER BY e.occurred_at DESC,e.id DESC
        """, (departure_id,))


@router.get("/transport-operators", tags=["Buses"])
def transport_operators(request: Request, mode: Literal["terrestre", "aereo"] = "terrestre",
                        _=Depends(operator)):
    with operation(request) as ops:
        return ops.store.all("""
            SELECT id,name,logo_path,website_url,transport_modes,schedule_docs_url,schedule_access_status
            FROM companies WHERE active AND transport_modes @> ARRAY[%s]::TEXT[]
            ORDER BY name
        """, (mode,))


@router.post("/transport-schedules/import", tags=["Buses"])
def import_transport_schedules(body: ScheduleImport, request: Request, user=Depends(require())):
    now = utcnow()
    with operation(request, user, write=True) as ops:
        company_id = ops.store.tenant()["company_id"]
        if body.carrier_company_id != company_id:
            raise OperationError("Solo puedes importar archivos de programación de tu empresa.", 403)
        if not ops.store.one("SELECT id FROM companies WHERE id=%s AND active", (company_id,)):
            raise OperationError("La empresa no está habilitada para importar nuevas salidas.", 403)
        carrier = ops.store.one("""
            SELECT id,name,website_url,schedule_docs_url,transport_modes FROM companies
            WHERE id=%s AND active
        """, (body.carrier_company_id,))
        if not carrier:
            raise OperationError("No se encontró una empresa transportadora activa.", 404)
        if any(entry.transport_mode != "terrestre" for entry in body.departures):
            raise OperationError("La operación y las importaciones actuales son únicamente terrestres.", 422)
        host = (urlparse(body.source_url).hostname or "").lower()
        official_hosts = {
            (urlparse(source).hostname or "").lower()
            for source in (carrier["website_url"], carrier["schedule_docs_url"])
            if source
        }
        if not any(host == official_host or host.endswith("." + official_host)
                   for official_host in official_hosts):
            raise OperationError("La fuente debe pertenecer al dominio oficial de la transportadora.", 422)
        modes = set(carrier["transport_modes"])
        if not modes:
            raise OperationError("La empresa no tiene modalidades habilitadas.", 422)
        if body.source_updated_at > now + timedelta(minutes=5):
            raise OperationError("La fecha de actualización de la fuente no puede ser futura.", 422)
        if any(not ops.store.one("SELECT code FROM destinations WHERE code=%s", (entry.origin,))
               or not ops.store.one("SELECT code FROM destinations WHERE code=%s", (entry.destination,))
               for entry in body.departures):
            raise OperationError("La importación incluye ciudades no registradas.", 422)
        if any(entry.origin == entry.destination for entry in body.departures):
            raise OperationError("El origen y destino de cada salida deben ser distintos.", 422)

        ops.store.run("SELECT set_config('smartlocker.schedule_import','on',true)")
        owner_company_id = ops.store.tenant()["company_id"]
        batch_id = ops.store.insert("schedule_import_batches", {
            "owner_company_id": owner_company_id,
            "carrier_company_id": carrier["id"],
            "source_url": body.source_url,
            "source_updated_at": body.source_updated_at,
            "imported_by": user["id"],
            "authorization_reference": body.authorization_reference,
            "entries_received": len(body.departures),
        })
        available = 0
        for entry in body.departures:
            mode = entry.transport_mode
            if mode not in modes:
                raise OperationError("La programación no coincide con la modalidad habilitada.", 422)
            identity = entry.vehicle_code
            placeholder_plate = "PEND-" + sha256((carrier["id"] + identity).encode()).hexdigest()[:10].upper()
            old_bus = ops.store.one("""
                SELECT * FROM buses WHERE company_id=%s AND code=%s
            """, (carrier["id"], identity))
            has_capacity = entry.max_weight_kg is not None and entry.max_volume_cm3 is not None
            if old_bus and old_bus["source_kind"] == "registered":
                raise OperationError("El archivo usa un código de bus registrado manualmente.", 409)
            if old_bus:
                bus_values = {
                    "transport_mode": mode, "website_url": carrier["website_url"],
                    "source_kind": "operator_import", "source_updated_at": body.source_updated_at,
                    "last_updated_at": now,
                }
                if entry.plate:
                    bus_values.update(plate=entry.plate, plate_confirmed=True)
                if has_capacity:
                    bus_values.update(max_weight_kg=entry.max_weight_kg,
                                      max_volume_cm3=entry.max_volume_cm3,
                                      capacity_confirmed=True, enabled=True)
                ops.store.update("buses", "id", old_bus["id"], bus_values)
                bus_id = old_bus["id"]
                capacity_available = has_capacity or old_bus["capacity_confirmed"]
            else:
                bus_id = ops.store.insert("buses", {
                    "company_id": carrier["id"], "transport_mode": mode, "code": identity,
                    "plate": entry.plate or placeholder_plate, "plate_confirmed": bool(entry.plate),
                    "max_weight_kg": entry.max_weight_kg or 1,
                    "max_volume_cm3": entry.max_volume_cm3 or 1,
                    "capacity_confirmed": has_capacity, "enabled": has_capacity,
                    "website_url": carrier["website_url"], "source_kind": "operator_import",
                    "source_updated_at": body.source_updated_at, "last_updated_at": now,
                })
                capacity_available = has_capacity
            existing = ops.store.one("""
                SELECT id FROM departures WHERE company_id=%s AND external_reference=%s
                  AND scheduled_at=%s
            """, (carrier["id"], entry.external_reference, entry.scheduled_at))
            departure_values = {
                "bus_id": bus_id, "company_id": carrier["id"],
                "origin": entry.origin, "destination": entry.destination,
                "scheduled_at": entry.scheduled_at, "estimated_arrival_at": entry.estimated_arrival_at,
                "parcel_limit": entry.parcel_limit or 1, "source_url": body.source_url,
                "external_reference": entry.external_reference, "source_kind": "operator_import",
                "source_updated_at": body.source_updated_at, "last_updated_at": now,
                "schedule_import_batch_id": batch_id,
            }
            if existing:
                ops.store.update("departures", "id", existing["id"], departure_values)
                departure_id = existing["id"]
            else:
                departure_id = ops.store.insert("departures", departure_values)
            if (entry.scheduled_at >= now + timedelta(hours=2)
                    and body.source_updated_at >= now - timedelta(hours=24)
                    and capacity_available):
                available += 1
        ops.store.update("schedule_import_batches", "id", batch_id, {"entries_available": available})
        return {
            "batch_id": batch_id, "carrier_company_id": carrier["id"],
            "source_url": body.source_url, "source_updated_at": body.source_updated_at,
            "imported_at": now, "entries_received": len(body.departures),
            "entries_available": available,
        }


@router.get("/departures", tags=["Buses"])
def departures(request: Request, origin: str | None = None, destination: str | None = None,
               status: str | None = None, mode: Literal["terrestre", "aereo"] | None = None,
               carrier_company_id: str | None = None,
               limit: int = Query(100, ge=1, le=200),
               offset: int = Query(0, ge=0), _=Depends(operator)):
    with operation(request) as ops:
        earliest = utcnow() + timedelta(hours=2)
        return ops.store.trips(
            origin, destination, status, limit, offset, carrier_company_id, mode,
            earliest, available_only=True, has_capacity=True,
        )


@router.post("/departures/recommend", tags=["Buses"])
def recommend_trip(body: TransportRequest, request: Request, _=Depends(require("envios"))):
    with operation(request) as ops:
        return ops.recommend({
            "origin": body.origin, "destination": body.destination, "transport_mode": body.transport_mode, "weight": body.weight_kg,
            "volume_cm3": body.width_cm * body.height_cm * body.depth_cm,
            "carrier_company_id": body.carrier_company_id or ops.store.tenant()["company_id"],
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
        current = ops.store.trip(departure_id)
        if not current or current["company_id"] != ops.store.tenant()["company_id"]:
            raise OperationError("No se encontró el viaje en tu empresa.", 404)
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
            trip_event(ops, departure_id, user["id"], "cancelada", {})
            return ops.store.trip(departure_id)
        trip = ops.update_trip(departure_id, action)
        if current["status"] != trip["status"]:
            trip_event(ops, departure_id, user["id"], trip["status"], {})
        if action == "depart":
            for parcel in ops.store.trip_parcels(departure_id):
                if parcel["status"] == "en_transito":
                    ops.notices.send(parcel, "transito")
        return trip
