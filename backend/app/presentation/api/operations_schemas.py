from datetime import datetime
from decimal import Decimal
from typing import Annotated, Literal
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, field_validator, model_validator

Money = Annotated[Decimal, Field(gt=0, max_digits=14, decimal_places=2)]
Dimension = Annotated[float, Field(gt=0, le=5000)]
Code = Annotated[str, Field(pattern=r"^[A-Z0-9-]{1,20}$")]
Guide = Annotated[str, Field(pattern=r"^[A-Za-z0-9_-]{1,60}$")]
Method = Literal["efectivo", "transferencia", "tarjeta_simulada"]
Channel = Literal["sms", "whatsapp", "email"]


class Form(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid", allow_inf_nan=False)


class Login(Form):
    username: str = Field(min_length=1, max_length=60)
    password: str = Field(min_length=1, max_length=256)


class Person(Form):
    full_name: str = Field(min_length=2, max_length=120)
    identity_number: str = Field(pattern=r"^[\w -]{2,32}$")
    complement: str = Field(default="", max_length=12)
    phone: str = Field(pattern=r"^\+?[0-9 ()-]{7,20}$")
    email: str | None = Field(default=None, pattern=r"^[^\s@]+@[^\s@]+\.[^\s@]+$", max_length=120)

    @field_validator("identity_number", "complement")
    @classmethod
    def normalize(cls, value):
        return value.upper()


class TransportRequest(Form):
    origin: Code
    destination: Code
    width_cm: Dimension
    height_cm: Dimension
    depth_cm: Dimension
    weight_kg: Dimension


class Shipment(TransportRequest):
    sender: Person
    recipient: Person
    pieces: int = Field(default=1, ge=1, le=100)
    description: str = Field(min_length=1, max_length=500)
    fragile: bool = False
    special_conditions: bool = False
    authorized: bool = False
    can_rotate: bool = False
    mode: Literal["prepago", "por_pagar"]
    amount: Money
    confirm_payment: bool = False
    payment_method: Method = "efectivo"
    departure_id: int | None = Field(default=None, gt=0)
    observations: str | None = Field(default=None, max_length=500)

    @model_validator(mode="after")
    def validate_payment(self):
        if self.mode == "por_pagar" and self.confirm_payment:
            raise ValueError("La modalidad por pagar se cobra al retirar.")
        return self


class ShipmentChange(Form):
    departure_id: int | None = Field(default=None, gt=0)
    recipient_id: int | None = Field(default=None, gt=0)
    reassign_bus: bool = False
    cancel: bool = False
    observations: str | None = Field(default=None, max_length=500)
    description: str | None = Field(default=None, min_length=1, max_length=500)
    width: Dimension | None = None
    height: Dimension | None = None
    depth: Dimension | None = None
    weight: Dimension | None = None
    pieces: int | None = Field(default=None, ge=1, le=100)
    fragile: bool | None = None
    special_conditions: bool | None = None
    authorized: bool | None = None
    can_rotate: bool | None = None


class Bus(Form):
    code: Code
    plate: Code
    max_weight_kg: Dimension
    max_volume_cm3: float = Field(gt=0, le=1_000_000_000)
    enabled: bool = True
    notes: str | None = Field(default=None, max_length=300)


class BusChange(Form):
    enabled: bool | None = None
    max_weight_kg: Dimension | None = None
    max_volume_cm3: float | None = Field(default=None, gt=0, le=1_000_000_000)
    notes: str | None = Field(default=None, max_length=300)


class Departure(Form):
    bus_id: int = Field(gt=0)
    origin: Code
    destination: Code
    scheduled_at: AwareDatetime
    estimated_arrival_at: AwareDatetime
    parcel_limit: int = Field(default=40, gt=0, le=1000)

    @model_validator(mode="after")
    def validate_route(self):
        if self.origin == self.destination or self.estimated_arrival_at <= self.scheduled_at:
            raise ValueError("La ruta debe conectar dos ciudades y llegar después de la salida.")
        return self


class Scan(Form):
    value: str = Field(min_length=1, max_length=100)


class ParcelRef(Form):
    guide: Guide


class Verification(ParcelRef):
    width: Dimension | None = None
    height: Dimension | None = None
    depth: Dimension | None = None
    weight: Dimension | None = None
    fragile: bool | None = None
    special_conditions: bool | None = None
    can_rotate: bool | None = None
    authorized: bool | None = None
    requires_review: bool = False
    damaged: bool = False
    observations: str | None = Field(default=None, max_length=500)


class Reservation(ParcelRef):
    code: Code | None = None


class Deposit(ParcelRef):
    present: bool
    closed: bool


class Reassign(ParcelRef):
    code: Code
    confirmed: bool = False


class Release(ParcelRef):
    empty: bool


class SlotChange(Form):
    enabled: bool | None = None
    width: Dimension | None = None
    height: Dimension | None = None
    depth: Dimension | None = None
    weight: Dimension | None = None
    opening_width: Dimension | None = None
    opening_height: Dimension | None = None
    accepts_fragile: bool | None = None


class LockerEvent(Form):
    event: Literal["fallo_siguiente", "retirar_paquete", "cerrar"]


class QRCredential(Form):
    token: str = Field(min_length=1, max_length=120)


class PickupConfirmation(QRCredential):
    removed: bool
    closed: bool


class Assisted(ParcelRef):
    identity_number: str = Field(min_length=2, max_length=32)
    complement: str = Field(default="", max_length=12)
    confirmed: bool


class Payment(ParcelRef):
    amount: Money
    method: Method
    request_id: UUID


class Notice(Form):
    channel: Channel = "sms"


class ParcelNotice(Notice, ParcelRef):
    pass


class SimulationEvent(Form):
    id: UUID
    scenario: Literal["E0", "E1", "E2"]
    kind: Literal["llegada_bus","descarga","recepcion","clasificacion","almacenamiento",
                  "llegada_destinatario","inicio_atencion","fin_atencion","retiro","liberacion"]
    occurred_at: AwareDatetime
    guide: Guide | None = None
    slot_code: Code | None = None
    data: dict = Field(default_factory=dict)


class SimulationBatch(Form):
    events: list[SimulationEvent] = Field(min_length=1, max_length=1000)


class Trace(Form):
    guide: str
    status: str
    origin: str | None
    destination: str | None
    registered_at: datetime
    departed_at: datetime | None
    arrived_at: datetime | None
    available_at: datetime | None
    picked_up_at: datetime | None
