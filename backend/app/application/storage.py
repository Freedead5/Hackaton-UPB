import hmac
import io
import secrets
from datetime import timedelta
from hashlib import sha256
from zoneinfo import ZoneInfo

import qrcode
from psycopg.types.json import Jsonb

from app.application.notifications import Notifications
from app.application.site_hours import is_open_at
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

    def release_cargo(self, parcel):
        if parcel["transport_mode"] != "aereo" or not parcel["arrived_at"]:
            raise OperationError("Primero registra el arribo del vuelo.")
        if parcel["cargo_released_at"] is None:
            now = utcnow()
            self.store.update("parcels", "guide", parcel["guide"],
                              {"cargo_released_at": now, "air_ready_at": now})
            self.store.event(parcel["guide"], "liberacion_carga_aerea", self.actor)
        return self.get(parcel["guide"])

    def receive_piece(self, parcel):
        if not parcel["arrived_at"] or parcel["status"] != "en_transito":
            raise OperationError("Registra el arribo antes de confirmar la descarga de la pieza.")
        if parcel.get("transport_mode") == "aereo" and not parcel.get("air_ready_at"):
            raise OperationError("Confirma la liberación de la carga aérea antes de recibirla.")
        if not parcel["received_at"]:
            self.store.update("parcels", "guide", parcel["guide"], {"received_at": utcnow()})
            self.store.event(parcel["guide"], "recepcion_pieza", self.actor)
        return self.get(parcel["guide"])

    def verify(self, parcel, data):
        if parcel.get("transport_mode") == "aereo" and not parcel.get("air_ready_at"):
            raise OperationError("Confirma la liberación de la carga aérea antes de recibirla.")
        if parcel["status"] == "en_transito":
            trip = self.store.trip(parcel["departure_id"])
            if not trip or trip["status"] != "llegada":
                raise OperationError("Primero registra la llegada del transporte.")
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
            parcel = self.transition(parcel, "recibida_destino", "recepcion", received_at=parcel["received_at"] or utcnow(), **updates)
        else:
            self.store.update("parcels", "guide", parcel["guide"], updates)
            parcel = self.get(parcel["guide"])
        if review:
            parcel = self.transition(parcel, "revision", "revision")
            self.notices.send(parcel, "incidencia")
        self.store.event(parcel["guide"], "verificacion_pieza", self.actor,
                         notes="Requiere revisión" if review else "Verificación conforme")
        return parcel

    def recommend_storage(self, parcel):
        if parcel["destination"] != "SCZ":
            return {"recommended": None, "alternatives": [], "rejected": [
                {"code": "", "reason": "El almacén piloto atiende Santa Cruz de la Sierra."},
            ]}
        if parcel["requires_review"] or parcel["special_conditions"]:
            return {"recommended": None, "alternatives": [], "rejected": [
                {"code": "", "reason": "Requiere revisión antes de almacenarse"},
            ]}
        return recommend_position(parcel, self.store.positions())

    def reserve(self, parcel, code=None):
        if parcel["destination"] != "SCZ":
            raise OperationError("El almacén piloto solo recibe envíos con destino Santa Cruz de la Sierra.")
        if parcel["status"] not in {"recibida_destino", "espera_espacio"}:
            raise OperationError("La encomienda debe estar verificada y pendiente de ubicación.")
        proposal = self.recommend_storage(parcel)
        chosen = self.pick_position(proposal, code)
        if not chosen:
            if eligible(parcel):
                self.record_capacity_request(parcel, None, "sin_cupo", "No hay casillero compatible.")
            return self.transition(parcel, "espera_espacio", "cola_espacio") if parcel["status"] != "espera_espacio" else parcel
        if eligible(parcel):
            if chosen["kind"] == "casillero":
                self.record_capacity_request(parcel, chosen["code"], "confirmada")
            else:
                self.record_capacity_request(parcel, None, "sin_cupo", "No hay casillero compatible; retiro asistido.")
        self.add_assignment(parcel, chosen)
        return self.transition(parcel, "pendiente_deposito", "reserva", slot_code=chosen["code"])

    def record_capacity_request(self, parcel, slot_code, status, reason=None):
        tenant = self.store.tenant()
        now = utcnow()
        window_hours = self.store.one(
            "SELECT pickup_window_hours FROM warehouses WHERE code=%s", (parcel["site_code"],)
        )["pickup_window_hours"]
        end = now + timedelta(hours=window_hours)
        if status == "confirmada":
            self.store.insert("capacity_requests", {
                "guide": parcel["guide"], "company_id": parcel["company_id"] or tenant["company_id"],
                "site_code": parcel["site_code"] or tenant["site_code"], "size": parcel["size"],
                "requested_from": now, "requested_until": end, "status": status, "slot_code": slot_code,
                "confirmed_at": now,
            })
        else:
            self.store.insert("capacity_requests", {
                "guide": parcel["guide"], "company_id": parcel["company_id"] or tenant["company_id"],
                "site_code": parcel["site_code"] or tenant["site_code"], "size": parcel["size"],
                "requested_from": now, "requested_until": end, "status": status, "reason": reason,
            })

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

    def deposit(self, parcel, present, closed, pickup_at=None):
        if parcel["status"] == "disponible":
            return {"shipment": parcel, "credential": None}
        if parcel["status"] != "pendiente_deposito" or not present:
            raise OperationError("Se requiere una reserva y confirmar la presencia de la encomienda.")
        code = parcel["slot_code"]
        locker = parcel["slot_kind"] == "casillero"
        now = utcnow()
        if pickup_at and (not locker or pickup_at <= now):
            raise OperationError("El horario de retiro debe ser futuro y corresponde a un casillero.")
        if locker:
            self.require_simulation()
            if not closed or not eligible(parcel):
                raise OperationError("Confirma el cierre y las condiciones de autoservicio.")
            self.locker.set(code, parcel_present=True, door_open=False, opened_at=None)
        self.store.run("UPDATE storage_assignments SET stored_at=%s WHERE guide=%s AND released_at IS NULL",
                       (now, parcel["guide"]))
        self.store.update("slots", "code", code, {"updated_at": now})
        if locker:
            window_hours = self.store.one(
                "SELECT pickup_window_hours FROM warehouses WHERE code=%s", (parcel["site_code"],)
            )["pickup_window_hours"]
            pickup_deadline = pickup_at or now
            self.store.run("""
                UPDATE capacity_requests SET requested_from=%s,requested_until=%s,size=%s
                WHERE guide=%s AND status='confirmada'
            """, (now, pickup_deadline + timedelta(hours=window_hours), parcel["size"], parcel["guide"]))
        parcel = self.transition(
            parcel, "almacenada_casillero" if locker else "almacenada_rack", "deposito_confirmado", stored_at=now,
        )
        available = self.transition(parcel, "disponible", "disponible_retiro", available_at=now,
                                    locker_pickup_at=(pickup_at or now) if locker else None)
        if locker:
            scheduled_at = pickup_at or now
            self.store.run("""
                INSERT INTO locker_appointments
                    (guide,company_id,site_code,slot_code,scheduled_at,expires_at,status)
                VALUES (%s,%s,%s,%s,%s,%s,'scheduled')
                ON CONFLICT (guide) DO UPDATE SET
                    company_id=excluded.company_id,site_code=excluded.site_code,
                    slot_code=excluded.slot_code,scheduled_at=excluded.scheduled_at,
                    expires_at=excluded.expires_at,status='scheduled',updated_at=clock_timestamp()
            """, (parcel["guide"], parcel["company_id"], parcel["site_code"], code,
                  scheduled_at, scheduled_at + timedelta(hours=24)))
        credential = self.issue(available) if locker else None
        self.notices.send(available, "disponible")
        return {"shipment": available, "credential": credential}

    def schedule_locker_appointment(self, parcel, scheduled_at):
        now = utcnow()
        if (parcel["status"] != "disponible" or parcel["slot_kind"] != "casillero"
                or not eligible(parcel)):
            raise OperationError("La encomienda debe estar disponible en un casillero compatible.")
        if not now < scheduled_at <= now + timedelta(days=30):
            raise OperationError("Elige una cita futura dentro de los próximos 30 días.", 422)
        site = self.store.one("SELECT timezone FROM warehouses WHERE code=%s", (parcel["site_code"],))
        local_datetime = scheduled_at.astimezone(ZoneInfo(site["timezone"]))
        if not is_open_at(self.store, parcel["site_code"], local_datetime):
            raise OperationError("La cita debe estar dentro del horario de atención de la sede.", 422)
        current = self.store.one("SELECT * FROM locker_appointments WHERE guide=%s", (parcel["guide"],))
        if current and (
            current["status"] == "expired"
            or (current["status"] == "scheduled" and current["expires_at"] <= now)
        ):
            raise OperationError("La cita venció. El operador debe devolver primero el paquete al rack.", 409)
        if current and current["status"] == "scheduled" and current["scheduled_at"] == scheduled_at:
            return {"appointment": current, "credential": None}

        expires_at = scheduled_at + timedelta(hours=24)
        self.store.run("""
            UPDATE parcels SET locker_pickup_at=%s WHERE guide=%s
        """, (scheduled_at, parcel["guide"]))
        self.store.run("""
            INSERT INTO locker_appointments
                (guide,company_id,site_code,slot_code,scheduled_at,expires_at,status)
            VALUES (%s,%s,%s,%s,%s,%s,'scheduled')
            ON CONFLICT (guide) DO UPDATE SET
                slot_code=excluded.slot_code,scheduled_at=excluded.scheduled_at,
                expires_at=excluded.expires_at,status='scheduled',updated_at=clock_timestamp()
        """, (parcel["guide"], parcel["company_id"], parcel["site_code"], parcel["slot_code"],
              scheduled_at, expires_at))
        self.store.run("""
            UPDATE capacity_requests SET requested_from=%s,requested_until=%s
            WHERE guide=%s AND status='confirmada'
        """, (scheduled_at, expires_at, parcel["guide"]))
        self.revoke(parcel["guide"])
        self.store.event(parcel["guide"], "cita_casillero_programada", self.actor,
                         slot=parcel["slot_code"], notes=scheduled_at.isoformat())
        updated = self.get(parcel["guide"])
        return {"appointment": self.store.one(
            "SELECT * FROM locker_appointments WHERE guide=%s", (parcel["guide"],)
        ), "credential": self.issue(updated)}

    def require_simulation(self):
        if not self.simulated:
            raise OperationError("El controlador simulado está desactivado.", 403)

    def revoke(self, guide):
        self.store.run("""
            UPDATE qr_tokens SET revoked_at=clock_timestamp()
            WHERE guide=%s AND used_at IS NULL AND revoked_at IS NULL
        """, (guide,))

    def expire_locker_reservations(self):
        expired = self.store.all("""
            UPDATE locker_appointments a SET status='expired',updated_at=clock_timestamp()
            WHERE a.status='scheduled' AND a.expires_at<=clock_timestamp()
              AND EXISTS (
                  SELECT 1 FROM parcels p
                  WHERE p.guide=a.guide AND p.status='disponible' AND p.slot_code=a.slot_code
              )
            RETURNING a.guide,a.slot_code
        """)
        for appointment in expired:
            self.revoke(appointment["guide"])
            self.store.open_alert(appointment["guide"], "cita_casillero_vencida")
            self.store.run("""
                UPDATE capacity_requests SET status='vencida',expired_at=clock_timestamp()
                WHERE guide=%s AND status='confirmada'
            """, (appointment["guide"],))
            self.store.event(
                appointment["guide"], "cita_casillero_vencida", self.actor,
                slot=appointment["slot_code"], actor_kind="sistema",
            )
        return len(expired)

    def issue(self, parcel):
        if (parcel["status"] != "disponible" or parcel["slot_kind"] != "casillero"
                or not eligible(parcel)):
            raise OperationError("La encomienda no cumple las condiciones de retiro autónomo.")
        state = self.locker.get(parcel["slot_code"])
        if state["door_open"] or not state["parcel_present"]:
            raise OperationError("El casillero debe estar cerrado y con la encomienda depositada.")
        now = utcnow()
        pickup_at = parcel.get("locker_pickup_at")
        site = self.store.one("SELECT pickup_window_hours FROM warehouses WHERE code=%s", (parcel["site_code"],))
        window_hours = site["pickup_window_hours"] if site else 24
        expires = pickup_at + timedelta(hours=window_hours) if pickup_at else now + timedelta(hours=window_hours)
        if expires <= now:
            raise OperationError("La reserva venció. Confirma el traslado a rack antes de programar otro retiro.")
        self.revoke(parcel["guide"])
        token = "SBL1_" + secrets.token_urlsafe(32)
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
        now = utcnow()
        if row["expires_at"] <= now:
            updated = self.store.one("""
                UPDATE qr_tokens SET revoked_at=%s WHERE id=%s AND revoked_at IS NULL
                RETURNING id
            """, (now, row["id"]))
            if updated:
                self.store.event(parcel["guide"], "qr_vencido", self.actor, slot=row["slot_code"],
                                 actor_kind="sistema")
                self.store.run("""
                    UPDATE capacity_requests SET status='vencida',expired_at=clock_timestamp()
                    WHERE guide=%s AND status='confirmada'
                """, (parcel["guide"],))
                self.store.run("""
                    UPDATE locker_appointments SET status='expired',updated_at=clock_timestamp()
                    WHERE guide=%s AND status='scheduled'
                """, (parcel["guide"],))
            return None
        pickup_at = parcel.get("locker_pickup_at")
        valid_stage = (parcel["status"] == "disponible" and row["expires_at"] > now
                       and (pickup_at is None or pickup_at <= now))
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
            self.store.open_alert(parcel["guide"], "incidencia_falla_puerta")
            return {"opened": False, "error": "El controlador simulado informó un fallo de apertura."}
        self.store.event(parcel["guide"], "puerta_abierta", self.actor, slot=row["slot_code"],
                         actor_kind="autoservicio")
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
        self.store.event(parcel["guide"], "cierre", self.actor, slot=row["slot_code"], actor_kind="autoservicio")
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
        if parcel["balance"] > 0 and not (
            parcel["mode"] == "cuenta_corporativa" and parcel.get("corporate_account_active", False)
        ):
            raise OperationError("Debes registrar el pago pendiente antes de entregar.")
        if parcel["slot_kind"] == "casillero":
            raise OperationError("Reubica la encomienda en un rack antes de un retiro asistido.")
        self.store.event(parcel["guide"], "identidad_verificada", self.actor, slot=parcel["slot_code"])
        return self.complete(parcel, "asistido")

    def complete(self, parcel, mode):
        self.end_assignment(parcel)
        self.revoke(parcel["guide"])
        shipment = self.transition(parcel, "entregada", "retiro_confirmado", picked_up_at=utcnow(), pickup_mode=mode)
        self.store.run("SELECT set_config('smartlocker.company_id',%s,true)", (parcel["company_id"],))
        shared_contract = self.store.one("""
            SELECT pickup_fee FROM commercial_contracts
            WHERE company_id=%s AND site_code=%s AND modality='shared_monthly'
              AND active_from<=CURRENT_DATE AND (active_until IS NULL OR active_until>=CURRENT_DATE)
            ORDER BY active_from DESC LIMIT 1
        """, (parcel["company_id"], parcel["site_code"]))
        pickup_fee = shared_contract["pickup_fee"] if shared_contract else 0
        self.store.run("""
            INSERT INTO pickup_completions (guide,company_id,site_code,pickup_mode,pickup_fee)
            VALUES (%s,%s,%s,%s,%s) ON CONFLICT (guide) DO NOTHING
        """, (parcel["guide"], parcel["company_id"], parcel["site_code"], mode, pickup_fee))
        self.store.run("""
            UPDATE capacity_requests SET status='retirada'
            WHERE guide=%s AND status IN ('confirmada','vencida')
        """, (parcel["guide"],))
        self.store.run("""
            UPDATE locker_appointments SET status='completed',updated_at=clock_timestamp()
            WHERE guide=%s AND status='scheduled'
        """, (parcel["guide"],))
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
        now = utcnow()
        pickup_at = parcel.get("locker_pickup_at")
        window_hours = self.store.one(
            "SELECT pickup_window_hours FROM warehouses WHERE code=%s", (parcel["site_code"],)
        )["pickup_window_hours"]
        if pickup_at and pickup_at + timedelta(hours=window_hours) <= now and chosen["kind"] != "rack":
            raise OperationError("La reserva venció. Traslada primero la encomienda a un rack.")
        if chosen["kind"] != "casillero":
            pickup_at = None
            self.store.run("""UPDATE alerts SET resolved_at=clock_timestamp()
                WHERE guide=%s AND kind='cita_casillero_vencida' AND resolved_at IS NULL""", (parcel["guide"],))
            self.store.run("""
                UPDATE capacity_requests SET status='retornada_rack'
                WHERE guide=%s AND status IN ('confirmada','vencida')
            """, (parcel["guide"],))
            self.store.run("""
                UPDATE locker_appointments SET status='returned_to_rack',updated_at=clock_timestamp()
                WHERE guide=%s AND status IN ('scheduled','expired')
            """, (parcel["guide"],))
        elif stored and pickup_at is None:
            pickup_at = now
        if chosen["kind"] == "casillero" and eligible(parcel):
            existing = self.store.one("""
                SELECT id FROM capacity_requests WHERE guide=%s AND status='confirmada'
            """, (parcel["guide"],))
            if existing:
                self.store.run("""
                    UPDATE capacity_requests SET slot_code=%s,requested_from=%s,requested_until=%s
                    WHERE id=%s
                """, (code, now, now + timedelta(hours=window_hours), existing["id"]))
            else:
                self.record_capacity_request(parcel, code, "confirmada")
            self.store.run("""
                INSERT INTO locker_appointments
                    (guide,company_id,site_code,slot_code,scheduled_at,expires_at,status)
                VALUES (%s,%s,%s,%s,%s,%s,'scheduled')
                ON CONFLICT (guide) DO UPDATE SET
                    company_id=excluded.company_id,site_code=excluded.site_code,
                    slot_code=excluded.slot_code,scheduled_at=excluded.scheduled_at,
                    expires_at=excluded.expires_at,status='scheduled',updated_at=clock_timestamp()
            """, (parcel["guide"], parcel["company_id"], parcel["site_code"], code,
                  pickup_at or now, (pickup_at or now) + timedelta(hours=24)))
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
        moved = self.transition(parcel, parcel["status"], "reubicacion", slot_code=code, locker_pickup_at=pickup_at)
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
        self.store.run("""
            UPDATE capacity_requests SET status='cancelada'
            WHERE guide=%s AND status IN ('confirmada','solicitada')
        """, (parcel["guide"],))
        self.store.run("""
            UPDATE locker_appointments SET status='cancelled',updated_at=clock_timestamp()
            WHERE guide=%s AND status='scheduled'
        """, (parcel["guide"],))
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
        self.store.run("""
            UPDATE capacity_requests SET status='cancelada'
            WHERE guide=%s AND status IN ('confirmada','solicitada')
        """, (parcel["guide"],))
        self.store.run("""
            UPDATE locker_appointments SET status='cancelled',updated_at=clock_timestamp()
            WHERE guide=%s AND status='scheduled'
        """, (parcel["guide"],))
        self.revoke(parcel["guide"])
        self.store.update("payments", "guide", parcel["guide"], {"cancelled": True})
        cancelled = self.transition(parcel, "cancelada", "cancelacion")
        if parcel["slot_code"]:
            self.fill_queue()
        return cancelled
