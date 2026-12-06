from base64 import b64encode
from datetime import date, timedelta

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import JSONResponse

from app.application.storage import qr_png
from app.application.warehouse import OperationError
from app.domain.logistics import classify, utcnow
from app.presentation.api.dependencies import operation
from app.presentation.api.operations_schemas import (
    Assisted, Deposit, ExistingRack, LockerEvent, Notice, ParcelNotice, ParcelRef, Payment, PickupConfirmation, QRCredential,
    LocationCount, Reassign, Release, Reservation, Scan, SlotChange, Verification, VisitFailure, WarehouseIncident,
)
from app.security import operator, require

router = APIRouter()
warehouse_staff = require("recepcion")
pickup_staff = require("ventanilla")


def with_qr(result):
    credential = result.get("credential")
    if credential:
        credential["image"] = "data:image/png;base64," + b64encode(qr_png(credential["token"])).decode()
    return result


@router.post("/reception/scan", tags=["Recepción"])
def scan(body: Scan, request: Request, _=Depends(warehouse_staff)):
    with operation(request) as ops:
        return ops.scan(body.value)


@router.post("/reception/release-cargo", tags=["Recepción"])
def release_cargo(body: ParcelRef, request: Request, user=Depends(warehouse_staff)):
    with operation(request, user, write=True) as ops:
        return ops.release_cargo(ops.get(body.guide))


@router.post("/reception/receive-piece", tags=["Recepción"])
def receive_piece(body: ParcelRef, request: Request, user=Depends(warehouse_staff)):
    with operation(request, user, write=True) as ops:
        return ops.receive_piece(ops.get(body.guide))


@router.post("/reception/verify", tags=["Recepción"])
def verify(body: Verification, request: Request, user=Depends(warehouse_staff)):
    with operation(request, user, write=True) as ops:
        return ops.verify(ops.get(body.guide), body.model_dump())


@router.post("/reception/recommend-position", tags=["Recepción"])
def recommend_position(body: ParcelRef, request: Request, _=Depends(warehouse_staff)):
    with operation(request) as ops:
        return ops.recommend_storage(ops.get(body.guide))


@router.get("/reception/recommend-position/{guide}", tags=["Recepción"])
def current_recommendation(guide: str, request: Request, _=Depends(warehouse_staff)):
    with operation(request) as ops:
        parcel = ops.get(guide)
        if parcel["status"] not in {"recibida_destino", "espera_espacio"}:
            raise OperationError("La encomienda debe estar verificada y pendiente de ubicación.")
        return ops.recommend_storage(parcel)


@router.post("/reception/reserve", tags=["Recepción"])
def reserve(body: Reservation, request: Request, user=Depends(warehouse_staff)):
    with operation(request, user, write=True) as ops:
        parcel = ops.get(body.guide)
        if parcel["status"] == "pendiente_deposito" and body.code in {None, parcel["slot_code"]}:
            return parcel
        return ops.reserve(parcel, body.code)


@router.post("/reception/confirm-storage", tags=["Recepción"])
def confirm_storage(body: Deposit, request: Request, user=Depends(warehouse_staff)):
    with operation(request, user, write=True) as ops:
        parcel = ops.get(body.guide)
        result = ops.deposit(parcel, body.present, body.closed, body.locker_pickup_at)
        if body.reason:
            ops.store.event(parcel["guide"], "motivo_deposito", user["id"], slot=parcel["slot_code"], notes=body.reason)
        return with_qr(result)


@router.get("/warehouse/summary", tags=["Almacén"])
def summary(request: Request, _=Depends(operator)):
    with operation(request) as ops:
        positions = ops.store.positions()
        states = ["disponible", "reservada", "ocupada", "pendiente_liberacion", "inhabilitada"]
        counts = {state: sum(p["state"] == state for p in positions) for state in states}
        groups = {
            kind: {state: sum(p[field] == kind and p["state"] == state for p in positions)
                   for state in states}
            for field, keys in (("kind", ["rack", "casillero"]), ("size", ["pequeno", "mediano", "grande"]))
            for kind in keys
        }
        return {"total": len(positions), **counts, "groups": groups}


@router.get("/metrics", tags=["Almacén"])
def metrics(request: Request, _=Depends(operator)):
    with operation(request) as ops:
        return {"source": "operacion_local", **ops.store.metrics(),
                "transport": ops.store.trips(limit=20, company_id=ops.store.tenant()["company_id"])}


@router.get("/warehouse/layout", tags=["Almacén"])
def layout(request: Request, _=Depends(operator)):
    with operation(request) as ops:
        return ops.store.layout()


@router.get("/warehouse/positions", tags=["Almacén"])
def positions(request: Request, kind: str | None = None, size: str | None = None,
              state: str | None = None, mode: str | None = None, rack: str | None = None,
              level: int | None = None, guide: str | None = None, since: date | None = None,
              min_hours: int | None = Query(None, ge=0), _=Depends(operator)):
    with operation(request) as ops:
        from app.domain.logistics import BOLIVIA

        now = utcnow()
        rows = ops.store.positions()
        fields = {"kind": kind, "size": size, "state": state, "mode": mode,
                  "rack_code": rack, "level": level, "guide": guide}
        return [
            row for row in rows
            if all(value is None or row[field] == value for field, value in fields.items())
            and (since is None or (row["stored_at"] and row["stored_at"].astimezone(BOLIVIA).date() >= since))
            and (min_hours is None or (row["stored_at"] and now - row["stored_at"] >= timedelta(hours=min_hours)))
        ]


@router.get("/warehouse/positions/{code}", tags=["Almacén"])
def position(code: str, request: Request, _=Depends(operator)):
    with operation(request) as ops:
        rows = ops.store.positions(code)
        if not rows:
            raise OperationError("No se encontró la posición.", 404)
        slot = rows[0]
        guide = slot["guide"]
        return {"position": slot, "shipment": ops.store.parcel(guide) if guide else None,
                "history": ops.store.history(guide) if guide else []}


@router.patch("/warehouse/positions/{code}", tags=["Almacén"])
def configure_position(code: str, body: SlotChange, request: Request, user=Depends(require())):
    with operation(request, user, write=True) as ops:
        rows = ops.store.positions(code)
        if not rows or rows[0]["guide"]:
            raise OperationError("Solo se puede configurar una posición sin encomienda.")
        changes = body.model_dump(exclude_none=True)
        ops.store.update("slots", "code", code, {**changes, "updated_at": utcnow()})
        ops.fill_queue()
        return ops.store.positions(code)[0]


@router.get("/warehouse/queue", tags=["Almacén"])
def queue(request: Request, _=Depends(operator)):
    with operation(request) as ops:
        return ops.store.queue()


@router.post("/warehouse/reassign", tags=["Almacén"])
def reassign(body: Reassign, request: Request, user=Depends(warehouse_staff)):
    with operation(request, user, write=True) as ops:
        parcel = ops.get(body.guide)
        result = ops.reassign(parcel, body.code, body.confirmed)
        if body.reason:
            ops.store.event(parcel["guide"], "motivo_reubicacion", user["id"], old_slot=parcel["slot_code"],
                            slot=body.code, notes=body.reason)
        return with_qr(result)


@router.post("/warehouse/incidents", status_code=201, tags=["Almacén"])
def report_incident(body: WarehouseIncident, request: Request, user=Depends(warehouse_staff)):
    with operation(request, user, write=True) as ops:
        parcel = ops.get(body.guide)
        ops.store.event(parcel["guide"], "incidencia_" + body.reason, user["id"],
                        slot=parcel["slot_code"], notes=body.notes)
        ops.store.open_alert(parcel["guide"], "incidencia_" + body.reason)
        return {"guide": parcel["guide"], "reason": body.reason}


@router.post("/warehouse/location-counts", status_code=201, tags=["Almacén"])
def count_location(body: LocationCount, request: Request, user=Depends(warehouse_staff)):
    with operation(request, user, write=True) as ops:
        slots = ops.store.positions(body.code)
        if not slots or not slots[0]["guide"] or slots[0]["state"] == "reservada":
            raise OperationError("Selecciona una posición ocupada de tu empresa.", 404)
        slot = slots[0]
        matched = slot["guide"] == body.observed_guide
        ops.store.event(slot["guide"], "conteo_ubicacion_correcta" if matched else "conteo_ubicacion_discrepante",
                        user["id"], slot=slot["code"], notes=body.observed_guide)
        if not matched:
            ops.store.open_alert(slot["guide"], "incidencia_discrepancia_ubicacion")
        return {"matched": matched}


@router.post("/warehouse/release", tags=["Almacén"])
def release(body: Release, request: Request, user=Depends(warehouse_staff)):
    with operation(request, user, write=True) as ops:
        return ops.release(ops.get(body.guide), body.empty)


@router.post("/warehouse/notify", tags=["Almacén"])
def notify_available(body: ParcelNotice, request: Request, user=Depends(warehouse_staff)):
    with operation(request, user, write=True) as ops:
        return ops.notices.send(ops.get(body.guide), "disponible", body.channel)


@router.get("/racks", tags=["Almacén"])
def racks(request: Request, _=Depends(operator)):
    with operation(request) as ops:
        return ops.store.layout()["racks"]


@router.post("/racks", status_code=201, tags=["Almacén"])
def register_rack(body: ExistingRack, request: Request, user=Depends(require())):
    with operation(request, user, write=True) as ops:
        if not ops.store.one("SELECT code FROM warehouses WHERE code=%s AND company_id=%s AND active",
                             (body.site_code, user["company_id"])):
            raise OperationError("Selecciona una sede habilitada de tu empresa.", 404)
        ops.store.insert("racks", {
            "code": body.code, "label": body.label, "warehouse_code": body.site_code,
            "exterior_width": body.width * body.positions_per_level,
            "exterior_height": body.height * body.levels, "exterior_depth": body.depth,
        }, key="code")
        size = classify(body.model_dump() | {"can_rotate": False})
        for level in range(1, body.levels + 1):
            ops.store.run("INSERT INTO rack_levels (rack_code,level) VALUES (%s,%s)", (body.code, level))
            for column in range(1, body.positions_per_level + 1):
                row = body.levels - level + 1
                ops.store.insert("slots", {
                    "code": f"{body.code}-N{level}-{column:02d}", "warehouse_code": body.site_code, "kind": "rack",
                    "rack_code": body.code, "level": level, "size": size, "accepts_fragile": body.accepts_fragile,
                    "width": body.width, "height": body.height, "depth": body.depth, "weight": body.weight,
                    "nominal_width": body.width, "nominal_height": body.height, "nominal_depth": body.depth,
                    "opening_width": body.width, "opening_height": body.height, "opening_depth": body.depth,
                    "layout_row": row, "layout_column": column, "x": (column - 1) * body.width,
                    "y": (row - 1) * body.height, "relative_width": body.width / 40,
                }, key="code")
        return {"code": body.code, "positions": body.levels * body.positions_per_level}


@router.get("/racks/{code}", tags=["Almacén"])
def rack(code: str, request: Request, _=Depends(operator)):
    with operation(request) as ops:
        record = next((rack for rack in ops.store.layout()["racks"] if rack["code"] == code), None)
        if not record:
            raise OperationError("No se encontró el rack.", 404)
        return record


@router.get("/lockers", tags=["Almacén"])
def lockers(request: Request, _=Depends(operator)):
    with operation(request) as ops:
        return ops.store.layout()["lockers"]


@router.get("/lockers/{code}", tags=["Almacén"])
def locker(code: str, request: Request, _=Depends(operator)):
    with operation(request) as ops:
        state = ops.locker.get(code)
        state["open_too_long"] = bool(state["door_open"] and state["opened_at"]
                                    and utcnow() - state["opened_at"] >= timedelta(minutes=2))
        return {**ops.store.positions(code)[0], **state}


@router.post("/lockers/{code}/simulate-event", tags=["Almacén"])
def simulate(code: str, body: LockerEvent, request: Request, user=Depends(warehouse_staff)):
    with operation(request, user, write=True) as ops:
        ops.require_simulation()
        state = ops.locker.get(code)
        if body.event == "fallo_siguiente":
            return ops.locker.set(code, fail_next=True)
        if not state["door_open"]:
            raise OperationError("El casillero no está abierto.")
        if body.event == "retirar_paquete":
            return ops.locker.set(code, parcel_present=False)
        return ops.locker.set(code, door_open=False)


@router.post("/pickup/issue-qr", tags=["Retiro"])
def issue_qr(body: ParcelRef, request: Request, user=Depends(require("recepcion", "ventanilla"))):
    with operation(request, user, write=True) as ops:
        return with_qr({"credential": ops.issue(ops.get(body.guide))})


@router.post("/pickup/revoke-qr", tags=["Retiro"])
def revoke_qr(body: ParcelRef, request: Request, user=Depends(warehouse_staff)):
    with operation(request, user, write=True) as ops:
        parcel = ops.get(body.guide)
        if parcel["status"] == "retiro_en_proceso":
            raise OperationError("Resuelve el retiro en curso antes de revocar la credencial.")
        ops.revoke(parcel["guide"])
        ops.store.event(parcel["guide"], "qr_revocado", user["id"], slot=parcel["slot_code"])
        return {"revoked": True}


@router.post("/pickup/validate-qr", tags=["Retiro autónomo"])
def validate_qr(body: QRCredential, request: Request):
    return kiosk_action(request, "validate-qr", body)


@router.post("/pickup/authorize-opening", tags=["Retiro autónomo"])
def authorize_opening(body: QRCredential, request: Request):
    return kiosk_action(request, "authorize-opening", body)


@router.post("/pickup/confirm", tags=["Retiro autónomo"])
def confirm_pickup(body: PickupConfirmation, request: Request):
    return kiosk_action(request, "confirm", body)


def kiosk_action(request, path, body):
    client = request.client.host if request.client else "local"
    with operation(request, write=True, public_access=True) as ops:
        if not ops.meter("qr:" + client):
            return JSONResponse({"detail": "Demasiados intentos. Intenta en un minuto."}, status_code=429)
        if path == "validate-qr":
            found = ops.validate(body.token, allow_in_progress=True)
            result = None
            if found:
                row, parcel = found
                ops.store.event(parcel["guide"], "qr_validado", slot=row["slot_code"])
                result = {"guide": parcel["guide"], "slot_code": row["slot_code"],
                          "expires_at": row["expires_at"], "in_progress": parcel["status"] == "retiro_en_proceso"}
        elif path == "authorize-opening":
            result = ops.authorize(body.token)
        else:
            result = ops.finish(body.token, body.removed, body.closed)
        if result is None:
            return JSONResponse({"detail": "La credencial no es válida, venció o ya se utilizó."}, status_code=403)
        return result


@router.post("/pickup/assisted", tags=["Retiro"])
def assisted(body: Assisted, request: Request, user=Depends(pickup_staff)):
    with operation(request, user, write=True) as ops:
        return ops.assisted(ops.get(body.guide), body.identity_number, body.complement, body.confirmed)


@router.post("/pickup/assisted-event/{event_type}", tags=["Retiro"])
def assisted_event(event_type: str, body: ParcelRef, request: Request, user=Depends(pickup_staff)):
    previous = {"llegada_destinatario": None, "atencion_iniciada": "llegada_destinatario",
                "ubicacion_localizada": "atencion_iniciada"}
    with operation(request, user, write=True) as ops:
        parcel = ops.get(body.guide)
        if event_type not in previous or parcel["status"] in {"entregada", "cancelada"}:
            raise OperationError("El hito requiere una encomienda activa.", 422)
        ops.store.run("SELECT id FROM parcels WHERE id=%s FOR UPDATE", (parcel["id"],))
        history = set()
        for item in ops.store.history(parcel["guide"]):
            if item["kind"] == "visita_sin_retiro":
                history.clear()
            else:
                history.add(item["kind"])
        required = previous[event_type]
        if required and required not in history:
            raise OperationError("Registra primero el hito anterior.")
        if event_type not in history:
            ops.store.event(parcel["guide"], event_type, user["id"], slot=parcel["slot_code"])
        return {"event": event_type, "guide": parcel["guide"]}


@router.post("/pickup/visit-failures", status_code=201, tags=["Retiro"])
def failed_visit(body: VisitFailure, request: Request, user=Depends(pickup_staff)):
    with operation(request, user, write=True) as ops:
        parcel = ops.get(body.guide)
        ops.store.run("SELECT id FROM parcels WHERE id=%s FOR UPDATE", (parcel["id"],))
        latest = ops.store.one("""SELECT kind FROM parcel_events WHERE guide=%s
            AND kind IN ('llegada_destinatario','visita_sin_retiro','retiro_confirmado') ORDER BY id DESC LIMIT 1""",
                               (parcel["guide"],))
        if not latest or latest["kind"] != "llegada_destinatario" or parcel["status"] in {"entregada", "cancelada"}:
            raise OperationError("Registra la llegada del cliente antes de cerrar la visita.")
        notes = body.reason + (" · " + body.notes if body.notes else "")
        ops.store.event(parcel["guide"], "visita_sin_retiro", user["id"], slot=parcel["slot_code"], notes=notes)
        ops.store.run("DELETE FROM pickup_visits WHERE guide=%s", (parcel["guide"],))
        return {"guide": parcel["guide"], "reason": body.reason}


@router.post("/pickup/register-payment", tags=["Pagos"])
def payment(body: Payment, request: Request, user=Depends(require("ventanilla", "envios"))):
    with operation(request, user, write=True) as ops:
        parcel = ops.get(body.guide)
        if user["role"] == "envios" and parcel["mode"] != "prepago":
            raise OperationError("El cobro contra entrega corresponde a ventanilla.", 403)
        if parcel["mode"] == "por_pagar" and parcel["status"] != "disponible":
            raise OperationError("Registra el pago cuando esté disponible para retiro.")
        return ops.pay(parcel["guide"], body.amount, body.method, body.request_id)


@router.get("/alerts", tags=["Alertas"])
@router.get("/alerts/pending", tags=["Alertas"])
def alerts(request: Request, pending: bool = False, limit: int = Query(100, ge=1, le=200),
           offset: int = Query(0, ge=0), _=Depends(operator)):
    with operation(request) as ops:
        return ops.store.alert_list(pending or request.url.path.endswith("/pending"), limit, offset)


@router.post("/alerts/check", tags=["Alertas"])
def check_alerts(request: Request, user=Depends(require())):
    with operation(request, user, write=True) as ops:
        return {"created": ops.notices.check()}


@router.post("/alerts/{alert_id}/notify", tags=["Alertas"])
def notify_alert(alert_id: int, body: Notice, request: Request,
                 user=Depends(require("recepcion", "ventanilla"))):
    with operation(request, user, write=True) as ops:
        item = ops.store.one("SELECT * FROM alerts WHERE id=%s AND kind='retiro_72h' AND resolved_at IS NULL", (alert_id,))
        if not item:
            raise OperationError("La alerta no existe o ya se resolvió.", 404)
        parcel = ops.get(item["guide"])
        if parcel["status"] != "disponible":
            raise OperationError("La encomienda ya no está disponible para retiro.")
        return ops.notices.send(parcel, "retiro_72h", body.channel, alert_id)


@router.post("/alerts/{alert_id}/resolve-incident", tags=["Alertas"])
def resolve_incident(alert_id: int, request: Request, user=Depends(require("recepcion", "ventanilla"))):
    with operation(request, user, write=True) as ops:
        item = ops.store.one("""UPDATE alerts SET resolved_at=clock_timestamp()
            WHERE id=%s AND resolved_at IS NULL AND left(kind,11)='incidencia_' RETURNING guide,kind""", (alert_id,))
        if not item:
            raise OperationError("No se encontró una incidencia abierta.", 404)
        ops.store.event(item["guide"], "incidencia_resuelta", user["id"], notes=item["kind"])
        return item


@router.get("/notifications/history", tags=["Alertas"])
def notification_history(request: Request, guide: str | None = None, limit: int = Query(100, ge=1, le=200),
                         offset: int = Query(0, ge=0), _=Depends(operator)):
    with operation(request) as ops:
        return ops.store.all("""
            SELECT * FROM notifications WHERE (%s::text IS NULL OR guide=%s)
            ORDER BY created_at DESC LIMIT %s OFFSET %s
        """, (guide, guide, limit, offset))
