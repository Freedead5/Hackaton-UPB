from typing import Protocol

from app.application.warehouse import OperationError
from app.domain.logistics import utcnow

MESSAGES = {
    "registro": "Registramos tu encomienda {guide}.",
    "transito": "Tu encomienda {guide} está en tránsito.",
    "disponible": "Tu encomienda {guide} está disponible para retiro.",
    "retiro_72h": "Tu encomienda {guide} lleva más de 72 horas disponible para retiro.",
    "incidencia": "Tu encomienda {guide} está en revisión. Consulta con la transportadora.",
    "retiro": "Se confirmó el retiro de tu encomienda {guide}.",
}


class NotificationProvider(Protocol):
    def send(self, message: dict) -> str: ...


class SimulatedNotificationProvider:
    def send(self, message: dict) -> str:
        return "simulada"


class Notifications:
    def __init__(self, store, actor=None, provider: NotificationProvider | None = None):
        self.store = store
        self.actor = actor
        self.provider = provider or SimulatedNotificationProvider()

    def send(self, parcel, kind, channel="sms", alert_id=None):
        if kind == "disponible" and parcel["status"] != "disponible":
            raise OperationError("Confirma el depósito antes de avisar disponibilidad.")
        guide = parcel["guide"]
        message = self.store.notification(
            guide, kind, channel, parcel["recipient_id"], MESSAGES[kind].format(guide=guide), alert_id,
        )
        if message["sent_at"] or message["attempts"] >= 3 or message["resolved_at"]:
            return message
        try:
            state = self.provider.send(message)
            changes = {"status": state, "sent_at": utcnow(), "error": None}
        except Exception as exc:
            changes = {"status": "fallida", "error": type(exc).__name__}
        self.store.update("notifications", "id", message["id"], {
            "attempts": message["attempts"] + 1, **changes,
        })
        self.store.event(guide, "notificacion_" + changes["status"], self.actor, notes=kind + " · " + channel)
        return self.store.one("SELECT * FROM notifications WHERE id=%s", (message["id"],))

    def check(self):
        alerts = self.store.check_alerts()
        for item in alerts:
            self.store.event(item["guide"], "alerta_72h", self.actor)
        return alerts
