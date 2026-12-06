import hmac
from datetime import timedelta
from zoneinfo import ZoneInfo

from app.application.site_hours import is_open_at
from app.application.warehouse import OperationError
from app.domain.logistics import eligible, utcnow


class PickupVisits:
    def __init__(self, store, secret, actor=None):
        self.store = store
        self.secret = secret.encode()
        self.actor = actor

    def access_code(self, guide):
        return hmac.digest(self.secret, ("rack-visit:" + guide).encode(), "sha256").hex()[:32].upper()

    def ownership_code(self, guide):
        return hmac.digest(self.secret, ("customer-claim:" + guide).encode(), "sha256").hex()[:32].upper()

    def locker_access_code(self, guide):
        return hmac.digest(self.secret, ("locker-appointment:" + guide).encode(), "sha256").hex()[:32].upper()

    def active_parcel(self, guide):
        parcel = self.store.parcel(guide)
        if parcel and parcel["status"] == "disponible" and parcel["slot_kind"] == "rack":
            return parcel
        return None

    def authorize(self, guide, code):
        valid = hmac.compare_digest(self.access_code(guide).encode(), code.strip().upper().encode())
        return self.active_parcel(guide) if valid else None

    def active_locker_parcel(self, guide):
        parcel = self.store.parcel(guide)
        if (parcel and parcel["status"] == "disponible" and parcel["slot_kind"] == "casillero"
                and eligible(parcel)):
            return parcel
        return None

    def authorize_locker(self, guide, code):
        valid = hmac.compare_digest(
            self.locker_access_code(guide).encode(), code.strip().upper().encode()
        )
        return self.active_locker_parcel(guide) if valid else None

    def schedule(self, parcel, scheduled_at):
        now = utcnow()
        if not now < scheduled_at <= now + timedelta(days=30):
            raise OperationError("Elige una fecha futura dentro de los próximos 30 días.", 422)
        site = self.store.one("SELECT timezone FROM warehouses WHERE code=%s", (parcel["site_code"],))
        local_datetime = scheduled_at.astimezone(ZoneInfo(site["timezone"]))
        if not is_open_at(self.store, parcel["site_code"], local_datetime):
            raise OperationError("La cita debe estar dentro del horario de atención de la sede.", 422)
        guide = parcel["guide"]
        visit = self.store.pickup_visit(guide)
        if visit and visit["arrived_at"]:
            raise OperationError("La llegada ya está registrada.")
        if visit and visit["scheduled_at"] == scheduled_at:
            return visit
        if visit:
            self.store.update("pickup_visits", "guide", guide, {"scheduled_at": scheduled_at})
        else:
            self.store.insert("pickup_visits", {"guide": guide, "scheduled_at": scheduled_at})
        self.store.event(guide, "cita_retiro_programada", slot=parcel["slot_code"], notes=scheduled_at.isoformat())
        return self.store.pickup_visit(guide)

    def arrive(self, parcel):
        guide = parcel["guide"]
        visit = self.store.pickup_visit(guide)
        if visit and visit["arrived_at"]:
            return visit
        now = utcnow()
        if visit:
            self.store.update("pickup_visits", "guide", guide, {"arrived_at": now})
        else:
            self.store.insert("pickup_visits", {"guide": guide, "arrived_at": now})
        if not any(item["kind"] == "llegada_destinatario" for item in self.store.history(guide)):
            self.store.event(guide, "llegada_destinatario", slot=parcel["slot_code"], notes="Portal del cliente")
        return self.store.pickup_visit(guide)

    def acknowledge(self, guide):
        parcel = self.active_parcel(guide)
        visit = self.store.pickup_visit(guide)
        if not parcel or not visit or not visit["arrived_at"]:
            raise OperationError("No hay una llegada activa para esta encomienda.", 404)
        if not visit["acknowledged_at"]:
            now = utcnow()
            self.store.update("pickup_visits", "guide", guide, {"acknowledged_at": now})
            kinds = {item["kind"] for item in self.store.history(guide)}
            if "atencion_iniciada" not in kinds:
                self.store.event(guide, "atencion_iniciada", self.actor, slot=parcel["slot_code"],
                                 notes="Aviso del cliente atendido")
        return self.store.pickup_visit(guide)
