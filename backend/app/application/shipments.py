from datetime import timedelta
from decimal import Decimal
from uuid import uuid4

from psycopg.types.json import Jsonb

from app.application.pricing import calculate_quote

from app.application.warehouse import OperationError
from app.domain.logistics import (
    BOLIVIA, SENDABLE, TRANSITIONS, classify, format_guide, locker_compatible,
    suitable_departures, utcnow,
)


class Shipments:
    def __init__(self, store, actor=None, load_minutes=15):
        self.store = store
        self.actor = actor
        self.load_minutes = max(120, load_minutes)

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
        if data.get("transport_mode", "terrestre") != "terrestre":
            raise OperationError("El alcance operativo actual es únicamente terrestre.", 422)
        route = self.store.trips(
            data["origin"], data["destination"], limit=1000,
            company_id=data.get("carrier_company_id"), transport_mode=data.get("transport_mode"),
            available_after=(now or utcnow()) + timedelta(minutes=self.load_minutes), available_only=True,
        )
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
        if {"weight", "width", "height", "depth", "service_type", "is_moving", "can_rotate"}.intersection(changes):
            requested_type = changes.get("service_type", parcel.get("service_type", "encomienda"))
            moving = changes.get("is_moving", parcel.get("is_moving", False))
            measurements = {
                "width": values["width"], "height": values["height"], "depth": values["depth"],
                "weight": values["weight"], "can_rotate": values.get("can_rotate", False),
            }
            updates["service_type"] = (
                "carga" if requested_type == "carga" or moving or values["weight"] >= 30
                or not locker_compatible(measurements) else "encomienda"
            )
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
        tenant = self.store.tenant()
        if not self.store.one("SELECT id FROM companies WHERE id=%s AND active", (tenant["company_id"],)):
            raise OperationError("La empresa no está habilitada para registrar nuevas guías.", 403)
        cities = {city["code"] for city in self.store.destinations()}
        if data["origin"] not in cities or data["destination"] not in cities:
            raise OperationError("La ciudad de origen o destino no existe.", 422)
        if data["origin"] == data["destination"]:
            raise OperationError("El origen y el destino deben ser diferentes.", 422)
        modality = data.get("transport_mode", "terrestre")
        if modality != "terrestre":
            raise OperationError("El alcance operativo actual es únicamente terrestre.", 422)
        carrier_company_id = data.get("carrier_company_id") or tenant["company_id"]
        carrier = self.store.one("""
            SELECT id,name,transport_modes FROM companies WHERE id=%s AND active
        """, (carrier_company_id,))
        if not carrier or modality not in carrier["transport_modes"]:
            raise OperationError("Selecciona una empresa habilitada para esta modalidad.", 422)
        corporate_account_code = data.get("corporate_account_code")
        corporate_account = None
        if data["mode"] == "cuenta_corporativa":
            corporate_account = self.store.one("""
                SELECT code,locker_eligible FROM corporate_accounts
                WHERE company_id=%s AND code=%s AND active
            """, (tenant["company_id"], corporate_account_code))
            if not corporate_account:
                raise OperationError("La cuenta corporativa no está activa para esta empresa.", 422)
        quote = calculate_quote(self.store, data) if data.get("amount") is None else None
        amount = Decimal(quote["total"]) if quote else data["amount"]
        if data.get("expected_quote") is not None and data["expected_quote"] != amount:
            raise OperationError("La tarifa cambió. Actualiza la cotización antes de guardar.", 409)
        measurements = {
            "width": data["width_cm"], "height": data["height_cm"], "depth": data["depth_cm"],
            "weight": data["weight_kg"], "can_rotate": data["can_rotate"],
        }
        route = {
            "origin": data["origin"], "destination": data["destination"], "weight": data["weight_kg"],
            "transport_mode": modality,
            "carrier_company_id": carrier_company_id,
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
        package_size = classify(measurements)
        locker_measurements = {**measurements, "weight": data["weight_kg"]}
        service_type = (
            "carga" if data.get("service_type") == "carga" or data.get("is_moving")
            or data["weight_kg"] >= 30 or not locker_compatible(locker_measurements) else "encomienda"
        )
        self.store.insert("parcels", {
            "guide": guide, "bus_reference": trip["bus_code"] if trip else "",
            "company_id": tenant["company_id"], "site_code": tenant["site_code"],
            "carrier_company_id": carrier_company_id,
            "carrier_reference": data.get("carrier_reference"),
            "service_type": service_type, "is_moving": data.get("is_moving", False),
            "corporate_account_code": corporate_account_code,
            "status": "registrada", "sender_id": sender, "recipient_id": recipient,
            "origin": data["origin"], "destination": data["destination"],
            "departure_id": trip["id"] if trip else None, "registered_at": now,
            "transport_mode": modality, "transport_quote": Jsonb(quote) if quote else None,
            **measurements, "size": package_size, "pieces": data["pieces"],
            "description": data["description"], "prepaid": data["mode"] == "prepago",
            "single_piece": data["pieces"] == 1, "authorized": data["authorized"],
            "fragile": data["fragile"], "special_conditions": data["special_conditions"],
            "requires_review": data["special_conditions"], "observations": data.get("observations"),
        })
        self.store.insert("payments", {"guide": guide, "mode": data["mode"], "total": amount}, "guide")
        for event in ("registro", "guia_generada"):
            self.store.event(guide, event, self.actor, after="registrada")
        parcel = self.transition(
            self.get(guide), "asignada_bus" if trip else "pendiente_transporte",
            ("bus_manual" if ID else "bus_automatico") if trip else "pendiente_transporte",
        )
        if data["mode"] == "prepago" and data["confirm_payment"]:
            parcel = self.pay(guide, amount, data["payment_method"], uuid4())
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
