from datetime import timedelta
from decimal import Decimal
from uuid import uuid4

from app.application.warehouse import OperationError
from app.domain.logistics import (
    BOLIVIA, SENDABLE, TRANSITIONS, classify, format_guide, suitable_departures, utcnow,
)


class Shipments:
    def __init__(self, store, actor=None, load_minutes=15):
        self.store = store
        self.actor = actor
        self.load_minutes = load_minutes

    def get(self, key):
        key = key.strip().upper() if isinstance(key, str) else key
        parcel = self.store.parcel(key)
        if not parcel:
            raise OperationError("No se encontró la encomienda.", 404)
        return parcel

    def transition(self, parcel, state, event, **changes):
        if state not in TRANSITIONS.get(parcel["status"], set()):
            raise OperationError("La operación no corresponde al estado actual de la encomienda.")
        guide = parcel["guide"]
        self.store.update("parcels", "guide", guide, {"status": state, **changes})
        self.store.event(
            guide, event, self.actor, parcel["status"], state,
            parcel["slot_code"], changes.get("slot_code", parcel["slot_code"]),
        )
        return self.get(guide)

    def recommend(self, data, current_departure=None, now=None):
        route = self.store.trips(data["origin"], data["destination"], limit=1000)
        earliest = (now or utcnow()) + timedelta(minutes=self.load_minutes)
        suggested = list(suitable_departures(route, data, earliest, current_departure))
        return {"recommended": suggested[0] if suggested else None, "alternatives": suggested[1:]}

    def edit_package(self, parcel, changes, assign_bus=False, departure_id=None):
        if parcel["status"] not in {"pendiente_transporte", "asignada_bus"}:
            raise OperationError("La edición de datos del paquete está disponible antes de la carga.")
        values = {**parcel, **changes}
        updates = dict(changes)
        if {"width", "height", "depth", "can_rotate"}.intersection(changes):
            updates["size"] = classify(values)
        if "pieces" in changes:
            updates["single_piece"] = values["pieces"] == 1
        self.store.update("parcels", "guide", parcel["guide"], updates)
        updated = self.get(parcel["guide"])
        if assign_bus:
            updated = self.assign(updated, departure_id)
        elif parcel["departure_id"]:
            trip = self.store.trip(parcel["departure_id"])
            if (trip["weight_used"] > float(trip["max_weight_kg"])
                    or trip["volume_used"] > float(trip["max_volume_cm3"])):
                raise OperationError("Las medidas exceden la capacidad del bus. Elige otra salida compatible.")
        self.store.event(parcel["guide"], "datos_paquete_actualizados", self.actor)
        return updated

    def create(self, data, now=None):
        now = now or utcnow()
        cities = {city["code"] for city in self.store.destinations()}
        if data["origin"] not in cities or data["destination"] not in cities:
            raise OperationError("La ciudad de origen o destino no existe.", 422)
        if data["origin"] == data["destination"]:
            raise OperationError("El origen y el destino deben ser diferentes.", 422)
        measurements = {
            "width": data["width_cm"], "height": data["height_cm"], "depth": data["depth_cm"],
            "weight": data["weight_kg"], "can_rotate": data["can_rotate"],
        }
        route = {
            "origin": data["origin"], "destination": data["destination"], "weight": data["weight_kg"],
            "volume_cm3": data["width_cm"] * data["height_cm"] * data["depth_cm"],
        }
        ID = data.get("departure_id")
        recommendation = self.recommend(route, now=now)
        trip = self.pick_trip(recommendation, ID)
        day = now.astimezone(BOLIVIA).date()
        number = self.store.guide_number(data["destination"], day)
        if number > 9999:
            raise OperationError("Se agotó el correlativo diario para este destino.")
        guide = format_guide(data["destination"], day, number)
        sender = self.store.save_person(data["sender"])
        recipient = self.store.save_person(data["recipient"])
        self.store.insert("parcels", {
            "guide": guide, "bus_reference": trip["bus_code"] if trip else "",
            "status": "registrada", "sender_id": sender, "recipient_id": recipient,
            "origin": data["origin"], "destination": data["destination"],
            "departure_id": trip["id"] if trip else None, "registered_at": now,
            **measurements, "size": classify(measurements), "pieces": data["pieces"],
            "description": data["description"], "prepaid": data["mode"] == "prepago",
            "single_piece": data["pieces"] == 1, "authorized": data["authorized"],
            "fragile": data["fragile"], "special_conditions": data["special_conditions"],
            "requires_review": data["special_conditions"], "observations": data.get("observations"),
        })
        self.store.insert("payments", {"guide": guide, "mode": data["mode"], "total": data["amount"]}, "guide")
        for event in ("registro", "guia_generada"):
            self.store.event(guide, event, self.actor, after="registrada")
        parcel = self.transition(
            self.get(guide), "asignada_bus" if trip else "pendiente_transporte",
            ("bus_manual" if ID else "bus_automatico") if trip else "pendiente_transporte",
        )
        if data["mode"] == "prepago" and data["confirm_payment"]:
            parcel = self.pay(guide, data["amount"], data["payment_method"], uuid4())
        return parcel

    @staticmethod
    def pick_trip(recommendation, trip_id):
        first = recommendation["recommended"]
        if trip_id is None:
            return first
        trips = [first, *recommendation["alternatives"]] if first else []
        for trip in trips:
            if trip["id"] == trip_id:
                return trip
        raise OperationError("La salida seleccionada no admite esta encomienda.")

    def assign(self, parcel, key):
        if parcel["status"] not in {"pendiente_transporte", "asignada_bus"}:
            raise OperationError("La encomienda ya inició la carga o no está activa.")
        recommendation = self.recommend(parcel, parcel["departure_id"])
        trip = self.pick_trip(recommendation, key)
        if not trip:
            raise OperationError("Aún no hay una salida compatible.")
        return self.transition(
            parcel, "asignada_bus", "bus_manual" if key else "bus_automatico",
            departure_id=trip["id"], bus_reference=trip["bus_code"],
        )

    def pay(self, guide, amount, method, request_id):
        parcel = self.get(guide)
        existing = self.store.one("SELECT * FROM payment_transactions WHERE request_id=%s", (request_id,))
        if existing:
            if (existing["guide"], existing["amount"], existing["method"]) != (guide, amount, method):
                raise OperationError("La referencia de pago ya se usó para otra operación.")
            return parcel
        if parcel["status"] in {"entregada", "cancelada"} or not Decimal("0") < amount <= parcel["balance"]:
            raise OperationError("El importe debe ser positivo y no superar el saldo pendiente.")
        self.store.insert("payment_transactions", {
            "guide": guide, "amount": amount, "operator_id": self.actor,
            "method": method, "request_id": request_id,
        })
        self.store.update("payments", "guide", guide, {"paid": parcel["paid"] + amount})
        self.store.event(guide, "pago", self.actor, notes=f"Bs {amount:.2f} · {method}")
        return self.get(guide)

    def update_trip(self, trip_id, action, now=None):
        trip = self.store.trip(trip_id)
        if not trip:
            raise OperationError("No se encontró la salida.", 404)
        now = now or utcnow()
        allowed = {"load": SENDABLE, "depart": SENDABLE, "arrive": {"en_transito"}}
        next_state = {"load": "en_carga", "depart": "en_transito", "arrive": "llegada"}[action]
        if trip["status"] == next_state:
            return trip
        if trip["status"] not in allowed[action] or (action != "arrive" and not trip["enabled"]):
            raise OperationError("La salida no permite esta operación.")
        # La demo admite registrar la salida real antes de lo programado.
        clock_field = {"depart": "departed_at", "arrive": "arrived_at"}.get(action)
        changes = {clock_field: now} if clock_field else {}
        self.store.update("departures", "id", trip_id, {"status": next_state, **changes})
        for parcel in self.store.trip_parcels(trip_id):
            if action == "load" and parcel["status"] == "asignada_bus":
                self.transition(parcel, "en_carga", "carga")
            if action == "depart" and parcel["status"] in {"asignada_bus", "en_carga"}:
                self.transition(parcel, "en_transito", "salida_bus", departed_at=now)
            if action == "arrive" and parcel["status"] == "en_transito":
                self.store.update("parcels", "guide", parcel["guide"], {"arrived_at": now})
                self.store.event(parcel["guide"], "llegada_bus", self.actor)
        return self.store.trip(trip_id)
