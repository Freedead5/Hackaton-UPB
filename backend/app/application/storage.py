import hmac
import io
import secrets
from datetime import timedelta
from hashlib import sha256

import qrcode
from psycopg.types.json import Jsonb

from app.application.notifications import Notifications
from app.application.shipments import Shipments
from app.application.warehouse import OperationError
from app.domain.logistics import classify, eligible, recommend_position, utcnow


def qr_png(value):
    output = io.BytesIO()
    qrcode.make(value, box_size=5, border=3).save(output, format="PNG")
    return output.getvalue()


def parse_guide(value):
    value = value.strip().upper()
    return value.removeprefix("SMARTLOCKER:GUIA:")


class LockerController:
    def __init__(self, store):
        self.store = store

    def get(self, code):
        state = self.store.one("SELECT * FROM locker_state WHERE slot_code=%s", (code,))
        if not state:
            raise OperationError("No se encontró el casillero.", 404)
        return state

    def set(self, code, **changes):
        self.store.update("locker_state", "slot_code", code, changes)
        return self.get(code)

    def open(self, code):
        state = self.get(code)
        if state["fail_next"]:
            self.set(code, fail_next=False)
            return False
        if not state["door_open"]:
            self.set(code, door_open=True, opened_at=utcnow())
        return True


class Storage(Shipments):
    def __init__(self, store, actor=None, load_minutes=15, qr_minutes=10, simulated=True):
        super().__init__(store, actor, load_minutes)
        self.qr_minutes = qr_minutes
        self.simulated = simulated
        self.locker = LockerController(store)
        self.notices = Notifications(store, actor)

    def scan(self, value):
        return self.get(parse_guide(value))

    def verify(self, parcel, data):
        if parcel["status"] == "en_transito":
            trip = self.store.trip(parcel["departure_id"])
            if not trip or trip["status"] != "llegada":
                raise OperationError("Primero registra la llegada del bus.")
        elif parcel["status"] not in {"revision", "recibida_destino", "espera_espacio"}:
            raise OperationError("Ya se registró la recepción o la encomienda no llegó a destino.")
        measurements = {
            key: data.get(key) if data.get(key) is not None else parcel[key]
            for key in ("width", "height", "depth", "weight", "can_rotate", "fragile", "special_conditions")
        }
        review = data["requires_review"] or data["damaged"] or measurements["special_conditions"]
        changed = [key for key, value in measurements.items() if parcel[key] != value]
        if changed:
            detail = ", ".join(f"{key}: {parcel[key]} → {measurements[key]}" for key in changed)
            self.store.event(parcel["guide"], "medidas_verificadas", self.actor, notes=detail)
        updates = {
            **measurements, "size": classify(measurements), "requires_review": review,
            "authorized": data["authorized"] if data["authorized"] is not None else parcel["authorized"],
            "observations": data["observations"] or parcel["observations"],
        }
        if parcel["status"] in {"en_transito", "revision"}:
            parcel = self.transition(parcel, "recibida_destino", "recepcion", received_at=utcnow(), **updates)
        else:
            self.store.update("parcels", "guide", parcel["guide"], updates)
            parcel = self.get(parcel["guide"])
        if review:
            parcel = self.transition(parcel, "revision", "revision")
            self.notices.send(parcel, "incidencia")
        return parcel

    def recommend_storage(self, parcel):
        if parcel["requires_review"] or parcel["special_conditions"]:
            return {"recommended": None, "alternatives": [], "rejected": [
                {"code": "", "reason": "Requiere revisión antes de almacenarse"},
            ]}
        return recommend_position(parcel, self.store.positions())

    def reserve(self, parcel, code=None):
        if parcel["status"] not in {"recibida_destino", "espera_espacio"}:
            raise OperationError("La encomienda debe estar verificada y pendiente de ubicación.")
        proposal = self.recommend_storage(parcel)
        chosen = self.pick_position(proposal, code)
        if not chosen:
            return self.transition(parcel, "espera_espacio", "cola_espacio") if parcel["status"] != "espera_espacio" else parcel
        self.add_assignment(parcel, chosen)
        return self.transition(parcel, "pendiente_deposito", "reserva", slot_code=chosen["code"])

    @staticmethod
    def pick_position(proposal, code):
        first = proposal["recommended"]
        if not code:
            return first
        for candidate in ([first, *proposal["alternatives"]] if first else []):
            if candidate["code"] == code:
                return candidate
        raise OperationError("La posición seleccionada está ocupada, inhabilitada o no es compatible.")

    def add_assignment(self, parcel, chosen, stored_at=None):
        self.store.insert("storage_assignments", {
            "guide": parcel["guide"], "slot_code": chosen["code"], "operator_id": self.actor,
            "orientation": Jsonb(chosen["orientation"]), "stored_at": stored_at,
        })
        self.store.update("slots", "code", chosen["code"], {"updated_at": utcnow()})

    def end_assignment(self, parcel):
        self.store.run("""
            UPDATE storage_assignments SET released_at=clock_timestamp()
            WHERE guide=%s AND released_at IS NULL
        """, (parcel["guide"],))
        self.store.update("slots", "code", parcel["slot_code"], {"updated_at": utcnow()})

    def fill_queue(self, skip=None):
        reserved = []
        for parcel in self.store.queue():
            if parcel["guide"] == skip:
                continue
            moved = self.reserve(parcel)
            if moved["status"] == "pendiente_deposito":
                reserved.append({"guide": moved["guide"], "slot_code": moved["slot_code"]})
        return reserved

    def deposit(self, parcel, present, closed):
        if parcel["status"] == "disponible":
            return {"shipment": parcel, "credential": None}
        if parcel["status"] != "pendiente_deposito" or not present:
            raise OperationError("Se requiere una reserva y confirmar la presencia de la encomienda.")
        code = parcel["slot_code"]
        locker = parcel["slot_kind"] == "casillero"
        if locker:
            self.require_simulation()
            if not closed or not eligible(parcel):
                raise OperationError("Confirma el cierre y las condiciones de autoservicio.")
            self.locker.set(code, parcel_present=True, door_open=False, opened_at=None)
        now = utcnow()
        self.store.run("UPDATE storage_assignments SET stored_at=%s WHERE guide=%s AND released_at IS NULL",
                       (now, parcel["guide"]))
        self.store.update("slots", "code", code, {"updated_at": now})
        parcel = self.transition(
            parcel, "almacenada_casillero" if locker else "almacenada_rack", "deposito_confirmado", stored_at=now,
        )
        available = self.transition(parcel, "disponible", "disponible_retiro", available_at=now)
        credential = self.issue(available) if locker else None
        self.notices.send(available, "disponible")
        return {"shipment": available, "credential": credential}

    def require_simulation(self):
        if not self.simulated:
            raise OperationError("El controlador simulado está desactivado.", 403)

    def revoke(self, guide):
        self.store.run("""
            UPDATE qr_tokens SET revoked_at=clock_timestamp()
            WHERE guide=%s AND used_at IS NULL AND revoked_at IS NULL
        """, (guide,))

    def issue(self, parcel):
        if (parcel["status"] != "disponible" or parcel["slot_kind"] != "casillero"
                or not eligible(parcel)):
            raise OperationError("La encomienda no cumple las condiciones de retiro autónomo.")
        state = self.locker.get(parcel["slot_code"])
        if state["door_open"] or not state["parcel_present"]:
            raise OperationError("El casillero debe estar cerrado y con la encomienda depositada.")
        self.revoke(parcel["guide"])
        token = "SBL1_" + secrets.token_urlsafe(32)
        expires = utcnow() + timedelta(minutes=self.qr_minutes)
        self.store.insert("qr_tokens", {
            "digest": sha256(token.encode()).hexdigest(), "guide": parcel["guide"],
            "slot_code": parcel["slot_code"], "expires_at": expires,
        })
        self.store.event(parcel["guide"], "qr_retiro_generado", self.actor, slot=parcel["slot_code"])
        return {"token": token, "expires_at": expires}

    def meter(self, client):
        now = int(utcnow().timestamp()) // 60
        self.store.run("DELETE FROM qr_limits WHERE bucket<%s", (now - 2,))
        row = self.store.one("""
            INSERT INTO qr_limits VALUES (%s,%s,1)
            ON CONFLICT (client_key,bucket) DO UPDATE SET attempts=qr_limits.attempts+1 RETURNING attempts
        """, (sha256(client.encode()).hexdigest(), now))
        return row["attempts"] <= 12

    def validate(self, token, allow_in_progress=False):
        if not token.startswith("SBL1_"):
            return None
        row = self.store.one("""
            SELECT * FROM qr_tokens WHERE digest=%s AND used_at IS NULL AND revoked_at IS NULL
        """, (sha256(token.encode()).hexdigest(),))
        if not row:
            return None
        parcel = self.get(row["guide"])
        valid_stage = parcel["status"] == "disponible" and row["expires_at"] > utcnow()
        if allow_in_progress and parcel["status"] == "retiro_en_proceso":
            valid_stage = True
        if not valid_stage or parcel["slot_code"] != row["slot_code"] or not eligible(parcel):
            return None
        return row, parcel

    def authorize(self, token):
        self.require_simulation()
        found = self.validate(token, allow_in_progress=True)
        if not found:
            return None
        row, parcel = found
        if parcel["status"] == "retiro_en_proceso":
            return {"guide": parcel["guide"], "slot_code": row["slot_code"], "opened": self.locker.get(row["slot_code"])["door_open"]}
        if not self.locker.open(row["slot_code"]):
            self.store.event(parcel["guide"], "fallo_apertura", self.actor, slot=row["slot_code"])
            return {"opened": False, "error": "El controlador simulado informó un fallo de apertura."}
        self.transition(parcel, "retiro_en_proceso", "apertura")
        return {"guide": parcel["guide"], "slot_code": row["slot_code"], "opened": True}

    def finish(self, token, removed, closed):
        self.require_simulation()
        found = self.validate(token, allow_in_progress=True)
        if not found:
            return None
        row, parcel = found
        if parcel["status"] != "retiro_en_proceso" or not removed or not closed:
            raise OperationError("Primero autoriza la apertura y confirma el retiro y el cierre.")
        self.locker.set(row["slot_code"], parcel_present=False, door_open=False, opened_at=None)
        self.store.update("qr_tokens", "id", row["id"], {"used_at": utcnow()})
        self.store.event(parcel["guide"], "cierre", self.actor, slot=row["slot_code"])
        result = self.complete(parcel, "autonomo")
        return {"guide": result["shipment"]["guide"], "status": "entregada"}

    def assisted(self, parcel, identity, complement, confirmed):
        if parcel["status"] != "disponible" or not confirmed:
            raise OperationError("La encomienda debe estar disponible y entregada físicamente.")
        person = self.store.person(parcel["recipient_id"])
        if not person or not (
            hmac.compare_digest(person["identity_number"].encode(), identity.strip().upper().encode())
            and hmac.compare_digest(person["complement"].encode(), complement.strip().upper().encode())
        ):
            raise OperationError("La identidad no coincide con el destinatario.", 403)
        if parcel["balance"] > 0:
            raise OperationError("Debes registrar el pago pendiente antes de entregar.")
        if parcel["slot_kind"] == "casillero":
            raise OperationError("Reubica la encomienda en un rack antes de un retiro asistido.")
        self.store.event(parcel["guide"], "identidad_verificada", self.actor, slot=parcel["slot_code"])
        return self.complete(parcel, "asistido")

    def complete(self, parcel, mode):
        self.end_assignment(parcel)
        self.revoke(parcel["guide"])
        shipment = self.transition(parcel, "entregada", "retiro_confirmado", picked_up_at=utcnow(), pickup_mode=mode)
        self.store.run("UPDATE alerts SET resolved_at=clock_timestamp() WHERE guide=%s AND resolved_at IS NULL",
                       (parcel["guide"],))
        self.store.run("UPDATE notifications SET resolved_at=clock_timestamp() WHERE guide=%s AND kind='retiro_72h'",
                       (parcel["guide"],))
        self.notices.send(shipment, "retiro")
        return {"shipment": shipment, "queue_reserved": self.fill_queue()}

    def reassign(self, parcel, code, confirmed):
        if parcel["status"] not in {"pendiente_deposito", "disponible"}:
            raise OperationError("Solo se pueden reubicar reservas o encomiendas disponibles.")
        chosen = self.pick_position(self.recommend_storage(parcel), code)
        stored = parcel["stored_at"] if parcel["status"] == "disponible" else None
        if stored and not confirmed:
            raise OperationError("Confirma el traslado físico de la encomienda.")
        if parcel["slot_kind"] == "casillero":
            self.require_simulation()
            if self.locker.get(parcel["slot_code"])["door_open"]:
                raise OperationError("Cierra el casillero antes de reubicar.")
            self.locker.set(parcel["slot_code"], parcel_present=False)
        self.revoke(parcel["guide"])
        self.end_assignment(parcel)
        self.add_assignment(parcel, chosen, stored)
        moved = self.transition(parcel, parcel["status"], "reubicacion", slot_code=code)
        credential = None
        if stored and moved["slot_kind"] == "casillero":
            self.require_simulation()
            self.locker.set(code, parcel_present=True, door_open=False)
            credential = self.issue(moved)
        return {"shipment": moved, "credential": credential, "queue_reserved": self.fill_queue()}

    def release(self, parcel, empty):
        if parcel["status"] != "pendiente_deposito" or not empty:
            raise OperationError("Solo se libera una reserva vacía confirmada por el operador.")
        if parcel["slot_kind"] == "casillero" and self.locker.get(parcel["slot_code"])["parcel_present"]:
            raise OperationError("Todavía hay una encomienda en el casillero.")
        self.end_assignment(parcel)
        shipment = self.transition(parcel, "espera_espacio", "liberacion_reserva", slot_code=None)
        return {"shipment": shipment, "queue_reserved": self.fill_queue(skip=parcel["guide"])}

    def cancel(self, parcel):
        if parcel["status"] not in {"asignada_bus", "en_carga", "pendiente_transporte", "revision",
                                    "espera_espacio", "pendiente_deposito"}:
            raise OperationError("La encomienda ya está en viaje o físicamente depositada.")
        if parcel["slot_code"]:
            if parcel["slot_kind"] == "casillero" and self.locker.get(parcel["slot_code"])["parcel_present"]:
                raise OperationError("Confirma la ubicación física antes de cancelar.")
            self.end_assignment(parcel)
        self.revoke(parcel["guide"])
        self.store.update("payments", "guide", parcel["guide"], {"cancelled": True})
        cancelled = self.transition(parcel, "cancelada", "cancelacion")
        if parcel["slot_code"]:
            self.fill_queue()
        return cancelled
